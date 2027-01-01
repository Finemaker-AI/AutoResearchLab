# Reviewer-driven evidence readiness record

The ten-axis plan should be locked before experimental outcomes are inspected. In an exploratory project, keep observed outcomes and label them as development. Lock new confirmatory protocols before independent data/outputs are opened. The gate checks declarations and file hashes, not factual veracity or chronology.

## Plan JSON schema 1
Top-level: schema (1), question, contribution, scope, decision_rule, author_id, claim_ids (distinct planned central claim IDs), axes (exact set from scripts/evidence_readiness.py AXES).
Each axis has boolean applicable, rationale, required_evidence and pass_rule strings. The five core axes cannot be waived. For a mathematical paper a comparator can be the nearest theorem/algorithm with an explicit construction and boundary, not necessarily an empirical benchmark.
lock: reviewer_id (different from author), execution_id (unique review execution), mode ("human" or "independent_agent"), notes, before_outcome_access (true only if genuinely verified), plan_digest (computed with plan-digest), receipt (relative path + SHA-256 to actual independent plan review).

## Final JSON schema 1
schema, status ("pending" until actually cleared), plan (artifact reference), main and supplement (artifact refs to exact final package; supplement can be null when genuinely not required), claim_ids (same planned central IDs), results (exact same axes).
Each result: status ("demonstrated" for applicable, "not_applicable" for justified nonapplicable; anything unresolved blocks), finding, location (main/supplement claim location), decision_explanation, evidence (one or more distinct hashed source/proof/raw/reproduction or applicability-justification artifacts; neither manuscript nor plan alone suffice).
review: reviewer_id (not author), execution_id (actual final review, not plan execution), mode, notes, axis_decisions (same ten keys and independently verified decisions), all_material_evidence_retained=true, claims_supported=true, reviewed_digest (computed with digest), receipt (distinct actual review artifact). True or cleared must never be set before independent reviewer evidence. Record material negative outcomes rather than deleting or cherry-selecting them.

Commands:

    python scripts/evidence_readiness.py plan-digest --root <private-project> --record evidence_readiness_plan.json
    python scripts/evidence_readiness.py plan --root <private-project> --record evidence_readiness_plan.json
    python scripts/evidence_readiness.py digest --root <private-project> --record evidence_readiness.json
    python scripts/evidence_readiness.py check --root <private-project> --record evidence_readiness.json

Independent reviewer receives plan, raw/source evidence and actual final manuscript pair, compares scope/claims and all decisions, supplies real receipts and digests. No generic script can certify novelty, sufficient empirical power, reviewer independence, correctness of evidence, deployment relevance or acceptance.

New portable research projects carry an evidence-readiness marker; submission schema 3 or later is mandatory and binds the evidence-readiness record to the same final PDF/supplement as peer review. Original Windows manuscript process schema 7 and later additionally binds the initial plan and final evidence record. Historic process/submission records remain historical; do not retrofit a passed record without new evidence. The skill applies to all new research and real revision efforts even when historical manuscript schemas are retained for archive compatibility.
