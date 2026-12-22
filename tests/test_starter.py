import pandas as pd
import pytest

from serviceperf import starter, warehouse
from serviceperf.config import ConfigError, load_config

ROWS = """\
Application ID,Date Received,Channel,Fee Paid,Completed,Year,Month,Notes
A001,15/01/2025,online,12.50,true,2025,Jan,first
A002,16/01/2025,phone,10,false,2025,Jan,
A003,17/02/2025,online,,true,2025,Feb,late
A004,18/02/2025,online,12.50,true,2025,Feb,
A005,03/03/2025,in person,8,false,2025,Mar,
A006,04/03/2025,online,12.50,true,2025,Mar,
"""


@pytest.fixture
def csv(tmp_path):
    path = tmp_path / "data" / "Permit Applications.csv"
    path.parent.mkdir()
    path.write_text(ROWS, encoding="utf-8")
    return path


def test_names_and_types():
    assert starter.snake("Date Received") == "date_received"
    assert starter.snake("2nd value (%)") == "c_2nd_value"
    assert starter.snake("***") == "column"
    assert starter._unique(["a", "b", "a", "a"]) == ["a", "b", "a_2", "a_3"]
    assert starter._config_type("DECIMAL(10,2)") == "float"
    assert starter._config_type("TIMESTAMP WITH TIME ZONE") == "datetime"
    assert starter._config_type("UBIGINT") == "int"
    assert starter._config_type("VARCHAR") == "str"


def test_build_from_a_csv(csv, tmp_path):
    project, kpis = starter.build(csv, tmp_path)
    src = project["sources"][0]
    assert src["name"] == "permit_applications"
    assert src["path"] == "data/Permit Applications.csv"
    assert src["rename"]["Date Received"] == "date_received"
    assert src["types"] == {
        "date_received": "date", "fee_paid": "float", "completed": "bool", "year": "int",
    }  # fmt: skip
    # Dates written day first need their format, or every one would fail to read.
    assert src["date_formats"] == {"date_received": "%d/%m/%Y"}
    checks = src["checks"]
    assert checks["application_id"] == {"nullable": False, "unique": True}
    assert checks["channel"] == {"isin": ["in person", "online", "phone"]}
    fact = project["facts"][0]
    assert fact["date"] == "date_received"
    # Names that clash with the date attributes get a suffix.
    assert fact["dimensions"] == {"channel": "channel", "month_field": "month"}
    assert fact["measures"] == {
        "records": "1", "fee_paid": '"fee_paid"',
        "completed": 'CAST("completed" AS INTEGER)', "year_field": '"year"',
    }  # fmt: skip
    assert kpis["kpis"][0]["dimensions"] == ["channel", "month_field"]


def test_init_from_data_builds_a_project_that_runs(csv, tmp_path):
    out = tmp_path / "project"
    paths = starter.init(out, csv)
    text = paths[0].read_text(encoding="utf-8")
    assert text.startswith("# Written by perf init from Permit Applications.csv.")
    cfg, kpis = load_config(paths[0])
    summary = warehouse.ingest(cfg, cfg.output_dir / "w.duckdb", log=lambda m: None)
    assert summary["facts"] == {"permit_applications": 6}
    assert summary["sources"][0]["type_failures"] == {}
    with pytest.raises(ConfigError, match="already exists; pass --force"):
        starter.init(out, csv)
    starter.init(out, csv, force=True)


def test_init_copies_the_templates(tmp_path):
    paths = starter.init(tmp_path)
    assert [p.name for p in paths] == ["project.yaml", "kpis.yaml"]
    assert "Project config template" in paths[0].read_text(encoding="utf-8")


def test_parquet_and_excel(tmp_path):
    df = pd.DataFrame(
        {
            "ticket": ["T1", "T2", "T3", "T4"],
            "opened": pd.to_datetime(["2025-01-02", "2025-01-03", "2025-02-01", "2025-02-02"]),
            "team": ["a", "b", "a", "a"],
            "minutes": [3.5, 2.0, 4.0, 1.5],
        }
    )
    df.to_parquet(tmp_path / "tickets.parquet")
    df.to_excel(tmp_path / "tickets.xlsx", index=False)
    for name in ("tickets.parquet", "tickets.xlsx"):
        project, _ = starter.build(tmp_path / name, tmp_path)
        src, fact = project["sources"][0], project["facts"][0]
        assert src["types"] == {"opened": "datetime", "minutes": "float"}, name
        assert fact["date"] == "opened" and fact["dimensions"] == {"team": "team"}, name
        assert "date_formats" not in src, name


def test_problems_are_explained(tmp_path):
    (tmp_path / "no_dates.csv").write_text("a,b\nx,1\ny,2\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="no date column"):
        starter.build(tmp_path / "no_dates.csv", tmp_path)
    (tmp_path / "notes.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ConfigError, match="not '.json'"):
        starter.build(tmp_path / "notes.json", tmp_path)
    with pytest.raises(ConfigError, match="data file not found"):
        starter.init(tmp_path / "p", tmp_path / "missing.csv")
