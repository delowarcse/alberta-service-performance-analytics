import urllib.parse

import pandas as pd
import pytest

from serviceperf import opendata


def test_seconds():
    assert opendata._seconds("01:27:40") == 5260.0
    assert opendata._seconds("30:00:00") == 108000.0  # totals can pass 24 hours
    assert opendata._seconds("") is None
    assert opendata._seconds("n/a") is None
    assert opendata._seconds(None) is None


@pytest.mark.parametrize(
    ("fy", "q", "expected"),
    [
        ("2015-16", "Q1", "2015-04-01"),
        ("2015-16", "Q2", "2015-07-01"),
        ("2015-16", "Q3", "2015-10-01"),
        ("2015-16", "Q4", "2016-01-01"),
        ("2026-27", " q2 ", "2026-07-01"),
    ],
)
def test_fiscal_quarter_start(fy, q, expected):
    assert str(opendata._fiscal_quarter_start(fy, q).date()) == expected


def test_socrata_url_selects_columns_and_window():
    ds = opendata.DATASETS["calgary_311_requests"]
    url = opendata.socrata_query_url(ds, 100000, "2023-01-01", "2023-12-31")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    assert q["$offset"] == "100000" and q["$order"] == ":id"
    assert "address" not in q["$select"] and "latitude" not in q["$select"]
    assert q["$where"] == "requested_date between '2023-01-01T00:00:00' and '2023-12-31T23:59:59'"


def test_every_dataset_has_licence_and_tidy_step():
    for key, ds in opendata.DATASETS.items():
        assert ds.licence.startswith("Open Government Licence")
        assert ds.licence_url.startswith("https://")
        assert key in opendata.TIDY


def test_tidy_311_requests(tmp_path):
    raw = tmp_path / "raw.csv"
    raw.write_text(
        "service_request_id,requested_date,closed_date,status_description,source,service_name,"
        "agency_responsible,comm_name\n"
        "26-001,2026-01-05T00:00:00.000,2026-01-07T00:00:00.000,Closed,App,Pothole,Roads,BELTLINE\n"
        "26-002,2026-01-06T00:00:00.000,,Open,Other, Graffiti ,Roads,\n",
        encoding="utf-8",
    )
    df = opendata.tidy_311_requests(raw)
    assert str(df.loc[0, "requested_date"]) == "2026-01-05"
    assert pd.isna(df.loc[1, "closed_date"])
    assert df.loc[1, "service_name"] == "Graffiti" and pd.isna(df.loc[1, "comm_name"])
    assert (df["sample_weight"] == 1.0).all()


def test_tidy_311_calls(tmp_path):
    raw = tmp_path / "raw.csv"
    raw.write_text(
        "timestamp,skillset,application,callsoffered,callsanswered,callsanswereddelay,"
        "averagecallsanswereddelay,maxanswereddelay,skillsetabandoned,skillsetabandoneddelay,"
        "maxskillsetabandoneddelay\n"
        "2026-12-20,CCC_311_CALGARY,x,345,303,05:19:50,00:01:03,00:12:38,20,00:36:09,00:09:37\n"
        "2026-12-19,NEW_QUEUE,x,10,9,00:01:00,00:00:06,00:00:30,1,00:00:10,00:00:10\n",
        encoding="utf-8",
    )
    df = opendata.tidy_311_calls(raw)
    first = df[df["queue_code"] == "CCC_311_CALGARY"].iloc[0]
    assert first["queue"] == "311 line" and first["direction"] == "inbound"
    assert first["answer_delay_mean_seconds"] == 63.0 and first["calls_abandoned"] == 20
    unknown = df[df["queue_code"] == "NEW_QUEUE"].iloc[0]
    assert unknown["queue"] == "NEW_QUEUE" and unknown["direction"] == "unknown"
    assert df["call_date"].is_monotonic_increasing


def _alis_workbook(path, extra_cols=True):
    header = [
        "Fiscal Year",
        "Quarter",
        "Total Pageviews",
        "Total Web Sessions",
        "Location - Calgary",
        "Location - Edmonton",
        "Location - \nRest of Alberta",
        "Location - Interprovincial",
        "Location - International",
        "YouTube - Views",
    ]
    if not extra_cols:
        header = header[:4]
    rows = [
        ["alis.alberta.ca - Web Traffic Statistics"] + [None] * (len(header) - 1),
        header,
        ["2025-26", "Q4", 100, 40, 10, 10, 10, 5, 5, 7][: len(header)],
        ["2026-27", "Q1", 120, 50, 12, 12, 12, 7, 7, 9][: len(header)],
        ["2026-27", "Q2", None, None, None, None, None, None, None, None][: len(header)],
    ]
    with pd.ExcelWriter(path) as xl:
        pd.DataFrame(rows).to_excel(xl, sheet_name="Dataset", header=False, index=False)


def test_tidy_alis(tmp_path):
    path = tmp_path / "raw.xlsx"
    _alis_workbook(path)
    df = opendata.tidy_alis(path)
    assert len(df) == 2  # the empty future quarter is dropped
    assert [str(d) for d in df["quarter_start"]] == ["2026-01-01", "2026-04-01"]
    assert df.loc[1, "sessions_rest_of_alberta"] == 12
    assert str(df["sessions"].dtype) == "Int64"


def test_tidy_alis_reports_layout_changes(tmp_path):
    path = tmp_path / "raw.xlsx"
    _alis_workbook(path, extra_cols=False)
    with pytest.raises(RuntimeError, match="layout changed"):
        opendata.tidy_alis(path)


def test_unknown_dataset(tmp_path):
    with pytest.raises(ValueError, match="Unknown dataset"):
        opendata.download("nope", tmp_path)


def test_download_writes_provenance(tmp_path, monkeypatch):
    csv = (
        b"timestamp,skillset,application,callsoffered,callsanswered,callsanswereddelay,"
        b"averagecallsanswereddelay,maxanswereddelay,skillsetabandoned,skillsetabandoneddelay,"
        b"maxskillsetabandoneddelay\n"
        b"2026-12-20,CCC_311_CALGARY,x,345,303,05:19:50,00:01:03,00:12:38,20,00:36:09,00:09:37\n"
    )
    monkeypatch.setattr(opendata, "_get", lambda url, **kw: csv)
    out = opendata.download("calgary_311_calls", tmp_path, log=lambda m: None)
    prov = opendata.load_provenance(out)
    assert prov["rows"] == 1 and prov["licence"] == opendata.CALGARY_LICENCE
    assert len(prov["raw_sha256"]) == 64 and prov["downloaded_utc"].endswith("+00:00")


def test_socrata_pages_resume_only_for_the_same_query(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return (
            b"service_request_id,requested_date,closed_date,status_description,source,"
            b"service_name,agency_responsible,comm_name\n"
            b"1,2026-01-05T00:00:00.000,,Open,App,Pothole,Roads,X\n"
        )

    monkeypatch.setattr(opendata, "_get", fake_get)
    quiet = {"log": lambda m: None}
    opendata.download("calgary_311_requests", tmp_path, **quiet)
    first = opendata.load_provenance(tmp_path / "calgary_311_requests.parquet")
    assert len(calls) == 1
    opendata.download("calgary_311_requests", tmp_path, **quiet)
    assert len(calls) == 1  # resumed from the saved page
    again = opendata.load_provenance(tmp_path / "calgary_311_requests.parquet")
    assert again["downloaded_utc"] == first["downloaded_utc"]
    opendata.download("calgary_311_requests", tmp_path, start="2025-01-01", **quiet)
    assert len(calls) == 2  # a different window starts again
    opendata.download("calgary_311_requests", tmp_path, start="2025-01-01", refresh=True, **quiet)
    assert len(calls) == 3


def _no_network(url, **kw):
    raise AssertionError(f"tried to download {url}")


def test_files_saved_by_hand_need_no_network(tmp_path, monkeypatch):
    monkeypatch.setattr(opendata, "_get", _no_network)
    header = (
        "service_request_id,requested_date,closed_date,status_description,source,"
        "service_name,agency_responsible,comm_name\n"
    )
    pages = []
    for i, row in enumerate(
        [
            "1,2026-01-05T00:00:00.000,,Open,App,Pothole,Roads,X\n",
            "2,2026-01-06T00:00:00.000,,Open,Web,Pothole,Roads,Y\n",
        ]
    ):
        page = tmp_path / f"page{i}.csv"
        page.write_text(header + row, encoding="utf-8")
        pages.append(page)
    out = opendata.download("calgary_311_requests", tmp_path / "raw", files=pages, log=print)
    prov = opendata.load_provenance(out)
    assert prov["rows"] == 2 and prov["saved_by_hand"] == ["page0.csv", "page1.csv"]
    assert prov["source_url"].startswith("https://data.calgary.ca/resource/iahh-g8bj.csv")

    book = tmp_path / "alis.xlsx"
    _alis_workbook(book)
    out = opendata.download("alis_web_traffic", tmp_path / "raw", files=[book], log=print)
    assert opendata.load_provenance(out)["saved_by_hand"] == ["alis.xlsx"]
    with pytest.raises(ValueError, match="one workbook"):
        opendata.download("alis_web_traffic", tmp_path / "raw", files=[book, book])


def test_files_saved_by_hand_with_the_wrong_columns(tmp_path, monkeypatch):
    monkeypatch.setattr(opendata, "_get", _no_network)
    export = tmp_path / "export.csv"
    # The portal's export button writes display names, not the API's field names.
    export.write_text("Service Request ID,Requested Date\n1,2026-01-05\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="API query instead of the portal's export"):
        opendata.download("calgary_311_requests", tmp_path / "raw", files=[export])
    with pytest.raises(FileNotFoundError):
        opendata.download("calgary_311_requests", tmp_path / "raw", files=[tmp_path / "x.csv"])
