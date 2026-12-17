"""A shuttle target's checks, its sign-off suite and its bundle as tools (checks/tapeout.py), the same as the HTTP API's
/l/{lib}/tapeout/{cell}/check, /suite and /export (Server.tapeout_checks, start_suite, tapeout_export).

They work on the project the agent works in: its changeset's working copy `<project>~<id>` once one is open, else the
project. None of them edits the design: the suite starts check jobs, the export writes a bundle under tapeout/.
"""
from __future__ import annotations

import time

from undine.checks import tapeout

CATEGORIES = 8           # a DRC summary's categories in the suite's answer (get_drc_report has all of them)


def _T():
    from undine.agents import agent_tools
    return agent_tools


def _target(a: dict, required: bool = True) -> str | None:
    t = str(a.get("target") or "").strip() or None
    if t is None and not required:
        return None
    if t not in tapeout.TARGETS:
        raise _T().ToolError(f"target is one of {', '.join(tapeout.TARGETS)}" + (f", not {t!r}" if t else ""))
    return t


def _params(a: dict) -> dict:
    p = a.get("params") or {}
    if not isinstance(p, dict):
        raise _T().ToolError("params is an object: the target's fields (top_module, tiles, ua ...), as the HTTP API takes them")
    return p


def _work(c) -> tuple[str, str | None]:
    """The project to work on (c.work) and a note: the project itself once the session's own changeset is closed
    (applied, discarded, reverted), whose working copy is gone, e.g. the export after a person applied it."""
    if c.changeset and not c.reading:
        try:
            status = c.cs._load(c.project, c.changeset)["status"]
        except (KeyError, ValueError, OSError):
            return c.work, None
        if status != "open":
            return c.project, (f"changeset {c.changeset} is {status} and its working copy is gone: this ran on the "
                               f"project {c.project}")
    return c.work, None


def _with(out: dict, note: str | None) -> dict:
    if note:
        out["note"] = note + (f". {out['note']}" if out.get("note") else "")
    return out


def _run(fn, *args):
    try:
        return fn(*args)
    except PermissionError as e:
        raise _T().ToolError(f"{e}: give a path under a directory the server may read (--import-root)") from e
    except (KeyError, ValueError, RuntimeError, OSError) as e:
        raise _T().ToolError(str(e).strip("'\"")) from e


def tapeout_check(c, a: dict):
    T = _T()
    lib, cell = T._lib_cell(a)
    target = _target(a)
    work, closed = _work(c)
    checks = _run(c.srv.tapeout_checks, work, lib, cell, target, _params(a))
    counts = {s: n for s in ("pass", "fail", "warn", "manual") if (n := sum(x["status"] == s for x in checks))}
    return _with({"target": target, "counts": counts, "checks": checks,
                  "note": "the target's layout checks only; DRC, LVS and the antenna check come from tapeout_suite. "
                          "tapeout_export refuses while a check fails"}, closed)


def _brief(s: dict) -> dict:
    """A job's summary, short: the DRC total and the first categories, the LVS verdict."""
    out = {k: s[k] for k in ("total", "match", "verdict") if k in s}
    cats = s.get("categories") or []
    if cats:
        out["categories"] = [{"name": x.get("name"), "count": x.get("count")} for x in cats[:CATEGORIES]]
        if len(cats) > CATEGORIES:
            out["categories_more"] = len(cats) - CATEGORIES
    return out


def tapeout_suite(c, a: dict):
    T = _T()
    lib, cell = T._lib_cell(a)
    target = _target(a, required=False)
    if T.stopping(c.srv):                          # a check started now would end with the server (sim.Jobs.close)
        return {"jobs": [], "stopping": True, "note": T.CHECKS_NOT_STARTED.format(again="tapeout_suite")}
    work, closed = _work(c)
    rows = _run(c.srv.start_suite, work, lib, cell, target, a.get("reuse") is not False)
    path = c.srv.project(work).path
    jobs = {r["job"]: c.srv.jobs.get(path, r["job"]) for r in rows if r.get("job")}
    t0 = time.time()
    while any(j.status().get("state") in ("queued", "running") for j in jobs.values()) \
            and time.time() - t0 < T.WAIT_S and not T.stopping(c.srv):
        time.sleep(1.5)
    out = []
    for r in rows:
        row = {k: r[k] for k in ("name", "kind", "tool", "job", "reused", "error", "code") if r.get(k) is not None}
        if r.get("job"):
            st = jobs[r["job"]].status()
            row["state"] = st.get("state")
            s = st.get("summary") or {}
            if st.get("state") == "done":
                row["passed"] = s.get("total") == 0 if "total" in s else bool(s.get("match"))
                row["summary"] = _brief(s)
            elif st.get("error"):
                row["error"] = st["error"]
        out.append(row)
    waiting = [r["job"] for r in out if r.get("state") in ("queued", "running")]
    res = {"target": target, "jobs": out,
           "signed_off": not waiting and all(r.get("passed") for r in out)}
    also = T._also(c, " ")
    if waiting and T.stopping(c.srv):
        return {**res, "stopping": True, "note": T.CHECKS_STOPPING.format(again="tapeout_suite")}
    if waiting:
        res["note"] = (f"still running: {', '.join(waiting)}. wait_for job:<id>{also} for each, or call tapeout_suite "
                       "again: it takes up the jobs that run on the design as it is")
    else:
        res["note"] = ("reused: true is a job that had already run on the same inputs (reuse false runs every check "
                       "anew). get_drc_report and get_lvs_report show where a failing check fails")
    return _with(res, closed)


def tapeout_export(c, a: dict):
    T = _T()
    lib, cell = T._lib_cell(a)
    target = _target(a)
    work, closed = _work(c)
    res = _run(c.srv.tapeout_export, work, lib, cell, target, _params(a))
    folder = res["dir"].split("/")[1:-1]
    out = {**res, "path": str(c.srv.project(work).path / res["dir"]),
           "download": f"/api/p/{work}/tapeout/download/{'/'.join(folder)}/{res['zip']}"}
    if work != c.project:
        out["note"] = (f"written into changeset {c.changeset}'s working copy, which is removed when the changeset "
                       "closes: for the bundle you submit, export again once the changeset is applied")
    return _with(out, closed)


# ------------------------------------------------------------------------------------------ the tool table


def specs(T) -> list[dict]:
    """The entries of agent_tools.TOOLS (T: that module, for its schema pieces)."""
    LIBCELL, _obj = T.LIBCELL, T._obj
    TARGET = {"target": {"type": "string", "enum": list(tapeout.TARGETS),
                         "description": "the shuttle target (tt-sky130-analog, wafer-space-gf180, chipfoundry-caravel, "
                                        "generic-layout)"}}
    PARAMS = {"params": {"type": "object", "description": "the target's fields, as the Tapeout panel and the HTTP API "
                         "take them (Tiny Tapeout: top_module, tiles, analog_pins, ua, ui, uo, uio, clock_hz, title, "
                         "author, description, docs; wafer.space: slot, cob; ChipFoundry: wrapper, golden_gds, template "
                         "...)"}}
    EXPORT = {"params": {**PARAMS["params"], "properties": {
        "allow_fail": {"type": "boolean", "description": "true: export even while a tapeout_check fails"},
        "out_dir": {"type": "string", "description": "a folder under tapeout/ instead of the target's"}}}}
    return [
        {"name": "tapeout_check", "write": False, "fn": tapeout_check,
         "description": "A shuttle target's layout checks of a cell (in your working copy if a changeset is open), as the "
                        "Tapeout panel runs them: for tt-sky130-analog the project area and prBoundary, template pins, "
                        "power stripes, ua[] pins against analog_pins, no met5, the GDS's top cell (top_module) ...; "
                        "each check with its status (pass, fail, warn, manual) and detail. DRC, LVS and the antenna "
                        "check are tapeout_suite's.",
         "input_schema": _obj({**LIBCELL, **TARGET, **PARAMS}, ["lib", "cell", "target"])},
        {"name": "tapeout_suite", "write": False, "fn": tapeout_suite,
         "description": "Run the sign-off suite of a cell (in your working copy if a changeset is open) and wait for it, "
                        "as the Tapeout panel's Run all: every KLayout DRC deck of the PDK, Magic DRC, KLayout LVS and "
                        "Magic + Netgen LVS, and with a target its own runs (tt-sky130-analog: LVS with VGND as the "
                        "substrate, flat; Magic's antenna check on sky130). reuse (default true) keeps a job that "
                        "already ran on the design as it is. Each row: name, job, reused, state, passed and a short "
                        "summary (DRC total and categories, LVS match), or the error why it did not start. run_checks "
                        "checks only what your changeset changed, with the main deck; this is the full sign-off of one "
                        "cell, which tapeout_export records.",
         "input_schema": _obj({**LIBCELL, **TARGET, "reuse": {"type": "boolean", "description": "reuse the jobs that "
                               "ran on the same inputs (default true); false runs every check anew"}}, ["lib", "cell"])},
        {"name": "tapeout_export", "write": False, "fn": tapeout_export,
         "description": "Export a cell's bundle for a shuttle target (from your working copy if a changeset is open), as "
                        "the Tapeout panel's Export: <project>/tapeout/<target>/<top>-<time>/ and its zip (GDS with the "
                        "top cell renamed, for tt-sky130-analog also LEF, Verilog stub, info.yaml, docs/info.md; "
                        "report.json with the checks and the sign-off state of tapeout_suite; SUBMIT.md). Refused while "
                        "a tapeout_check fails (params.allow_fail: true exports anyway). params.out_dir: a folder under "
                        "tapeout/ instead of the target's (a scratch copy's bundles apart from the real tile's). "
                        "Answers dir (in the project), path (on the server), zip, download (the HTTP path of the zip), "
                        "files and checks.",
         "input_schema": _obj({**LIBCELL, **TARGET, **EXPORT}, ["lib", "cell", "target"])},
    ]
