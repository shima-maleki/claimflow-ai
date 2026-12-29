# Evaluation dataset, version 2 (draft: no corrections approved yet)

The original datasets are never edited and are protected by `eval/historical_checksums.json`
(`python -m eval.safeguards`). Version 2 is the originals plus an **overlay** of owner-approved corrections:

| File | Purpose |
|---|---|
| `label_overlay.json` | approved corrections only. **Empty today**, so v2 currently equals v1. |
| `PROPOSED_LABEL_CHANGES.md` | the disputed and weak labels, with options, for the owner's decision. |

## Splits

| Split | Files | Role |
|---|---|---|
| `claims` | `data/claims/claim_01..40` | used while designing the system (development) |
| `dev` | `data/eval/uncertainty_dev` (13) | used while designing the uncertainty handling (development) |
| `heldout` | `data/eval/uncertainty_heldout` (16) | **not** used to tune the current implementation |

The held-out split was looked at when earlier systems' results were analysed, so it is held out *for the current implementation*,
not pristine. Use it once per implementation, deliberately (`--confirm-heldout`), and do not change the application in response to it.
Because it has only 16 claims, treat any difference of one or two answers as noise.

## Known limits of this dataset
- All claims and labels were written by one author, and the same model family writes the answers under test.
- Small sample (40 + 13 + 16), few `needs_info` cases and few risk-flag cases, one injection case.
- Three claims have a report date before the incident date (a generator defect), and one label is disputed.
