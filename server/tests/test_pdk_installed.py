"""GF180MCU and IHP SG13 with their real PDKs (skipped where they are not installed): the decks, Magic / Netgen and
models and PCells run on the PDKs' inverters and a schematic-driven SG13CMOS5L inverter."""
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
from undine.pdks import tested
from undine.store.project import pick_pdk
from undine.simulation import sim, simresults
from undine import tools
from undine.server.api import Server  # noqa: E402
from installed_pdks import installed_pdks  # noqa: E402
from test_simresults import _tb  # noqa: E402

PDKS = installed_pdks()
CELLS = {
    "gf180mcuD": ("gf180mcu_fd_sc_mcu7t5v0", "gf180mcu_fd_sc_mcu7t5v0__inv_1"),
    "ihp-sg13g2": ("sg13g2_stdcell", "sg13g2_inv_1"),
    "ihp-sg13cmos5l": ("sg13cmos5l_stdcell", "sg13cmos5l_inv_1"),
}


@pytest.mark.parametrize("pdk", [p for p in PDKS.values() if p.name == "ihp-sg13g2"], ids=lambda p: getattr(p, "id", "missing"))
def test_ihp_selected_installation(pdk):
    if prefix := os.environ.get("UNDINE_TEST_IHP_COMMIT"):
        assert pdk.commit.startswith(prefix.strip().lower())
    assert all(p.commit == pdk.commit for p in PDKS.values() if p.family == "ihp-sg13")


def _setup(name):
    pdk = pick_pdk(PDKS, name)
    if pdk and not tested.exercised(name, pdk.commit):
        pytest.skip("SG13CMOS5L needs IHP-Open-PDK e73adb40")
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


def _wait(job):
    while job.status()["state"] in ("queued", "running"):
        time.sleep(0.2)
    st = job.status()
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
    if name == "ihp-sg13cmos5l" and tools.find("magic"):
        assert _wait(srv.start_magic_drc("p", "l", cell))["total"] == 0
    if name != "ihp-sg13cmos5l" and tools.find("magic") and tools.find("netgen"):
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


@pytest.mark.parametrize("name", ["ihp-sg13g2", "ihp-sg13cmos5l"])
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


@pytest.fixture
def cmos5l(tmp_path):
    pdk = pick_pdk(PDKS, "ihp-sg13cmos5l")
    if not pdk or not tested.exercised(pdk.name, pdk.commit):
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
        call("add_instance", symbol=f"sg13cmos5l_pr/sg13_lv_{kind}.sym", x=0, y=y,
             params={"name": name, "w": w, "l": "0.13u"})
    for i, (pin, kind) in enumerate((("in", "ipin"), ("out", "opin"), ("vdd", "iopin"), ("vss", "iopin"))):
        call("add_instance", symbol=f"devices/{kind}.sym", x=-200, y=100 * i, params={"lab": pin})
    call("connect_nets", nets={"in": ["MN:G", "MP:G"], "out": ["MN:D", "MP:D"],
                               "vdd": ["MP:S", "MP:B"], "vss": ["MN:S", "MN:B"]}, style="label")
    call("create_cell", views=["symbol"])
    return pdk, srv, ctx, call


def test_sg13cmos5l_inverter_dc(cmos5l, isolated_spice_home):
    pdk, srv, ctx, call = cmos5l
    if not tools.find("ngspice") or not tools.ngspice_osdi(tools.find("ngspice")):
        pytest.skip("ngspice with OSDI is not installed")
    _stage_osdi(pdk)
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
        assert len(vin) == 121 and (vin[0], vin[-1]) == pytest.approx((0, 1.2))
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
    drc = _wait(srv.start_drc(ctx.work, "l", "inv"))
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


def test_ihp_switching_variants_uses_the_right_pcell_library():
    from undine.pdks import pcell
    g2, c5 = (pick_pdk(PDKS, name) for name in ("ihp-sg13g2", "ihp-sg13cmos5l"))
    if not g2 or not c5 or not tested.exercised(c5.name, c5.commit) or not pcell.python_exe():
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
