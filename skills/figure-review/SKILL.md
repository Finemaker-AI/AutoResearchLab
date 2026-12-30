---
name: figure-review
description: Gate scientific manuscripts on a complete overview figure, truthful diagrams, and independent visual review at final paper size.
---
# Figure review

## Required figures and roles

- Every methods paper needs an overview/main pipeline in its manuscript, not just result plots. Show the inputs, core operations and outputs; emphasize the proposed contribution, distinguish training and inference if relevant, and use meaningful arrows. For a theory or analysis paper, make the corresponding conceptual mechanism/analysis workflow figure. Do not invent an architecture.
- Plan this figure before drafting the methods section. Ensure captions explain the figure without requiring the reader to reverse-engineer a paragraph. Keep editable source and final render for each scientific figure.
- Result figures must compare like against like, use real data, label uncertainty/exclusions, and never exaggerate effects. Content correctness is a non-negotiable condition for visual quality.

## Producer–reviewer loop

1. The figure producer prepares a compact brief (scientific claim, semantics, real evidence, page/column size), selects a style, and draws vector or high-resolution figures. Use suitable installed publication-figure or architecture-diagram skills when their licensing and dependencies are known. Do not copy a protected figure or redistribute an unlicensed skill. Use consistent font, spacing, limited semantic palette, alignment, visual hierarchy, readable arrows and non-redundant labels.
2. Render the actual compiled manuscript at the final single-/double-column size, plus high-resolution figure previews. Inspect color, grayscale and final physical size. Verify no clipping, collisions, tiny labels, broken arrows, missing units/legends, or misleading data. Test the PDF pages, not only standalone large previews.
3. Request a fresh visually capable **figure aesthetics reviewer** (separate subagent/session or human, within the user's authorized context and resource policy). Provide only the necessary rendered figures, page views, intended semantics and rubric. Ask it to judge visual composition independently, not to praise the producer or repeat its rating. It must visually inspect artifacts. A text-only review, a self-review, or an unavailable reviewer cannot be called independent. Use a human reviewer if the agent host lacks an independent visual reviewer. Do not send private unpublished materials to an unapproved external service.
4. Reviewer returns per-figure scores from 1 to 5 for clarity/readability, composition/visual hierarchy, style consistency, and professional polish (1 unusable, 3 ordinary draft, 4 conference-quality, 5 excellent), with concrete criticisms and requested changes. Separately check semantic correctness, size/legibility, no overlap/clipping, contrast/grayscale, and data/caption fidelity. A misleading figure is a blocker regardless of aesthetic score.
5. If any score is below 4 or any check/blocker fails, redraw from editable source, rerender the paper and ask the independent reviewer to reassess the new artifacts. Preserve previous versions and review notes, and record which changes fixed each problem. Iterate within an explicit bounded budget (e.g. two review/redraw rounds, then escalate an unresolved issue rather than mark it passed). Never manufacture a reviewer verdict.
6. Record final review under the private research project. Use `python scripts/figure_review.py init <slug>` to create an empty local record (no passing claims), fill it with actual artifact paths, SHA-256 values and genuine reviewer assessments, then `python scripts/figure_review.py check <slug>`. The checker rejects missing main figures, stale artifact hashes, self-review, scores below 4 and failed technical checks. It verifies record consistency only: it cannot see aesthetics, establish reviewer independence or scientific truth, and is not authorization to submit. A work-in-progress draft may be delivered with its review status explicitly pending; don't label it quality-cleared until the review is valid.

When a PI or user gives recurring visual feedback, route the root cause through the feedback-to-skill workflow so future papers benefit.
