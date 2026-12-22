from pathlib import Path

import pytest
import yaml

from serviceperf import synth

KPIS = {
    "kpis": [
        {
            "id": "sessions",
            "name": "Sessions",
            "group": "Online service",
            "fact": "sessions",
            "expression": "count(*)",
            "unit": "count",
            "direction": "neutral",
            "dimensions": ["device"],
            "logic_model": "output",
            "definition": "Visits to the service.",
            "formula": "count of sessions",
            "plain_language": "How many visits the service had.",
            "data_source": "sessions.csv",
            "owner": "Service owner",
        },
        {
            "id": "completion_rate",
            "name": "Completion rate",
            "group": "Online service",
            "fact": "sessions",
            "numerator": {"expression": "sum(completed)"},
            "denominator": {"expression": "sum(started)"},
            "unit": "percent",
            "direction": "higher_is_better",
            "target": 0.65,
            "target_tolerance": 0.02,
            "dimensions": ["device"],
            "logic_model": "outcome",
            "definition": "Share of started forms that were submitted.",
            "formula": "completions / starts",
            "plain_language": "Of the people who began the form, how many finished it.",
            "data_source": "sessions.csv",
            "owner": "Service owner",
        },
        {
            "id": "cost_per_completion",
            "name": "Cost per completion",
            "group": "Online service",
            "fact": "costs",
            "frequency": "month",
            "numerator": {"expression": "sum(operating_cost)"},
            "denominator": {"expression": "sum(completed)", "fact": "sessions"},
            "unit": "currency",
            "direction": "lower_is_better",
            "logic_model": "input",
            "definition": "Operating cost divided by completed applications.",
            "formula": "operating cost / completions",
            "plain_language": "What each finished application costs to deliver.",
            "data_source": "costs.csv and sessions.csv",
            "owner": "Finance",
        },
    ]
}


def project_dict(data_dir: Path) -> dict:
    return {
        "project": "test",
        "output_dir": "out",
        "kpi_file": "kpis.yaml",
        "as_of": "2025-10-31",
        "sources": [
            {
                "name": "sessions",
                "path": str(data_dir / "sessions.csv"),
                "types": {
                    "session_date": "date",
                    "form_started": "bool",
                    "form_completed": "bool",
                    "error_count": "int",
                    "duration_seconds": "float",
                },
                "checks": {
                    "session_id": {"nullable": False, "unique": True, "regex": r"^S\d{7}$"},
                    "device": {"isin": ["mobile", "desktop", "tablet"]},
                    "error_count": {"min": 0},
                    "session_date": {"nullable": False, "not_in_future": True},
                },
                "freshness": {"date_column": "session_date", "max_age_days": 7},
            },
            {
                "name": "costs",
                "path": str(data_dir / "costs.csv"),
                "types": {"month": "date", "operating_cost": "float"},
            },
        ],
        "facts": [
            {
                "name": "sessions",
                "source": "sessions",
                "date": "session_date",
                "dimensions": {"device": "device", "service": "service", "arm": "experiment_arm"},
                "measures": {
                    "started": "CAST(form_started AS INTEGER)",
                    "completed": "CAST(form_completed AS INTEGER)",
                    "errors": "error_count",
                },
            },
            {
                "name": "costs",
                "source": "costs",
                "date": "month",
                "period": "month",
                "dimensions": {"service": "service"},
                "measures": {"operating_cost": "operating_cost"},
            },
        ],
    }


def write_project(folder: Path, raw: dict) -> Path:
    """Write a project config and the test KPI file into a folder; returns the config path."""
    (folder / "kpis.yaml").write_text(yaml.safe_dump(KPIS), encoding="utf-8")
    path = folder / "project.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def everything_dict(synth_dir: Path) -> dict:
    """The test project with a survey source, an impact and feedback themes."""
    raw = project_dict(synth_dir)
    raw["sources"].append(
        {
            "name": "survey",
            "path": str(synth_dir / "survey.csv"),
            "types": {"response_date": "date", "satisfaction": "int"},
        }
    )
    raw["impact"] = [
        {
            "name": "Address lookup",
            "kpi": "completion_rate",
            "release_date": "2025-10-01",
            "exclude_start": "2025-09-02",
            "exclude_end": "2025-09-30",
            "frequency": "day",
            "before_after_days": 28,
            "simulation": {"truth_file": str(synth_dir / "truth.json"), "runs": 10},
        }
    ]
    raw["feedback"] = {
        "source": "survey",
        "text_column": "feedback_text",
        "date_column": "response_date",
        "group_column": "version",
        "n_themes": 7,
    }
    return raw


@pytest.fixture(scope="session")
def synth_dir(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("synth")
    synth.write(out, synth.SynthConfig(start="2025-08-01", end="2025-10-31", sessions_per_day=200))
    return out


@pytest.fixture
def project(tmp_path, synth_dir) -> Path:
    """A config file and KPI file in a temporary folder; returns the config path."""
    (tmp_path / "kpis.yaml").write_text(yaml.safe_dump(KPIS), encoding="utf-8")
    path = tmp_path / "project.yaml"
    path.write_text(yaml.safe_dump(project_dict(synth_dir)), encoding="utf-8")
    return path
