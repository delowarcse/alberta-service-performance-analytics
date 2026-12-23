import json
import re
import subprocess
from pathlib import Path

import duckdb
import pytest

from serviceperf import cli, opendata, pipeline, synth
from tests.conftest import everything_dict, project_dict, write_project


@pytest.fixture
def everything(tmp_path, synth_dir) -> Path:
    """The test project with a survey source, an impact and feedback themes."""
    return write_project(tmp_path, everything_dict(synth_dir))


def _log(cfg_path: Path) -> list[dict]:
    path = cfg_path.parent / "out" / "run_log.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.main(["--help"])
    assert exit_.value.code == 0
    out = capsys.readouterr().out
    for cmd in ("demo", "init", "run", "ingest", "validate", "kpis", "impact", "feedback",
                "dashboard", "download", "synth"):  # fmt: skip
        # Before Python 3.12, argparse puts the help of the longest command on
        # the next line, so match the name at the start of a line, not the gap after it.
        assert re.search(rf"^ {{4}}{cmd}(\s|$)", out, re.MULTILINE), cmd


def test_run_does_every_step_and_logs_it(everything, capsys):
    assert cli.main(["run", "--config", str(everything)]) == 0
    out = capsys.readouterr().out
    for i, step in enumerate(pipeline.STEPS, start=1):
        assert f"[{i}/5] {step}" in out
    assert "Completion rate" in out
    # No experiment is configured, so the impact summary starts with the time series.
    assert "Address lookup: The interrupted time series" in out
    assert "Address lookup: re-running the methods on 10 fresh draws" in out
    assert "the analysis found 7 themes" in out
    out_dir = everything.parent / "out"
    for name in ("warehouse.duckdb", "quality.json", "kpi_summary.json", "impact.json",
                 "feedback.json", "run_log.jsonl"):  # fmt: skip
        assert (out_dir / name).exists(), name
    entry = _log(everything)[-1]
    assert entry["command"] == "run" and entry["status"] == "ok"
    assert set(entry["steps"]) == set(pipeline.STEPS)


def test_each_step_on_its_own(everything, capsys):
    for cmd in ("ingest", "validate", "kpis", "feedback"):
        assert cli.main([cmd, "--config", str(everything)]) == 0, cmd
    assert cli.main(["impact", "--config", str(everything), "--no-simulation"]) == 0
    saved = json.loads((everything.parent / "out" / "impact.json").read_text(encoding="utf-8"))
    assert "simulation" not in saved[0]
    out = capsys.readouterr().out
    assert "Warehouse:" in out and "Report:" in out and "Results:" in out
    assert [e["command"] for e in _log(everything)] == [
        "ingest", "validate", "kpis", "feedback", "impact",
    ]  # fmt: skip


def test_a_project_without_impact_or_feedback(project, capsys):
    out_dir = project.parent / "out"
    out_dir.mkdir()
    (out_dir / "impact.json").write_text("[]", encoding="utf-8")  # left by an earlier config
    assert cli.main(["run", "--config", str(project)]) == 0
    out = capsys.readouterr().out
    assert "no impact section in the config" in out
    assert "no feedback section in the config" in out
    assert not (out_dir / "impact.json").exists()


def test_quality_failures_stop_the_run(tmp_path, synth_dir, capsys):
    raw = project_dict(synth_dir)
    # Every device but tablets: tablets fail the check, within a 50% tolerance.
    raw["sources"][0]["checks"]["device"] = {"isin": ["mobile", "desktop"], "tolerance": 0.5}
    path = write_project(tmp_path, raw)
    assert cli.main(["validate", "--config", str(path)]) == 2  # nothing ingested yet
    assert "perf ingest" in capsys.readouterr().err
    assert cli.main(["ingest", "--config", str(path)]) == 0
    assert cli.main(["validate", "--config", str(path)]) == 0
    assert cli.main(["validate", "--config", str(path), "--strict"]) == 1
    assert cli.main(["run", "--config", str(path), "--strict"]) == 1
    assert "Stopped: the data quality status is 'warn'" in capsys.readouterr().out
    assert not (tmp_path / "out" / "kpi_summary.json").exists()

    raw["sources"][0]["checks"]["device"]["tolerance"] = 0.0
    path = write_project(tmp_path, raw)
    assert cli.main(["run", "--config", str(path)]) == 1
    assert cli.main(["run", "--config", str(path), "--keep-going"]) == 1
    assert (tmp_path / "out" / "kpi_summary.json").exists()
    assert _log(path)[-1]["status"] == "fail"


def test_errors_exit_2_with_a_message(tmp_path, monkeypatch, capsys):
    assert cli.main(["kpis", "--config", str(tmp_path / "missing.yaml")]) == 2
    assert "error:" in capsys.readouterr().err
    monkeypatch.chdir(tmp_path)
    assert cli.main(["kpis"]) == 2
    assert "run perf init to create project.yaml" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (PermissionError("[WinError 32] in use"), "close it and try again"),
        (duckdb.IOException("Could not set lock"), "the database reported"),
    ],
)
def test_locked_files_are_explained(project, monkeypatch, capsys, error, message):
    def boom(*a, **k):
        raise error

    monkeypatch.setattr(pipeline, "ingest", boom)
    assert cli.main(["ingest", "--config", str(project)]) == 2
    assert message in capsys.readouterr().err


def test_init_writes_a_project(tmp_path, capsys):
    out = tmp_path / "mine"
    assert cli.main(["init", "--out", str(out)]) == 0
    assert (out / "project.yaml").exists() and (out / "kpis.yaml").exists()
    assert cli.main(["init", "--out", str(out)]) == 2
    assert cli.main(["init", "--out", str(out), "--force"]) == 0
    assert "Next: edit them, then run: perf run --config" in capsys.readouterr().out


def test_dashboard_starts_streamlit_with_the_config(project, monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "call", lambda cmd: calls.append(cmd) or 0)
    assert cli.main(["dashboard", "--config", str(project), "--port", "8600", "--headless"]) == 0
    cmd = calls[0]
    assert cmd[1:4] == ["-m", "streamlit", "run"]
    assert cmd[4].endswith(str(Path("serviceperf") / "dashboard" / "app.py"))
    assert cmd[cmd.index("--server.port") + 1] == "8600"
    assert "--server.headless" in cmd
    assert cmd[cmd.index("--server.address") + 1] == "localhost"
    assert cmd[cmd.index("--browser.serverAddress") + 1] == "localhost"
    assert "--browser.gatherUsageStats=false" in cmd
    assert "--theme.dark.backgroundColor=#0b0b0b" in cmd
    assert cmd[-2:] == ["--config", str(project.resolve())]

    # In a container the server listens everywhere, but the browser address
    # stays named, so Streamlit never looks up the public IP to print it.
    assert cli.main(["dashboard", "--config", str(project), "--address", "0.0.0.0"]) == 0
    cmd = calls[1]
    assert cmd[cmd.index("--server.address") + 1] == "0.0.0.0"
    assert cmd[cmd.index("--browser.serverAddress") + 1] == "localhost"

    monkeypatch.setattr(cli.importlib.util, "find_spec", lambda name: None)
    assert cli.main(["dashboard", "--config", str(project)]) == 2


def test_demo_runs_from_a_copy_of_the_packaged_files(tmp_path, monkeypatch):
    packaged = tmp_path / "site-packages" / "serviceperf"
    (packaged / "_demo" / "configs").mkdir(parents=True)
    (packaged / "_demo" / "configs" / "demo.yaml").write_text("project: x", encoding="utf-8")
    monkeypatch.setattr(cli.resources, "files", lambda name: packaged)
    monkeypatch.chdir(tmp_path)
    root = cli.demo_root(Path("perf-demo"))
    assert root == Path("perf-demo") and (root / "configs" / "demo.yaml").exists()
    assert cli.demo_root(Path("perf-demo")) == root  # copied once, then reused

    runs = []
    served = []
    monkeypatch.setattr(cli, "run_all", lambda path, **kw: runs.append((path, kw)) or 0)
    monkeypatch.setattr(cli, "dashboard", lambda *a: served.append(a) or 0)
    monkeypatch.setattr(synth, "write", lambda out: runs.append(out))
    assert cli.main(["demo", "--no-simulation"]) == 0
    assert runs[0] == Path("perf-demo") / "data" / "synthetic" / "epermit"
    assert runs[1] == (Path("perf-demo") / "configs" / "demo.yaml", {"simulate": False})
    assert served[-1][1:] == (8501, False, "localhost")
    # The Docker image serves the dashboard beyond the container.
    assert cli.main(["demo", "--address", "0.0.0.0", "--headless", "--port", "9000"]) == 0
    assert served[-1][1:] == (9000, True, "0.0.0.0")


def test_demo_needs_the_packaged_files(tmp_path, monkeypatch):
    monkeypatch.setattr(cli.resources, "files", lambda name: tmp_path / "nothing")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["demo", "--no-dashboard"]) == 2


def test_download_and_synth(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(opendata, "download", lambda key, out, **kw: calls.append((key, kw)))
    assert cli.main(["download", "--dataset", "alis_web_traffic", "--refresh"]) == 0
    expected = {"start": None, "end": None, "refresh": True, "files": None}
    assert calls == [("alis_web_traffic", expected)]
    assert cli.main(["download", "--dataset", "alis_web_traffic", "--file", "a.xlsx"]) == 0
    assert calls[-1][1]["files"] == ["a.xlsx"]
    # Files saved by hand belong to one dataset.
    assert cli.main(["download", "--file", "a.csv"]) == 2
    out = tmp_path / "synth"
    assert cli.main(["synth", "--out", str(out), "--seed", "3"]) == 0
    assert json.loads((out / "truth.json").read_text(encoding="utf-8"))["config"]["seed"] == 3
