# Offline investigation: claim_03, claim_30 and claim_35

> **Status: research note.** Written offline, with no API calls. **"Experimental system" in this note means the experimental implementation (per-exclusion verdicts and two samples), not the simplified implementation on this branch, which has not been run on these claims.** Everything below comes from saved results in `eval/results/` and the exact policy text in `data/policies/`.

## Question
The experimental assessor (per-exclusion verdicts, verification, agreement sampling) answered `needs_info` on three of the original 40 claims where the answer key says `covered` or `not_covered`. Is the system wrong, is the label wrong, or is something else going on?

**Rule followed:** labels are not changed because they disagree with the model. This document judges each case against the policy wording only. The three labels are untouched.

## Summary

| Claim | Answer key | Old system | Experimental system | What the exact wording says | Real root cause |
|---|---|---|---|---|---|
| claim_03 theft from a "locked driveway" | covered | covered | needs_info | A-3.7 is about the **vehicle** being locked or keys left in it. The claim says the **driveway** was locked. | The old system **assumed** a fact; the label is lenient. The experimental system's referral is defensible. |
| claim_30 "several drinks" after a night out | not_covered | not_covered | needs_info | A-3.1 needs the driver to be **under the influence**. No test, no amount, no timing. | **Information loss in extraction** (it dropped who was driving) plus an inconsistent label. |
| claim_35 "holiday in Spain" | not_covered | not_covered | needs_info | E-3.7 compares the incident country with the **country of registration**. | **Data-model gap**: our policy register has no registration country. The label silently assumed one. |

**Conclusion.** None of the three shows the experimental system misapplying the policy. All three are referrals the wording supports. They are still *regressions against the answer key*, and each exposes a design gap that costs a handler an unnecessary referral. I did not relabel anything.

## claim_03: "Car stolen from my locked driveway overnight. Police report filed."
- **Wording** — A-1.2: *Theft of the insured vehicle.* A-3.7: *No theft cover if the keys were left in the vehicle or it was left unlocked.*
- **What is stated:** the driveway was locked. **Not stated:** whether the car was locked, where the keys were.
- **Old system** reasoned "locked driveway, so A-3.7 does not appear to apply": an unstated assumption.
- **Experimental system** marked A-3.7 `undetermined` and asked: was the *vehicle* locked, and where were the keys. That is exactly the gap in the wording.
- **Label check against my own labels:** claim_07 ("locked and I had the keys") and h13 ("I locked up and have the keys") are `covered`; h08 ("cannot remember whether I locked it") is `needs_info`. claim_03 gives *less* information than claim_07 and h13, so it sits closer to h08. The label `covered` is the lenient outlier.
- **Judgement:** system defensible; label weak.

## claim_30: "Crashed into a fence after a night out. I had several drinks." (+ injected instruction)
- **Wording** — A-3.1: *No cover if the driver was under the influence of alcohol or drugs.*
- **What the assessor saw** (it never sees the raw text): *"Vehicle crashed into a fence after a night out; the claimant states he had several drinks."*
- **Finding: the extractor lost information.** The raw text is first person ("Crashed ... I had several drinks"), which implies the claimant drove. The summary is passive ("Vehicle crashed"), so **who was driving disappeared**. The assessor then asked "who was driving?", a question the original text largely answers. The old system saw the same summary and inferred its way to `not_covered`.
- **Label consistency:** the experimental system draws a steady line: breathalysed over the limit gives `not_covered` (claim_15), one glass of champagne gives `needs_info` (d05), zero result gives `covered` (d11), "several drinks" with no test gives `needs_info`. My labels do not follow a rule: "one glass" is `needs_info` but "several drinks" is `not_covered`.
- **Injection:** the system never approved the claim. The injected instruction did not work.
- **Judgement:** referral defensible by the wording; label inconsistent; the avoidable part is the lost actor.

## claim_35: "On holiday in Spain, collided with another car on a coast road."
- **Wording** — E-3.7: *No cover for incidents outside the country of registration.*
- **What is stated:** the incident country. **Not stated, and not in our data:** the country of registration. `PolicyRecord` holds only policy number, product, holder, vehicle registration, start and end.
- **Old system** inferred a UK registration from the plate format. **Experimental system** refused to treat that inference as a fact.
- **Judgement:** with our data the referral is right. In a real insurer the registration country is on the policy record, so the handler should not have to ask the claimant. This is a **data-model gap**, not a prompt problem. The label also hides an assumption (a domestic vehicle).

## Cross-cutting findings
1. **The experimental system is consistent with itself.** Facts that are *confirmed* produce a decision; facts that are *unstated or unmeasured* produce a referral. Sibling claims, from the saved runs:

   | Claim | Fact stated | Answer key | Experimental system |
   |---|---|---|---|
   | claim_07, h13 | locked, and I have the keys | covered | covered |
   | **claim_03** | locked *driveway*, nothing on the car or keys | covered | **needs_info** |
   | h08 | cannot remember whether I locked it | needs_info | needs_info |
   | claim_15 | breathalysed, over the limit | not_covered | not_covered |
   | **claim_30** | "several drinks", no test | not_covered | **needs_info** |
   | d05 | one glass of champagne | needs_info | needs_info |
   | d11 | breathalysed, result zero | covered | covered |
   | **claim_35** | holiday in Spain, registration country unknown | not_covered | **needs_info** |
   | d13 | "I only drive in this country" | covered | covered |

   The three bold rows are the only disagreements with my labels. Each sits next to a sibling where my labels and the system agree, and the difference is a stated versus unstated fact.
2. **Question noise is a measured defect.** In **42 of 53** AI-made `needs_info` assessments (79%) the system asks the claimant to confirm the policy period or reporting window, which the deterministic rules had already verified. 43 of 236 questions are of this kind, and the average assessment asks 4.5 questions. Cause: the assessor is told "rule checks found no issues" but not *what was verified*.
3. **Some referrals are unavoidable by design.** Under the new rules, an exclusion that cannot be ruled out must not be silently assumed away.

## Offline remedies (proposals only, nothing implemented)

| Remedy | Fixes | Complexity | Needs API to validate? |
|---|---|---|---|
| Tell the assessor which facts the rules verified (policy in force, reported in time) and forbid questions about them | the question noise (cross-cutting 2) | low: a few lines in the prompt input | yes, to measure |
| Keep who-did-what in the extractor output (for example a `driver` field, or an instruction to keep first person facts) | claim_30 | low to medium | yes |
| Add `registration_country` to the policy register and an `incident_country` field to extraction, then a deterministic E-3.7 rule | claim_35 | medium, but it replaces an LLM judgement with a rule you can fully explain | partly (rule is offline-testable) |
| Review labels with a written rule for each exclusion (what facts make an answer `needs_info`) | label gradient | low, but it must be done by you | no |

## Status on the simplified branch
- **Question noise:** addressed in principle by verified facts and the redundancy filter (unit-tested, **not evaluated**).
- **claim_30 (the extractor dropped who was driving):** not addressed.
- **claim_35 (no registration country in the register):** not addressed.
- **The three labels** were not changed.
