import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from plot_execution import validate_plot_execution

def asset(root, name, payload):
    p = root / name
    p.write_bytes(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
    return {"path": name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}

def artifact(root, entry, label):
    if not isinstance(entry, dict):
        raise ValueError(label + ": missing artifact")
    rel = PurePosixPath(entry["path"])
    p = root.joinpath(*rel.parts)
    if not p.resolve().is_relative_to(root.resolve()) or not p.is_file():
        raise ValueError(label + ": invalid artifact")
    if hashlib.sha256(p.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError(label + ": stale artifact hash")
    return p

def fixture(root):
    fig = {"id": "fig2", "role": "results",
           "source": asset(root, "plot.py", b"synthetic source"),
           "render": asset(root, "render.pdf", b"synthetic output")}
    spec = {"required": True, "skill_name": "synthetic helper", "version": "1.0",
            "entry_point": "helper.finalize", "helper": asset(root, "helper.py", b"synthetic helper"),
            "inputs": [asset(root, "input.csv", b"x,y\\n1,2")]}
    fig["plot_execution"] = spec
    a = {k: spec[k] for k in ("skill_name", "version", "entry_point", "helper", "inputs")}
    a.update(schema=1, mode="executed", figure_id=fig["id"], source=fig["source"],
             reviewed_render=fig["render"], output=fig["render"], exit_code=0,
             invocation=["python", "plot.py"], environment="synthetic test env", operator="producer",
             log=asset(root, "run.log", b"synthetic log"))
    b = copy.deepcopy(a)
    b.update(operator="reviewer", log=asset(root, "redraw.log", b"synthetic separate log"),
             output=asset(root, "redraw.pdf", b"synthetic same data different metadata"),
             data_and_render_compared=True, comparison_notes="Synthetic fixture only, not a real review.")
    spec["receipt"] = asset(root, "run.json", a)
    spec["redraw_receipt"] = asset(root, "redraw.json", b)
    return fig

def test_matching_execution_receipts(tmp_path):
    assert validate_plot_execution(tmp_path, fixture(tmp_path), artifact)

def test_optional_reference_only(tmp_path):
    assert not validate_plot_execution(tmp_path, {"id": "fig2", "plot_execution": {
        "required": False, "reason": "visual reference only"}}, artifact)

@pytest.mark.parametrize("case", ["missing", "waived", "wrong_skill", "reference_only", "stale_input",
                                  "old_render", "wrong_helper", "bad_exit", "same_operator",
                                  "same_output", "no_comparison", "stale_log", "no_invocation"])
def test_failure(tmp_path, case):
    fig = fixture(tmp_path)
    spec = fig["plot_execution"]
    if case in ("missing", "waived", "wrong_skill"):
        fig["authoring"] = {"executable_helper_required": True, "skill_name": spec["skill_name"]}
        if case == "missing":
            del fig["plot_execution"]
        elif case == "waived":
            spec.update(required=False, reason="not really")
        else:
            spec["skill_name"] = "wrong"
    elif case == "stale_input":
        (tmp_path / "input.csv").write_bytes(b"changed")
    elif case == "old_render":
        fig["render"] = asset(tmp_path, "new.pdf", b"updated visual")
    elif case == "wrong_helper":
        (tmp_path / "helper.py").write_bytes(b"changed")
    elif case == "stale_log":
        (tmp_path / "run.log").write_bytes(b"changed")
    else:
        key = "redraw_receipt" if case in ("same_operator", "same_output", "no_comparison") else "receipt"
        rec = json.loads((tmp_path / spec[key]["path"]).read_text())
        if case == "reference_only": rec["mode"] = "reference_only"
        elif case == "bad_exit": rec["exit_code"] = 1
        elif case == "same_operator": rec["operator"] = " producer "
        elif case == "same_output": rec["output"] = fig["render"]
        elif case == "no_comparison": rec["data_and_render_compared"] = False
        elif case == "no_invocation": rec["invocation"] = []
        spec[key] = asset(tmp_path, spec[key]["path"], rec)
    with pytest.raises(ValueError):
        validate_plot_execution(tmp_path, fig, artifact)
