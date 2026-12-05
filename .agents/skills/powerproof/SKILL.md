---
name: powerproof
description: >
  Design and review power converters with a citation-first datasheet knowledge
  base and GB/T 16935.1 / GB 4943.1 creepage-clearance checks. Use when the
  user asks for a power design, datasheet-grounded component selection,
  creepage/clearance calculation, or a PCB safety audit.
---

# PowerProof workflow

Use the local `powerproof` CLI.  Do not invent datasheet values, pin numbers,
or safety distances.

## 1. Check the environment

```powershell
powerproof doctor
```

If the EDA CLI is disconnected, ask the user to open EasyEDA Pro or start a
session.  Never download or install the EDA client without consent.

## 2. Build the datasheet evidence

```powershell
powerproof kb fetch <PART>
powerproof kb search "<parameter>" --part <PART>
powerproof kb profile <PART>
```

Read the returned page numbers and quotes.  If a fact is missing, say so and
ask for a datasheet page or a reviewed value.  Do not fill a missing absolute
maximum or pin from memory.  A profile marked `machine_draft` is not a
production sign-off.

## 3. Calculate GB spacing

Collect:

- working voltage (RMS or DC)
- peak working voltage
- insulation type
- pollution degree
- material group / CTI
- altitude
- overvoltage category or required withstand voltage

Then run:

```powershell
powerproof safety calc --voltage <V> --peak <V> --insulation basic `
  --pollution 2 --material IIIa --altitude 2000 --ovc II --json
```

The bundled table pack is `design_aid_unverified`.  For a real product,
request a reviewed GB data pack and pass it with `--pack`.  Always mention the
applicable product standard; GB/T 16935.1 is insulation coordination, not a
substitute for the product safety standard.

## 4. Plan the power stage

```powershell
powerproof design plan examples/buck_5v2a.yaml --out runs/<case>
```

Use the datasheet profile evidence and the calculated safety constraints.
The plan is first-order; SPICE and EDA DRC still have to be run.

## 5. Check a PCB snapshot

```powershell
powerproof safety check <snapshot.json> --insulation reinforced --json
```

Each violation gives object IDs, nets, measured distance, required distance,
margin and rule.  Fix the copper/placement or add a qualified insulation
barrier; do not simply lower the rule.

## 6. Report honestly

State:

- datasheet URL, page and quote for every key value
- standards table pack revision and review status
- whether the check is 2D Euclidean or a full 3D surface path
- what was not run (SPICE, EDA DRC, physical test)
- that certification requires a qualified review

