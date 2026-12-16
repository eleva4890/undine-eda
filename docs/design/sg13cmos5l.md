# IHP SG13CMOS5L (design)

Status: design, for review.

## Goal

Draw a 1.2 V inverter in Undine, simulate the schematic, generate both transistors from IHP's PCells and check the
routed layout against the same schematic. A contributor preparing a Tiny Tapeout design should be able to repeat
these checks before choosing a shuttle target. See [issue #57](https://github.com/kadomoto-lab/undine-eda/issues/57).

## Decisions

- Extend `profile_ihp_sg13`. Ciel installs both variants together. Keep SG13G2's device and layer definitions intact.
  SG13CMOS5L has four thin metals and TopMetal1. A shuttle can reserve a layer for power in a separate target.
- Use IHP-Open-PDK `e73adb40` for SG13CMOS5L. It ships the device symbols, standard cells and KLayout LVS deck.
  Exercise SG13G2 on this revision and on `89d42ee6`. Keep the latter available for existing SG13G2 projects.
- For a bare PDK name without a pin, prefer installations whose PCells Undine can run. Within that group, prefer tested
  revisions in profile order, with `e73adb40` first. An explicit id in `project.json` takes precedence over a lock.
- A tested family revision need not cover both variants. For profile package `1.1.0`, keep the verification record
  in `pdks/tested.py`. Mark SG13CMOS5L as `verified` only on `e73adb40`. Warn for other or unknown revisions
  and give them no preference as tested installations. This keeps `89d42ee6` eligible for SG13G2.
- Use KLayout for LVS. Check Magic extraction separately. Matching connectivity does not establish parasitic accuracy.

## Compatibility proposals for review

**KLayout results across all PDKs.** A nonzero DRC exit fails the run, even if a report exists. Reject reports
with no rule categories unless the profile's `drc_sparse` entry matches the deck and its selected tags. The three
SKY130 auxiliary decks and GF180MCU's density-only run emit categories only on violations. A clean run may
therefore have none. This exception does not cover GF180MCU's main or antenna run.

An empty LVS cross-reference or zero circuit pairs cannot establish a match. Accept a positive exit code as a
completed comparison only if the database contains a mismatched circuit pair and the summary has no error.
Report that comparison as a mismatch. A signal or any other nonzero exit fails the run.

**Locked revisions across all PDKs.** When `project.json` gives only a name, such as `sky130A`, the proposed
behavior changes both lock formats, including for SKY130 and GF180MCU.

| Lock | Current behavior on main | Proposed behavior |
| --- | --- | --- |
| Format 1 | Name-based selection ignores the locked id. | Resolve the matching locked id exactly. |
| Format 2 | Prefer the pinned commit but allow another installed revision if it is absent. | Require the pinned commit or a unique matching prefix. |

If the pinned revision is missing, show the locked id (for example, `sky130A@8afc8346a57f`) and open the project
without a resolved PDK. Installing that revision and rescanning should restore it. Opening and rescanning must
leave the lock intact. Users can explicitly change the PDK.

**Generated cell names.** Preserve names for SKY130, GF180MCU, unversioned SG13G2 and SG13G2 on `89d42ee6`.
For other versioned SG13G2 installations and for SG13CMOS5L, include the technology and revision in the name
hash. Existing cells may need regeneration. Undo, redo or replay of unsaved edits can fail if an operation
expects the old name. Replay may skip that operation.

## Steps

1. Run SG13G2 tests separately on each revision. Set `UNDINE_TEST_IHP_COMMIT` to a unique installed commit
   prefix. Search all roots, including `~/.ciel` and `~/.volare`. Zero or multiple matching revisions are errors.
   Copy only compiled models for that revision and variant from `UNDINE_TEST_OSDI_ROOT` into the temporary
   test store. If the variable is set, a missing model fails the test. Isolate the simulation tests' home directory
   so the user's `~/.spiceinit` cannot load other OSDI models.
2. List `e73adb40` first. Test both discovery orders, explicit ids, both lock formats, a missing pin followed by
   a rescan, and an installation with only the older revision.
3. Check the PDK's `sg13cmos5l_inv_1` GDS against its CDL. Run the LV NMOS testbench with SG13CMOS5L symbols
   and OSDI models.
4. Load `sg13cmos5l_pycell_lib` for technology `sg13cmos5l`. Both variants register `SG13_dev` in separate worker
   processes. Switch from SG13G2 to SG13CMOS5L and back in one library. Check the cached catalog at each step
   and ensure generated cells are never reused across technologies. The SG13CMOS5L catalog must include LV
   NMOS and PMOS and exclude HBTs, MIM capacitors and isolated NMOS devices.

## Inverter checks

- Sweep the input from 0 to 1.2 V at `mos_tt`, `mos_ss` and `mos_ff`. Require the output to decrease
  monotonically, allowing no upward step larger than 1 µV for numerical noise. Require more than 90%
  of the supply at 0 V and less than 10% at 1.2 V. These thresholds apply to this example.
- Generate the two LV PCells, connect gates and body ties, route and label the pins. The routing coordinates
  assume the `e73adb40` geometry. Require zero cell-level KLayout DRC violations. Add a 0.1 µm wide Metal1
  shape in a separate check and require an `M1.a` violation.
- Require KLayout LVS to pair the layout and schematic inverter and extract exactly one `sg13_lv_nmos` and one
  `sg13_lv_pmos`. Open the output connection and require a net mismatch. A tool failure must fail the test.

## Delivery

After this note, propose the following pull requests in order.

1. KLayout DRC and LVS result handling, including profiles for decks that report only violations.
2. Revision selection and OSDI isolation in the IHP tests.
3. The IHP default revision, locked projects and rescanning.
4. PCell naming and reuse across IHP technologies and revisions.
5. SG13CMOS5L profile, PCells and inverter regression.

## Open questions

Should the revision-specific verification record stay in `tested.py` or move into profile data? Are the proposed
rules for sparse reports, unavailable pins and PCell names acceptable for existing projects?

## Not covered (yet)

- SG13CMOS5L on `89d42ee6`, whole-chip density, shuttle pin and power rules, and Tiny Tapeout precheck.
- `mos_sf` and `mos_fs`, PCells for HV devices, `rhigh` and `cap_cmomf`, Magic/Netgen LVS on SG13CMOS5L, and
  post-layout simulation.
- Detecting in-place updates such as `git pull` in an unversioned SG13G2 root. Its cell names carry no revision.
- Analog extraction accuracy. Issue #57 reports that Magic missed a `cap_cmomf` device, misread the length of
  folded `rhigh`, and extracted a MOSCAP as an LV NMOS. Reproduce each with pinned tool and PDK versions
  before relying on PEX.
