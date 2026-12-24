# GB safety data packs

PowerProof keeps standards data separate from code so a reviewed pack can
replace the public default without changing the engine.

## Required fields

See `data/standards/gb16935_2023.json`.  A pack should include:

- `standard_id`, `title`, `adopted_standard`, `edition`
- `table_revision`, `review_status`
- `source_notes`, `citations`
- `material_groups`
- `clearance_table_basic`, `clearance_table_reinforced`
- `creepage_table`
- `hf_creepage_table`
- `altitude_table`
- `nominal_impulse_table`
- `minimum_clearance_mm`, `minimum_creepage_mm`

Tables are lists of numeric rows.  The first column is the independent
variable; the remaining columns are the tabulated values.  Do not silently
mix editions.

## Review status

- `design_aid_unverified`: preliminary, not for production sign-off.
- `human_reviewed`: checked against the official text by a qualified person.
- `certified`: reserved for an approved certification workflow.

## What the engine does not do

- It does not decide the applicable product standard.
- It does not replace a 3D creepage path, slot credit, coating qualification,
  CTI measurement, or a certified test lab.
- It does not turn a 2D AABB/Shapely distance into a compliance certificate.

