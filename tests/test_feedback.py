import json
from types import SimpleNamespace

import duckdb
import numpy as np
import pandas as pd
import pytest

from serviceperf import feedback
from serviceperf.config import ConfigError, FeedbackConfig


def _fb(synth_dir, **kw) -> FeedbackConfig:
    base = dict(
        source="survey", text_column="feedback_text", date_column="response_date",
        group_column="version", id_column="session_id", n_themes=7,
        truth=synth_dir / "feedback_truth.csv",
    )  # fmt: skip
    base.update(kw)
    return FeedbackConfig.model_validate(base)


@pytest.fixture
def con(synth_dir):
    c = duckdb.connect()
    c.execute(
        "CREATE TABLE src_survey AS SELECT * FROM read_csv(?)", [str(synth_dir / "survey.csv")]
    )
    yield c
    c.close()


def _add(con, texts: list[str], date="2025-10-15", version="new"):
    for i, text in enumerate(texts):
        con.execute(
            "INSERT INTO src_survey (session_id, response_date, version, feedback_text) "
            "VALUES (?, ?, ?, ?)",
            [f"X{i:06d}", date, version, text],
        )


def test_mask_hides_identifiers_and_leaves_ordinary_text():
    text = (
        "Call 403-555-0199 or (780) 555 0123, write to jane.doe+x@example.ca, "
        "I live at T2P 1J9 (t2p1j9) and my file is 123456789."
    )
    assert feedback.mask(text) == (
        "Call [phone] or [phone], write to [email], "
        "I live at [postal code] ([postal code]) and my file is [number]."
    )
    plain = "The address lookup said my postal code was not valid after 3 tries in 2025."
    assert feedback.mask(plain) == plain


def test_label_terms_skip_terms_that_add_no_new_word():
    ranked = ["address", "address lookup", "lookup", "search", "address search", "street"]
    assert feedback._label_terms(ranked, 3) == ["address", "address lookup", "search"]


def test_themes_recover_the_planted_ones(con, synth_dir):
    res = feedback.run(con, _fb(synth_dir), log=lambda m: None)
    s = res.summary
    assert s["n_themes"] == 7 and s["selection"]["method"] == "set in the config"
    assert s["distinct"] < s["comments"]  # copies are clustered once
    ev = s["evaluation"]
    assert ev["adjusted_rand_index"] > 0.85
    assert ev["recovered"] == ev["true_themes"] == 7
    assert set(ev["adjusted_rand_index_by_k"]) == {str(k) for k in range(3, 11)}
    # Themes are numbered by size and their shares add up.
    sizes = [t["comments"] for t in s["themes"]]
    assert sizes == sorted(sizes, reverse=True)
    assert sum(t["share"] for t in s["themes"]) == pytest.approx(1)

    address = next(t for t in s["themes"] if t["label"].startswith("address"))
    g = s["groups"]
    assert g["order"] == ["old", "new"] and g["column"] == "version"
    row = next(r for r in g["themes"] if r["theme"] == address["theme"])
    # The release fixed most address problems, so their share falls. With
    # only 500 comments, the test of the whole mix cannot tell that from
    # chance; the shipped demo, with 20 times as many, can.
    assert row["change"] < 0 and row["ci_low"] < row["change"] < row["ci_high"]
    assert g["dof"] == 6 and 0.01 < g["p_value"] < 1
    assert "differs by no more than chance" in s["narrative"]
    assert "adjusted Rand index" in s["narrative"]

    a = res.assignments
    assert list(a.columns) == ["id", "date", "group", "theme", "theme_label"]
    assert (a["theme"] >= 1).all() and len(a) == s["comments"]
    month_totals = res.monthly.groupby("month")["share"].sum()
    assert np.allclose(month_totals, 1)


def test_auto_cuts_at_the_largest_gap(con, synth_dir):
    s = feedback.run(con, _fb(synth_dir, n_themes="auto", truth=None), log=lambda m: None).summary
    gaps = {int(k): v for k, v in s["selection"]["gaps"].items()}
    assert s["selection"]["k"] == max(gaps, key=gaps.get)
    assert 3 <= s["n_themes"] <= 10
    assert "evaluation" not in s


def test_large_inputs_cluster_a_sample_and_assign_the_rest(con, synth_dir):
    msgs = []
    res = feedback.run(con, _fb(synth_dir, max_distinct=100), log=msgs.append)
    s = res.summary
    assert s["clustered"] == 100 < s["distinct"]
    assert msgs == [f"  clustering 100 of {s['distinct']:,} distinct comments"]
    assert set(res.assignments["theme"]) == set(range(1, s["n_themes"] + 1))


def test_short_comments_and_identifiers(con, synth_dir):
    _add(con, ["No.", "It is.", "No."])
    _add(con, [f"Email me at person{i}@example.com about the address lookup" for i in range(6)])
    res = feedback.run(con, _fb(synth_dir, truth=None), log=lambda m: None)
    short = next(t for t in res.summary["themes"] if t["theme"] == feedback.TOO_SHORT)
    assert short["label"] == feedback.TOO_SHORT_LABEL and short["comments"] == 3
    examples = [e for t in res.summary["themes"] for e in t["examples"]]
    assert not any("@" in e for e in examples)


def test_errors_name_the_problem(con, synth_dir, tmp_path):
    with pytest.raises(ConfigError, match=r"no column \['comment'\]"):
        feedback.run(con, _fb(synth_dir, text_column="comment"))
    with pytest.raises(ConfigError, match="only .* distinct comments to group"):
        feedback.run(con, _fb(synth_dir, n_themes=100000, truth=None, max_themes=200000))
    with pytest.raises(ConfigError, match="run perf synth"):
        feedback.run(con, _fb(synth_dir, truth=tmp_path / "missing.csv"), log=lambda m: None)
    bad = tmp_path / "truth.csv"
    pd.DataFrame({"session_id": ["nope"], "theme": ["x"]}).to_csv(bad, index=False)
    with pytest.raises(ConfigError, match="no comment ids match"):
        feedback.run(con, _fb(synth_dir, truth=bad), log=lambda m: None)
    con.execute("DELETE FROM src_survey")
    with pytest.raises(ConfigError, match="no comments"):
        feedback.run(con, _fb(synth_dir))


def test_config_checks():
    base = dict(source="s", text_column="t", date_column="d")
    with pytest.raises(ValueError, match="min_themes is larger"):
        FeedbackConfig(**base, min_themes=6, max_themes=4)
    with pytest.raises(ValueError, match="at least 2"):
        FeedbackConfig(**base, n_themes=1)
    with pytest.raises(ValueError, match="needs id_column"):
        FeedbackConfig(**base, truth="t.csv")


class _Messages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def parse(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return self.response


def _client(**kw):
    return SimpleNamespace(beta=SimpleNamespace(messages=_Messages(**kw)))


THEMES = [
    {"theme": 1, "terms": ["easy", "quick"], "examples": ["Quick and easy."], "share": 0.5},
    {"theme": 2, "terms": ["payment"], "examples": ["Payment failed."], "share": 0.4},
    {"theme": 0, "terms": [], "examples": ["No."], "share": 0.1},
]


def test_claude_names_themes_and_caches_the_answer(tmp_path):
    parsed = feedback._ThemeNames(
        themes=[
            feedback._ThemeName(theme=1, name="quick and easy", summary="It was fast."),
            feedback._ThemeName(theme=9, name="not a theme", summary="Ignored."),
        ]
    )
    client = _client(response=SimpleNamespace(stop_reason="end_turn", parsed_output=parsed))
    cache = tmp_path / "cache.json"
    names, note = feedback.name_themes(THEMES, "claude-opus-5-5", client=client, cache=cache)
    assert names == {1: {"name": "quick and easy", "summary": "It was fast."}}
    assert note == {"used": True, "model": "claude-opus-5-5"}
    call = client.beta.messages.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["fallbacks"] == "default"
    assert call["output_format"] is feedback._ThemeNames
    sent = json.loads(call["messages"][0]["content"].split("\n", 1)[1])
    # Only terms and examples leave the machine, and never the too-short group.
    assert [set(t) for t in sent] == [{"theme", "terms", "examples"}] * 2
    # The same request again is answered from the cache without a call.
    broken = _client(error=RuntimeError("should not be called"))
    again, _ = feedback.name_themes(THEMES, "claude-opus-5-5", client=broken, cache=cache)
    assert again == names and broken.beta.messages.calls == []


def test_claude_failures_fall_back_to_term_labels(con, synth_dir):
    names, note = feedback.name_themes(
        THEMES, "m", client=_client(error=ConnectionError("no network"))
    )
    assert names == {} and note == {"used": False, "reason": "ConnectionError: no network"}
    refusal = SimpleNamespace(stop_reason="refusal", parsed_output=None)
    names, note = feedback.name_themes(THEMES, "m", client=_client(response=refusal))
    assert names == {} and "refusal" in note["reason"]

    msgs = []
    fb = _fb(synth_dir, summarizer="anthropic", truth=None)
    res = feedback.run(con, fb, log=msgs.append, client=_client(error=TimeoutError("slow")))
    assert res.summary["summarizer"]["used"] is False
    assert msgs == ["  theme names from Claude not used: TimeoutError: slow"]
    assert all(t["label"] and "name" not in t for t in res.summary["themes"])


def test_write_results(con, synth_dir, tmp_path):
    res = feedback.run(con, _fb(synth_dir), log=lambda m: None)
    paths = feedback.write_results(res, tmp_path / "out")
    assert sorted(p.name for p in paths) == sorted(
        [
            "feedback_assignments.parquet", "feedback_assignments.csv",
            "feedback_by_month.parquet", "feedback_by_month.csv", "feedback.json",
        ]
    )  # fmt: skip
    saved = json.loads((tmp_path / "out" / "feedback.json").read_text(encoding="utf-8"))
    assert saved["n_themes"] == 7 and saved["narrative"] == res.summary["narrative"]
    assert "text" not in pd.read_csv(tmp_path / "out" / "feedback_assignments.csv").columns
