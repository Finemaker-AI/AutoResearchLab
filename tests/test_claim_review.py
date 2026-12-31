import hashlib
import json
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import claim_review as gate

def asset(root,name,data):
    p=root/name
    p.write_bytes(data if isinstance(data,bytes) else data.encode())
    return {"path":name,"sha256":hashlib.sha256(p.read_bytes()).hexdigest()}

def fixture(root):
    text="Accuracy improved by 4.2 percentage points against linear baseline."
    c={"id":"abstract-result","kind":"quantitative","text":text,
       "source":asset(root,"abstract.tex",text+"\n"),"lines":[1,1],
       "facts":{"comparator":"linear-v1","split":"synthetic development",
                "metric":"accuracy difference","unit":"percentage points",
                "independent_unit":"synthetic source group","denominator":"100 groups",
                "uncertainty":"synthetic test CI", "values":"+4.2", "scope":"synthetic fixture only"},
       "evidence":[asset(root,"evidence.json",b"synthetic evidence")]}
    c["review"]={"mode":"independent_agent","reviewer":"synthetic reviewer",
                 "notes":"synthetic test only", "reviewed_digest":gate.claim_digest(c)}
    return {"schema":1,"manuscript":asset(root,"paper.pdf",b"synthetic PDF"),"claims":[c]}

def test_valid_and_candidate_digest(tmp_path):
    r=fixture(tmp_path)
    assert gate.validate(tmp_path,r,["abstract-result"])["abstract-result"]==r["claims"][0]["review"]["reviewed_digest"]
    del r["claims"][0]["review"]
    assert gate.validate(tmp_path,r,approvals=False)
    with pytest.raises(ValueError,match="independent evidence review"):
        gate.validate(tmp_path,r)

@pytest.mark.parametrize("case",["wording","comparator","source_stale","changed_evidence","scope",
                                  "missing_required","same_id","bad_span","bad_facts","paper",
                                  "narrative_without_evidence","self_review"])
def test_stale_or_invalid(tmp_path,case):
    r=fixture(tmp_path); c=r["claims"][0]; kwargs={}
    if case=="wording":
        # Exact same number, but stronger comparison is a different scientific claim.
        c["text"]=c["text"].replace("linear baseline","strongest tree baseline")
        c["source"]=asset(tmp_path,"abstract.tex",c["text"]+"\n")
    elif case=="comparator":c["facts"]["comparator"]="tree-v1"
    elif case=="source_stale":(tmp_path/"abstract.tex").write_text("changed")
    elif case=="changed_evidence":c["evidence"]=[asset(tmp_path,"evidence.json",b"new evidence")]
    elif case=="scope":c["facts"]["scope"]="new dataset"
    elif case=="missing_required":kwargs["required_ids"]=["caption-result"]
    elif case=="same_id":r["claims"].append(c.copy())
    elif case=="bad_span":c["lines"]=[2,2]
    elif case=="bad_facts":del c["facts"]["denominator"]
    elif case=="paper":kwargs["manuscript"]=asset(tmp_path,"other.pdf",b"new paper")
    elif case=="narrative_without_evidence":c["kind"]="narrative";c["evidence"]=[]
    elif case=="self_review":c["review"]["mode"]="self_review"
    with pytest.raises(ValueError):gate.validate(tmp_path,r,**kwargs)

def test_unrelated_edit_rebinds_source_without_inheriting_new_wording(tmp_path):
    r=fixture(tmp_path); c=r["claims"][0]
    c["source"]=asset(tmp_path,"abstract.tex","unrelated line\n"+c["text"]+"\n")
    c["lines"]=[2,2]
    assert gate.validate(tmp_path,r)
    # A substantive edit must be reviewed even when the raw numeric value stays fixed.
    c["text"]=c["text"].replace("linear baseline","strongest tree baseline")
    c["source"]=asset(tmp_path,"abstract.tex","unrelated line\n"+c["text"]+"\n")
    with pytest.raises(ValueError,match="stale claim"):
        gate.validate(tmp_path,r)
