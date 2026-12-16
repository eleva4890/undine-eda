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
- Prefer `e73adb40` when selecting between equally usable tested installations by name. An explicit PDK id or an
  existing lock still takes precedence. Opening a project must leave its pin alone.
- Use KLayout for LVS. Check Magic extraction separately. A matching device netlist gives no assurance about
  extracted parasitic values.

## Compatibility proposals for review

- If `project.json` names a PDK without a revision, honor a matching lock in either format. If the pinned revision
  is missing, show its id and leave the PDK unresolved until it is installed or explicitly changed. This would
  affect all families, including SKY130 and GF180MCU. Test reopening and rescanning without rewriting the lock.
- Keep existing PCell names for unversioned SG13G2 installations and for `89d42ee6`. Include the technology
  and revision in the generated names for other versioned SG13G2 installations and for SG13CMOS5L. Older
  layouts on those revisions may need regeneration. Check reuse by switching processes in the same library.

## Steps

1. Run the SG13G2 regression tests with one revision at a time. Make the compiled OSDI models for that revision
   available in the tests' temporary store. Keep tests independent of the user's projects and writable store.
2. List `e73adb40` first among tested commits. Exercise discovery in both orders, an explicit id, a lock and an
   installation with only the older revision.
3. Check `sg13cmos5l_inv_1` from the PDK's GDS against its CDL. This exercises the decks independently of the
   schematic and PCell code. Run the LV NMOS testbench with the SG13CMOS5L symbols and OSDI models.
4. Load `sg13cmos5l_pycell_lib` for technology `sg13cmos5l`. Both variants call their library `SG13_dev`, so switch
   from SG13G2 to SG13CMOS5L and back in one session and check the generated cells. Exercise gate contacts,
   body ties, routing and pin labels with the inverter below.

## Inverter checks

Sweep the input from 0 to 1.2 V at `mos_tt`, `mos_ss` and `mos_ff`. At the two endpoints require the output to
exceed 90% and fall below 10% of the supply, respectively. These are regression thresholds for this example.
Run the cell-level KLayout DRC deck and require zero violations. Compare the layout with the schematic through
KLayout LVS, then open an output connection and require a mismatch. A failed tool invocation must fail the test.

## Open questions

Which analog primitives should be covered next? Small reproducible layouts with an independent reference for
capacitance or resistance would help distinguish an extraction issue from a model limitation.

## Not covered (yet)

- SG13CMOS5L on `89d42ee6`, whole-chip density, shuttle pin and power rules, and Tiny Tapeout precheck.
- Analog extraction accuracy. Issue #57 reports that Magic missed a `cap_cmomf` device, misread the length of
  folded `rhigh`, and extracted a MOSCAP as an LV NMOS. Reproduce each with pinned tool and PDK versions
  before relying on PEX.
