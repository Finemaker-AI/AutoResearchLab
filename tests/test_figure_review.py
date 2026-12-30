import copy
import hashlib
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import figure_review as gate

def artifact(root,path,content):
    f=root/path
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_bytes(content)
    return {"path":path,"sha256":hashlib.sha256(content).hexdigest()}

def reviewed(root):
    return {"schema":1,"manuscript":artifact(root,"paper/demo.pdf",b"synthetic test PDF placeholder"),
            "review":{"mode":"independent_agent","reviewer":"toy reviewer","round":1,"inspected_compiled_pdf":True},
            "figures":[{"id":"fig1","role":"main_pipeline",
                        "source":artifact(root,"paper/fig1.svg",b"synthetic editable placeholder"),
                        "render":artifact(root,"paper/fig1.png",b"synthetic preview placeholder"),
                        "reviewed_width_mm":85,"paper_page":1,"inspected_at_final_size":True,
                        "scores":{k:4 for k in gate.RUBRIC},"checks":{k:True for k in gate.CHECKS},
                        "blockers":[],"notes":"Synthetic fixture only: demonstrates required records, not real review."}]}

def test_valid_record(tmp_path):
    assert gate.validate(tmp_path,reviewed(tmp_path))==1

@pytest.mark.parametrize(("scenario","message"),[
    ("missing-main","main_pipeline"),("self-review","independent"),("poor-style","rubric"),
    ("bad-check","technical check"),("blocker","blockers"),("no-inspection","final-size"),
    ("stale-render","stale artifact hash"),("stale-paper","stale artifact hash"),
    ("escaped-path","relative"),("no-figure","no figures"),("duplicate","unique"),
    ("missing-notes","notes")])
def test_regression_failures(tmp_path,scenario,message):
    d=reviewed(tmp_path); f=d["figures"][0]
    if scenario=="missing-main": f["role"]="results"
    elif scenario=="self-review":d["review"]["mode"]="self_review"
    elif scenario=="poor-style":f["scores"]["professional_polish"]=3
    elif scenario=="bad-check":f["checks"]["no_overlap_or_clipping"]=False
    elif scenario=="blocker":f["blockers"]=["overlap"]
    elif scenario=="no-inspection":f["inspected_at_final_size"]=False
    elif scenario=="stale-render":(tmp_path/"paper/fig1.png").write_bytes(b"changed")
    elif scenario=="stale-paper":(tmp_path/"paper/demo.pdf").write_bytes(b"changed")
    elif scenario=="escaped-path":f["render"]["path"]="../other.png"
    elif scenario=="no-figure":d["figures"]=[]
    elif scenario=="duplicate":
        second=copy.deepcopy(f)
        second["role"]="results"
        d["figures"].append(second)
    elif scenario=="missing-notes":f["notes"]=""
    with pytest.raises(ValueError,match=message):gate.validate(tmp_path,d)

def test_template_not_passed(tmp_path):
    with pytest.raises(ValueError):gate.validate(tmp_path,gate.template())
