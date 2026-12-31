# Executable plotting Skill evidence

For a quantitative figure whose project or user requires an executable plotting
helper, freeze the helper name, pinned version, entry point and input data
before plotting. The requirement is not satisfied by reading a Skill, using a
generic substitute or recoloring a plot. For reference-only guidance or figures
where no executable helper is designated, record the reason without claiming
execution. Do not manufacture or backfill evidence for historic figures.

The private figure object contains id, source and render artifact records (each
artifact is a normalized project-relative path plus sha256), and plot_execution:
- required: true; skill_name, version and entry_point (exact called symbol).
- helper: artifact for the audited project-local helper source.
- inputs: nonempty list of artifact records for the actual plot data.
- receipt and redraw_receipt: artifact records for distinct JSON receipts.

Each receipt (schema: 1) must record mode: executed, figure_id, the exact
skill_name, version, entry_point, helper, inputs, source, reviewed_render
(the figure's actual render record), exit_code: 0, invocation (argument list),
environment, operator, log (artifact with actual execution/import evidence)
and output (actual rendered artifact). The primary output must exactly match
the reviewed_render. The independent redraw uses the same pinned inputs,
source and helper, a distinct operator label, log and output path. Byte hashes
of the two renders need not agree (e.g. PDF metadata); the independent
reviewer records data_and_render_compared: true and concrete comparison_notes
about data/axis/style fidelity and the fresh render. The reviewer must actually
perform this comparison; a label or JSON field is not proof.

On the public figure-review record, put plot_execution on each designated
quantitative figure; authoring.executable_helper_required: true cannot waive
or omit it. The original process record's figures stage uses plot_figures
(the corresponding figure objects), and its idea_protocol stage uses
required_plot_ids (the predeclared IDs that cannot be waived or omitted).
On each new run, enumerate all such
quantitative figures in the protocol and the applicable final record; a
missing required receipt keeps the figure pending. Explicitly record
plot_execution: {required: false, reason: "..."} for reference-only guidance.
Historical records without a declaration remain unchanged. The existing
review and actual compiled-PDF inspection remain mandatory. A passing record
only establishes artifact/receipt consistency; it does not establish genuine
execution, reviewer independence, aesthetics, scientific truth or PI approval.
Keep receipts, data, helper copies and figures in the private research project;
the public repository receives only generic checks and synthetic tests.
