"""Check a real main-figure mechanism plan and blinded visual-review receipts.

Judgment of the image remains with a visually capable independent reviewer.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
from claim_review import artifact, nonempty, require

ROLES=("input","mechanism","output","training_inference")
ENCODINGS=("image","shape","token_spans","symbol","math_diagram","comparison","plot","hybrid","other")
CHECKS=("figure_only","blind_to_expected_explanation","actual_final_render",
        "accurate_readout","all_critical_modules_visually_expressed","no_text_or_arrow_only_dependency")
MODULE_CHECKS=("semantically_accurate","not_text_only","not_arrow_only")

def fields(obj,names,label):
    require(isinstance(obj,dict) and all(nonempty(obj.get(k)) for k in names),
            f"{label}: explicit explanation required")

def validate_plan(plan):
    require(isinstance(plan,dict) and type(plan.get("schema")) is int and plan["schema"]==1,
            "mechanism plan schema 1 required")
    fields(plan,("figure_id","visual_focus")+ROLES,"mechanism plan")
    modules=plan.get("critical_modules")
    require(isinstance(modules,list) and bool(modules),"critical mechanism module inventory required")
    ids={}
    for m in modules:
        fields(m,("id","scientific_role","intended_visual_encoding"),"critical module")
        require(m["id"] not in ids,"duplicate critical module")
        require(m.get("encoding_type") in ENCODINGS,"critical module must have a substantive visual encoding, not a text card")
        ids[m["id"]]=m
    return ids

def digest(record):
    payload={k:v for k,v in record.items() if k!="review"}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,
                    separators=(",",":"),allow_nan=False).encode()).hexdigest()

def validate(root,record,manuscript=None,render=None,plan_artifact=None,*,approvals=True):
    require(isinstance(record,dict) and type(record.get("schema")) is int and record["schema"]==1,
            "mechanism visual review schema 1 required")
    pdf=artifact(root,record.get("manuscript"),"mechanism-reviewed manuscript")
    require(pdf.suffix.lower()==".pdf","compiled final manuscript PDF required")
    if manuscript is not None:require(record["manuscript"]==manuscript,"mechanism manuscript differs from final PDF")
    fig=artifact(root,record.get("render"),"mechanism final figure render")
    require(fig!=pdf and fig.suffix.lower() in (".pdf",".png",".svg",".jpg",".jpeg"),
            "distinct actual visual main-figure render required")
    if render is not None:require(record["render"]==render,"mechanism reviewed render differs from final figure")
    p=artifact(root,record.get("plan"),"mechanism design plan")
    if plan_artifact is not None:require(record["plan"]==plan_artifact,"mechanism plan differs from declared figure design plan")
    plan=json.loads(p.read_text(encoding="utf-8-sig"));modules=validate_plan(plan)
    require(record.get("figure_id")==plan["figure_id"],"mechanism figure ID differs from plan")
    readout=record.get("figure_only_readout")
    fields(readout,ROLES,"unaided independent figure-only readout")
    fields(record,("comparison_notes","producer"),"comparison of unaided readout to scientific mechanism")
    evidence=record.get("module_evidence")
    require(isinstance(evidence,list) and bool(evidence),"per-module visual evidence required")
    seen=set()
    for m in evidence:
        fields(m,("id","region","visual_evidence","observed_change"),"module visual evidence")
        require(m["id"] in modules and m["id"] not in seen,"unknown or duplicate critical module")
        seen.add(m["id"])
        require(m.get("encoding_type") in ENCODINGS,"critical module visually unexpressed: text card is not a visual encoding")
        require(all(m.get(k) is True for k in MODULE_CHECKS),"critical module failed mechanism semantics, text-only or arrow-only review")
    require(seen==set(modules),"missing critical mechanism module review")
    unaided=artifact(root,record.get("figure_only_receipt"),"unaided figure-only reviewer response")
    final=artifact(root,record.get("comparison_receipt"),"mechanism comparison/review receipt")
    require(all(x.stat().st_size>0 for x in (pdf,fig,unaided,final)),"empty visual or review evidence")
    require(len({pdf,fig,p,unaided,final})==5 and record["figure_only_receipt"]["sha256"]!=record["comparison_receipt"]["sha256"],
            "separate genuine unaided and final review receipts required")
    value=digest(record)
    if approvals:
        review=record.get("review")
        fields(review,("mode","reviewer","notes","reviewed_digest"),"independent mechanism figure review")
        require(review["mode"] in ("human","independent_agent") and review["reviewer"].strip().casefold()!=record["producer"].strip().casefold(),
                "independent figure-only review required, not producer self-review")
        require(review.get("reviewed_render")==record["render"],"reviewer figure hash differs from actual final render")
        require(all(review.get(k) is True for k in CHECKS),"figure-only readout failed or a mechanism depends on text/arrows alone")
        require(review.get("blockers")==[],"unresolved mechanism visual blockers")
        require(review["reviewed_digest"]==value,"stale mechanism visual review")
    return value

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("plan","digest","check"))
    parser.add_argument("--root",required=True);parser.add_argument("--record")
    args=parser.parse_args()
    try:
        root=Path(args.root).absolute();require(root.is_dir() and not root.is_symlink(),"private project root required")
        rel=PurePosixPath(args.record or ("mechanism_plan.json" if args.action=="plan" else "mechanism_visual_review.json"))
        require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in str(rel) and ":" not in str(rel),"relative record required")
        p=root.joinpath(*rel.parts);require(p.resolve().is_relative_to(root.resolve()) and not p.is_symlink(),"invalid record path")
        record=json.loads(p.read_text(encoding="utf-8-sig"))
        if args.action=="plan":
            validate_plan(record);print("Mechanism plan consistent; visual encoding remains to be independently judged.")
        else:
            result=validate(root,record,approvals=args.action=="check")
            print(result if args.action=="digest" else "Mechanism visual review record consistent; actual independent review still required.")
    except (OSError,ValueError,KeyError,TypeError) as exc:parser.exit(1,f"error: {exc}\n")
if __name__=="__main__":main()
