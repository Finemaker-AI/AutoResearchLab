# Private narrative review contract

Read skills/research-narrative/SKILL.md before running this consistency check. The original research protocol, scientific, claim-review, figure-review and venue gates are separate and cannot be replaced. No actual manuscript content belongs in the public repository.

Create narrative_review.json (schema 1) within a private manuscript directory. It is a framing/coverage record, **not** an independent evidence ledger, and reuses claim_review.json rather than copying facts. Use each real reviewed claim's existing ID. Artifact references use relative path and SHA-256, as in docs/CLAIM_REVIEW.md.

Fields:
- schema: 1; manuscript: final compiled PDF artifact; claim_review: actual claim-review JSON artifact.
- candidates: 2–4 distinct objects, each with id, problem, gap, claim, mechanism, decisive_evidence, strong_alternative, implication. Compare truthful alternatives to the same research, not new invented results.
- chosen: a candidate ID; primary_claim_id: existing reviewed claim ID.
- why_now, what, why, so_what, one_sentence, selection_reason, strongest_objection, response_or_boundary, negative_results_and_limits: nonempty explanatory strings.
- abstract: problem, gap, mechanism, evidence, implication (five planned rhetorical units; venue syntax takes precedence).
- alignment: list of question_id, intro_question, results_answer, claim_id objects, including the primary claim. Include every material question and answer and have the reviewer inspect both directions; this script cannot discover omitted statements.
- figure1: problem, insight, transformation, output, example_provenance and arrow_plan. Use actual licensed examples where relevant; explain when not applicable. Distinguish illustration from experimental evidence.
- figure_jobs: list of id, job, claim_id, caveat objects for all planned figures/tables; use fig1 for the primary overview. Review scientific/visual roles independently, not just titles.
- review: mode (human or independent_agent), reviewer, retold_claim, objection, notes, receipt (artifact), reviewed_digest. Record actual independent review and resolution, not an automatically generated receipt.

After the existing claim review passes, compute candidate digest:
    python scripts/narrative_review.py digest --root <private-directory>
The digest binds the whole narrative brief (excluding review itself), exact PDF and exact graded claim ledger. It does not grant approval; provide the actual PDF, ledger, brief and evidence to a separate reviewer. Record their actual feedback, resolution and matching digest only after this review, then run:
    python scripts/narrative_review.py check --root <private-directory>
A substantive change to narrative, PDF, claim ledger or evidence invalidates approval until rechecked and independently reviewed. This gate constrains record integrity, candidate count, IDs and review data, not the completeness, truth or originality of the story. It cannot establish genuine independent reviewer identity, causal claims, author acceptance or submission readiness.

For projects with a stricter manuscript-stage gate, require this narrative artifact and claim-review ledger at final quality clearance. Preserve historical receipts; never retrofit or downgrade a record to bypass a new gate. Running this checker alone does not establish a qualifying paper.

## Identity and complete seed evidence

Use docs/MANUSCRIPT_REPORTING.md for title/name collision, method identity consistency and honest complete predeclared-seed aggregates. Rendered title, abstract, introduction, method, visuals, tables, supplement and metadata need actual review; code-arm mapping retains original experiment IDs. Do not mistake branding for novelty or select a best seed for the main result.
