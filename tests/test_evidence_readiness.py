"""Synthetic evidence-readiness record fixtures; never evidence of scientific merit."""
import hashlib
import json
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import evidence_readiness as gate

def asset(root,name,data):
    f=root/name
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(data)
    return {"path":name,"sha256":hashlib.sha256(data).hexdigest()}

def fixture(root,main=None,supp=None):
    plan={"schema":1,"question":"synthetic","contribution":"toy result",
          "scope":"test fixture only","decision_rule":"test only", "author_id":"author",
          "claim_ids":["main-claim"],"axes":{a:{"applicable":True,"rationale":"toy",
          "required_evidence":"fixture data","pass_rule":"toy"} for a in gate.AXES}}
    plan["axes"]["output_validity_and_failure_modes"]["applicable"]=False
    plan["lock"]={"reviewer_id":"plan-reviewer","execution_id":"plan",
        "mode":"independent_agent","notes":"synthetic fixture not a real review",
        "before_outcome_access":True,"plan_digest":gate.plan_digest(plan),
        "receipt":asset(root,"plan_receipt.txt",b"synthetic plan review")}
    r={"schema":1,"status":"cleared","claim_ids":plan["claim_ids"],
       "plan":asset(root,"evidence_plan.json",json.dumps(plan).encode()),
       "main":main or asset(root,"main.pdf",b"synthetic"),
       "supplement":supp or asset(root,"supplemental.zip",b"synthetic supplement"),
       "results":{a:{"status":"demonstrated" if plan["axes"][a]["applicable"] else "not_applicable",
                     "finding":"toy","location":"toy table","decision_explanation":"test only",
                     "evidence":[asset(root,f"evidence/{a}.txt",a.encode())]} for a in gate.AXES}}
    r["review"]={"reviewer_id":"reviewer","execution_id":"result","mode":"independent_agent",
        "notes":"synthetic fixture, no actual verification","axis_decisions":{a:r["results"][a]["status"] for a in gate.AXES},
        "all_material_evidence_retained":True,"claims_supported":True,
        "reviewed_digest":gate.result_digest(r),"receipt":asset(root,"final_receipt.txt",b"synthetic final review")}
    return r

def test_exact_binding(tmp_path):
    r=fixture(tmp_path)
    assert gate.validate(tmp_path,r,r["main"],r["supplement"],expected_plan=r["plan"],bind_package=True)==gate.result_digest(r)
    assert gate.validate_plan(tmp_path,json.loads((tmp_path/r["plan"]["path"]).read_text()))
    assert gate.validate(tmp_path,r)
    with pytest.raises(ValueError,match="supplement differs"):
        gate.validate(tmp_path,r,r["main"],None,bind_package=True)
    with pytest.raises(ValueError,match="differs from locked plan"):
        gate.validate(tmp_path,r,expected_plan={"path":"other"})
    with pytest.raises(ValueError,match="main differs"):
        gate.validate(tmp_path,r,{"path":"other"})

@pytest.mark.parametrize("mutation,match",[
    ("unresolved","unresolved"),("missing_axis","all evidence-readiness result axes"),
    ("empty_evidence","actual evidence"),("manuscript_only","distinct source evidence"),
    ("stale_source","stale artifact"),("self_review","independent final"),
    ("reused_execution","independent final"),("reused_receipt","distinct final"),
    ("missing_review_axis","every evidence axis"),("hidden_evidence","full material evidence"),
    ("changed_claim","claim coverage"),("stale_digest","stale evidence-readiness"),
    ("pending","pending"),("not_applicable_core","unresolved"),
])
def test_result_rejections(tmp_path,mutation,match):
    r=fixture(tmp_path)
    a=gate.AXES[0]; row=r["results"][a]
    if mutation=="unresolved":row["status"]="unresolved"
    elif mutation=="missing_axis":r["results"].pop(a)
    elif mutation=="empty_evidence":row["evidence"]=[]
    elif mutation=="manuscript_only":row["evidence"]=[r["main"]]
    elif mutation=="stale_source":(tmp_path/row["evidence"][0]["path"]).write_bytes(b"changed")
    elif mutation=="self_review":r["review"]["reviewer_id"]="author"
    elif mutation=="reused_execution":r["review"]["execution_id"]="plan"
    elif mutation=="reused_receipt":r["review"]["receipt"]=row["evidence"][0]
    elif mutation=="missing_review_axis":r["review"]["axis_decisions"].pop(a)
    elif mutation=="hidden_evidence":r["review"]["all_material_evidence_retained"]=False
    elif mutation=="changed_claim":r["claim_ids"]=["different"]
    elif mutation=="stale_digest":row["finding"]="changed"
    elif mutation=="pending":r["status"]="pending"
    elif mutation=="not_applicable_core":row["status"]="not_applicable"
    with pytest.raises(ValueError,match=match):gate.validate(tmp_path,r)

@pytest.mark.parametrize("mutation,match",[
    ("waive_core","cannot be waived"),("missing_axis","all evidence-readiness axes"),
    ("after_outcomes","prospectively locked"),("self_plan","independent prospective"),
    ("changed_rule","prospectively locked"),("missing_receipt","artifact not found"),
])
def test_prospective_plan_rejections(tmp_path,mutation,match):
    r=fixture(tmp_path);plan=json.loads((tmp_path/r["plan"]["path"]).read_text())
    if mutation=="waive_core":plan["axes"][gate.AXES[0]]["applicable"]=False
    elif mutation=="missing_axis":plan["axes"].pop(gate.AXES[0])
    elif mutation=="after_outcomes":plan["lock"]["before_outcome_access"]=False
    elif mutation=="self_plan":plan["lock"]["reviewer_id"]="author"
    elif mutation=="changed_rule":plan["decision_rule"]="different"
    elif mutation=="missing_receipt":(tmp_path/plan["lock"]["receipt"]["path"]).unlink()
    with pytest.raises(ValueError,match=match):gate.validate_plan(tmp_path,plan)

def test_mirrored_skill_and_contract():
    root=Path(__file__).resolve().parents[1]
    for rel in ("SKILL.md","references/evidence-readiness.md"):
        original=(root/"skills/evidence-readiness"/rel).read_bytes()
        for mirror in (".agents",".claude"):
            assert original==(root/mirror/"skills/evidence-readiness"/rel).read_bytes()
