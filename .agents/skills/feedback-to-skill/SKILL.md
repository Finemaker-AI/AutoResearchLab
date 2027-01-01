---
name: feedback-to-skill
description: Turn recurring research feedback into versioned, testable workflow improvements without leaking private research.
---
# Feedback to skill

Use when a user corrects a manuscript, experiment, diagram, writing process or research decision.

1. Fix the current artifact and test the correction. Record the specific issue, root cause, correction, and before/after evidence in the private research project.
2. Decide whether it is a reusable failure mode or a one-off preference. Extract a general rule (trigger + action + verification + what to do if it fails), not the private manuscript/comment. One-off instructions stay scoped to that project. Never turn a user preference into a claim of fact or circumvent required disclosure, peer review or resource approval.
3. Put a reusable rule in the existing canonical skill under `skills/<slug>/SKILL.md`, or add a narrowly scoped new skill and update the index and AGENTS.md routing. If deterministically checkable, add a checker and regression tests that fail for the old mistake and pass for a corrected toy fixture. For subjective checks, define a rubric and a real reviewer handoff; do not fake automation, reviewer independence, or quality.
4. Keep private user quotes, unpublished paper/data/results, lab infrastructure, secrets, third-party unlicensed code and specific project instructions out of public changes. Prefer a synthetic, sanitized example. Verify licenses of external skills; integrate by reference if redistribution is unclear.
5. Follow CONTRIBUTING.md: synchronize native skill mirrors, run drift check and tests, inspect staged paths and diff, then commit only the relevant generalized files. Use the intended authorized public repo, not a private research checkout. Record the commit SHA and pass/fail evidence. Do not publish private research or make unrelated changes.
6. Apply relevant new rules to future projects via AGENTS.md and active project guidance. If a quality gate fails, revise and retest instead of declaring the manuscript ready. Preserve actual prior failures as learning evidence privately.

Examples: missing main method overview -> require the pipeline/conceptual figure up front and validate its review record; visually poor figures -> distinguish architecture diagrams from result charts, require actual architecture skill usage when specified, compare layout alternatives and accepted visual references, raise the main-figure polish gate, independently assess representative source examples rather than rubber-stamp the layout, record rights and distinguish illustrative data from real results, independently critique each intermediate module and its coherent palette instead of relying on a polished example or overall score, and require a fresh review after explicit rejection; unverified numerical claim -> bind it to experiment identifiers and independently recompute.

When a user repeats a complaint about text-heavy mechanism modules or excessive arrows, treat it as a hard failed main-figure visual gate under docs/MECHANISM_VISUAL_REVIEW.md, not a color or font retouch. Record the exact module failure and new graphic encoding, require a fresh blind figure-only readout on the final actual render and preserve prior versions. For recurring manuscript revision feedback, record a generalizable failure/action/check in docs/MANUSCRIPT_REVISION_EXPERIENCE.md or the existing specialist skill. Preserve earlier delivered revisions and final independent review receipts; do not publicize private conversation or manuscript assets.


## Independent peer review and scientific prose

Use [peer-review-revision](../peer-review-revision/SKILL.md) after the actual draft and narrative/figure checks, before submission. Three isolated independent specialist reviewers, separate AC synthesis, author issue-by-issue response and recheck exact revised PDF/supplement; no reviewer available means pending, not pass. Use ordinary scientific prose and factual results/limitations, not internal workflow reports or gratuitous statements of researcher integrity. Retain material uncertainty, posthoc changes, negative evidence and scope transparently; never suppress contradictory results. Preserve revision evidence privately and require the new gate before final handoff.

## Reviewer-driven scientific readiness

Load [evidence-readiness](../evidence-readiness/SKILL.md) at question selection, before confirmatory outcomes, and before drafting. Evidence-readiness requires strongest and closest comparators including inexpensive alternatives, direct mechanism evidence and matched controls, absolute/end-to-end/real-use scope, all denominators, independent selection/uncertainty, output validity and exact reproduction. Independently lock the prospective plan and recheck final evidence, not just polished narrative. A failed or missing critical result remains pending. See docs/EVIDENCE_READINESS.md; new final handoffs require its bound record.
