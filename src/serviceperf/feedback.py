"""Themes in free-text feedback: what people write about, and whether it changes.

How the themes are found:

1. Identical comments are counted once. Short answers such as "Easy" or
   "Thanks" repeat a lot, and if every copy counted, a few frequent
   phrasings would split into themes of their own and crowd out the rest.
   Every copy still gets the theme of its wording.
2. Each distinct comment becomes a TF-IDF vector of its words and word
   pairs, leaving out common English words.
3. Average-linkage hierarchical clustering on cosine distance joins the most
   alike comments step by step into a tree, and cutting the tree gives the
   themes. How many themes to keep is a judgment, so it is set in the
   config. With `auto`, the tree is cut where the next join would bring
   together groups much less alike than any join before it (its largest
   gap): a starting point, not an answer.
4. Each theme is labelled with the terms most over-represented in it and
   shown with the distinct comments closest to its centre, after masking
   anything that looks like an email address, phone number, postal code or
   long number.
5. Theme shares are compared across groups, such as the old and new
   versions of a form, with a chi-square test and an interval for the
   change in each theme's share.

Everything runs offline. Optionally, Claude names and describes each theme.
That is off by default; when switched on it sends only each theme's masked
examples and top terms (never the comments file), and if the call fails the
term labels stay.

TF-IDF groups comments that share words, so comments describing the same
problem in entirely different words can land in different themes.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import BaseModel
from scipy import stats

from serviceperf import warehouse
from serviceperf.config import ConfigError, FeedbackConfig

TOO_SHORT = 0  # the theme number of comments with no words left to compare
TOO_SHORT_LABEL = "too short to group"

# --------------------------------------------------------------------------
# Masking
# --------------------------------------------------------------------------

_MASKS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?!\d)"), "[phone]"),
    (
        re.compile(r"\b[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z][ -]?\d[ABCEGHJ-NPRSTV-Z]\d\b", re.I),
        "[postal code]",
    ),
    (re.compile(r"\d{5,}"), "[number]"),
]


def mask(text: str) -> str:
    """Hide anything that looks like an email, phone number, postal code or long number."""
    for pattern, token in _MASKS:
        text = pattern.sub(token, text)
    return text


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def load_comments(con, fb: FeedbackConfig) -> pd.DataFrame:
    """Non-empty comments with their date, and group and id when configured."""
    table = f"src_{fb.source}"
    cols = warehouse.columns_of(con, table)
    wanted = {"text": fb.text_column, "date": fb.date_column}
    if fb.group_column:
        wanted["group"] = fb.group_column
    if fb.id_column:
        wanted["id"] = fb.id_column
    missing = [c for c in wanted.values() if c not in cols]
    if missing:
        raise ConfigError(
            f"feedback: source '{fb.source}' has no column {missing}; it has {list(cols)}"
        )
    select = ", ".join(f"{warehouse.q(c)} AS {warehouse.q(k)}" for k, c in wanted.items())
    df = con.execute(
        f"SELECT {select} FROM {table} WHERE {warehouse.q(fb.text_column)} IS NOT NULL"
    ).df()
    df["text"] = df["text"].astype(str).str.strip()
    df = df[df["text"] != ""].reset_index(drop=True)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df


# --------------------------------------------------------------------------
# Finding the themes
# --------------------------------------------------------------------------


def _key(text: str) -> str:
    return " ".join(text.casefold().split())


def vectorise(texts):
    from sklearn.feature_extraction.text import TfidfVectorizer

    # A term must appear in at least two distinct comments to count, so a
    # one-off typo or name cannot hold a theme together.
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=2, sublinear_tf=True)
    try:
        X = vec.fit_transform(texts)
    except ValueError as exc:
        raise ConfigError("feedback: the comments share too few words to find themes") from exc
    return X.tocsr(), np.array(vec.get_feature_names_out())


def _tree(X):
    """Average-linkage tree on cosine distance between the rows of X."""
    from scipy.cluster.hierarchy import linkage
    from scipy.spatial.distance import squareform

    # TF-IDF rows have unit length, so cosine distance is one minus the dot
    # product; computing it from the sparse matrix avoids a dense copy of X.
    dist = 1.0 - (X @ X.T).toarray()
    np.fill_diagonal(dist, 0.0)
    return linkage(squareform(np.clip(dist, 0.0, 2.0), checks=False), method="average")


def _cut(tree, k: int) -> np.ndarray:
    from scipy.cluster.hierarchy import fcluster

    return fcluster(tree, k, criterion="maxclust")


def _gaps(tree, lo: int, hi: int) -> dict[int, float]:
    """For each k, how much less alike the next join is than the one that made k groups."""
    h = tree[:, 2]
    return {k: float(h[-(k - 1)] - h[-k]) for k in range(lo, hi + 1)}


def _centroids(X, labels: np.ndarray, k: int) -> np.ndarray:
    cent = np.vstack([np.asarray(X[labels == j].mean(axis=0)).ravel() for j in range(1, k + 1)])
    return cent / np.maximum(np.linalg.norm(cent, axis=1, keepdims=True), 1e-12)


def _label_terms(ranked, n: int) -> list[str]:
    """The top terms, skipping any that adds no word the earlier ones lack."""
    chosen: list[str] = []
    words: set[str] = set()
    for term in ranked:
        new = set(term.split())
        if new <= words:
            continue
        chosen.append(term)
        words |= new
        if len(chosen) == n:
            break
    return chosen


def _describe(X, terms, distinct: pd.DataFrame, n_examples: int) -> list[dict]:
    w = distinct["comments"].to_numpy(float)
    present = (X > 0).astype(float)
    n_words = np.array([t.count(" ") + 1 for t in terms])
    total = int(w.sum())
    themes = []
    for t in sorted(distinct["theme"].unique()):
        rows = np.flatnonzero(distinct["theme"].to_numpy() == t)
        size = int(w[rows].sum())
        entry = {"theme": int(t), "comments": size, "share": size / total, "distinct": len(rows)}
        if t == TOO_SHORT:
            examples = distinct["text"].iloc[rows[np.argsort(-w[rows])][:n_examples]]
            entry.update(label=TOO_SHORT_LABEL, terms=[], examples=[mask(x) for x in examples])
            themes.append(entry)
            continue
        # Terms by the share of this theme's comments that use them, less the
        # share of all other comments that do. The word every comment in a
        # theme shares (address, payment) comes first, and words common to
        # every theme label none of them.
        others = np.ones(len(distinct), dtype=bool)
        others[rows] = False
        inside = np.asarray(present[rows].T @ w[rows]).ravel() / w[rows].sum()
        outside = np.asarray(present[others].T @ w[others]).ravel() / max(w[others].sum(), 1)
        # Ties are words that always appear together; the word pair says more.
        order = np.lexsort((terms, -n_words, -(inside - outside)))
        top = _label_terms(terms[order[:40]], 8)
        # The label keeps to single words used in at least a quarter of the
        # theme's comments, so it describes the theme, not one phrasing.
        label = [terms[i] for i in order[:40] if n_words[i] == 1 and inside[i] >= 0.25][:3]
        mean = np.asarray(X[rows].T @ w[rows]).ravel() / w[rows].sum()
        centre = mean / max(np.linalg.norm(mean), 1e-12)
        closest = rows[np.argsort(-np.asarray(X[rows] @ centre).ravel())][:n_examples]
        entry.update(
            label=" / ".join(label or top[:1]),
            terms=top,
            examples=[mask(x) for x in distinct["text"].iloc[closest]],
        )
        themes.append(entry)
    return themes


# --------------------------------------------------------------------------
# Comparing groups and checking against a known truth
# --------------------------------------------------------------------------


def compare_groups(df: pd.DataFrame, labels: dict[int, str], alpha: float = 0.05) -> dict | None:
    """Theme shares by group, in date order, and the change from the first group to the last."""
    if "group" not in df:
        return None
    d = df.dropna(subset=["group"]).assign(group=lambda x: x["group"].astype(str))
    order = d.groupby("group")["date"].median().sort_values(na_position="last").index.tolist()
    if len(order) < 2:
        return None
    ct = pd.crosstab(d["theme"], d["group"]).reindex(columns=order, fill_value=0)
    chi = stats.chi2_contingency(ct.to_numpy())
    n = ct.sum()
    first, last = order[0], order[-1]
    z = stats.norm.ppf(1 - alpha / 2)
    rows = []
    for t in ct.index:
        p0, p1 = ct.at[t, first] / n[first], ct.at[t, last] / n[last]
        se = math.sqrt(p0 * (1 - p0) / n[first] + p1 * (1 - p1) / n[last])
        rows.append(
            {
                "theme": int(t),
                "label": labels[int(t)],
                "comments": {g: int(ct.at[t, g]) for g in order},
                "shares": {g: float(ct.at[t, g] / n[g]) for g in order},
                "change": float(p1 - p0),
                "ci_low": float(p1 - p0 - z * se),
                "ci_high": float(p1 - p0 + z * se),
            }
        )
    return {
        "order": order,
        "comments": {g: int(n[g]) for g in order},
        "chi_square": float(chi.statistic),
        "dof": int(chi.dof),
        "p_value": float(chi.pvalue),
        "alpha": alpha,
        "themes": rows,
    }


def by_month(df: pd.DataFrame, labels: dict[int, str]) -> pd.DataFrame:
    d = df.dropna(subset=["date"])
    month = d["date"].dt.to_period("M").dt.to_timestamp().rename("month")
    counts = d.groupby([month, d["theme"]]).size().rename("comments").reset_index()
    counts["share"] = counts["comments"] / counts.groupby("month")["comments"].transform("sum")
    counts["label"] = counts["theme"].map(labels)
    return counts


def _read_truth(fb: FeedbackConfig) -> pd.DataFrame:
    path = fb.truth
    if not path.exists():
        raise ConfigError(f"feedback: truth file not found: {path} (run perf synth)")
    truth = pd.read_csv(path, dtype=str)
    tid = fb.truth_id_column or fb.id_column
    if tid not in truth or "theme" not in truth:
        raise ConfigError(f"feedback: the truth file needs columns '{tid}' and 'theme'")
    return truth[[tid, "theme"]].rename(columns={tid: "id", "theme": "true_theme"})


def evaluate(df: pd.DataFrame, truth: pd.DataFrame) -> dict:
    from sklearn import metrics as skm

    m = df.assign(id=df["id"].astype(str)).merge(truth, on="id")
    if m.empty:
        raise ConfigError("feedback: no comment ids match the truth file")
    found, true = m["theme"].to_numpy(), m["true_theme"].to_numpy()
    h, c, v = skm.homogeneity_completeness_v_measure(true, found)
    ct = pd.crosstab(m["theme"], m["true_theme"])
    per_found = [
        {
            "theme": int(t),
            "main_true_theme": str(ct.loc[t].idxmax()),
            "purity": float(ct.loc[t].max() / ct.loc[t].sum()),
        }
        for t in ct.index
    ]
    per_true = [
        {
            "true_theme": str(tt),
            "main_theme": int(ct[tt].idxmax()),
            "recall": float(ct[tt].max() / ct[tt].sum()),
        }
        for tt in ct.columns
    ]
    recovered = sorted({r["main_true_theme"] for r in per_found})
    return {
        "comments_matched": len(m),
        "adjusted_rand_index": float(skm.adjusted_rand_score(true, found)),
        "homogeneity": float(h),
        "completeness": float(c),
        "v_measure": float(v),
        "true_themes": int(ct.shape[1]),
        "recovered": len(recovered),
        "themes_found": per_found,
        "true_themes_detail": per_true,
    }


# --------------------------------------------------------------------------
# Optional theme names from Claude
# --------------------------------------------------------------------------


class _ThemeName(BaseModel):
    theme: int
    name: str
    summary: str


class _ThemeNames(BaseModel):
    themes: list[_ThemeName]


_SYSTEM = (
    "You name themes that clustering found in public feedback about a government digital "
    "service. For each theme you get its most distinctive terms and a few example comments. "
    "Give each theme a plain-language name of two to five words, in lower case, and one "
    "sentence on what people say about it. Describe only what the examples show: no "
    "quotes, no invented details and no personal information. If a theme's examples share "
    "no clear topic, name it 'mixed comments'."
)


def name_themes(themes: list[dict], model: str, client=None, cache: Path | None = None):
    """Names and one-line summaries from Claude, or nothing if the call is not possible.

    Returns (names by theme number, a note on what happened). Only the terms
    and masked examples in `themes` are sent.
    """
    payload = json.dumps(
        [{k: t[k] for k in ("theme", "terms", "examples")} for t in themes if t["theme"]],
        indent=1,
    )
    key = hashlib.sha256(f"{model}\n{_SYSTEM}\n{payload}".encode()).hexdigest()
    cached = json.loads(cache.read_text(encoding="utf-8")) if cache and cache.exists() else {}
    if key in cached:
        return {int(k): v for k, v in cached[key].items()}, {"used": True, "model": model}
    if client is None:
        try:
            import anthropic
        except ImportError:
            reason = (
                "the anthropic package is not installed "
                "(pip install 'alberta-service-performance-analytics[anthropic]')"
            )
            return {}, {"used": False, "reason": reason}
    # The summarizer is optional by design: whatever stops it (no credentials,
    # no network, a rate limit), the offline labels stand and the reason is
    # reported, rather than the whole analysis failing.
    try:
        client = client or anthropic.Anthropic()
        response = client.beta.messages.parse(
            model=model,
            max_tokens=8000,
            system=_SYSTEM,
            messages=[{"role": "user", "content": f"Themes:\n{payload}"}],
            output_format=_ThemeNames,
            # If a safety classifier declines, the API retries on a fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except Exception as exc:  # noqa: BLE001
        return {}, {"used": False, "reason": f"{type(exc).__name__}: {exc}"}
    if response.stop_reason == "refusal" or response.parsed_output is None:
        return {}, {
            "used": False,
            "reason": f"no usable answer (stop reason {response.stop_reason})",
        }
    known = {t["theme"] for t in themes}
    names = {
        t.theme: {"name": t.name.strip()[:60], "summary": t.summary.strip()}
        for t in response.parsed_output.themes
        if t.theme in known and t.name.strip()
    }
    if cache:
        cached[key] = names
        cache.write_text(json.dumps(cached, indent=1), encoding="utf-8")
    return names, {"used": True, "model": model}


# --------------------------------------------------------------------------
# Running the analysis
# --------------------------------------------------------------------------


@dataclass
class FeedbackResult:
    summary: dict
    assignments: pd.DataFrame
    monthly: pd.DataFrame


def run(
    con, fb: FeedbackConfig, seed: int = 42, cache_dir: Path | None = None, log=print, client=None
) -> FeedbackResult:
    df = load_comments(con, fb)
    if df.empty:
        raise ConfigError(f"feedback: no comments in '{fb.text_column}' of source '{fb.source}'")
    df["key"] = df["text"].map(_key)
    distinct = (
        df.groupby("key", sort=True)
        .agg(text=("text", "first"), comments=("text", "size"))
        .reset_index()
    )
    X, terms = vectorise(distinct["text"])
    usable = np.flatnonzero(X.getnnz(axis=1) > 0)
    if len(usable) <= fb.min_themes:
        raise ConfigError(
            f"feedback: only {len(usable)} distinct comments have words to compare, "
            f"too few for {fb.min_themes} themes"
        )
    rng = np.random.default_rng(seed)
    clustered = usable
    if len(usable) > fb.max_distinct:
        clustered = np.sort(rng.choice(usable, fb.max_distinct, replace=False))
        log(f"  clustering {fb.max_distinct:,} of {len(usable):,} distinct comments")
    tree = _tree(X[clustered])
    hi = min(fb.max_themes, len(clustered) - 1)
    lo = min(fb.min_themes, hi)
    gaps = _gaps(tree, lo, hi)
    if fb.n_themes == "auto":
        k, how = max(gaps, key=gaps.get), "largest gap in the tree"
    else:
        if fb.n_themes >= len(clustered):
            raise ConfigError(
                f"feedback: n_themes is {fb.n_themes} but there are only "
                f"{len(clustered)} distinct comments to group"
            )
        k, how = fb.n_themes, "set in the config"
    labels = np.full(len(distinct), TOO_SHORT)
    labels[clustered] = _cut(tree, k)
    rest = np.setdiff1d(usable, clustered)
    if len(rest):
        centres = _centroids(X[clustered], labels[clustered], k)
        labels[rest] = np.asarray(X[rest] @ centres.T).argmax(axis=1).ravel() + 1
    # Number the themes by size, largest first.
    sizes = pd.Series(distinct["comments"].to_numpy()).groupby(labels).sum()
    sizes = sizes.drop(TOO_SHORT, errors="ignore").sort_values(ascending=False, kind="stable")
    renumber = {old: new for new, old in enumerate(sizes.index, start=1)} | {TOO_SHORT: TOO_SHORT}
    distinct["theme"] = pd.Series(labels).map(renumber).to_numpy()

    themes = _describe(X, terms, distinct, fb.examples)
    summarizer = {"used": False, "reason": "off (summarizer: none)"}
    if fb.summarizer == "anthropic":
        cache = cache_dir / "feedback_names_cache.json" if cache_dir else None
        names, summarizer = name_themes(themes, fb.model, client=client, cache=cache)
        if not summarizer["used"]:
            log(f"  theme names from Claude not used: {summarizer['reason']}")
        for t in themes:
            t.update(names.get(t["theme"], {}))
    names_by_theme = {t["theme"]: t.get("name") or t["label"] for t in themes}

    df["theme"] = df["key"].map(distinct.set_index("key")["theme"]).astype(int)
    df["theme_label"] = df["theme"].map(names_by_theme)
    summary = {
        "source": fb.source,
        "comments": len(df),
        "distinct": len(distinct),
        "clustered": len(clustered),
        "n_themes": len(sizes),
        "selection": {"method": how, "k": int(k), "gaps": {str(j): g for j, g in gaps.items()}},
        "themes": themes,
        "summarizer": summarizer,
    }
    groups = compare_groups(df, names_by_theme)
    if groups:
        groups["column"] = fb.group_column
        summary["groups"] = groups
    if fb.truth:
        truth = _read_truth(fb)
        summary["evaluation"] = evaluate(df, truth)
        # Agreement at every size the tree allows, so the choice of size can
        # be judged against the truth.
        key_of = distinct["key"].to_numpy()
        by_k = {}
        for j in range(lo, hi + 1):
            cut = dict(zip(key_of[clustered], _cut(tree, j), strict=True))
            sub = df[df["key"].isin(cut)]
            ev = evaluate(sub.assign(theme=sub["key"].map(cut)), truth)
            by_k[str(j)] = ev["adjusted_rand_index"]
        summary["evaluation"]["adjusted_rand_index_by_k"] = by_k
    summary["narrative"] = narrative(summary)
    cols = [c for c in ("id", "date", "group") if c in df] + ["theme", "theme_label"]
    return FeedbackResult(summary, df[cols], by_month(df, names_by_theme))


def _name(t: dict) -> str:
    return t.get("name") or t["label"]


def narrative(s: dict) -> str:
    found = [t for t in s["themes"] if t["theme"] != TOO_SHORT]
    parts = [
        f"Of {s['comments']:,} comments ({s['distinct']:,} distinct wordings), the analysis "
        f'found {len(found)} themes. The largest is "{_name(found[0])}", with '
        f"{found[0]['share']:.0%} of comments."
    ]
    g = s.get("groups")
    if g:
        r = max(g["themes"], key=lambda row: abs(row["change"]))
        first, last, col = g["order"][0], g["order"][-1], g["column"]
        level = f"{1 - g['alpha']:.0%} CI"
        parts.append(
            f'Between {col} "{first}" and {col} "{last}", "{r["label"]}" changed the '
            f"most: from {r['shares'][first]:.1%} of comments to {r['shares'][last]:.1%} "
            f"({r['change'] * 100:+.1f} points, {level} {r['ci_low'] * 100:+.1f} to "
            f"{r['ci_high'] * 100:+.1f})."
        )
        if g["p_value"] < g["alpha"]:
            parts.append(
                "Differences in the theme mix this large are unlikely to be chance "
                f"(chi-square p {_p(g['p_value'])})."
            )
        else:
            parts.append(
                "The theme mix differs by no more than chance would explain "
                f"(chi-square p {_p(g['p_value'])})."
            )
    ev = s.get("evaluation")
    if ev:
        parts.append(
            "Because the comments are synthetic, their true themes are known: the themes "
            f"found agree with them with an adjusted Rand index of "
            f"{ev['adjusted_rand_index']:.2f} (1 is perfect agreement, 0 what chance would "
            f"give), and {ev['recovered']} of the {ev['true_themes']} planted themes are the "
            "main topic of a theme found."
        )
    return " ".join(parts)


def _p(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"= {p:.3f}"


def write_results(result: FeedbackResult, out_dir: Path) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, df in (("feedback_assignments", result.assignments),
                     ("feedback_by_month", result.monthly)):  # fmt: skip
        for fmt in ("parquet", "csv"):
            path = out_dir / f"{name}.{fmt}"
            if fmt == "parquet":
                df.to_parquet(path, index=False)
            else:
                df.to_csv(path, index=False)
            paths.append(path)
    path = out_dir / "feedback.json"
    path.write_text(json.dumps(result.summary, indent=2, default=str), encoding="utf-8")
    paths.append(path)
    return paths
