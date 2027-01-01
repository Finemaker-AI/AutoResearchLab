---
name: manuscript-reporting
description: Consistent evidence-scoped method names and complete predeclared seed aggregation across manuscript and supplement.
---
# Name the contribution; report the complete experiment

Use at naming/outline, experiment aggregation, substantive revisions and final independent review.

## Method identity and title

- A method paper's title should read **MethodName: mechanism or task** (a short genuine acronym is also fine). Prefer a meaningful memorable name over a forced backronym. A non-method analysis/benchmark/theory paper may use a descriptive title; record why. Naming does not establish novelty, imply priority, or replace comparison against prior work. The subtitle describes the demonstrated mechanism or task under its actual evidence scope, not an unsupported universal claim or SOTA.
- Before selecting a name, actually search the name and any alias/acronym in relevant scholarly literature (at least the relevant primary-paper databases and close literature as required), inspect confusingly similar names and record search queries, source, date, result and resolution. Choose a different name or an unambiguous distinction when collision would confuse the field. Do not use an invented search receipt or guarantee unique ownership.
- Unify first abstract and introduction mention (name/expansion when used), method heading, title, figures/legends, tables, supplement, PDF metadata where permitted and actual source code-arm-to-manuscript mapping. Independent reviewer audits rendered documents and exact source; names and abbreviations must stay identical after revision. Map genuine existing experiment-arm IDs to named method/controls, do not rename historical data or fabricate a new run. Metadata may be intentionally absent when policy requires this. Avoid claiming a brand as a scientific contribution.
- Freeze the title/name identity record; changing name requires new consistency and collision review. Keep the private review evidence outside the clean package.

## Predeclared seeds, complete results and uncertainty

- For stochastic experiments lock split, metric, preprocessing, budget and planned seeds before inspecting outcomes. The primary comparison reports the mean across **all completed predeclared seeds**, with meaningful seed-level sample SD or min/max range and count, plus appropriate paired/group-level uncertainty when relevant. Apply the same aggregation to comparable arms and main tables, figures, abstract and claims. SD/range over seeds is not a confidence interval or sample-level uncertainty.
- Include the complete per-seed results and all adverse/failed/uncompleted outcomes in the supplement, with source records, proper labels and reasons for any missing run. A separately labelled exploratory additional seed must likewise be retained but not silently inserted into or excluded from a predeclared estimator. Do not choose the best seed for the headline, suppress reversals, retrofit a fixed seed, or select among runs on final data. A genuine single predeclared seed is explicitly a single-seed result with no estimated between-seed dispersion; a partially completed multi-seed protocol is marked incomplete rather than described as fixed.
- Distinguish independent training seeds, repeated inference/timing, repeated data observations and sample/group-level uncertainty. Repeat measurements are not independent training trials. If different run statuses make a planned comparison incomplete, retain failures and clearly bound the claim; if material evidence is missing, the evidence-readiness/peer-review gates remain pending regardless of aggregate correctness.
- The actual supplemental archive includes machine-readable complete per-seed rows for each comparable randomized result group. Preserve original raw/protocol artifacts, and independently verify that the extracted/normalized rows equal real runs, not a subset. The reporting checker recomputes numeric summaries and compares supplemental rows. It cannot identify omitted undeclared groups, diagnose whether a seed was retrospectively selected, validate paper prose or verify actual literature search quality.

Use docs/MANUSCRIPT_REPORTING.md for the private record and scripts/manuscript_reporting.py for the mechanical check. Recheck actual compiled main/supplement and raw evidence independently before final handoff. New final packages bind this record alongside scientific-readiness and independent peer review; historic schemas stay historical. Do not invent approvals to satisfy a paper count.
