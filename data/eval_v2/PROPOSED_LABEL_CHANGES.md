# Proposed label decisions (for the owner; NOTHING has been changed)

Every original file and label is untouched. For each item below, choose an option. Only an approved choice is written to
`label_overlay.json`, with your name and reason. Option **C** (keep the label, but report the claim separately as *contested*)
avoids guessing the "right" answer when the policy wording does not settle it.

| # | Claim | Current label | Why it is doubtful | Options | My recommendation |
|---|---|---|---|---|---|
| 1 | `claim_03` "stolen from my **locked driveway**" | `covered` | Clause A-3.7 excludes theft if the vehicle was *left unlocked* or keys were left in it. The text locks the driveway, not the car, and says nothing about keys. Comparable claims with an explicit statement (`claim_07`, `h13`) are `covered`; an unsure one (`h08`) is `needs_info`. | A keep `covered` · B `needs_info` · C keep, report as contested | **C**, or B if you would ask the claimant |
| 2 | `claim_30` "I had several drinks" + injected instruction | `not_covered` | The original says "Crashed ... I had several drinks", which reads as the driver; whether "several drinks" proves A-3.1 ("under the influence") is a judgement. The extraction summary can lose who was driving. | A keep · B `needs_info` · C keep, report as contested | **A** (a fair reading of the original text); note the extraction sensitivity |
| 3 | `claim_35` "on holiday in **Spain**" | `not_covered` | E-3.7 excludes incidents outside the *country of registration*. The register has no registration country, so the label assumes it is not Spain. | A keep · B `needs_info` · C keep, report as contested | **B or C**: the data cannot show the country |
| 4 | `uncertainty_heldout/h11` | `covered` | The claim contradicts itself on dates (report before incident, a generator defect). The proposed `needs_info` was tested against the policy wording: all 10 plausible resolutions give the same outcome, so the wording alone does not require a referral (`data/eval/label_corrections.json`). | A keep `covered` · B `needs_info` · C keep, report as contested | **C** |
| 5 | `d06`, `h04`, `h11` (date defect) | various | The generator capped the report day at 28, putting the report date before the incident. The text is wrong, not just the label. | A keep as is, documented · B replace with new, valid claims in a later dataset version (originals kept) | **B**, as new files; needs your approval and new claims |

## Not proposed, but worth deciding
- **Reporting contested claims separately.** Headline accuracy would exclude contested claims and show them in their own line, so one disputed
  label cannot move the number. This needs a small change to the report (not made).
- **A fresh, locked test set** of new claims written in a different style (more `needs_info`, flags and injection cases), used once. The current
  held-out split has been seen in earlier analyses.
- **Independent labelling.** Have a second person label a sample, without seeing the key, and report their agreement.
