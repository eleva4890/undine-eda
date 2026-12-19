"""PCells: the supported generation (open_pdks 2025+, gdsfactory 8 / kfactory) runs; the older one is reported."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from undine.pdks import pcell  # noqa: E402
from undine.pdks.pdk import default_pdk_roots, discover  # noqa: E402
from undine.store.project import ProjectStore, pick_pdk  # noqa: E402


class _Pdk:
    def __init__(self, tech: Path, name="sky130A", version="0" * 40):
        self.klayout_tech, self.name, self.version, self.family = tech, name, version, "sky130"

    @property
    def id(self):
        return f"{self.name}@{self.version[:12]}"

    def public(self):
        return {"id": self.id, "name": self.name, "version": self.version}


def _tech(*dirs: str) -> Path:
    t = Path(tempfile.mkdtemp())
    for d in dirs:
        (t / d / "cells").mkdir(parents=True)
        (t / d / "cells" / "__init__.py").write_text("")
    return t


def test_only_the_newer_pcell_code_runs():
    new, old = _tech("python"), _tech("pymacros")
    (new / "pymacros").mkdir()                       # a newer PDK keeps pymacros/ for its loader macro, without cells
    assert pcell.macros_dir(_Pdk(new)) == new / "python" and not pcell.legacy(_Pdk(new))
    assert pcell.macros_dir(_Pdk(old)) is None and pcell.legacy(_Pdk(old))
    why = pcell.unavailable_reason(_Pdk(old, version="bdc9412b3e468c102d01b7cf6337be06ec6e9c9a"))
    from undine.pdks import profiledata
    assert "no longer supports" in why and "set-pdk PROJECT sky130A@8afc8346a57f" in why
    assert profiledata.tested_commits("sky130")[0].startswith("8afc8346a57f")       # the built-in profile's
    assert "no PCell generators" in pcell.unavailable_reason(_Pdk(_tech()))


def test_missing_environment_is_named(monkeypatch):
    monkeypatch.setattr(pcell, "python_exe", lambda env="pcell": None)
    assert "pixi install -e pcell" in pcell.unavailable_reason(_Pdk(_tech("python")))


def test_a_bare_pdk_name_prefers_the_supported_version():
    old = _Pdk(_tech("pymacros"), version="b" * 40)
    new = _Pdk(_tech("python"), version="8" * 40)
    pdks = {old.id: old, new.id: new}                # the old one is found first
    assert pick_pdk(pdks, "sky130A") is new and pick_pdk(pdks, old.id) is old and pick_pdk(pdks, "x") is None


def test_set_pdk_moves_a_project_and_records_it():
    old = _Pdk(_tech("pymacros"), version="b" * 40)
    new = _Pdk(_tech("python"), version="8" * 40)
    store = ProjectStore(Path(tempfile.mkdtemp()), {old.id: old, new.id: new})
    prj = store.create("p", old.id)
    pub = prj.public()
    assert pub["pdk_unsupported"] and pub["pdk_upgrade"] == new.id
    assert prj.set_pdk("sky130A") == (old.id, new.id)
    prj = store.get("p")
    assert prj.meta["pdk"] == new.id and prj.meta["pdk_history"][-1]["from"] == old.id
    assert json.loads((prj.path / "undine.lock").read_text())["pdk"] == new.id
    assert prj.public()["pdk_unsupported"] is None
    assert store.create("q", "sky130A").meta["pdk"] == new.id             # new projects get the supported version


def test_real_pcells_list_and_generate():
    pdks = discover(default_pdk_roots())
    pdk = next((p for p in pdks.values() if p.family == "sky130" and pcell.available(p)), None)
    if pdk is None:
        pytest.skip("no sky130 PDK with supported PCells and the PCell environment installed")
    cat = {c["name"]: c for c in pcell.catalog(pdk)}
    assert {"nfet", "pfet", "vias_gen"} <= set(cat)
    typ = next(q for q in cat["nfet"]["params"] if q["name"] == "type")
    assert typ["type"] == "list" and "sky130_fd_pr__nfet_01v8" in typ["choice_values"]   # a string with choices
    path, name, info = pcell.generate(pdk, "nfet", {"type": "sky130_fd_pr__nfet_01v8", "w": 1.0, "l": 0.15, "nf": 2})
    assert path.is_file() and info["bbox"][2] - info["bbox"][0] > 1000
    import klayout.db as kdb
    ly = kdb.Layout()
    ly.read(str(path))
    c = ly.cell(name)
    meta = json.loads(next(m for m in c.each_meta_info() if m.name == "undine.pdks.pcell").value)
    assert meta["pcell"] == "nfet" and meta["params"]["nf"] == 2
    poly = ly.find_layer(66, 20)
    assert poly is not None and not c.shapes(poly).is_empty()                     # the gates are there


def test_the_worker_is_run_without_writing_bytecode(monkeypatch):
    # PCell code imported from the PDK must leave no __pycache__ in the PDK tree: the lock pins the tree's hash
    seen = {}

    def run(argv, **kw):
        seen.update(kw)
        return type("R", (), {"returncode": 0, "stdout": "[]\n", "stderr": ""})()

    monkeypatch.setattr(pcell, "python_exe", lambda env="pcell": sys.executable)
    monkeypatch.setattr(pcell.subprocess, "run", run)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "")
    pcell._run({"env": "pcell"}, ["list"])
    assert seen["env"]["PYTHONDONTWRITEBYTECODE"] == "1" and seen["env"]["PATH"] == os.environ["PATH"]


def test_a_worker_run_leaves_no_pycache_in_the_pcell_package(tmp_path):
    # a stand-in PDK: a PCell package and a pya with an empty library, both imported from the PDK's paths
    lib = tmp_path / "pdk" / "libs.tech" / "klayout" / "python"
    (lib / "cells").mkdir(parents=True)
    (lib / "cells" / "__init__.py").write_text("from . import nfet\n")
    (lib / "cells" / "nfet.py").write_text("X = 1\n")
    (lib / "pya.py").write_text(
        "class _Layout:\n    def pcell_names(self):\n        return []\n"
        "class _Lib:\n    def layout(self):\n        return _Layout()\n"
        "class Library:\n    @staticmethod\n    def library_by_name(*a):\n        return _Lib()\n")
    spec = {"paths": [str(lib)], "module": "cells", "init": None, "library": "fake", "technology": None}
    env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}   # the worker itself must see to it
    r = subprocess.run([sys.executable, str(pcell.WORKER), json.dumps(spec), "list"], capture_output=True, text=True,
                       env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == []
    assert not list(tmp_path.rglob("__pycache__"))


def test_ihp_cell_identity_distinguishes_revisions_and_technologies(tmp_path):
    from undine.pdks import profiledata
    from undine.pdks.pdk import Pdk
    from undine.layouts.sdl import Sdl
    new, old = profiledata.tested_commits("ihp-sg13")[:2]
    g2 = Pdk("ihp-sg13g2", "ihp-sg13", old, tmp_path)
    updated = Pdk(g2.name, g2.family, new, tmp_path)
    c5 = Pdk("ihp-sg13cmos5l", g2.family, new, tmp_path)
    params = {"w": "1u", "l": "0.13u"}
    dev = {"kind": "pcell", "pcell": "nmos", "params": params}
    assert pcell.cell_name("nmos", params, g2) == pcell.cell_name("nmos", params)
    plain = Pdk(g2.name, g2.family, "", tmp_path)
    assert pcell.cell_name("nmos", params, plain) == pcell.cell_name("nmos", params)
    collision = Pdk(g2.name, g2.family, old[:12] + "0" * 28, tmp_path)
    assert collision.id == g2.id and collision.commit != old
    for name, family in (("sky130A", "sky130"), ("gf180mcuD", "gf180mcu")):
        other = Pdk(name, family, new, tmp_path)
        assert pcell.cell_name("nfet", params, other) == pcell.cell_name("nfet", params)
    assert not pcell._origin(g2) and not pcell._origin(plain)
    assert pcell._origin(collision)["commit"] == collision.commit
    layouts = [Sdl(p, None, tmp_path / "inv.sch", None) for p in (g2, updated, c5, collision)]
    strapped = {**dev, "params": {**params, "ng": "2"}}
    wrapper = layouts[0]._expected_cell(strapped)
    assert wrapper.endswith("_par")
    assert layouts[0]._state(strapped, [{"cell": wrapper}])[0] == "ok"
    assert layouts[1]._state(strapped, [{"cell": wrapper}])[0] == "stale"
    for i, source in enumerate(layouts):
        pieces = [{"cell": source._expected_cell(dev)}]
        for j, dest in enumerate(layouts):
            assert dest._state(dev, pieces)[0] == ("ok" if i == j else "stale")


@pytest.mark.parametrize("version", ["", "89d42ee6d2fd9b50b86a1aada6fee6673c3e6008"])
def test_legacy_g2_journal_replays_with_the_original_cell_name(tmp_path, monkeypatch, version, capsys):
    import klayout.db as kdb
    from undine.layouts.layout import LayoutDB
    from undine.layouts.connectivity import _pcell_fingers
    from undine.pdks.pdk import Pdk
    from undine.store.oplog import OpLog
    from undine.store.project import Library

    pdk = Pdk("ihp-sg13g2", "ihp-sg13", version, tmp_path)
    name = "nmos_w1u_l0p13u_957775"   # recorded before PCell names included the revision
    src = {"pcell": "nmos", "params": {"w": "1u", "l": "0.13u"}}

    def generate(pdk, device, params):
        ly = kdb.Layout()
        cname = pcell.cell_name(device, params, pdk)
        cell = ly.create_cell(cname)
        cell.shapes(ly.layer(1, 0)).insert(kdb.Box(0, 0, 100, 100))
        cell.add_meta_info(kdb.LayoutMetaInfo("undine.pdks.pcell", json.dumps(src), None, True))
        path = tmp_path / "device.oas"
        ly.write(str(path))
        return path, cname, {}

    monkeypatch.setattr(pcell, "generate", generate)
    lib = Library("t", tmp_path / "lib")
    lib.path.mkdir()
    log = OpLog(tmp_path / "history" / "t.jsonl")
    db = LayoutDB(lib, pdk, log)
    db.new_cell("top")
    db.save()
    db.replay([{"k": "c", "do": "add", "cell": name, "src": src}], {"op": "edit", "args": {}})
    assert _pcell_fingers(db.layout, db.cell(name)) == 1
    db.place("top", name, 0, 0)
    assert db.undo() == "top" and not db.instances("top")
    assert db.redo() == "top" and db.instances("top")[0]["cell"] == name
    reopened = LayoutDB(lib, pdk, OpLog(log.path))
    assert reopened.instances("top")[0]["cell"] == name
    assert not reopened.cell(name).is_empty()

    # The same journal cannot reconstruct the old cell on a different revision.
    from undine.pdks import profiledata
    new = Pdk(pdk.name, pdk.family, profiledata.tested_commits(pdk.family)[0], tmp_path)
    other = LayoutDB(lib, new, OpLog(log.path))
    err = capsys.readouterr().err
    assert "cannot replay layout operation" in err and f"not {name}" in err
    assert other.layout.cell(name) is None and not other.instances("top")


def test_ihp_pcell_origin_survives_save_and_reuse(tmp_path, monkeypatch):
    from installed_pdks import installed_pdks
    from undine.layouts.layout import LayoutDB
    from undine.layouts.sdl import pcell_variant
    from undine.store.project import Library

    pdk = next((p for p in installed_pdks().values() if p.name == "ihp-sg13g2"), None)
    if not pcell.available(pdk):
        pytest.skip("SG13G2 or its PCell environment is not installed")
    lib = Library("t", tmp_path / "lib")
    lib.path.mkdir()
    params = {"w": "2u", "l": "0.13u", "ng": "2"}
    name = pcell_variant(pdk, LayoutDB(lib, pdk), "nmos", params)
    db = LayoutDB(lib, pdk)
    meta = next(m.value for m in db.cell(name).each_meta_info() if m.name == "undine.pdks.pcell")
    expected = {"pcell": "nmos", "params": params}
    if pdk.commit not in (None, "89d42ee6d2fd9b50b86a1aada6fee6673c3e6008"):
        expected.update(pdk=pdk.id, technology="sg13g2", commit=pdk.commit)
    assert json.loads(meta) == expected
    monkeypatch.setattr(pcell, "generate", lambda *args: pytest.fail("regenerated an existing PCell"))
    assert pcell_variant(pdk, db, "nmos", params) == name


def test_sg13cmos5l_switch_reuses_only_the_matching_geometry(tmp_path, monkeypatch):
    from installed_pdks import installed_pdks
    from undine.layouts import sdl
    from undine.server.api import Server
    from undine.pdks import profiledata
    pdks = installed_pdks()
    g2, c5 = (pick_pdk(pdks, name) for name in ("ihp-sg13g2", "ihp-sg13cmos5l"))
    if (not g2 or not c5 or g2.commit != c5.commit or not pcell.python_exe()
            or profiledata.revision_warning(c5.name, c5.commit)):
        pytest.skip("both IHP variants on e73adb40 and the PCell environment are needed")
    srv = Server(tmp_path / "projects", pdks, [tmp_path])
    project = srv.store.create("p", g2.id)
    project.create_library("lib")
    names = {}
    for step, pdk in enumerate((g2, c5, g2)):
        project.set_pdk(pdk.id)
        srv.dbs.clear()   # reopen the same library as the set-pdk endpoint does
        db = srv.db("p", "lib")
        if step == 2:
            monkeypatch.setattr(pcell, "generate", lambda *args: pytest.fail("regenerated the original device"))
        for dev in ("nmos", "pmos"):
            name = sdl.pcell_variant(db.pdk, db, dev, {"w": "1u", "l": "0.13u"})
            assert name == names.setdefault((pdk.id, dev), name)
            meta = next(m for m in db.cell(name).each_meta_info() if m.name == sdl.PCELL_META)
            info = json.loads(meta.value)
            assert info["pdk"] == pdk.id and info["technology"] == pdk.name.removeprefix("ihp-")
            assert info["commit"] == pdk.commit
    assert len(set(names.values())) == 4


def test_snap_keeps_flattened_text_and_snaps_only_geometry(tmp_path):
    import klayout.db as kdb
    from undine.pdks import pcell_worker

    ly = kdb.Layout()
    child, top = ly.create_cell("child"), ly.create_cell("top")
    mixed, labels = ly.layer(40, 0), ly.layer(63, 0)
    text = kdb.Text("sub!", kdb.Trans(2, False, 11, 17), 50, 2)
    text.halign, text.valign = kdb.Text.HAlignRight, kdb.Text.VAlignTop
    for li in (mixed, labels):
        child.shapes(li).insert(text)
        child.shapes(li).insert(text)
    child.shapes(mixed).insert(kdb.Box(1, 1, 14, 18))
    transform = kdb.Trans(1, True, 100, 200)
    top.insert(kdb.CellInstArray(child.cell_index(), transform))
    top.flatten(True)
    pcell_worker._snap(kdb, top, 5, keep_text=True)
    for li in (mixed, labels):
        texts = [s.text for s in top.shapes(li).each() if s.is_text()]
        assert texts == [text.transformed(transform)] * 2
    assert kdb.Region(top.shapes(mixed)).bbox() == transform * kdb.Box(0, 0, 15, 20)


def test_generation_changes_only_for_ihp_device_labels(tmp_path):
    from undine.layouts.sdl import Sdl
    from undine.pdks.pdk import Pdk

    g2 = Pdk("ihp-sg13g2", "ihp-sg13", None, tmp_path)
    sdl = Sdl(g2, None, tmp_path / "cap.sch", None)
    for kind in ("moscap_n", "moscap_p", "ptap1", "ntap1"):
        old = pcell.cell_name(kind, {})
        dev = {"kind": "pcell", "pcell": kind, "params": {}}
        assert pcell.gen_version(kind, {}, g2) == 5
        assert sdl._state(dev, [{"cell": old}])[0] == "stale"
        for name, family in (("sky130A", "sky130"), ("gf180mcuD", "gf180mcu")):
            assert pcell.cell_name(kind, {}, Pdk(name, family, None, tmp_path)) == old
    for kind in ("nmos", "pmos", "rhigh"):
        assert pcell.gen_version(kind, {}, g2) == 3


def test_magic_filters_only_paired_identifiers_in_generated_taps(tmp_path):
    import klayout.db as kdb
    from undine.checks import magicflow
    from undine.pdks.pdk import Pdk

    pdk = Pdk("ihp-sg13g2", "ihp-sg13", None, tmp_path)
    ly = kdb.Layout()
    top, tap = ly.create_cell("top"), ly.create_cell("tap")
    top.insert(kdb.CellInstArray(tap.cell_index(), kdb.Trans()))
    tap.add_meta_info(kdb.LayoutMetaInfo("undine.pdks.pcell", '{"pcell":"ptap1"}', None, True))
    marker, draw = ly.layer(63, 0), ly.layer(40, 0)
    for c in (top, tap):
        for li in (marker, draw):
            c.shapes(li).insert(kdb.Text("sub!", kdb.Trans()))
    tap.shapes(draw).insert(kdb.Text("sub!", kdb.Trans(10, 20)))
    tap.shapes(draw).insert(kdb.Text("VSS", kdb.Trans()))
    copy = magicflow.extraction_layout(ly, "top", pdk)
    assert tap.shapes(draw).size() == 3 and copy.cell("top").shapes(draw).size() == 1
    assert copy.cell("tap").shapes(marker).size() == 1
    assert sorted(s.text.string for s in copy.cell("tap").shapes(draw).each()) == ["VSS", "sub!"]
