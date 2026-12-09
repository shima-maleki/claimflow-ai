# ClaimFlow AI: Product Requirements (v2)

## Problem
Motor insurance claim handlers read unstructured documents, look up policy wording by hand, and decide coverage. It is slow, inconsistent, and hard to audit.

## Goal
An AI assistant that reads a claim, checks it against the policy, and recommends a decision with cited evidence. **A human always makes the final call.**

## Users
- **Claims handler** (primary): reviews the AI recommendation and accepts it, overrides it with a justified alternative decision, or returns the claim for further investigation.

## In scope (MVP)
1. Upload a claim document (text or PDF).
2. Extract key fields (policy number, name, date, description, amount).
3. Validate fields (missing data, bad dates, amount sanity).
4. Retrieve relevant policy clauses.
5. Recommend a decision (covered / partial / not covered / needs info) with reasoning and citations, plus risk flags.
6. Human review step: accept, override (explicit outcome + justification) or refer for investigation. The original AI recommendation is always preserved.
7. Audit log of every step.

## Out of scope
Real insurer integrations, fine-tuning, authentication and multi-tenancy, real customer data, payments.

## Success metrics
- Field extraction accuracy of at least 90% on the eval set.
- Decision agreement with the labelled answer of at least 80%.
- Every recommendation has at least one policy citation.
- Under 30 s and under $0.10 per claim.

## User journey
Upload claim -> AI processes -> handler opens the review screen (extracted fields, what the rules checked, issues, recommendation, cited clauses, open questions, risk flags, and the model's self-reported confidence) -> accept / override / refer -> logged (reviewer, justification, timestamp, override flag).
The AI only recommends. The model's confidence is shown as informational and uncalibrated: it is never used to accept, reject or route an answer, and the system does not flag "low confidence".

## Risk flags (defined)
Late reporting, amount above typical, missing documents, inconsistent details, injection attempt (claim text tries to instruct the AI), unsupported conclusion (the AI answer failed deterministic verification and a human must assess the claim).

## Data
Fully synthetic: 5 short policy documents and 30 labelled claims (10 covered, 10 not covered, 5 partial, 5 edge/fraud cases). Each claim has a ground-truth extraction and decision.

## Build order
1. Data and schemas 2. Extraction 3. Validation and rules 4. Policy RAG 5. Assessment 6. Graph and human review 7. Eval 8. UI and deploy
