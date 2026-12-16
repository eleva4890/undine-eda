"""Checks with installed PDKs: SKY130 auxiliary decks and the GF180MCU and IHP SG13G2 inverters and models."""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

import klayout.db as kdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from undine.agents import agent_tools as T  # noqa: E402
from undine.checks import verify
from undine.simulation import sim, simresults
from undine.store.project import pick_pdk
from undine import tools
from undine.server.api import Server  # noqa: E402
from installed_pdks import installed_pdks  # noqa: E402
from test_simresults import _tb  # noqa: E402
from test_tapeout import tile  # noqa: E402

PDKS = installed_pdks()
CELLS = {
    "gf180mcuD": ("gf180mcu_fd_sc_mcu7t5v0", "gf180mcu_fd_sc_mcu7t5v0__inv_1"),
    "ihp-sg13g2": ("sg13g2_stdcell", "sg13g2_inv_1"),
}


@pytest.mark.parametrize("pdk", [p for p in PDKS.values() if p.name == "ihp-sg13g2"], ids=lambda p: getattr(p, "id", "missing"))
def test_ihp_selected_installation(pdk):
    if prefix := os.environ.get("UNDINE_TEST_IHP_COMMIT"):
        assert pdk.commit.startswith(prefix.strip().lower())
    assert all(p.commit == pdk.commit for p in PDKS.values() if p.family == "ihp-sg13")


def _setup(name):
    pdk = pick_pdk(PDKS, name)
    if pdk is None or not tools.find("klayout"):
        pytest.skip(f"{name} or KLayout is not installed")
    lib, cell = CELLS[name]
    root = Path(tempfile.mkdtemp())
    full = kdb.Layout()
    full.read(str(pdk.root / "libs.ref" / lib / "gds" / f"{lib}.gds"))
    one = kdb.Layout()
    one.dbu = full.dbu
    one.create_cell(cell).copy_tree(full.cell(cell))
    one.write(str(root / "inv.gds"))
    spice = (pdk.root / "libs.ref" / lib / "spice" / f"{lib}.spice").read_text()
    sub = spice[spice.lower().index(f".subckt {cell} "):]
    (root / "inv.spice").write_text(sub[:sub.lower().index(".ends") + 5] + "\n")
    srv = Server(root / "projects", PDKS, [root])
    srv.store.create("p", pdk.id).create_library("l")
    srv.db("p", "l").import_oas(root / "inv.gds")
    return root, srv, pdk, cell


def _finished(job):
    while job.status()["state"] in ("queued", "running"):
        time.sleep(0.2)
    return job.status()


def _wait(job):
    st = _finished(job)
    assert st["state"] == "done", st
    return st["summary"]


def _check_inverter(job, cell, lvs):
    assert any(c["layout"].lower() == c["schematic"].lower() == cell.lower() and c["status"] == "Match"
               for c in lvs["circuits"]), lvs
    devices = [s for s in (job.path / "extracted.cir").read_text().splitlines() if s.startswith("M")]
    assert sorted(s.split()[5] for s in devices) == ["sg13_lv_nmos", "sg13_lv_pmos"], devices


@pytest.mark.parametrize("name", list(CELLS))
def test_the_pdk_decks_check_and_compare_its_inverter(name):
    root, srv, pdk, cell = _setup(name)
    drc_job = srv.start_drc("p", "l", cell)
    drc = _wait(drc_job)
    assert drc_job.status()["rc"] == 0 and drc["rules"] > 0
    # a lone standard cell has no well taps (they come from tap cells in a row); anything else is a profile mistake
    assert {c["name"] for c in drc["categories"]} <= {"DF.13_MV", "DF.14_MV"}, drc
    # the LVS readers take devices as M (what the symbols' lvs_format writes): IHP's CDL; for GF180 the cell's netlist with
    # the wells as the deck extracts them (substrate SUB, the n-well a net of its own: taps come from tap cells)
    if pdk.family == "ihp-sg13":
        from undine.checks.verify import drc_counts
        assert drc["total"] == 0, drc
        assert drc_counts(drc_job.path / "result.lyrdb")["M1.a"] == 0
        lib = CELLS[name][0]
        cdl = (pdk.root / "libs.ref" / lib / "cdl" / f"{lib}.cdl").read_text()
        sub = cdl[cdl.index(f".SUBCKT {cell} "):]
        ref = sub[:sub.index(".ENDS") + 5] + "\n"
    else:
        ref = (f".SUBCKT {cell} I ZN VDD VSS SUB\nM0 ZN I VSS SUB nfet_05v0 W=8.2e-07 L=6e-07\n"
               "M1 ZN I VDD nw pfet_05v0 W=1.22e-06 L=5e-07\n.ENDS\n")
    (root / "ref.spice").write_text(ref)
    job = srv.start_lvs("p", "l", cell, schematic_file=str(root / "ref.spice"))
    lvs = _wait(job)
    assert lvs["match"], lvs
    if pdk.family == "ihp-sg13":
        _check_inverter(job, cell, lvs)
    if tools.find("magic") and tools.find("netgen"):
        assert _wait(srv.start_magic_drc("p", "l", cell))["total"] == 0
        assert _wait(srv.start_netgen_lvs("p", "l", cell, schematic_file=str(root / "inv.spice")))["match"]
    shutil.rmtree(root)


def test_gf180_testbench_gets_its_models_and_corners():
    if not tools.find("ngspice"):
        pytest.skip("ngspice not installed")
    root, srv, pdk, _ = _setup("gf180mcuD")
    ctx = _tb(srv, "tb", [("devices/vsource.sym", 0, {"name": "V1", "value": "3.3"}),
                          ("devices/res.sym", 100, {"name": "R1", "value": "10k"}),
                          ("symbols/nfet_03v3.sym", 200, {"name": "M1", "W": "1u", "L": "0.28u"})],
              {"vdd": ["V1:p", "R1:P", "M1:G"], "d": ["R1:M", "M1:D"], "0": ["V1:m", "M1:S", "M1:B"]})
    res, err = T.call(ctx, "run_simulation", {"lib": "l", "cell": "tb", "analysis": {"type": "op"}, "signals": ["d"]})
    assert not err, res
    res = json.loads(res)
    assert "typical corner" in res["notes"][0] and "corner.sym" not in res["notes"][0]     # GF180 has no corner symbol
    vd = {"typical": res["node_voltages"]["d"]}
    for corner in ("ss", "ff"):
        job = srv.start_sim(ctx.work, "l", "tb", {"type": "op"}, corner=corner)
        while job.status()["state"] in ("queued", "running"):
            time.sleep(0.2)
        assert job.status()["state"] == "done", job.status()
        assert f"sm141064.ngspice {corner}" in (job.path / "netlist.cir").read_text()
        vd[corner] = simresults.summary(job, ["d"])["node_voltages"]["d"]
    assert vd["ff"] < vd["typical"] < vd["ss"], vd                    # a faster device pulls the drain lower
    shutil.rmtree(root)


@pytest.mark.parametrize("deck,category", [
    ("met_min_ca_density.lydrc", "m1.pd.1d"),
    ("pin_label_purposes_overlapping_drawing.rb.drc", "68/16: met1, pin/label not-over drawing:68/20"),
    ("zeroarea.rb.drc", "zero_area_shape"),
])
@pytest.mark.parametrize("violation", [False, True], ids=["clean", "violation"])
def test_sky130_auxiliary_deck(tmp_path, deck, category, violation):
    pdk = pick_pdk(PDKS, "sky130A")
    if pdk is None or not tools.find("klayout"):
        pytest.skip("sky130A or KLayout is not installed")
    ly = tile()
    top = ly.top_cell()
    if violation:
        if category == "m1.pd.1d":
            # The deck measures clear area. Cover the entire prBoundary with met1.
            top.shapes(ly.layer(68, 20)).insert(top.bbox(ly.layer(235, 4)))
        elif category == "zero_area_shape":
            top.shapes(ly.layer(68, 20)).insert(kdb.Path([kdb.Point(1000, 1000), kdb.Point(3000, 1000)], 0))
        else:
            top.shapes(ly.layer(68, 16)).insert(kdb.Box(1000, 1000, 3000, 3000))  # pin without met1
    jobs = sim.Jobs()
    try:
        job = verify.start_drc(jobs, tmp_path, pdk, ly, top.name, "l", deck=deck)
        st = _finished(job)
        if not violation:
            assert st["state"] == "done" and st["rc"] == 0, st
            assert st["summary"] == {"total": 0, "categories": [], "rules": 0}
        else:
            # The pin and zero-area decks signal a violation by exiting nonzero. Inspect the saved markers too.
            assert (st["state"], st["rc"]) == (("done", 0) if category == "m1.pd.1d" else ("failed", 2)), st
            assert verify.drc_counts(job.path / "result.lyrdb") == {category: 1}
    finally:
        jobs.close()


def test_wafer_space_suite_runs_density_and_antenna_with_the_main_deck():
    root, srv, pdk, cell = _setup("gf180mcuD")
    runs = dict(srv.suite("p", "l", cell, "wafer-space-gf180"))
    assert {"KLayout gf180mcu.drc", "KLayout density", "KLayout antenna", "Magic DRC"} <= set(runs) or not tools.find("magic")
    assert runs["KLayout density"].inputs["options"] == {"decks": "density"}
    density = _wait(runs["KLayout density"].launch())
    assert {"M1.4", "PL.8"} <= {c["name"] for c in density["categories"]}       # one inverter does not fill a die
    names = [c["name"] for c in srv.signoff("p", "l", cell, "wafer-space-gf180")]
    sign = {c["name"]: c for c in srv.signoff("p", "l", cell, "wafer-space-gf180")}
    assert sign["KLayout density"].get("fresh") and not sign["KLayout gf180mcu.drc"].get("job")   # the main run is another check
    assert len(names) == len(set(names))
    shutil.rmtree(root)


def test_wafer_space_clean_density_and_antenna():
    root, srv, pdk, cell = _setup("gf180mcuD")
    try:
        # Keep the inverter for antenna checks. Separate stripes cover about 40% of each density layer.
        db = srv.db("p", "l")
        layout = db.layout
        for layer in ("poly", "metal1", "metal2", "metal3", "metal4", "metal5", "metaltop"):
            shapes = layout.cell(cell).shapes(layout.layer(*pdk.profile.layers[layer]))
            for i in range(40):
                x = 20 + i * 2
                shapes.insert(kdb.DBox(x, 0, x + 1, 80))
        db.save()
        runs = dict(srv.suite("p", "l", cell, "wafer-space-gf180"))
        for name in ("KLayout density", "KLayout antenna"):
            job = runs[name].launch()
            summary = _wait(job)
            assert job.status()["rc"] == 0 and summary["total"] == 0, summary
            if name == "KLayout antenna":
                assert summary["rules"] > 0
    finally:
        shutil.rmtree(root)


def _stage_osdi(pdk):
    """Opt in to using the installed PDK's compiled models, keeping the test store isolated (conftest.py)."""
    root = os.environ.get("UNDINE_TEST_OSDI_ROOT")
    if root and not pdk.commit:
        pytest.fail(f"UNDINE_TEST_OSDI_ROOT requires a versioned PDK: {pdk.id}")
    if root:
        source = Path(root) / pdk.commit / pdk.variant / "osdi"
        models = [source / f"{model}.osdi" for model in pdk.profile.osdi]
        if missing := [f.name for f in models if not f.is_file()]:
            pytest.fail(f"missing OSDI models in {source}: {missing}")
        pdk.osdi_dir.mkdir(parents=True, exist_ok=True)
        for f in models:
            shutil.copyfile(f, pdk.osdi_dir / f.name)


@pytest.fixture
def isolated_spice_home(tmp_path, monkeypatch):
    # ngspice inherits ~/.spiceinit, which may load unrelated OSDI models.
    monkeypatch.setenv("HOME", str(tmp_path))


def _check_ihp_models(path, pdk, corner):
    lines = (path / ".spiceinit").read_text().splitlines()
    assert [s for s in lines if s.lower().lstrip().startswith("osdi ")] == [f"osdi '{f}'" for f in pdk.osdi_files()]
    if os.environ.get("UNDINE_TEST_OSDI_ROOT"):
        assert all(f.parent == pdk.osdi_dir for f in pdk.osdi_files())
    assert f".lib {pdk.root / pdk.profile.model_lib} {corner}" in (path / "netlist.cir").read_text().splitlines()


def test_ihp_osdi_staging_is_specific_to_the_commit_and_variant(tmp_path, fresh_store, monkeypatch):
    from undine.pdks.pdk import Pdk
    root = tmp_path / "compiled"
    monkeypatch.setenv("UNDINE_TEST_OSDI_ROOT", str(root))
    pdk = Pdk("ihp-sg13cmos5l", "ihp-sg13", "a" * 40, tmp_path / "pdk")
    for commit, name in (("b" * 40, pdk.name), (pdk.commit, "ihp-sg13g2"), (pdk.commit, pdk.name)):
        source = root / commit / name / "osdi"
        source.mkdir(parents=True)
        for m in pdk.profile.osdi:
            (source / f"{m}.osdi").write_text(m)
        (source / "extra.osdi").write_text("unused")
        if (commit, name) != (pdk.commit, pdk.name):
            with pytest.raises(pytest.fail.Exception, match="missing OSDI"):
                _stage_osdi(pdk)
            assert not pdk.osdi_dir.exists()
        else:
            _stage_osdi(pdk)
    assert pdk.osdi_dir.is_relative_to(fresh_store)
    assert {f.read_text() for f in pdk.osdi_dir.iterdir()} == set(pdk.profile.osdi)


@pytest.mark.parametrize("name", ["ihp-sg13g2"])
def test_ihp_testbench_runs_with_its_osdi_models_at_each_corner(name, isolated_spice_home):
    if not tools.find("ngspice") or not tools.ngspice_osdi(tools.find("ngspice")):
        pytest.skip("ngspice with OSDI is not installed (pixi run ngspice)")
    root, srv, pdk, _ = _setup(name)
    _stage_osdi(pdk)
    if not all(f.is_file() for f in pdk.osdi_files()):
        shutil.rmtree(root)
        pytest.skip("IHP's Verilog-A models are unavailable (pixi run osdi and set UNDINE_TEST_OSDI_ROOT)")
    ctx = _tb(srv, "tb", [("devices/vsource.sym", 0, {"name": "V1", "value": "1.2"}),
                          ("devices/res.sym", 100, {"name": "R1", "value": "10k"}),
                          (f"{name.removeprefix('ihp-')}_pr/sg13_lv_nmos.sym", 200, {"name": "M1", "w": "1u", "l": "0.13u"})],
              {"vdd": ["V1:p", "R1:P", "M1:G"], "d": ["R1:M", "M1:D"], "0": ["V1:m", "M1:S", "M1:B"]})
    res, err = T.call(ctx, "run_simulation", {"lib": "l", "cell": "tb", "analysis": {"type": "op"}, "signals": ["d"]})
    assert not err, res
    res = json.loads(res)
    assert "mos_tt corner" in res["notes"][0]
    _check_ihp_models(srv.project(ctx.work).path / "runs" / res["job"], pdk, "mos_tt")
    vd = {"mos_tt": res["node_voltages"]["d"]}
    for corner in ("mos_ss", "mos_ff"):
        job = srv.start_sim(ctx.work, "l", "tb", {"type": "op"}, corner=corner)
        while job.status()["state"] in ("queued", "running"):
            time.sleep(0.2)
        assert job.status()["state"] == "done", job.status()
        _check_ihp_models(job.path, pdk, corner)
        vd[corner] = simresults.summary(job, ["d"])["node_voltages"]["d"]
    assert vd["mos_ff"] < vd["mos_tt"] < vd["mos_ss"] < 1.2, vd
    shutil.rmtree(root)


@pytest.mark.parametrize("name,pcell_name,params,model,w", [
    ("gf180mcuD", "nfet", {"w_gate": 2.0, "l_gate": 0.5, "nf": 2, "bulk": "Bulk Tie"}, "nfet_03v3", "2U"),   # W per finger
    ("ihp-sg13g2", "nmos", {"w": "2u", "l": "0.13u", "ng": "2"}, "sg13_lv_nmos", "1u"),                      # W in total
])
def test_the_pdk_pcells_generate_devices_its_lvs_extracts(name, pcell_name, params, model, w):
    from undine.pdks import pcell
    pdk = next((p for p in PDKS.values() if p.name == name), None)
    if pdk is None or not pcell.available(pdk) or not tools.find("klayout"):
        pytest.skip(f"{name}, its PCell environment or KLayout is not installed")
    assert pcell_name in {c["name"] for c in pcell.catalog(pdk)}
    root = Path(tempfile.mkdtemp())
    srv = Server(root / "projects", PDKS, [root])
    srv.store.create("p", pdk.id).create_library("l")
    path, cell, _ = pcell.generate(pdk, pcell_name, params)
    srv.db("p", "l").import_oas(path)
    (root / "ref.spice").write_text(f".SUBCKT {cell}\n.ENDS\n")         # an empty reference: only the extraction counts
    job = srv.start_lvs("p", "l", cell, schematic_file=str(root / "ref.spice"))
    assert _wait(job)["match"] is False
    devs = [x for x in (job.path / "extracted.cir").read_text().splitlines() if x.startswith("M")]
    assert len(devs) == 2 and all(model in d and f"W={w}" in d for d in devs), devs
    shutil.rmtree(root)
