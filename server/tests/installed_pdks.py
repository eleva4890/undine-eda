"""Select one IHP release consistently across real-tool tests, including all default search roots."""
import os

import pytest

from undine.pdks.pdk import default_pdk_roots, discover
from undine.store.project import pick_pdk


def installed_pdks():
    pdks = discover(default_pdk_roots())
    prefix = os.environ.get("UNDINE_TEST_IHP_COMMIT", "").strip().lower()
    ihp = [p for p in pdks.values() if p.family == "ihp-sg13"]
    if prefix:
        commits = {p.commit for p in ihp if p.commit and p.commit.startswith(prefix)}
        if len(commits) != 1:
            raise pytest.UsageError(f"UNDINE_TEST_IHP_COMMIT={prefix} matches {len(commits)} installed revisions")
        chosen = [p for p in ihp if p.commit in commits]
        if not any(p.name == "ihp-sg13g2" for p in chosen):
            raise pytest.UsageError(f"no SG13G2 installation for {prefix}")
    else:
        chosen = [pick_pdk(pdks, name) for name in sorted({p.name for p in ihp})]
    return {**{k: p for k, p in pdks.items() if p.family != "ihp-sg13"}, **{p.id: p for p in chosen}}
