import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import narrative_review as gate
from test_claim_review import fixture as claim_fixture


def asset(root, name, content):
    p = root / name
    p.write_text(content, encoding="utf-8")
    return {"path": name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}


def fixture(root):
    ledger = claim_fixture(root)
    primary = ledger["claims"][0]["id"]
    rec = {"schema": 1, "manuscript": ledger["manuscript"],
           "claim_review": asset(root, "narrative_claims.json", json.dumps(ledger)),
           "primary_claim_id": primary, "chosen": "A"}
    rec.update({k: "Synthetic test-only " + k for k in gate.BRIEF})
    rec["candidates"] = [{"id": i, **{k: i+" synthetic "+k for k in gate.SPINE}} for i in ("A", "B")]
    rec["abstract"] = {k: "Synthetic " + k for k in gate.ABSTRACT}
    rec["alignment"] = [{"question_id": "q1", "intro_question": "test question",
                         "results_answer": "test answer", "claim_id": primary}]
    rec["figure1"] = {k: "Synthetic " + k for k in gate.HOOK}
    rec["figure_jobs"] = [{"id": "fig1", "job": "test overview", "claim_id": primary, "caveat": "schematic"}]
    rec["review"] = {"mode": "independent_agent", "reviewer": "synthetic fixture reviewer",
                     "retold_claim": "test-only", "objection": "test-only",
                     "notes": "synthetic unit-test receipt; no actual review",
                     "receipt": asset(root, "narrative_review_receipt.txt", "synthetic review only"),
                     "reviewed_digest": gate.digest(rec)}
    return rec


def test_valid_narrative_and_ledger(tmp_path):
    record = fixture(tmp_path)
    assert gate.validate(tmp_path, record) == gate.digest(record)


@pytest.mark.parametrize("failure,match", [
    ("one", "two to four"), ("duplicate", "distinct"), ("bad_choice", "chosen"),
    ("unknown_claim", "primary claim"), ("missing_q", "alignment"), ("no_fig1", "fig1"),
    ("no_caveat", "figure job"), ("self", "independent narrative"), ("stale", "stale narrative"),
    ("changed_pdf", "stale artifact hash"), ("changed_ledger", "stale artifact hash"),
    ("changed_receipt", "stale artifact hash"),
])
def test_narrative_gate_failures(tmp_path, failure, match):
    r = fixture(tmp_path)
    if failure == "one": r["candidates"].pop()
    elif failure == "duplicate": r["candidates"][1].update({k:r["candidates"][0][k] for k in gate.SPINE})
    elif failure == "bad_choice": r["chosen"] = "C"
    elif failure == "unknown_claim": r["primary_claim_id"] = "unknown"
    elif failure == "missing_q": r["alignment"] = []
    elif failure == "no_fig1": r["figure_jobs"][0]["id"] = "fig2"
    elif failure == "no_caveat": del r["figure_jobs"][0]["caveat"]
    elif failure == "self": r["review"]["mode"] = "self"
    elif failure == "stale": r["why_now"] = "new scope"
    elif failure == "changed_pdf": (tmp_path/r["manuscript"]["path"]).write_bytes(b"changed")
    elif failure == "changed_ledger": (tmp_path/r["claim_review"]["path"]).write_bytes(b"changed")
    elif failure == "changed_receipt": (tmp_path/r["review"]["receipt"]["path"]).write_bytes(b"changed")
    with pytest.raises(ValueError, match=match):
        gate.validate(tmp_path, r)


def test_cli_and_alternative_framing_of_same_claim(tmp_path):
    import subprocess
    rec = fixture(tmp_path)
    rec["candidates"][1]["claim"] = rec["candidates"][0]["claim"]
    rec["review"]["reviewed_digest"] = gate.digest(rec)
    (tmp_path/"narrative_review.json").write_text(json.dumps(rec), encoding="utf-8")
    cmd = [sys.executable, str(Path(gate.__file__)), "check", "--root", str(tmp_path)]
    assert subprocess.run(cmd, capture_output=True, text=True).returncode == 0
    rec["review"]["mode"] = "self"
    (tmp_path/"narrative_review.json").write_text(json.dumps(rec), encoding="utf-8")
    assert subprocess.run(cmd, capture_output=True, text=True).returncode != 0
