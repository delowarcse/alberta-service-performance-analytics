"""Download and tidy the public datasets used by the demo.

Each dataset has a download step, which saves the publisher's data untouched
apart from the columns and date window requested, and a tidy step, which
turns it into one typed table. A provenance file records where the data came
from, under which licence, when it was downloaded and a checksum, so every
result can be traced back to a specific download.

Only aggregate or service-level data is fetched. The 311 download leaves out
street addresses and coordinates: the community name is enough for every KPI,
and an address can point to someone's home.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

USER_AGENT = "alberta-service-performance-analytics (open data download)"
PAGE_SIZE = 50_000


@dataclass(frozen=True)
class OpenDataset:
    key: str
    title: str
    publisher: str
    page_url: str
    licence: str
    licence_url: str
    attribution: str
    description: str
    # How to fetch it: a Socrata dataset id, or a CKAN package name.
    socrata_domain: str | None = None
    socrata_id: str | None = None
    columns: tuple[str, ...] = ()
    date_column: str | None = None
    ckan_package: str | None = None
    defaults: dict = field(default_factory=dict)


CALGARY_LICENCE = "Open Government Licence - City of Calgary"
CALGARY_LICENCE_URL = "https://data.calgary.ca/stories/s/u45n-7awa/"
CALGARY_ATTRIBUTION = (
    "Contains information licensed under the Open Government Licence - City of Calgary."
)
ALBERTA_LICENCE = "Open Government Licence - Alberta"
ALBERTA_LICENCE_URL = "https://open.alberta.ca/licence"
ALBERTA_ATTRIBUTION = "Contains information licensed under the Open Government Licence - Alberta."

DATASETS: dict[str, OpenDataset] = {
    "calgary_311_requests": OpenDataset(
        key="calgary_311_requests",
        title="311 Service Requests",
        publisher="The City of Calgary (311 & Insights)",
        page_url="https://data.calgary.ca/Services-and-Amenities/311-Service-Requests/iahh-g8bj",
        licence=CALGARY_LICENCE,
        licence_url=CALGARY_LICENCE_URL,
        attribution=CALGARY_ATTRIBUTION,
        description="Every public service request made through 311 since 2012, with dates, status, "
        "channel, service type, responsible department and community.",
        socrata_domain="data.calgary.ca",
        socrata_id="iahh-g8bj",
        columns=(
            "service_request_id",
            "requested_date",
            "closed_date",
            "status_description",
            "source",
            "service_name",
            "agency_responsible",
            "comm_name",
        ),
        date_column="requested_date",
        defaults={"start": "2023-01-01", "end": "2026-11-30"},
    ),
    "calgary_311_calls": OpenDataset(
        key="calgary_311_calls",
        title="311 Call Center Daily Statistics",
        publisher="The City of Calgary (311 & Insights)",
        page_url="https://data.calgary.ca/d/rz7i-fryz",
        licence=CALGARY_LICENCE,
        licence_url=CALGARY_LICENCE_URL,
        attribution=CALGARY_ATTRIBUTION,
        description="Daily calls offered, answered and abandoned, with answer delays, for each 311 "
        "call centre queue.",
        socrata_domain="data.calgary.ca",
        socrata_id="rz7i-fryz",
    ),
    "alis_web_traffic": OpenDataset(
        key="alis_web_traffic",
        title="alis.alberta.ca - Web Traffic Statistics",
        publisher="Government of Alberta, Assisted Living and Social Services",
        page_url="https://open.alberta.ca/opendata/alis-alberta-ca-web-traffic",
        licence=ALBERTA_LICENCE,
        licence_url=ALBERTA_LICENCE_URL,
        attribution=ALBERTA_ATTRIBUTION,
        description="Quarterly page views and web sessions for alis.alberta.ca, the province's "
        "career, learning and employment information website, by visitor location.",
        ckan_package="alis-alberta-ca-web-traffic",
    ),
}


# --------------------------------------------------------------------------
# HTTP with retries
# --------------------------------------------------------------------------


def _get(url: str, retries: int = 4, timeout: int = 300) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == retries:
                raise RuntimeError(
                    f"Download failed after {retries + 1} attempts: {url}\n{exc}"
                ) from exc
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# Socrata (City of Calgary portal)
# --------------------------------------------------------------------------


def socrata_query_url(ds: OpenDataset, offset: int, start: str | None, end: str | None) -> str:
    params = {"$limit": str(PAGE_SIZE), "$offset": str(offset), "$order": ":id"}
    if ds.columns:
        params["$select"] = ",".join(ds.columns)
    if ds.date_column and start and end:
        params["$where"] = f"{ds.date_column} between '{start}T00:00:00' and '{end}T23:59:59'"
    return f"https://{ds.socrata_domain}/resource/{ds.socrata_id}.csv?" + urllib.parse.urlencode(
        params
    )


def _download_socrata(
    ds: OpenDataset, raw_dir: Path, start: str | None, end: str | None, refresh: bool, log
) -> tuple[Path, datetime]:
    pages_dir = raw_dir / "pages"
    # Saved pages let an interrupted download resume, but only pages fetched
    # with the same query; anything else, or a refresh, starts again.
    query = {"url": socrata_query_url(ds, 0, start, end)}
    stamp = pages_dir / "query.json"
    if pages_dir.exists() and (
        refresh or not stamp.exists() or json.loads(stamp.read_text("utf-8")) != query
    ):
        shutil.rmtree(pages_dir)
    pages_dir.mkdir(parents=True, exist_ok=True)
    stamp.write_text(json.dumps(query), "utf-8")
    frames, fetched = [], []
    offset = 0
    while True:
        page = pages_dir / f"page_{offset // PAGE_SIZE:04d}.csv"
        if not page.exists():
            page.write_bytes(_get(socrata_query_url(ds, offset, start, end)))
        fetched.append(page.stat().st_mtime)
        df = pd.read_csv(page, dtype=str, keep_default_na=False)
        frames.append(df)
        log(f"  {ds.key}: {offset + len(df):,} rows")
        if len(df) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
    out = raw_dir / "raw.csv"
    pd.concat(frames, ignore_index=True).to_csv(out, index=False)
    # The download time is when the first page was fetched, not when it was tidied.
    return out, datetime.fromtimestamp(min(fetched), timezone.utc)


# --------------------------------------------------------------------------
# CKAN (Alberta Open Government Portal)
# --------------------------------------------------------------------------


def _download_ckan_xlsx(ds: OpenDataset, raw_dir: Path, log) -> tuple[Path, str]:
    api = "https://open.alberta.ca/api/3/action/package_show?id=" + urllib.parse.quote(
        ds.ckan_package or ""
    )
    meta = json.loads(_get(api))["result"]
    xlsx = [r for r in meta["resources"] if (r.get("format") or "").upper() == "XLSX"]
    if not xlsx:
        raise RuntimeError(f"No XLSX resource found in {ds.page_url}")
    # The publisher replaces the file each quarter; take the newest.
    res = max(xlsx, key=lambda r: r.get("last_modified") or r.get("created") or "")
    raw_dir.mkdir(parents=True, exist_ok=True)
    out = raw_dir / "raw.xlsx"
    out.write_bytes(_get(res["url"]))
    log(f"  {ds.key}: {res['name']}")
    return out, res["url"]


def _from_files(ds: OpenDataset, raw_dir: Path, files: list[Path]) -> tuple[Path, datetime]:
    """Files saved by hand when the automatic download is not possible.

    They must be what the download itself would fetch: for the City of Calgary
    datasets, the CSV pages of the API query (socrata_query_url), and for
    alis.alberta.ca, the XLSX workbook from the dataset page.
    """
    files = [Path(f) for f in files]
    missing = [str(f) for f in files if not f.exists()]
    if missing:
        raise FileNotFoundError(f"File not found: {', '.join(missing)}")
    raw_dir.mkdir(parents=True, exist_ok=True)
    if ds.socrata_id:
        out = raw_dir / "raw.csv"
        frames = [pd.read_csv(f, dtype=str, keep_default_na=False) for f in files]
        pd.concat(frames, ignore_index=True).to_csv(out, index=False)
    else:
        if len(files) != 1:
            raise ValueError(f"{ds.key} is published as one workbook: give one --file")
        out = raw_dir / "raw.xlsx"
        shutil.copyfile(files[0], out)
    # The best record of when the data was fetched is when the file was saved.
    saved = min(f.stat().st_mtime for f in files)
    return out, datetime.fromtimestamp(saved, timezone.utc)


# --------------------------------------------------------------------------
# Tidy steps
# --------------------------------------------------------------------------


def tidy_311_requests(raw: Path) -> pd.DataFrame:
    df = pd.read_csv(raw, dtype=str, keep_default_na=False)
    for col in ("requested_date", "closed_date"):
        df[col] = pd.to_datetime(df[col].replace("", None), errors="coerce").dt.date
    for col in ("status_description", "source", "service_name", "agency_responsible", "comm_name"):
        df[col] = df[col].str.strip().replace("", None)
    # Each row stands for one request. A random sample of rows sets this to
    # 1 / sampling fraction, so totals computed from the sample estimate the
    # real totals and the same KPI definitions work on both.
    df["sample_weight"] = 1.0
    return df


def _seconds(v: str) -> float | None:
    """'01:27:40' -> 5260.0; totals can exceed 24 hours, so no time parsing."""
    if not isinstance(v, str) or not v.strip():
        return None
    parts = v.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        h, m, s = (int(p) for p in parts)
    except ValueError:
        return None
    return float(h * 3600 + m * 60 + s)


QUEUE_LABELS = {
    "CCC_311_CALGARY": ("311 line", "inbound"),
    "CCC_268_CITY": ("City general line (403-268-CITY)", "inbound"),
    "OB_CCC_311_CALGARY_CB": ("311 line callbacks", "outbound"),
    "OB_CCC_268_CITY_CB": ("City general line callbacks", "outbound"),
}


def tidy_311_calls(raw: Path) -> pd.DataFrame:
    df = pd.read_csv(raw, dtype=str, keep_default_na=False)
    out = pd.DataFrame(
        {
            "call_date": pd.to_datetime(df["timestamp"], errors="coerce").dt.date,
            "queue_code": df["skillset"].str.strip(),
        }
    )
    out["queue"] = out["queue_code"].map(lambda c: QUEUE_LABELS.get(c, (c, "unknown"))[0])
    out["direction"] = out["queue_code"].map(lambda c: QUEUE_LABELS.get(c, (c, "unknown"))[1])
    for src, dst in (
        ("callsoffered", "calls_offered"),
        ("callsanswered", "calls_answered"),
        ("skillsetabandoned", "calls_abandoned"),
    ):
        out[dst] = pd.to_numeric(df[src], errors="coerce").astype("Int64")
    for src, dst in (
        ("callsanswereddelay", "answer_delay_total_seconds"),
        ("averagecallsanswereddelay", "answer_delay_mean_seconds"),
        ("maxanswereddelay", "answer_delay_max_seconds"),
        ("skillsetabandoneddelay", "abandon_delay_total_seconds"),
        ("maxskillsetabandoneddelay", "abandon_delay_max_seconds"),
    ):
        out[dst] = df[src].map(_seconds)
    return out.sort_values(["call_date", "queue_code"]).reset_index(drop=True)


def _fiscal_quarter_start(fiscal_year: str, quarter: str) -> pd.Timestamp:
    # Alberta's fiscal year starts on April 1: 2015-16 Q1 is April to June 2015.
    first_year = int(str(fiscal_year)[:4])
    q = int(str(quarter).strip().upper().lstrip("Q"))
    month = 4 + 3 * (q - 1)
    year = first_year + (month - 1) // 12
    return pd.Timestamp(year=year, month=(month - 1) % 12 + 1, day=1)


def tidy_alis(raw: Path) -> pd.DataFrame:
    sheet = pd.read_excel(raw, sheet_name="Dataset", header=1)
    sheet.columns = [" ".join(str(c).split()) for c in sheet.columns]
    sheet = sheet[sheet["Fiscal Year"].astype(str).str.match(r"^\d{4}-\d{2}$")]
    # The workbook carries empty rows for the quarters still to come.
    sheet = sheet[pd.to_numeric(sheet["Total Web Sessions"], errors="coerce").notna()]
    sheet = sheet.reset_index(drop=True)
    rename = {
        "Total Pageviews": "pageviews",
        "Total Web Sessions": "sessions",
        "Location - Calgary": "sessions_calgary",
        "Location - Edmonton": "sessions_edmonton",
        "Location - Rest of Alberta": "sessions_rest_of_alberta",
        "Location - Interprovincial": "sessions_other_provinces",
        "Location - International": "sessions_international",
        "YouTube - Views": "youtube_views",
    }
    missing = [c for c in rename if c not in sheet.columns]
    if missing:
        raise RuntimeError(f"The ALIS workbook layout changed: missing columns {missing}")
    out = pd.DataFrame(
        {
            "quarter_start": [
                _fiscal_quarter_start(fy, q).date()
                for fy, q in zip(sheet["Fiscal Year"], sheet["Quarter"], strict=True)
            ],
            "fiscal_year": sheet["Fiscal Year"].astype(str).to_numpy(),
            "fiscal_quarter": sheet["Quarter"].astype(str).str.strip().to_numpy(),
            "website": "alis.alberta.ca",
        }
    )
    for src, dst in rename.items():
        out[dst] = pd.to_numeric(sheet[src], errors="coerce").astype("Int64")
    return out


TIDY: dict[str, Callable[[Path], pd.DataFrame]] = {
    "calgary_311_requests": tidy_311_requests,
    "calgary_311_calls": tidy_311_calls,
    "alis_web_traffic": tidy_alis,
}


# --------------------------------------------------------------------------
# Public entry point
# --------------------------------------------------------------------------


def download(
    key: str,
    data_dir: Path,
    start: str | None = None,
    end: str | None = None,
    log=print,
    refresh: bool = False,
    files: list[Path] | None = None,
) -> Path:
    """Download one dataset, tidy it and write data_dir/<key>.parquet plus provenance.

    An interrupted download of a large dataset resumes from its saved pages;
    `refresh` discards them and fetches everything again. `files` tidies
    files saved by hand instead of fetching (see _from_files).
    """
    if key not in DATASETS:
        raise ValueError(f"Unknown dataset '{key}'. Choose from: {', '.join(DATASETS)}")
    ds = DATASETS[key]
    start = start or ds.defaults.get("start")
    end = end or ds.defaults.get("end")
    raw_dir = Path(data_dir) / key
    raw_dir.mkdir(parents=True, exist_ok=True)
    if files:
        raw, fetched = _from_files(ds, raw_dir, files)
        source_url = (
            socrata_query_url(ds, 0, start, end).replace("$offset=0&", "")
            if ds.socrata_id
            else ds.page_url
        )
    elif ds.socrata_id:
        raw, fetched = _download_socrata(ds, raw_dir, start, end, refresh, log)
        source_url = socrata_query_url(ds, 0, start, end).replace("$offset=0&", "")
    else:
        fetched = datetime.now(timezone.utc)
        raw, source_url = _download_ckan_xlsx(ds, raw_dir, log)
    downloaded = fetched.isoformat(timespec="seconds")
    try:
        tidy = TIDY[key](raw)
    except KeyError as exc:
        if not files:
            raise
        raise RuntimeError(
            f"{key}: the file is missing the column {exc}. Save the data from the API "
            f"query instead of the portal's export button, which renames the columns: "
            f"{source_url}"
        ) from exc
    out = Path(data_dir) / f"{key}.parquet"
    tidy.to_parquet(out, index=False)
    provenance = {
        **{k: v for k, v in asdict(ds).items() if k not in ("defaults", "columns")},
        "columns_requested": list(ds.columns) or "all",
        "date_window": {"start": start, "end": end} if ds.date_column else None,
        "source_url": source_url,
        "downloaded_utc": downloaded,
        "rows": int(len(tidy)),
        "raw_file": raw.name,
        "raw_sha256": _sha256(raw),
        "tidy_file": out.name,
    }
    if files:
        provenance["saved_by_hand"] = [Path(f).name for f in files]
    (Path(data_dir) / f"{key}.provenance.json").write_text(
        json.dumps(provenance, indent=2), "utf-8"
    )
    log(f"  wrote {out} ({len(tidy):,} rows)")
    return out


def load_provenance(path: Path) -> dict | None:
    p = Path(path)
    prov = p.with_name(p.stem + ".provenance.json")
    if prov.exists():
        return json.loads(prov.read_text("utf-8"))
    return None
