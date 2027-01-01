"""Synthetic record/CLI tests; no claim of real reviews or scientific clearance."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import peer_review_revision as gate

def asset(root,name,content=None):
    p=root/name; p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(content if content is not None else ("synthetic fixture "+name).encode())
    return {"path":name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}

def fixture(root,final_main=None,final_supp=None):
    start={"main":asset(root,"review/draft.pdf"),"supplement":None}
    final={"main":final_main or asset(root,"review/revised.pdf"),"supplement":final_supp}
    snap=lambda s:{k:v["sha256"] if v else None for k,v in s.items()}
    reviewers=[]; rechecks=[]; responses=[]
    for i,role in enumerate(gate.ROLES,1):
        issue={"id":f"R{i}-1","severity":"major" if i==1 else "minor","location":f"Page {i}",
               "evidence":"Synthetic evidence locator", "requested_change":"Synthetic revision"}
        common={"role":role,"reviewer_id":f"r{i}","mode":"independent_agent","strengths":"Synthetic strengths",
                "weaknesses":"Synthetic weakness","confidence":"Fixture only","limitations":"Not real review",
                "workflow_prose_checked":True,"material_limits_checked":True}
        reviewers.append(dict(common,execution_id=f"initial-{i}",isolated_context=True,blind_first_round=True,
                              reviewed_digest=gate.digest(snap(start)),receipt=asset(root,f"review/initial{i}.txt"),issues=[issue]))
        responses.append({"issue_id":issue["id"],"action":"revised","response":"Synthetic response","change_location":f"Page {i}",
                          "evidence":[final["main"]]})
        rechecks.append(dict(common,execution_id=f"recheck-{i}",receipt=asset(root,f"review/recheck{i}.txt"),
                            decisions=[{"issue_id":issue["id"],"status":"resolved","evidence":"Synthetic changed page","reason":"Fixture"}],
                            new_issues=[]))
    ac={"actor_id":"ac","summary":"Synthetic synthesis","priorities":"Fixture","disagreements":"None in fixture",
        "issue_ids":[r["issue_id"] for r in responses],"reviewed_digest":gate.digest(reviewers),"receipt":asset(root,"review/ac.txt")}
    rev={"author_id":"author","snapshot":final,"diff":asset(root,"review/diff.txt"),
         "reviewed_digest":gate.digest({"reviews":reviewers,"ac":ac}),"no_unapproved_experiments":True,
         "all_material_evidence_retained":True,"responses":responses}
    for r in rechecks:r["reviewed_digest"]=gate.digest(rev)
    return {"schema":1,"status":"cleared","author_id":"author","ac_id":"ac","max_rounds":2,"rounds":[{"round":1,"draft":start,
            "reviews":reviewers,"ac":ac,"revision":rev,"rechecks":rechecks}],"pending_minor":[],"final_note":"Synthetic only"}

def update_digest(rec):
    r=rec["rounds"][0]
    r["ac"]["reviewed_digest"]=gate.digest(r["reviews"])
    r["revision"]["reviewed_digest"]=gate.digest({"reviews":r["reviews"],"ac":r["ac"]})
    for rr in r["rechecks"]:rr["reviewed_digest"]=gate.digest(r["revision"])

def test_cli_pending_and_valid(tmp_path):
    cmd=[sys.executable,gate.__file__]
    assert subprocess.run(cmd+["init","--root",str(tmp_path)],capture_output=True).returncode==0
    assert subprocess.run(cmd+["check","--root",str(tmp_path)],capture_output=True).returncode!=0
    assert subprocess.run(cmd+["init","--root",str(tmp_path)],capture_output=True).returncode!=0
    rec=fixture(tmp_path)
    (tmp_path/"peer_review_revision.json").write_text(json.dumps(rec),encoding="utf-8")
    assert gate.validate(tmp_path,rec)["rounds"]==1
    assert subprocess.run(cmd+["check","--root",str(tmp_path)],capture_output=True).returncode==0

@pytest.mark.parametrize("case,match",[
 ("pending","pending"),("missing_role","three specialist"),("self","repeated reviewer"),("dup_actor","repeated reviewer"),
 ("fake_mode","genuine independent"),("duplicate_receipt","distinct actual"),("not_blind","blind"),("context","isolated"),
 ("prose","transparent"),("unlisted_issue","cover every"),("missing_response","explicit author"),
 ("unsupported","preserve material"),("changed_bytes","stale artifact"),("stale","stale snapshot"),
 ("unresolved","unresolved critical"),("hidden_minor","minor issues"),("new_major","unresolved critical"),
 ("no_revision","did not change"),("bad_rounds","bounded"),("missing_recheck","three independent"),
 ("missing_decision","address each"),("new_duplicate","new issue ID"),("duplicate_execution","duplicate execution"),
 ("stale_final","differs from final manuscript"),("stale_supp","differs from final supplement")
])
def test_rejections(tmp_path,case,match):
    rec=fixture(tmp_path); r=rec["rounds"][0]; review=r["reviews"][0]; rev=r["revision"]; check=r["rechecks"][0]
    args={}
    if case=="pending":rec["status"]="pending"
    elif case=="missing_role":r["reviews"].pop()
    elif case=="self":review["reviewer_id"]="author"
    elif case=="dup_actor":r["reviews"][1]["reviewer_id"]=review["reviewer_id"]
    elif case=="fake_mode":review["mode"]="self"
    elif case=="duplicate_receipt":r["reviews"][1]["receipt"]=review["receipt"]
    elif case=="not_blind":review["blind_first_round"]=False
    elif case=="context":review["isolated_context"]=False
    elif case=="prose":review["workflow_prose_checked"]=False
    elif case=="unlisted_issue":r["ac"]["issue_ids"].pop()
    elif case=="missing_response":rev["responses"].pop()
    elif case=="unsupported":rev["all_material_evidence_retained"]=False
    elif case=="changed_bytes":(tmp_path/r["draft"]["main"]["path"]).write_bytes(b"changed")
    elif case=="stale":review["reviewed_digest"]="0"*64
    elif case=="unresolved":check["decisions"][0]["status"]="unresolved"
    elif case=="hidden_minor":r["rechecks"][1]["decisions"][0]["status"]="unresolved"
    elif case=="new_major":check["new_issues"]=[dict(review["issues"][0],id="NEW")]
    elif case=="no_revision":rev["snapshot"]=r["draft"]
    elif case=="bad_rounds":rec["max_rounds"]=4
    elif case=="missing_recheck":r["rechecks"].pop()
    elif case=="missing_decision":check["decisions"].pop()
    elif case=="new_duplicate":check["new_issues"]=[review["issues"][0]]
    elif case=="duplicate_execution":check["execution_id"]=review["execution_id"]
    elif case=="stale_final":args["manuscript"]=asset(tmp_path,"other.pdf")
    elif case=="stale_supp":args.update(supplement=asset(tmp_path,"other.zip"),bind_package=True)
    update_digest(rec)
    with pytest.raises(ValueError,match=match):
        gate.validate(tmp_path,rec,**args)

def test_minor_disclosure_and_exact_package(tmp_path):
    main=asset(tmp_path,"submission/main.pdf"); supp=asset(tmp_path,"submission/supplemental.zip")
    r=fixture(tmp_path,main,supp); r["rounds"][0]["rechecks"][1]["decisions"][0]["status"]="unresolved"
    r["pending_minor"]=["R2-1"]
    assert gate.validate(tmp_path,r,main,supp,bind_package=True)["pending_minor"]==["R2-1"]

def test_carry_cannot_disappear(tmp_path):
    import copy
    r=fixture(tmp_path); a=r["rounds"][0]; a["rechecks"][0]["decisions"][0]["status"]="unresolved"
    b=copy.deepcopy(a);b["round"]=2;b["draft"]=a["revision"]["snapshot"]
    snap={k:v["sha256"] if v else None for k,v in b["draft"].items()}
    for review in b["reviews"]: review["issues"]=[]
    for i,x in enumerate(b["reviews"]):
        x["execution_id"]=f"second-{i}";x["receipt"]=asset(tmp_path,f"review/second{i}.txt");x["reviewed_digest"]=gate.digest(snap)
    r["rounds"].append(b)
    with pytest.raises(ValueError,match="unresolved issues disappeared"):
        gate.validate(tmp_path,r)


def test_second_round_resolves_preserved_issue(tmp_path):
    import copy
    r=fixture(tmp_path); a=r["rounds"][0]
    a["rechecks"][0]["decisions"][0]["status"]="unresolved"
    b=copy.deepcopy(a);b["round"]=2;b["draft"]=a["revision"]["snapshot"]
    snap={k:v["sha256"] if v else None for k,v in b["draft"].items()}
    for i,x in enumerate(b["reviews"]):
        x["execution_id"]=f"second-{i}";x["receipt"]=asset(tmp_path,f"review/second{i}.txt");x["reviewed_digest"]=gate.digest(snap)
        if i: x["issues"]=[]
    b["ac"]["issue_ids"]=["R1-1"];b["ac"]["receipt"]=asset(tmp_path,"review/ac-second.txt")
    b["ac"]["reviewed_digest"]=gate.digest(b["reviews"])
    rev=b["revision"];rev["snapshot"]={"main":asset(tmp_path,"review/revised-second.pdf"),"supplement":None}
    rev["diff"]=asset(tmp_path,"review/diff-second.txt");rev["responses"]=rev["responses"][:1]
    rev["reviewed_digest"]=gate.digest({"reviews":b["reviews"],"ac":b["ac"]})
    for i,x in enumerate(b["rechecks"]):
        x["execution_id"]=f"second-check-{i}";x["receipt"]=asset(tmp_path,f"review/check-second{i}.txt")
        x["reviewed_digest"]=gate.digest(rev)
        if i: x["decisions"]=[]
        else: x["decisions"][0]["status"]="resolved"
    r["rounds"].append(b)
    assert gate.validate(tmp_path,r)["rounds"]==2
