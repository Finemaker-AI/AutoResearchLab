import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import palette_review as gate


def asset(root, name, content):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return {"path":name, "sha256":hashlib.sha256(content).hexdigest()}


def plan():
    values = ("#184D3A", "#335B84", "#9F6436", "#A52B2B", "#FFFFFF", "#202020")
    return {"schema":1, "theme":"toy scene", "source_context":"synthetic test",
            "paper_wide_rationale":"test design, not a default", "accessibility_plan":"shape and labels",
            "roles":{r:{"hex":v,"meaning":r} for r,v in zip(gate.ROLES,values)},
            "entities":{"ours":{"role":"primary","cue":"solid circle"},
                        "baseline":{"role":"comparison","cue":"dashed triangle"}},
            "contrast_checks":[{"foreground":"#184D3A","background":"#FFFFFF",
                               "kind":"graphic","context":"essential mark"}],
            "visual_ids":["fig1","table1"]}


def fixture(root, manuscript=None, render=None):
    p = plan()
    rec = {"schema":1, "manuscript":manuscript or asset(root,"paper.pdf",b"synthetic PDF placeholder"),
           "plan":asset(root,"palette_plan.json",json.dumps(p).encode()),
           "visuals":[{"id":"fig1","render":render or asset(root,"fig1.png",b"test render"),"notes":"synthetic",
                       "mapping":[{"entity":"ours","hex":"#184D3A","cue":"solid circle"}]},
                      {"id":"table1","render":asset(root,"table1.png",b"test table"),"notes":"synthetic",
                       "mapping":[{"entity":"baseline","hex":"#335B84","cue":"dashed triangle"}]}],
           "unused_entities":{}}
    rec["review"] = {"mode":"independent_agent","reviewer":"synthetic fixture reviewer",
                     "notes":"test receipt only", "receipt":asset(root,"palette_receipt.txt",b"test only"),
                     "reviewed_digest":gate.digest(rec), **{k:True for k in gate.CHECKS}}
    return rec


def test_declared_plan_and_review(tmp_path):
    rec = fixture(tmp_path)
    assert gate.contrast("#000000","#FFFFFF")==21
    assert gate.validate(tmp_path,rec)==gate.digest(rec)
    path=tmp_path/"palette_review.json"; path.write_text(json.dumps(rec),encoding="utf-8")
    for action in ("plan","digest","check"):
        assert subprocess.run([sys.executable,gate.__file__,action,"--root",str(tmp_path)],
                              capture_output=True,text=True).returncode == 0


@pytest.mark.parametrize("case,match",[("invalid_hex","hex|color"),("contrast","contrast"),
    ("missing_role","roles"),("missing_cue","cue"),("color_change","unexplained"),
    ("cue_change","unexplained"),("missing_figure","cover"),("other_render","exact render"),
    ("stale_render","stale artifact"),("stale_plan","stale artifact"),
    ("stale_pdf","stale artifact"),("gray_fail","failed color"),("self","independent"),("stale_digest","stale palette")])
def test_reject(tmp_path,case,match):
    r=fixture(tmp_path)
    kwargs={}
    if case in ("invalid_hex","contrast","missing_role","missing_cue"):
        p=plan()
        if case=="invalid_hex":p["roles"]["primary"]["hex"]="green"
        elif case=="contrast":p["contrast_checks"][0]["foreground"]="#EEEEEE"
        elif case=="missing_role":del p["roles"]["negative"]
        elif case=="missing_cue":del p["entities"]["ours"]["cue"]
        r["plan"]=asset(tmp_path,"palette_plan.json",json.dumps(p).encode())
    elif case=="color_change":r["visuals"][0]["mapping"][0]["hex"]="#123456"
    elif case=="cue_change":r["visuals"][0]["mapping"][0]["cue"]="diamond"
    elif case=="missing_figure":r["visuals"].pop()
    elif case=="other_render":kwargs["required_visuals"]={"fig1":r["visuals"][1]["render"]}
    elif case=="stale_render":(tmp_path/r["visuals"][0]["render"]["path"]).write_bytes(b"bad")
    elif case=="stale_plan":(tmp_path/r["plan"]["path"]).write_bytes(b"bad")
    elif case=="stale_pdf":(tmp_path/r["manuscript"]["path"]).write_bytes(b"bad")
    elif case=="gray_fail":r["review"]["grayscale_pdf"]=False
    elif case=="self":r["review"]["mode"]="self"
    elif case=="stale_digest":r["visuals"][0]["notes"]="new notes"
    with pytest.raises(ValueError,match=match): gate.validate(tmp_path,r,**kwargs)


def test_explained_local_variation(tmp_path):
    rec=fixture(tmp_path)
    rec["visuals"][0]["mapping"][0].update(hex="#245D31",cue="labeled circle",
        variation_reason="local illustration contrast",same_semantics=True)
    rec["review"]["reviewed_digest"]=gate.digest(rec)
    assert gate.validate(tmp_path,rec)==gate.digest(rec)
