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
    return {"schema":3,"manuscript":artifact(root,"paper/demo.pdf",b"synthetic test PDF placeholder"),
            "review":{"mode":"independent_agent","reviewer":"toy reviewer","round":1,"inspected_compiled_pdf":True},
            "figures":[{"id":"fig1","role":"main_pipeline",
                        "source":artifact(root,"paper/fig1.svg",b"synthetic editable placeholder"),
                        "render":artifact(root,"paper/fig1.png",b"synthetic preview placeholder"),
                        "reviewed_width_mm":85,"paper_page":1,"inspected_at_final_size":True,
                        "scores":{"clarity":4,"composition":5,"consistency":4,"professional_polish":5},
                        "checks":{k:True for k in gate.CHECKS},
                        "authoring":{"skill_status":"used","skill_required":True,
                                     "skill_name":"toy architecture skill","render_method":"toy renderer"},
                        "design_alternatives":[artifact(root,"paper/design-a.svg",b"toy layout A"),
                                               artifact(root,"paper/design-b.svg",b"toy layout B")],
                        "selected_design":"paper/design-a.svg",
                        "main_checks":{k:True for k in gate.MAIN_CHECKS},
                        "comparison":{"blind_to_producer_preference":True,"notes":"Toy comparison only.",
                                      "reference":None,"no_reference_reason":"No prior reference for toy."},
                        "example_review":{"applicable":True,"real_sample_required":True,
                                          "aesthetic_score":5,"task_relevant":True,
                                          "truthful_representation":True,"reviewer_notes":"Toy fixture only.",
                                          "assets":[dict(artifact(root,"paper/sample.png",b"synthetic fixture"),
                                                         kind="real",origin="synthetic unit-test input",
                                                         license_or_permission="test fixture only",
                                                         description="Synthetic unit-test placeholder; not a real image.",
                                                         permission_confirmed=True)]},
                        "blockers":[],"notes":"Synthetic fixture only: demonstrates required records, not real review."}]}

def test_valid_record(tmp_path):
    assert gate.validate(tmp_path,reviewed(tmp_path))==1

@pytest.mark.parametrize(("scenario","message"),[
    ("missing-main","main_pipeline"),("self-review","independent"),("poor-style","rubric"),
    ("bad-check","technical check"),("blocker","blockers"),("no-inspection","final-size"),
    ("stale-render","stale artifact hash"),("stale-paper","stale artifact hash"),
    ("escaped-path","relative"),("no-figure","no figures"),("duplicate","unique"),
    ("missing-notes","notes"),("ordinary-main","excellent"),("legacy","schema 3"),
    ("missing-authoring","workflow"),("required-skill-skipped","required architecture skill"),
    ("wrong-editable-format","required editable source format"),
    ("missing-alternatives","two rendered"),("duplicate-alternatives","distinct"),
    ("stale-alternative","stale artifact hash"),("wrong-selection","selected design"),
    ("table-substitute","visual comparison"),("user-rejection","user-feedback"),
    ("biased-review","producer preference"),("reference-missing","reference availability"),
    ("reference-failed","reference visual quality"),
    ("no-example-review","example visual review"),("bad-example-style","example visual aesthetics"),
    ("toy-only","real sample required"),("no-provenance","provenance and license"),
    ("no-permission","permission not confirmed"),("not-relevant","task relevance or truthfulness"),
    ("misleading-example","task relevance or truthfulness"),("no-example-critique","criticism"),
    ("stale-example","stale artifact hash"),("waive-real-example","real sample cannot be excluded"),
    ("no-example-reason","justification")])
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
    elif scenario=="ordinary-main":f["scores"]["composition"]=4
    elif scenario=="legacy":d["schema"]=1
    elif scenario=="missing-authoring":del f["authoring"]
    elif scenario=="required-skill-skipped":f["authoring"]["skill_status"]="unavailable"
    elif scenario=="wrong-editable-format":f["authoring"]["required_source_suffix"]=".drawio"
    elif scenario=="missing-alternatives":f["design_alternatives"].pop()
    elif scenario=="duplicate-alternatives":
        f["design_alternatives"][1]=artifact(tmp_path,"paper/design-b.svg",b"toy layout A")
    elif scenario=="stale-alternative":(tmp_path/"paper/design-a.svg").write_bytes(b"changed")
    elif scenario=="wrong-selection":f["selected_design"]="paper/other.svg"
    elif scenario=="table-substitute":f["main_checks"]["diagram_not_table_substitute"]=False
    elif scenario=="user-rejection":f["main_checks"]["user_feedback_resolved"]=False
    elif scenario=="biased-review":f["comparison"]["blind_to_producer_preference"]=False
    elif scenario=="reference-missing":f["comparison"]["no_reference_reason"]=""
    elif scenario=="reference-failed":
        f["comparison"]["reference"]=artifact(tmp_path,"paper/reference.svg",b"toy prior reference")
        f["comparison"]["matches_reference_quality"]=False
    elif scenario=="no-example-review":del f["example_review"]
    elif scenario=="bad-example-style":f["example_review"]["aesthetic_score"]=4
    elif scenario=="toy-only":f["example_review"]["assets"][0]["kind"]="illustration"
    elif scenario=="no-provenance":f["example_review"]["assets"][0]["license_or_permission"]=""
    elif scenario=="no-permission":f["example_review"]["assets"][0]["permission_confirmed"]=False
    elif scenario=="not-relevant":f["example_review"]["task_relevant"]=False
    elif scenario=="misleading-example":f["example_review"]["truthful_representation"]=False
    elif scenario=="no-example-critique":f["example_review"]["reviewer_notes"]=""
    elif scenario=="stale-example":(tmp_path/"paper/sample.png").write_bytes(b"changed")
    elif scenario=="waive-real-example":f["example_review"]["applicable"]=False
    elif scenario=="no-example-reason":
        f["example_review"]["applicable"]=False
        f["example_review"]["real_sample_required"]=False
    with pytest.raises(ValueError,match=message):gate.validate(tmp_path,d)

def test_no_example_for_abstract_paper(tmp_path):
    d=reviewed(tmp_path)
    d["figures"][0]["example_review"]={"applicable":False,"real_sample_required":False,
                                      "not_applicable_reason":"Toy abstract-theory fixture; no input example."}
    assert gate.validate(tmp_path,d)==1

def test_template_not_passed(tmp_path):
    with pytest.raises(ValueError):gate.validate(tmp_path,gate.template())


def test_designated_plot_missing_receipt_is_blocked(tmp_path):
    from test_plot_execution import fixture
    d=reviewed(tmp_path); plot=fixture(tmp_path)
    # Supply unrelated visual checks; gate must fail on missing execution evidence first.
    plot['authoring']={'executable_helper_required':True,'skill_name':'synthetic helper'}
    del plot['plot_execution']
    d['figures'].append(plot)
    with pytest.raises(ValueError,match='required plotting execution record missing'):
        gate.validate(tmp_path,d)


def test_designated_plot_and_visual_checks_both_required(tmp_path):
    from test_plot_execution import fixture
    d=reviewed(tmp_path); plot=fixture(tmp_path)
    plot.update(reviewed_width_mm=85,paper_page=2,inspected_at_final_size=True,
                scores={k:4 for k in gate.RUBRIC},checks={k:True for k in gate.CHECKS},
                blockers=[],notes='Synthetic visual review fixture only.')
    d['figures'].append(plot)
    assert gate.validate(tmp_path,d)==2
    plot['scores']['professional_polish']=3
    with pytest.raises(ValueError, match='rubric'):
        gate.validate(tmp_path,d)

def test_new_schema_requires_palette_review(tmp_path):
    import json
    from test_palette_review import fixture
    r = reviewed(tmp_path)
    r["schema"] = 4
    with pytest.raises(ValueError,match="palette review missing"):
        gate.validate(tmp_path,r)
    palette = fixture(tmp_path,r["manuscript"],r["figures"][0]["render"])
    r["palette_review"] = artifact(tmp_path,"palette_review.json",json.dumps(palette).encode())
    assert gate.validate(tmp_path,r)==1
    assert gate.template()["schema"]==5

def test_new_schema_rejects_mechanism_even_if_high_visual_scores(tmp_path):
    import json
    from test_palette_review import fixture as palette_fixture
    from test_mechanism_visual_review import fixture as mechanism_fixture
    r=reviewed(tmp_path);r["schema"]=5
    f=r["figures"][0]
    r["palette_review"]=artifact(tmp_path,"palette_review.json",json.dumps(palette_fixture(tmp_path,r["manuscript"],f["render"])).encode())
    with pytest.raises(ValueError,match="mechanism visual review missing"):
        gate.validate(tmp_path,r)
    m=mechanism_fixture(tmp_path,r["manuscript"],f["render"])
    r["mechanism_visual_review"]=artifact(tmp_path,"mechanism_review.json",json.dumps(m).encode())
    assert gate.validate(tmp_path,r)==1
    m["module_evidence"][1]["not_text_only"]=False
    r["mechanism_visual_review"]=artifact(tmp_path,"mechanism_review.json",json.dumps(m).encode())
    with pytest.raises(ValueError,match="text-only"):
        gate.validate(tmp_path,r)
