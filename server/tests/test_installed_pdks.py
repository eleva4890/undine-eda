"""The real-tool test selector and model staging work without any installed PDK."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installed_pdks import installed_pdks, stage_osdi  # noqa: E402
from undine.pdks.pdk import Pdk, default_pdk_roots, discover, family_of  # noqa: E402

G2 = "ihp-sg13g2"
OTHER = "ihp-sg13cmos5l"
OLD, NEW = "8" * 40, "e" * 40


@pytest.fixture
def roots(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PDK_ROOT", str(tmp_path / "pdks"))
    monkeypatch.delenv("UNDINE_TEST_IHP_COMMIT", raising=False)
    return default_pdk_roots()


def _install(root, commit, name=G2):
    source = "volare" if root.name == ".volare" else "ciel"
    path = root / source / family_of(name) / "versions" / commit / name
    (path / "libs.tech").mkdir(parents=True)
    return path


@pytest.mark.parametrize("first, second", [(OLD, NEW), (NEW, OLD)])
def test_select_release_across_roots(roots, monkeypatch, first, second):
    for name in (G2, OTHER, "sky130A", "gf180mcuD"):
        _install(roots[0], first, name)
        _install(roots[1], second, name)
    expected = {k: p for k, p in discover(roots).items() if p.family != "ihp-sg13"}
    for prefix, commit in [(OLD[:8], OLD), (NEW.upper(), NEW)]:
        monkeypatch.setenv("UNDINE_TEST_IHP_COMMIT", prefix)
        selected = installed_pdks()
        assert {k: p for k, p in selected.items() if p.family != "ihp-sg13"} == expected
        assert {(p.name, p.commit) for p in selected.values() if p.family == "ihp-sg13"} == {(G2, commit), (OTHER, commit)}


def test_select_before_collapsing_short_ids(roots, monkeypatch):
    first = _install(roots[0], OLD)
    _install(roots[1], OLD)
    other = OLD[:12] + "a" * 28
    last = _install(roots[2], other)
    monkeypatch.setenv("UNDINE_TEST_IHP_COMMIT", OLD[:12])
    with pytest.raises(pytest.UsageError, match="matches 2"):
        installed_pdks()
    for commit, path in [(OLD, first), (other, last)]:
        monkeypatch.setenv("UNDINE_TEST_IHP_COMMIT", commit)
        assert [p.root for p in installed_pdks().values()] == [path]


def test_optional_and_required_installations(roots, monkeypatch):
    assert not installed_pdks()
    _install(roots[0], OLD)
    _install(roots[1], NEW, OTHER)
    assert {p.commit for p in installed_pdks().values()} == {OLD, NEW}
    monkeypatch.setenv("UNDINE_TEST_IHP_COMMIT", "bad")
    with pytest.raises(pytest.UsageError, match="matches 0"):
        installed_pdks()
    monkeypatch.setenv("UNDINE_TEST_IHP_COMMIT", NEW)
    with pytest.raises(pytest.UsageError, match="no SG13G2"):
        installed_pdks()
    monkeypatch.delenv("UNDINE_TEST_IHP_COMMIT")
    _install(roots[1], NEW)
    selected = installed_pdks()
    assert [p.commit for p in selected.values() if p.name == G2] == [OLD]


def test_stage_only_required_models_for_one_release_and_variant(tmp_path, fresh_store, monkeypatch):
    root = tmp_path / "compiled"
    monkeypatch.setenv("UNDINE_TEST_OSDI_ROOT", str(root))
    pdk = Pdk(G2, "ihp-sg13", NEW, tmp_path / "pdk")
    names = [f"{m}.osdi" for m in pdk.profile.osdi]
    for commit, variant in [(OLD, G2), (NEW, OTHER), (NEW, G2)]:
        source = root / commit / variant / "osdi"
        source.mkdir(parents=True)
        for name in names + ["extra.osdi"]:
            (source / name).write_text(commit + variant + name)
    missing = root / NEW / G2 / "osdi" / names[-1]
    missing.unlink()
    with pytest.raises(pytest.fail.Exception, match=missing.name):
        stage_osdi(pdk)
    assert not pdk.osdi_dir.exists()
    missing.write_text(NEW + G2 + missing.name)
    stage_osdi(pdk)
    assert pdk.osdi_dir == fresh_store / "build" / NEW / G2 / "osdi"
    assert {f.name: f.read_text() for f in pdk.osdi_dir.iterdir()} == {name: NEW + G2 + name for name in names}
