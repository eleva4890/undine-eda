"""Verification job setup, tool exits and incomplete KLayout reports."""
import dataclasses
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import klayout.db as kdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from undine.checks import magicflow, verify  # noqa: E402
from undine.pdks import pdkprofile
from undine.simulation import sim


@pytest.fixture(params=["klayout_drc", "klayout_lvs", "magic_drc", "netgen_lvs", "magic_antenna"])
def runner(request, tmp_path, monkeypatch):
    pdk = SimpleNamespace(root=tmp_path / "pdk", name="test", klayout_tech=tmp_path / "tech", decks_dir=tmp_path / "tech",
                          profile=dataclasses.replace(pdkprofile.GENERIC, netgen_setup="setup.tcl"))
    setup = pdk.root / "libs.tech" / "netgen" / "setup.tcl"
    setup.parent.mkdir(parents=True)
    setup.write_text("# test setup")
    project = tmp_path / "project"
    project.mkdir()
    layout = kdb.Layout()
    layout.create_cell("top")
    jobs = sim.Jobs()
    monkeypatch.setattr(verify, "decks", lambda _: {"drc": ["check.drc"], "lvs": ["check.lvs"], "extra": []})
    monkeypatch.setattr(verify, "_klayout", lambda: "klayout")
    monkeypatch.setattr(magicflow, "_magic", lambda _: ("magic", tmp_path / "magic.rc"))
    monkeypatch.setattr(magicflow, "_env", lambda _: {})
    monkeypatch.setattr(magicflow.tools, "find", lambda _: "netgen")
    args = (jobs, project, pdk, layout, "top", "l")
    launches = {
        "klayout_drc": lambda: verify.start_drc(*args),
        "klayout_lvs": lambda: verify.start_lvs(*args, ".subckt top\n.ends top\n"),
        "magic_drc": lambda: magicflow.start_drc(*args),
        "netgen_lvs": lambda: magicflow.start_lvs(*args, ".subckt top\n.ends top\n"),
        "magic_antenna": lambda: magicflow.start_antenna(*args),
    }
    case = SimpleNamespace(backend=request.param, project=project, jobs=jobs, launch=launches[request.param])
    try:
        yield case
    finally:
        for path in (project / "runs").glob("*"):
            verify.LIVE.pop(path.name, None)


def test_missing_executable_does_not_allocate_a_job(runner, monkeypatch):
    def missing(*args):
        raise RuntimeError("verification tool missing")

    monkeypatch.setattr(verify, "_klayout", missing)
    monkeypatch.setattr(magicflow, "_magic", missing)
    with pytest.raises(RuntimeError, match="verification tool missing"):
        runner.launch()
    assert not (runner.project / "runs").exists()
    assert not runner.jobs.live


@pytest.mark.parametrize("failure", ["export", "thread"])
def test_failed_setup_retains_artifacts_and_is_no_longer_active(runner, monkeypatch, failure):
    def export(layout, cell, path, **kwargs):
        path.write_bytes(b"partial or complete exported design")
        if failure == "export":
            raise OSError("input export failed")

    def start():
        raise RuntimeError("worker launch failed")

    monkeypatch.setattr(verify, "_export", export)
    monkeypatch.setattr(verify.threading, "Thread", lambda **kwargs: SimpleNamespace(start=start))
    with pytest.raises((OSError, RuntimeError), match="export failed|launch failed"):
        runner.launch()
    paths = list((runner.project / "runs").iterdir())
    assert len(paths) == 1
    path = paths[0]
    status = sim.Job(path).status()
    assert status["state"] == "failed" and status["finished"] >= status["created"]
    assert status["error"] == ("input export failed" if failure == "export" else "worker launch failed")
    assert (path / "input.gds").read_bytes() == b"partial or complete exported design"
    assert status["id"] not in verify.LIVE and status["id"] not in runner.jobs.live


def test_empty_lvs_cross_reference_is_not_a_match(tmp_path):
    db = kdb.LayoutVsSchematic("TOP", 0.001)
    db.extract_netlist()
    db.reference = kdb.Netlist()
    db.compare(kdb.NetlistComparer())
    path = tmp_path / "result.lvsdb"
    db.write(str(path))
    result = verify.lvs_summary(path)
    assert result["match"] is False and not result["circuits"] and result["error"]


def test_empty_drc_report_is_not_clean(tmp_path):
    path = tmp_path / "result.lyrdb"
    verify.krdb.ReportDatabase("empty").save(str(path))
    with pytest.raises(ValueError, match="no rule categories"):
        verify.drc_summary(path)
    assert verify.drc_summary(path, allow_empty=True) == {"total": 0, "categories": [], "rules": 0}


@pytest.mark.parametrize("deck,tags,allowed", [
    ("main.drc", "density", True),
    ("main.drc", "density,antenna", False),
    ("main.drc", "antenna", False),
    ("other.drc", "density", False),
])
def test_empty_drc_requires_the_listed_deck_and_exact_tags(tmp_path, monkeypatch, deck, tags, allowed):
    profile = dataclasses.replace(pdkprofile.GENERIC, drc_switches="tags", drc_sparse={"main.drc": "density"})
    pdk = SimpleNamespace(profile=profile, name="test", decks_dir=tmp_path)
    monkeypatch.setattr(verify, "decks", lambda _: {"drc": ["main.drc", "other.drc"], "extra": []})
    monkeypatch.setattr(verify, "_klayout", lambda: "klayout")
    layout = kdb.Layout()
    layout.create_cell("top")

    def empty_report(job, argv, **kwargs):
        verify.krdb.ReportDatabase("empty").save(str(job.path / "result.lyrdb"))
        return SimpleNamespace(wait=lambda **kw: 0)

    jobs = sim.Jobs()
    monkeypatch.setattr(jobs, "step", empty_report)
    try:
        job = verify.start_drc(jobs, tmp_path, pdk, layout, "top", "l", deck, {"decks": tags})
        deadline = time.monotonic() + 10
        while job.status()["state"] in ("queued", "running"):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        st = job.status()
        assert st["state"] == ("done" if allowed else "failed") and st["rc"] == 0, st
        if not allowed:
            assert "no rule categories" in st["error"]
    finally:
        jobs.close()


@pytest.mark.parametrize("rc,result,summary,expected", [
    (0, "result.lvsdb", {"match": False, "circuits": [], "error": "no circuit pairs"}, "failed"),
    (0, "result.lvsdb", {"match": False, "circuits": [{"status": "NoMatch"}]}, "done"),
    (1, "result.lyrdb", {"total": 0, "rules": 1}, "failed"),
    (-11, "result.lyrdb", {"total": 0, "rules": 0}, "failed"),
    (1, "result.lvsdb", {"match": True, "circuits": [{"status": "Match"}]}, "failed"),
    (1, "result.lvsdb", {"match": False, "circuits": []}, "failed"),
    (1, "result.lvsdb", {"match": False, "circuits": [{"status": "Skipped"}]}, "failed"),
    (1, "result.lvsdb", {"match": False, "circuits": [{"status": "MatchWithWarning"}]}, "failed"),
    (1, "result.lvsdb", {"match": False, "circuits": [{"status": "NoMatch"}], "error": "incomplete"}, "failed"),
    (-11, "result.lvsdb", {"match": False, "circuits": [{"status": "NoMatch"}]}, "failed"),
    (1, "result.lvsdb", {"match": False, "circuits": [{"status": "NoMatch"}]}, "done"),
    (1, "result.lvsdb", {"match": False, "circuits": [{"status": "Mismatch"}, {"status": "Skipped"}]}, "done"),
])
def test_klayout_result_and_exit(tmp_path, rc, result, summary, expected):
    state = {}

    def record(job, **values):
        state.update(values)
        return True

    jobs = SimpleNamespace(record=record, step=lambda *a, **kw: SimpleNamespace(wait=lambda **kw: rc),
                           untrack=lambda job: None)
    job = SimpleNamespace(path=tmp_path, id="example", cancelled=False, log=lambda size: f"exit code {rc}")
    (tmp_path / result).touch()
    verify._run(jobs, job, ["klayout"], lambda job: {"summary": summary}, result)
    assert state["state"] == expected and state["rc"] == rc, state
    if expected == "done":
        assert state["summary"] == summary
    elif "error" in summary:
        assert state["error"] == summary["error"]
