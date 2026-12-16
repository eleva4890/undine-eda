"""Select installed PDKs for real-tool tests without changing the server's selection rules."""
import os
import shutil
from pathlib import Path

import pytest

from undine.pdks.pdk import default_pdk_roots, discover, installs
from undine.store.project import pick_pdk


def installed_pdks():
    roots = default_pdk_roots()
    prefix = os.environ.get("UNDINE_TEST_IHP_COMMIT", "").strip().lower()
    if not prefix:
        pdks = discover(roots)
        names = {p.name for p in pdks.values() if p.family == "ihp-sg13"}
        chosen = [pick_pdk(pdks, name) for name in sorted(names)]
        return {**{k: p for k, p in pdks.items() if p.family != "ihp-sg13"}, **{p.id: p for p in chosen}}

    # discover() would collapse two commits sharing the first 12 digits before we could check ambiguity.
    found = installs(roots)
    commits = {p.commit for p in found if p.family == "ihp-sg13" and p.commit and p.commit.startswith(prefix)}
    if len(commits) != 1:
        raise pytest.UsageError(f"UNDINE_TEST_IHP_COMMIT={prefix} matches {len(commits)} installed revisions")
    pdks = {}
    for p in found:
        if p.family != "ihp-sg13" or p.commit in commits:
            pdks.setdefault(p.id, p)  # first root wins, as in discover()
    if not any(p.name == "ihp-sg13g2" for p in pdks.values()):
        raise pytest.UsageError(f"no SG13G2 installation for {prefix}")
    return pdks


def stage_osdi(pdk):
    """Copy only the selected PDK's required models into the test's fresh store."""
    root = os.environ.get("UNDINE_TEST_OSDI_ROOT")
    if not root:
        return
    if not pdk.commit:
        pytest.fail(f"UNDINE_TEST_OSDI_ROOT requires a versioned PDK: {pdk.id}")
    source = Path(root) / pdk.commit / pdk.variant / "osdi"
    models = [source / f"{model}.osdi" for model in pdk.profile.osdi]
    if missing := [f.name for f in models if not f.is_file()]:
        pytest.fail(f"missing OSDI models in {source}: {missing}")
    pdk.osdi_dir.mkdir(parents=True, exist_ok=True)
    for f in models:
        shutil.copyfile(f, pdk.osdi_dir / f.name)
