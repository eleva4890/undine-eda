"""Installed SKY130, GF180MCU and IHP decks, cells and simulations, including a custom CMOS5L inverter."""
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
from undine.checks import stdcells, verify
from undine.pdks import profiledata
from undine.simulation import sim, simresults
from undine.store.project import pick_pdk
from undine import tools
from undine.server.api import Server  # noqa: E402
from installed_pdks import installed_pdks, stage_osdi  # noqa: E402
from test_simresults import _tb  # noqa: E402
from test_tapeout import tile  # noqa: E402

PDKS = installed_pdks()
CELLS = {
    "gf180mcuD": ("gf180mcu_fd_sc_mcu7t5v0", "gf180mcu_fd_sc_mcu7t5v0__inv_1"),
    "ihp-sg13g2": ("sg13g2_stdcell", "sg13g2_inv_1"),
    "ihp-sg13cmos5l": ("sg13cmos5l_stdcell", "sg13cmos5l_inv_1"),
}


@pytest.mark.parametrize("pdk", [p for p in PDKS.values() if p.name == "ihp-sg13g2"], ids=lambda p: getattr(p, "id", "missing"))
def test_ihp_selected_installation(pdk):
    assert [p for p in PDKS.values() if p.name == pdk.name] == [pdk]
    if prefix := os.environ.get("UNDINE_TEST_IHP_COMMIT", "").strip().lower():
        assert pdk.commit.startswith(prefix)
        assert all(p.commit == pdk.commit for p in PDKS.values() if p.family == "ihp-sg13")


def _setup(name, root=None):
    pdk = next((p for p in PDKS.values() if p.name == name), None)
    if name == "ihp-sg13cmos5l" and pdk and profiledata.revision_warning(name, pdk.commit):
        pytest.skip("SG13CMOS5L needs IHP-Open-PDK e73adb40")
    if pdk is None or not tools.find("klayout"):
        pytest.skip(f"{name} or KLayout is not installed")
    lib, cell = CELLS[name]
    root = root or Path(tempfile.mkdtemp())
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
    # a lone standard cell has no well taps (they come from tap cells in a row); anything else is a profile mistake
    assert {c["name"] for c in drc["categories"]} <= {"DF.13_MV", "DF.14_MV"}, drc
    # the LVS readers take devices as M (what the symbols' lvs_format writes): IHP's CDL; for GF180 the cell's netlist with
    # the wells as the deck extracts them (substrate SUB, the n-well a net of its own: taps come from tap cells)
    if pdk.family == "ihp-sg13":
        assert drc_job.status()["rc"] == 0 and drc["rules"] > 0
        assert drc["total"] == 0, drc
        assert verify.drc_counts(drc_job.path / "result.lyrdb")["M1.a"] == 0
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
    if name == "ihp-sg13cmos5l" and tools.find("magic"):
        assert _wait(srv.start_magic_drc("p", "l", cell))["total"] == 0
    if name != "ihp-sg13cmos5l" and tools.find("magic") and tools.find("netgen"):
        assert _wait(srv.start_magic_drc("p", "l", cell))["total"] == 0
        assert _wait(srv.start_netgen_lvs("p", "l", cell, schematic_file=str(root / "inv.spice")))["match"]
    shutil.rmtree(root)


def _cmos5l_stdcell_pdk():
    pdk = pick_pdk(PDKS, "ihp-sg13cmos5l")
    if not pdk or profiledata.revision_warning(pdk.name, pdk.commit):
        pytest.skip("SG13CMOS5L needs IHP-Open-PDK e73adb40")
    return pdk


@pytest.mark.parametrize("mode", ["deep", "flat"])
@pytest.mark.parametrize("connected", [True, False], ids=["connected", "open-wire"])
def test_sg13cmos5l_standard_cell_chain_lvs(tmp_path, mode, connected):
    pdk = _cmos5l_stdcell_pdk()
    if not tools.find("klayout") or tools.xschem_library() is None:
        pytest.skip("KLayout and Xschem's devices library are required")
    srv = Server(tmp_path / "projects", PDKS, [tmp_path])
    srv.store.create("p", pdk.id).create_library("l")
    ctx = T.ToolCtx(srv, "p", actor="agent:t")
    assert not T.call(ctx, "open_changeset", {"title": "Standard-cell chain", "reason": "test"})[1]

    def call(tool, **args):
        res, err = T.call(ctx, tool, {"lib": "l", "cell": "chain", "reason": "test", **args})
        assert not err, res

    inv, dff = "sg13cmos5l_inv_1", "sg13cmos5l_dfrbpq_1"
    call("create_cell", views=["schematic"])
    for inst, name, x in (("x0", inv, 0), ("x1", dff, 350)):
        call("add_instance", symbol=f"sg13cmos5l_stdcells/{name}.sym", x=x, y=0,
             params={"name": inst, "VDD": "vdd", "VSS": "vss"})
    for i, (pin, kind) in enumerate((("a", "ipin"), ("clk", "ipin"), ("rst", "ipin"),
                                     ("q", "opin"), ("vdd", "iopin"), ("vss", "iopin"))):
        call("add_instance", symbol=f"devices/{kind}.sym", x=-300, y=100 * i, params={"lab": pin})
    call("connect_nets", nets={"a": ["x0:A"], "n": ["x0:Y", "x1:D"], "clk": ["x1:CLK"],
                               "rst": ["x1:RESET_B"], "q": ["x1:Q"]}, style="label")

    full = kdb.Layout()
    full.read(str(pdk.root / "libs.ref/sg13cmos5l_stdcell/gds/sg13cmos5l_stdcell.gds"))
    layout = kdb.Layout()
    layout.dbu = full.dbu
    top = layout.create_cell("chain")
    # Coordinates in microns for the e73adb40 library.
    for name, x in ((inv, 0), (dff, 1.44)):
        child = layout.create_cell(name)
        child.copy_tree(full.cell(name))
        top.insert(kdb.DCellInstArray(child.cell_index(), kdb.DTrans(x, 0)))
    for label, x, y in (("a", .48, 1.68), ("vdd", .705, 3.78), ("vss", .72, 0),
                         ("clk", 8.13, 1.655), ("q", 13.93, 2.61), ("rst", 3.825, 1.73)):
        top.shapes(layout.layer(8, 25)).insert(kdb.DText(label, x, y))
    if connected:
        top.shapes(layout.layer(8, 0)).insert(kdb.DBox(.95, 1.44, 1.77, 1.62))
    path = tmp_path / "chain.gds"
    layout.write(str(path))
    srv.db(ctx.work, "l").import_oas(path)
    drc = srv.start_drc(ctx.work, "l", "chain")
    result = _wait(drc)
    assert drc.status()["rc"] == 0 and result["rules"] > 0 and result["total"] == 0, result

    # Let Undine resolve both definitions from the schematic's standard-cell calls.
    lvs = _wait(srv.start_lvs(ctx.work, "l", "chain", options={"run_mode": mode}))
    assert lvs["match"] is connected, lvs
    circuits = {c["layout"].lower(): c for c in lvs["circuits"] if c["layout"]}
    parent = circuits["chain"]
    assert (parent["schematic"] or "").lower() == "chain", lvs
    if connected:
        assert not lvs.get("pin_errors"), lvs
        assert set(circuits) == ({"chain", inv, dff} if mode == "deep" else {"chain"}), lvs
        assert all(c["status"] == "Match" and c["nets_ok"] > 0 and not c["nets_bad"]
                   for c in circuits.values()), lvs
    elif mode == "deep":
        assert parent["status"] == "Skipped", lvs
        assert all(circuits[name]["status"] == "NoMatch" for name in (inv, dff)), lvs
    else:
        assert parent["status"] == "NoMatch" and parent["nets_bad"] > 0, lvs


def test_sg13cmos5l_missing_standard_cell_definition_names_the_cell():
    pdk = _cmos5l_stdcell_pdk()
    name = "sg13cmos5l_missing_for_lvs_test"
    with pytest.raises(ValueError, match=rf"no SPICE of the standard cells {name}"):
        stdcells.reference(f".subckt chain a b\nX1 a b {name}\n.ends\n", pdk)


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


def _check_ihp_models(path, pdk, corner):
    lines = (path / ".spiceinit").read_text().splitlines()
    actual = [s for s in lines if s.lower().split(maxsplit=1)[:1] == ["osdi"]]
    assert actual == [f"osdi '{f}'" for f in pdk.osdi_files()]
    if os.environ.get("UNDINE_TEST_OSDI_ROOT"):
        assert all(f.parent == pdk.osdi_dir for f in pdk.osdi_files())
    assert f".lib {pdk.root / pdk.profile.model_lib} {corner}" in (path / "netlist.cir").read_text().splitlines()


def _isolate_spice_home(home, monkeypatch):
    # Resolve ~/undine-tools before hiding ~/.spiceinit. Keep the interpreter's usual search priority.
    prefix = tools.tools_prefix()
    monkeypatch.setattr(tools, "tools_prefix", lambda: prefix)
    monkeypatch.setenv("HOME", str(home))


def test_isolated_spice_home_keeps_user_tools(tmp_path, fresh_store, monkeypatch):
    monkeypatch.delenv("UNDINE_TOOLS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    prefix = tmp_path / "undine-tools"
    (prefix / "bin").mkdir(parents=True)
    library = prefix / "share/xschem/xschem_library"
    library.mkdir(parents=True)
    (tmp_path / ".spiceinit").write_text("osdi 'foreign.osdi'\n")
    search = tools.search()
    _isolate_spice_home(fresh_store.parent, monkeypatch)
    assert tools.search() == search and prefix / "bin" in search
    assert tools.xschem_library() == library
    assert "foreign.osdi" not in sim.spiceinit()


def test_ihp_testbench_runs_with_its_osdi_models_at_each_corner(tmp_path, fresh_store, monkeypatch):
    _run_ihp_testbench("ihp-sg13g2", tmp_path, fresh_store, monkeypatch)


def test_sg13cmos5l_osdi_at_each_corner(tmp_path, fresh_store, monkeypatch):
    _run_ihp_testbench("ihp-sg13cmos5l", tmp_path, fresh_store, monkeypatch)


def _run_ihp_testbench(name, tmp_path, fresh_store, monkeypatch):
    _isolate_spice_home(fresh_store.parent, monkeypatch)
    ngspice = tools.find("ngspice")
    if not ngspice or not tools.ngspice_osdi(ngspice):
        pytest.skip("ngspice with OSDI is not installed (pixi run ngspice)")
    _, srv, pdk, _ = _setup(name, tmp_path)
    stage_osdi(pdk)
    if not all(f.is_file() for f in pdk.osdi_files()):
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


@pytest.fixture
def cmos5l(tmp_path):
    return _cmos5l_inverter(tmp_path, hv=False)


def _cmos5l_inverter(tmp_path, *, hv):
    pdk = pick_pdk(PDKS, "ihp-sg13cmos5l")
    if not pdk or profiledata.revision_warning(pdk.name, pdk.commit):
        pytest.skip("SG13CMOS5L needs IHP-Open-PDK e73adb40")
    if tools.xschem_library() is None:
        pytest.skip("Xschem's devices library is not installed")
    srv = Server(tmp_path / "projects", PDKS, [tmp_path])
    srv.store.create("p", pdk.id).create_library("l")
    ctx = T.ToolCtx(srv, "p", actor="agent:t")
    assert not T.call(ctx, "open_changeset", {"title": "inverter", "reason": "test"})[1]

    def call(tool, cell="inv", **args):
        res, err = T.call(ctx, tool, {"lib": "l", "cell": cell, "reason": "inverter", **args})
        assert not err, res
        return json.loads(res)

    call("create_cell", views=["schematic", "layout"])
    for name, kind, y, w in (("MN", "nmos", 200, "1u"), ("MP", "pmos", 0, "2u")):
        model = f"sg13_{'hv' if hv else 'lv'}_{kind}"
        size = {"w": "20u", "l": "1u", "ng": "4"} if hv else {"w": w, "l": "0.13u"}
        call("add_instance", symbol=f"sg13cmos5l_pr/{model}.sym", x=0, y=y, params={"name": name, **size})
    for i, (pin, kind) in enumerate((("in", "ipin"), ("out", "opin"), ("vdd", "iopin"), ("vss", "iopin"))):
        call("add_instance", symbol=f"devices/{kind}.sym", x=-200, y=100 * i, params={"lab": pin})
    call("connect_nets", nets={"in": ["MN:G", "MP:G"], "out": ["MN:D", "MP:D"],
                               "vdd": ["MP:S", "MP:B"], "vss": ["MN:S", "MN:B"]}, style="label")
    call("create_cell", views=["symbol"])
    return pdk, srv, ctx, call


@pytest.mark.parametrize("analysis", ["dc", "tran"])
@pytest.mark.parametrize("explicit", [False, True])
def test_sg13cmos5l_mixed_mos(cmos5l, fresh_store, monkeypatch, analysis, explicit):
    """Two inverters (HV inside a subcircuit), then a cross-coupled 1.2 to 3.3 V shifter."""
    import numpy as np

    _isolate_spice_home(fresh_store.parent, monkeypatch)
    pdk, srv, ctx, call = cmos5l
    if not tools.find("ngspice") or not tools.ngspice_osdi(tools.find("ngspice")):
        pytest.skip("ngspice with OSDI is not installed")
    stage_osdi(pdk)
    if not all(f.is_file() for f in pdk.osdi_files()):
        pytest.skip("IHP OSDI models unavailable")
    lv = pdk.root / pdk.profile.model_lib
    hv = lv.with_name("cornerMOShv.lib")
    models = f".lib {hv} mos_tt\n.lib {lv} mos_tt\n" if explicit else ""
    common = """VL lo 0 1.2
VH hi 0 3.3
XN inv din 0 0 sg13_lv_nmos w=1u l=0.13u mm_ok=1
XP inv din lo lo sg13_lv_pmos w=2u l=0.13u mm_ok=1
CL q 0 50f
.save v(din) v(inv) v(q)
"""
    if analysis == "dc":
        circuit = """VIN din 0 0
EHV drive 0 din 0 2.75
XH drive q hi 0 hinv
.subckt hinv a y p n
XN y a n n sg13_hv_nmos w=20u l=1u ng=4 mm_ok=1
XP y a p p sg13_hv_pmos w=20u l=1u ng=4 mm_ok=1
.ends hinv"""
        sweep = dict(type="dc", source="VIN", start="0", stop="1.2", step="0.01")
    else:
        circuit = """VIN din 0 PULSE(0 1.2 2n 500p 500p 9.5n 20n)
XN1 qb din 0 0 sg13_hv_nmos w=20u l=1u ng=4
XP1 qb q hi hi sg13_hv_pmos w=1u l=1u
XN2 q inv 0 0 sg13_hv_nmos w=20u l=1u ng=4
XP2 q qb hi hi sg13_hv_pmos w=1u l=1u
CB qb 0 50f"""
        sweep = dict(type="tran", step="5p", tmax="5p", stop="62n")
    call("create_cell", "tb", views=["schematic"])
    call("add_instance", "tb", symbol="devices/code_shown.sym", x=0, y=0,
         params={"name": "bench", "value": models + common + circuit})
    cases = [("mos_tt", None), ("mos_ss", None), ("mos_ff", None)]
    if analysis == "dc":
        cases.extend([("mos_ss", 57), (None, 57)])
    for corner, seed in cases:
        job = srv.start_sim(ctx.work, "l", "tb", sweep, corner=corner, mismatch=seed)
        assert _finished(job)["state"] == "done", (job.path / "log.txt").read_text()[-500:]
        net = (job.path / "netlist.cir").read_text()
        section = (corner or "mos_tt") + ("_mismatch" if seed else "")
        assert sorted(s for s in net.splitlines() if s.startswith(".lib ")) == sorted(
            f".lib {path} {section}" for path in (lv, hv))
        if seed:
            assert ".option seed=57" in net
        raw = sim.read_raw(Path(job.raw_files()[0]))
        for node, rail in [("inv", 1.2), ("q", 3.3)]:
            x, y = simresults.trace(raw, node)
            if analysis == "dc":
                assert len(y) == 121 and y[0] > .9 * rail and y[-1] < .1 * rail
                assert np.all(np.diff(y) <= 1e-6)
            else:
                assert x[-1] == pytest.approx(62e-9, abs=1e-12)
                sign = 1 if node == "q" else -1
                levels = np.interp(np.arange(11.5, 62, 10), x * 1e9, y) / rail
                assert np.all((levels - .5) * sign * np.array([1, -1] * 3) > .4)
                assert np.count_nonzero(np.diff(y > rail / 2)) == 6


def test_sg13cmos5l_inverter_dc(cmos5l, fresh_store, monkeypatch):
    _isolate_spice_home(fresh_store.parent, monkeypatch)
    pdk, srv, ctx, call = cmos5l
    if not tools.find("ngspice") or not tools.ngspice_osdi(tools.find("ngspice")):
        pytest.skip("ngspice with OSDI is not installed")
    stage_osdi(pdk)
    if not all(f.is_file() for f in pdk.osdi_files()):
        pytest.skip("IHP OSDI models unavailable (pixi run osdi and set UNDINE_TEST_OSDI_ROOT)")
    call("create_cell", "tb", views=["schematic"])
    call("add_instance", "tb", symbol="l/inv/inv.sym", x=0, y=0, params={"name": "X1"})
    for i, (source, value) in enumerate((("Vdd", "1.2"), ("Vin", "0"))):
        call("add_instance", "tb", symbol="devices/vsource.sym", x=-200, y=150 * i,
             params={"name": source, "value": value})
    call("add_instance", "tb", symbol="devices/capa.sym", x=200, y=0, params={"name": "C1", "value": "5f"})
    call("connect_nets", "tb", nets={"vdd": ["Vdd:p", "X1:vdd"], "in": ["Vin:p", "X1:in"],
                                     "out": ["X1:out", "C1:p"], "0": ["Vdd:m", "Vin:m", "X1:vss", "C1:m"]},
         style="label")
    for corner in ("mos_tt", "mos_ss", "mos_ff"):
        analysis = {"type": "dc", "source": "Vin", "start": "0", "stop": "1.2", "step": "0.01"}
        job = srv.start_sim(ctx.work, "l", "tb", analysis, corner=corner)
        while job.status()["state"] in ("queued", "running"):
            time.sleep(0.2)
        assert job.status()["state"] == "done", job.status()
        vin, vout = simresults.trace(sim.read_raw(Path(job.raw_files()[0])), "out")
        assert len(vout) == 121 and list(vin) == pytest.approx([i / 100 for i in range(121)])
        _check_ihp_models(job.path, pdk, corner)
        assert vout[0] > 0.9 * 1.2 and vout[-1] < 0.1 * 1.2, corner
        # Allow a microvolt for numerical noise on the flat ends of the transfer curve.
        assert all(b <= a + 1e-6 for a, b in zip(vout, vout[1:])), corner


def test_sg13cmos5l_inverter_layout(cmos5l):
    from undine.pdks import pcell
    pdk, srv, ctx, call = cmos5l
    if not pcell.python_exe() or not tools.find("klayout"):
        pytest.skip("IHP PCell environment or KLayout is not installed")
    assert pcell.available(pdk), pcell.unavailable_reason(pdk)
    result = call("sync_layout")
    assert sorted(result["added"]) == ["MN", "MP"], result
    # Coordinates below follow the e73adb40 LV PyCell geometry.
    # Align the channels. Each source runs left to the Metal1 of its own PCell guard ring.
    call("move_instance", instance="MP", dx=-0.52, dy=0)
    for y, net in ((1.7, "vss"), (8.5, "vdd")):
        call("add_box", layer="metal1", box=[-0.12, y - 0.12, 1.18, y + 0.12])
        call("add_label", layer="metal1.label", text=net, x=0.7, y=y)
    # Fan the gates out to the left and drains to the right before placing vias on two parallel tracks.
    for net, x, bottom, top in (("in", 1.19, 0.85, 7.16), ("out", 1.90, 1.7, 8.5)):
        left, right = (1.05, 1.5) if net == "in" else (1.65, 2.05)
        for y in (bottom, top):
            call("add_box", layer="metal1", box=[left, y - 0.15, right, y + 0.15])
            call("add_via", x=x, y=y, from_layer="metal1", to_layer="metal2")
        call("route", layer="metal2", **{"from": [x, bottom], "to": [x, top]})
        call("add_label", layer="metal2.label", text=net, x=x, y=bottom)
    drc_job = srv.start_drc(ctx.work, "l", "inv")
    drc = _wait(drc_job)
    assert drc_job.status()["rc"] == 0 and drc["rules"] > 0
    assert drc["total"] == 0, drc
    job = srv.start_lvs(ctx.work, "l", "inv")
    lvs = _wait(job)
    assert lvs["match"], lvs
    _check_inverter(job, "inv", lvs)
    # Open the drain connection only. The label stays on the lower via pad.
    assert call("delete_shapes", layer="metal2", box=[1.75, 1.45, 2.05, 8.75])["deleted"] == 1
    mismatch = _wait(srv.start_lvs(ctx.work, "l", "inv"))
    assert mismatch["match"] is False and any(c["nets_bad"] for c in mismatch["circuits"]), mismatch
    call("add_box", layer="metal1", box=[10, 0, 10.1, 2])
    bad = _wait(srv.start_drc(ctx.work, "l", "inv"))
    assert "M1.a" in {c["name"] for c in bad["categories"]}, bad


@pytest.mark.parametrize("open_ring", [None, "vss", "vdd"], ids=["connected", "open-vss", "open-vdd"])
def test_sg13cmos5l_hv_inverter_layout(tmp_path, open_ring):
    """The four-finger HV devices need both source straps and their guard-ring ties."""
    from undine.pdks import pcell
    pdk, srv, ctx, call = _cmos5l_inverter(tmp_path, hv=True)
    if not pcell.python_exe() or not tools.find("klayout"):
        pytest.skip("IHP PCell environment or KLayout is not installed")
    assert pcell.available(pdk), pcell.unavailable_reason(pdk)
    result = call("sync_layout")
    assert sorted(result["added"]) == ["MN", "MP"], result

    # Coordinates in microns follow the e73adb40 HV PyCells. Shorten just one
    # Metal1 strap for each open-ring control, leaving the label on the source.
    call("move_instance", instance="MP", dx=-0.56, dy=0)
    for y, net in ((4, "vss"), (15, "vdd")):
        left = 0.65 if open_ring == net else -0.12
        call("add_box", layer="metal1", box=[left, y - 0.15, 1.5, y + 0.15])
        call("add_label", layer="metal1.label", text=net, x=0.7, y=y)
    # Connect the gate and drain straps on separate Metal3 tracks.
    for net, layer, x, bottom in (("in", "metal1", 2.35, 1.22), ("out", "metal2", 4.2, 1.655)):
        top = bottom + 11.27
        for y in (bottom, top):
            call("add_via", x=x, y=y, from_layer=layer, to_layer="metal3")
        call("route", layer="metal3", **{"from": [x, bottom], "to": [x, top]})
        call("add_label", layer="metal3.label", text=net, x=x, y=bottom)

    drc_job = srv.start_drc(ctx.work, "l", "inv")
    drc = _wait(drc_job)
    assert drc_job.status()["rc"] == 0 and drc["rules"] > 0
    assert drc["total"] == 0, drc
    for mode in ("deep", "flat"):
        job = srv.start_lvs(ctx.work, "l", "inv", options={"run_mode": mode})
        lvs = _wait(job)
        circuit, = lvs["circuits"]
        assert circuit["layout"].lower() == circuit["schematic"].lower() == "inv", lvs
        if open_ring:
            assert not lvs["match"] and circuit["nets_bad"] > 0, lvs
        else:
            assert lvs["match"] and circuit["status"] == "Match", lvs
            assert circuit["nets_ok"] == 4 and circuit["nets_bad"] == 0, lvs
        lines = (job.path / "extracted.cir").read_text().splitlines()
        devices = [line.split() for line in lines if line.startswith("M")]
        assert sorted(d[5] for d in devices) == ["sg13_hv_nmos", "sg13_hv_pmos"], devices
        for _, drain, gate, source, bulk, model, *params in devices:
            rail = "vss" if model == "sg13_hv_nmos" else "vdd"
            assert gate == "in" and {drain, source} == {"out", rail}, devices
            # Only the disconnected bulk may be on an unnamed net.
            if rail == open_ring:
                assert bulk not in {"in", "out", "vdd", "vss", "0"}, devices
            else:
                assert bulk == rail, devices
            assert "W=20u" in params and "L=1u" in params, devices

    if not open_ring:
        assert call("delete_shapes", layer="metal3", box=[4.0, 1.4, 4.4, 13.2])["deleted"] == 1
        mismatch = _wait(srv.start_lvs(ctx.work, "l", "inv"))
        assert not mismatch["match"] and any(c["nets_bad"] for c in mismatch["circuits"]), mismatch
        call("add_box", layer="metal1", box=[12, 0, 12.1, 2])
        bad = _wait(srv.start_drc(ctx.work, "l", "inv"))
        assert "M1.a" in {c["name"] for c in bad["categories"]}, bad


def test_sg13cmos5l_switching_variants_uses_the_right_pcell_library():
    from undine.pdks import pcell
    g2, c5 = (pick_pdk(PDKS, name) for name in ("ihp-sg13g2", "ihp-sg13cmos5l"))
    if (not g2 or not c5 or g2.commit != c5.commit or not pcell.python_exe()
            or profiledata.revision_warning(c5.name, c5.commit)):
        pytest.skip("both IHP variants on e73adb40 and the PCell environment are needed")
    for pdk, tech in ((g2, "sg13g2"), (c5, "sg13cmos5l"), (g2, "sg13g2")):
        assert pcell.spec(pdk)["technology"] == tech
        names = {c["name"] for c in pcell.catalog(pdk)}
        assert {"nmos", "pmos"} <= names
        assert ("cmim" in names) == (pdk is g2)
        if pdk is c5:
            assert names.isdisjoint({"isolbox", "cmim", "rfcmim", "npn13G2", "npn13G2L", "npn13G2V"})
        path, _, info = pcell.generate(pdk, "nmos", {"w": "1u", "l": "0.13u"})
        assert info["bbox"][2] > info["bbox"][0]
        shutil.rmtree(path.parent)


def _labelled_device(root, name, kind, tool):
    from undine.pdks import pcell

    pdk = pick_pdk(PDKS, name)
    if not pdk or profiledata.revision_warning(name, pdk.commit) or not tools.find(tool) or not pcell.python_exe():
        pytest.skip(f"{name} with PCells and {tool} required")
    assert pcell.available(pdk), pcell.unavailable_reason(pdk)
    params = {"w": "10u", "l": "10u"} if kind.startswith("moscap") else {}
    path, cell, _ = pcell.generate(pdk, kind, params)
    ly = kdb.Layout()
    try:
        ly.read(str(path))
    finally:
        shutil.rmtree(path.parent)
    srv = Server(root / "projects", PDKS, [root])
    srv.store.create("p", pdk.id).create_library("l")
    return srv, ly, cell


@pytest.mark.parametrize("name", ["ihp-sg13g2", "ihp-sg13cmos5l"])
@pytest.mark.parametrize("kind, marker, layer, device", [
    ("moscap_n", "moscap_n", None, "C0 A B sg13_moscap_n w=10u l=10u"),
    ("moscap_p", "moscap_p", None, "C0 A B sg13_moscap_p w=10u l=10u"),
    ("ptap1", "sub!", 40, "R0 A B ptap1 A=0.6084p P=3.12u"),
    ("ntap1", "well", 31, "R0 A B ntap1 A=0.6084p P=3.12u"),
], ids=["moscap_n", "moscap_p", "ptap1", "ntap1"])
def test_pcell_device_labels(tmp_path, name, kind, marker, layer, device):
    srv, ly, cell = _labelled_device(tmp_path, name, kind, "klayout")
    for i in (63, layer) if layer else (63,):
        assert [s.text.string for s in ly.cell(cell).shapes(ly.layer(i, 0)).each() if s.is_text()] == [marker]
    top = ly.create_cell("device")
    top.insert(kdb.CellInstArray(ly.cell(cell).cell_index(), kdb.Trans(1, True, 300, 600)))
    ly.write(str(tmp_path / "device.gds"))
    srv.db("p", "l").import_oas(tmp_path / "device.gds")
    for target, mode in ((cell, "deep"), ("device", "deep"), ("device", "flat")):
        ref = tmp_path / "ref.cir"
        ref.write_text(f"* One device\n.SUBCKT {target}\n{device}\n.ENDS\n")
        job = srv.start_lvs("p", "l", target, schematic_file=str(ref), options={"run_mode": mode})
        result = _wait(job)
        assert result["match"], result
        assert any(c["layout"] == target and c["nets_ok"] == 2 and not c["nets_bad"]
                   for c in result["circuits"]), result
        assert device.split()[3] in (job.path / "extracted.cir").read_text().split()


@pytest.mark.parametrize("name", ["ihp-sg13g2", "ihp-sg13cmos5l"])
@pytest.mark.parametrize("kind", ["ptap1", "ntap1"])
def test_tap_marker_is_not_a_magic_port(tmp_path, name, kind):
    srv, ly, cell = _labelled_device(tmp_path, name, kind, "magic")
    layer, marker = (40, "sub!") if kind == "ptap1" else (31, "well")
    for i in (63, layer):
        assert [s.text.string for s in ly.cell(cell).shapes(ly.layer(i, 0)).each() if s.is_text()] == [marker]
    # A real Metal1 port must survive, without an alias from the marker on 40/0 or 31/0.
    ly.cell(cell).shapes(ly.layer(8, 25)).insert(kdb.Text("CONTACT", kdb.Trans(390, 390)))
    ly.write(str(tmp_path / "tap.oas"))
    srv.db("p", "l").import_oas(tmp_path / "tap.oas")
    job = srv.start_extraction("p", "l", cell, "c")
    _wait(job)
    extracted = kdb.Layout()
    extracted.read(str(job.path / "input.gds"))
    drawing = extracted.layer(layer, 0)
    assert not any(s.is_text() for s in extracted.cell(cell).shapes(drawing).each())
    lines = (job.path / "c.spice").read_text().splitlines()
    assert next(s.split()[2:] for s in lines if s.lower().startswith(".subckt")) == ["CONTACT"], lines
