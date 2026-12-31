"""Check hash-bound execution and independent-redraw records, not visual quality."""
from __future__ import annotations
import json

def require(ok, message):
    if not ok:
        raise ValueError(message)

def nonempty(value):
    return isinstance(value, str) and bool(value.strip())

def validate_plot_execution(root, fig, artifact):
    """Opt-in per figure. A declared required executable helper cannot use reference-only evidence."""
    require(isinstance(fig, dict) and nonempty(fig.get("id")), "plot figure ID required")
    label = fig["id"]
    spec = fig.get("plot_execution")
    workflow = fig.get("authoring") or {}
    declared = isinstance(workflow, dict) and workflow.get("executable_helper_required") is True
    if spec is None:
        require(not declared, f"{label}: required plotting execution record missing")
        return False
    require(isinstance(spec, dict) and type(spec.get("required")) is bool,
            f"{label}: explicit plotting execution requirement needed")
    if not spec["required"]:
        require(not declared and nonempty(spec.get("reason")),
                f"{label}: required helper cannot be waived; otherwise document reason")
        return False
    for key in ("skill_name", "version", "entry_point"):
        require(nonempty(spec.get(key)), f"{label}: plotting {key} required")
    if declared and workflow.get("skill_name"):
        require(spec["skill_name"] == workflow["skill_name"], f"{label}: designated skill mismatch")
    source = artifact(root, fig.get("source"), label + " plotting source")
    reviewed = artifact(root, fig.get("render"), label + " reviewed render")
    helper = artifact(root, spec.get("helper"), label + " pinned helper")
    inputs = spec.get("inputs")
    require(isinstance(inputs, list) and bool(inputs), f"{label}: plotting input data required")
    input_paths = [artifact(root, x, label + " plotting input") for x in inputs]
    require(len(set(input_paths)) == len(input_paths), f"{label}: duplicate plotting inputs")
    a = artifact(root, spec.get("receipt"), label + " execution receipt")
    b = artifact(root, spec.get("redraw_receipt"), label + " redraw receipt")
    require(a != b, f"{label}: distinct execution and redraw receipts required")
    receipts = [json.loads(p.read_text(encoding="utf-8")) for p in (a, b)]
    logs, outputs, persons = [], [], []
    expected = {k: spec[k] for k in ("skill_name", "version", "entry_point", "helper", "inputs")}
    expected.update(figure_id=fig["id"], source=fig["source"], reviewed_render=fig["render"])
    for record in receipts:
        require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] == 1,
                f"{label}: plotting receipt schema 1 required")
        require(record.get("mode") == "executed", f"{label}: actual execution required, not reference-only")
        require(all(record.get(k) == v for k, v in expected.items()),
                f"{label}: plotting receipt does not match helper, inputs, source or reviewed render")
        require(type(record.get("exit_code")) is int and record["exit_code"] == 0,
                f"{label}: plotting execution did not succeed")
        invocation = record.get("invocation")
        require(isinstance(invocation, list) and bool(invocation) and all(nonempty(x) for x in invocation),
                f"{label}: actual invocation required")
        require(nonempty(record.get("environment")) and nonempty(record.get("operator")),
                f"{label}: execution environment and operator required")
        persons.append(record["operator"].strip().casefold())
        logs.append(artifact(root, record.get("log"), label + " actual execution log"))
        outputs.append(artifact(root, record.get("output"), label + " execution output"))
    require(receipts[0]["output"] == fig["render"] and outputs[0] == reviewed,
            f"{label}: primary execution output must be the reviewed render")
    require(outputs[1] != reviewed and persons[0] != persons[1] and logs[0] != logs[1],
            f"{label}: independent redraw requires a different operator label, log and output path")
    require(not set(logs) & {source, helper, reviewed, *input_paths, *outputs, a, b},
            f"{label}: logs must be distinct from input, output and receipt artifacts")
    require(receipts[1].get("data_and_render_compared") is True and nonempty(receipts[1].get("comparison_notes")),
            f"{label}: independent redraw comparison required")
    return True
