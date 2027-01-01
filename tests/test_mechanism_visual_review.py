import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import mechanism_visual_review as gate

def asset(root,name,data):
    p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    return {"path":name,"sha256":hashlib.sha256(data).hexdigest()}

def plan():
    return {"schema":1,"figure_id":"fig1","visual_focus":"synthetic fixture focal object",
            "input":"test input","mechanism":"test transformation","output":"test output",
            "training_inference":"test-only distinction",
            "critical_modules":[{"id":"edit","scientific_role":"test edit","intended_visual_encoding":"contrasting test spans","encoding_type":"token_spans"},
                                {"id":"objective","scientific_role":"test objective","intended_visual_encoding":"test relationship","encoding_type":"math_diagram"}]}

def fixture(root,manuscript=None,render=None):
    r={"schema":1,"figure_id":"fig1","producer":"toy producer",
       "manuscript":manuscript or asset(root,"paper.pdf",b"synthetic PDF placeholder"),
       "render":render or asset(root,"figure.png",b"synthetic visual placeholder"),
       "plan":asset(root,"mechanism_plan.json",json.dumps(plan()).encode()),
       "figure_only_readout":{x:"synthetic unaided "+x for x in gate.ROLES},
       "comparison_notes":"synthetic test fixture, not a real visual judgment",
       "figure_only_receipt":asset(root,"first_readout.txt",b"synthetic unaided response"),
       "comparison_receipt":asset(root,"comparison.txt",b"synthetic comparison"),
       "module_evidence":[{"id":i,"region":"test panel","visual_evidence":"test visual cue",
                           "observed_change":"test role change","encoding_type":t,
                           **{k:True for k in gate.MODULE_CHECKS}} for i,t in (("edit","token_spans"),("objective","math_diagram"))]}
    r["review"]={"mode":"independent_agent","reviewer":"toy reviewer","notes":"test only",
                 "reviewed_render":r["render"],"blockers":[],"reviewed_digest":gate.digest(r),
                 **{k:True for k in gate.CHECKS}}
    return r

def test_plan_and_actual_cli(tmp_path):
    r=fixture(tmp_path)
    assert gate.validate(tmp_path,r)==gate.digest(r)
    (tmp_path/"mechanism_visual_review.json").write_text(json.dumps(r),encoding="utf-8")
    for action in ("plan","digest","check"):
        assert subprocess.run([sys.executable,gate.__file__,action,"--root",str(tmp_path)],
                              capture_output=True).returncode==0

@pytest.mark.parametrize("case,match",[
 ("no_modules","critical mechanism module"),("text_plan","substantive visual"),
 ("missing_module","missing critical"),("text_only","text-only"),("arrow_only","arrow-only"),
 ("wrong_semantics","failed mechanism"),("text_card","visually unexpressed"),("wrong_readout","figure-only readout failed"),
 ("context_leaked","figure-only readout failed"),("wrong_hash","reviewer figure hash"),
 ("stale_render","stale artifact"),("other_final","differs from final figure"),("other_plan","differs from declared"),
 ("self","independent"),("same_reviewer","self-review"),("no_receipt","missing artifact"),("reuse_receipt","separate genuine"),
 ("blocker","unresolved"),("stale_digest","stale mechanism"),("stale_first","stale artifact"),("empty_receipt","empty visual or review evidence")])
def test_reject(tmp_path,case,match):
    r=fixture(tmp_path);kwargs={}
    if case in ("no_modules","text_plan"):
        p=plan()
        if case=="no_modules":p["critical_modules"]=[]
        else:p["critical_modules"][0]["encoding_type"]="text_only"
        r["plan"]=asset(tmp_path,"mechanism_plan.json",json.dumps(p).encode())
    elif case=="missing_module":r["module_evidence"].pop()
    elif case=="text_only":r["module_evidence"][0]["not_text_only"]=False
    elif case=="arrow_only":r["module_evidence"][0]["not_arrow_only"]=False
    elif case=="wrong_semantics":r["module_evidence"][0]["semantically_accurate"]=False
    elif case=="text_card":r["module_evidence"][0]["encoding_type"]="text_only"
    elif case=="wrong_readout":r["review"]["accurate_readout"]=False
    elif case=="context_leaked":r["review"]["blind_to_expected_explanation"]=False
    elif case=="wrong_hash":r["review"]["reviewed_render"]=asset(tmp_path,"other.png",b"different image")
    elif case=="stale_render":(tmp_path/r["render"]["path"]).write_bytes(b"changed")
    elif case=="other_final":kwargs["render"]=asset(tmp_path,"other.png",b"different image")
    elif case=="other_plan":kwargs["plan_artifact"]=asset(tmp_path,"another_plan.json",b"{}")
    elif case=="self":r["review"]["mode"]="self"
    elif case=="same_reviewer":r["review"]["reviewer"]=r["producer"]
    elif case=="no_receipt":del r["figure_only_receipt"]
    elif case=="reuse_receipt":r["comparison_receipt"]=r["figure_only_receipt"]
    elif case=="blocker":r["review"]["blockers"]=["objective invisible"]
    elif case=="stale_digest":r["comparison_notes"]="new comparison"
    elif case=="stale_first":(tmp_path/r["figure_only_receipt"]["path"]).write_bytes(b"changed")
    elif case=="empty_receipt":r["figure_only_receipt"]=asset(tmp_path,"first_readout.txt",b"")
    with pytest.raises(ValueError,match=match):gate.validate(tmp_path,r,**kwargs)
