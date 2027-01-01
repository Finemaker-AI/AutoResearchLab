"""Synthetic reporting fixtures; they are not scholarly searches or experiments."""
import hashlib
import json
import statistics
import zipfile
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import manuscript_reporting as gate

def asset(root,name,data):
    f=root/name; f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(data)
    return {"path":name,"sha256":hashlib.sha256(data).hexdigest()}

def pack(root,rows):
    path=root/"report_supplement.zip"
    with zipfile.ZipFile(path,"w") as z:z.writestr("seeds/group.json",json.dumps(rows))
    return {"path":path.name,"sha256":hashlib.sha256(path.read_bytes()).hexdigest()}

def fixture(root,main=None,supp=None,seed_applicable=True):
    source=asset(root,"title_source.txt",b"ToyMethod: Synthetic demonstration.")
    ident={"paper_kind":"method","title":"ToyMethod: Synthetic demonstration","scope":"toy fixture",
          "scope_basis":"no real scientific claim","name":"ToyMethod","alias":None,"title_prefix":"ToyMethod",
          "collision_resolution":"synthetic fixture, not literature search",
          "collision_search":[{"query":"ToyMethod","source":"fixture scholarly source","checked_at":"2026-01-01",
             "finding":"synthetic","receipt":asset(root,"toy_search.txt",b"synthetic search")}],
          "locations":{name:{"status":"checked","notes":"synthetic","observed_name":"ToyMethod",
                     "location":name,"source":source} for name in gate.LOCATIONS},
          "code_arm_mapping":[{"raw_id":"toy_arm","paper_label":"ToyMethod","meaning":"synthetic marker","role":"method"}]}
    rows=[{"seed":"1","role":"predeclared","status":"completed","value":1.0,"notes":"toy"},
          {"seed":"2","role":"predeclared","status":"completed","value":3.0,"notes":"toy adverse"},
          {"seed":"3","role":"exploratory","status":"completed","value":9.0,"notes":"toy exploratory"},
          {"seed":"4","role":"exploratory","status":"failed","value":None,"notes":"toy failure"}]
    group={"id":"toy","metric":"toy","unit":"toy","split":"toy","arm":"toy_arm","notes":"test only",
           "main_location":"table toy","supplement_member":"seeds/group.json",
           "plan":asset(root,"toy_plan.json",json.dumps({"planned_seeds":["1","2"]}).encode()),
           "raw_rows":asset(root,"toy_rows.json",json.dumps(rows).encode()),
           "aggregate":{"n":2,"label":"all_completed_predeclared","digits":5,"mean":2.0,
                        "dispersion_kind":"sample_sd","dispersion":statistics.stdev([1.,3.])}}
    r={"schema":1,"status":"cleared","author_id":"author","identity":ident,
       "main":main or asset(root,"report_main.pdf",b"synthetic pdf"),
       "supplement":supp if supp is not None else pack(root,rows),
       "seeds":{"applicable":seed_applicable,"rationale":"toy fixture only","groups":[group] if seed_applicable else []}}
    r["review"]={"reviewer_id":"independent reviewer","execution_id":"toy","mode":"independent_agent","notes":"fixture",
        "identity_and_scope_checked":True,"collision_and_mapping_checked":True,"actual_main_and_supplement_checked":True,
        "all_runs_and_uncertainty_checked":True,"reviewed_digest":gate.digest(r),
        "receipt":asset(root,"report_review.txt",b"synthetic review")}
    return r

def test_complete_seed_mean_and_identity(tmp_path):
    r=fixture(tmp_path)
    assert gate.validate(tmp_path,r,r["main"],r["supplement"],bind_package=True)==gate.digest(r)

@pytest.mark.parametrize("case,match",[
 ("title","method title"),("collision","collision search"),("alias","must each be searched"),
 ("intro","inconsistent method name"),("missing_scope","missing required"),("mapping","canonical method arm"),
 ("missing_seed","include every predeclared seed"),("omit_adverse","retain every seed"),
 ("best_seed","aggregate differs"),("false_fixed","label incorrect"),("no_sd","dispersion"),
 ("invalid_sd","aggregate differs"),("not_count","aggregate count"),("wrong_receipt","distinct actual"),
 ("self","independent reporting reviewer"),("stale","stale manuscript"),("incomplete_review","review incomplete"),
])
def test_reject_reporting(tmp_path,case,match):
    r=fixture(tmp_path);idn=r["identity"];group=r["seeds"]["groups"][0];a=group["aggregate"]
    if case=="title":idn["title"]="A synthetic method"
    elif case=="collision":idn["collision_search"]=[]
    elif case=="alias":idn["alias"]="UnsearchedAlias"
    elif case=="intro":idn["locations"]["intro_first"]["observed_name"]="Different"
    elif case=="missing_scope":idn.pop("scope")
    elif case=="mapping":idn["code_arm_mapping"][0]["paper_label"]="Other"
    elif case=="missing_seed":
        rows=json.loads((tmp_path/group["raw_rows"]["path"]).read_text());rows.pop(1)
        group["raw_rows"]=asset(tmp_path,"toy_rows.json",json.dumps(rows).encode())
    elif case=="omit_adverse":
        rows=json.loads((tmp_path/group["raw_rows"]["path"]).read_text());rows.pop(1)
        r["supplement"]=pack(tmp_path,rows)
    elif case=="best_seed":a["mean"]=3.0
    elif case=="false_fixed":a["label"]="single_predeclared"
    elif case=="no_sd":a["dispersion_kind"]="none";a["dispersion"]=None
    elif case=="invalid_sd":a["dispersion"]=0.0
    elif case=="not_count":a["n"]=1
    elif case=="wrong_receipt":r["review"]["receipt"]=r["main"]
    elif case=="self":r["review"]["reviewer_id"]=r["author_id"]
    elif case=="stale":idn["scope"]="changed"
    elif case=="incomplete_review":r["review"]["all_runs_and_uncertainty_checked"]=False
    with pytest.raises(ValueError,match=match):gate.validate(tmp_path,r)

def test_single_seed_predeclared_and_incomplete_are_distinct(tmp_path):
    r=fixture(tmp_path);g=r["seeds"]["groups"][0]
    rows=json.loads((tmp_path/g["raw_rows"]["path"]).read_text())
    rows[1]["status"]="failed";rows[1]["value"]=None;rows[1]["notes"]="failed toy"
    g["raw_rows"]=asset(tmp_path,"toy_rows.json",json.dumps(rows).encode());r["supplement"]=pack(tmp_path,rows)
    g["aggregate"].update(n=1,label="incomplete_predeclared",mean=1.0,dispersion_kind="none",dispersion=None)
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)
    # A different genuinely predeclared single-seed experiment can be represented.
    rows.pop(1);g["plan"]=asset(tmp_path,"toy_plan.json",json.dumps({"planned_seeds":["1"]}).encode())
    g["raw_rows"]=asset(tmp_path,"toy_rows.json",json.dumps(rows).encode());r["supplement"]=pack(tmp_path,rows)
    g["aggregate"]["label"]="single_predeclared";r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)

def test_non_method_naming_and_non_stochastic_exception(tmp_path):
    r=fixture(tmp_path,seed_applicable=False)
    r["identity"]={"paper_kind":"non_method","title":"A synthetic survey","scope":"toy","scope_basis":"toy",
                   "non_method_reason":"survey only"}
    r["review"]["reviewed_digest"]=gate.digest(r)
    assert gate.validate(tmp_path,r)
