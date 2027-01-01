"""Verify declared manuscript identity and complete seed reporting records.

This validates consistency, not literature search adequacy, scientific quality,
raw-run completeness or independent reviewer identity.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import statistics
import zipfile
from pathlib import Path, PurePosixPath
from claim_review import artifact, nonempty, require

LOCATIONS=("title","abstract_first","intro_first","method_heading","figures","tables","supplement","metadata","code_arms")
CORE_LOCATIONS={"title","abstract_first","intro_first","method_heading"}
RUN_STATES={"completed","failed","not_completed"}

def digest(record):
    return hashlib.sha256(json.dumps({k:v for k,v in record.items() if k!="review"},
        sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")).hexdigest()

def fields(obj,keys,label):
    require(isinstance(obj,dict) and all(nonempty(obj.get(k)) for k in keys),f"{label}: missing required explanations")

def load(root,ref,label):
    return json.loads(artifact(root,ref,label).read_text(encoding="utf-8-sig"))

def finite(v):
    return type(v) in (int,float) and math.isfinite(v)

def unique_ids(values,label):
    require(isinstance(values,list) and bool(values) and all(nonempty(x) for x in values)
            and len(values)==len(set(values)),f"{label}: distinct nonempty IDs required")

def review_identity(root,record,main,supp):
    ident=record.get("identity")
    fields(ident,("title","paper_kind","scope","scope_basis"),"paper identity")
    require(ident["paper_kind"] in ("method","non_method"),"paper kind must be explicit")
    if ident["paper_kind"]=="non_method":
        fields(ident,("non_method_reason",),"non-method title exception")
        return
    fields(ident,("name","title_prefix","collision_resolution"),"method identity")
    names={ident["name"]}
    if ident.get("alias") is not None:
        require(nonempty(ident["alias"]),"method alias must be nonempty or absent")
        names.add(ident["alias"])
    require(ident["title_prefix"] in names and ident["title"].startswith(ident["title_prefix"]+": ")
            and bool(ident["title"][len(ident["title_prefix"])+2:].strip()),"method title must begin with canonical name or short alias, colon, and mechanism/task")
    queries=ident.get("collision_search")
    require(isinstance(queries,list) and bool(queries),"actual scholarly collision search evidence required")
    keys=set()
    for item in queries:
        fields(item,("query","source","checked_at","finding"),"name collision search")
        key=(item["query"].casefold(),item["source"].casefold())
        require(key not in keys,"duplicate name search")
        keys.add(key)
        artifact(root,item.get("receipt"),"actual scholarly name search receipt")
    for name in names:
        require(any(name.casefold() in item["query"].casefold() for item in queries),
                "canonical name and alias must each be searched")
    loc=ident.get("locations")
    require(isinstance(loc,dict) and set(loc)==set(LOCATIONS),"every identity location requires review")
    for k,row in loc.items():
        fields(row,("notes",),k)
        require(row.get("status") in ("checked","not_applicable"),f"{k}: unresolved name check")
        if k in CORE_LOCATIONS:
            require(row["status"]=="checked",f"{k}: core identity location cannot be waived")
        if row["status"]=="checked":
            require(row.get("observed_name") in names,f"{k}: inconsistent method name")
            fields(row,("location",),k)
            artifact(root,row.get("source"),f"{k} identity source")
    mapping=ident.get("code_arm_mapping")
    if loc["code_arms"]["status"]=="checked":
        require(isinstance(mapping,list) and bool(mapping),"actual raw code-arm mapping required")
        labels=set(); methods=0
        for item in mapping:
            fields(item,("raw_id","paper_label","meaning"),"raw code-arm identity")
            require(item["raw_id"] not in labels and item.get("role") in ("method","control"),
                    "unique raw arm ID and method/control role required")
            labels.add(item["raw_id"])
            if item["role"]=="method":
                methods+=1
                require(item["paper_label"] in names,"canonical method arm label mismatch")
        require(methods>0,"at least one named proposed method arm")
    else:
        require(not mapping,"code-arm mapping contradicts inapplicability")
    if supp is not None:
        require(loc["supplement"]["status"]=="checked","existing supplement requires name consistency review")

def read_rows(obj,label):
    require(isinstance(obj,list) and bool(obj),f"{label}: seed rows required")
    rows={}
    for row in obj:
        fields(row,("seed","notes"),label)
        require(row["seed"] not in rows and row.get("role") in ("predeclared","exploratory")
                and row.get("status") in RUN_STATES,f"{label}: unique seed, role and status required")
        if row["status"]=="completed":
            require(finite(row.get("value")),f"{label}: completed seed value required")
        else:
            require(row.get("value") is None,f"{label}: failed/uncompleted seed must not fabricate value")
        rows[row["seed"]]=row
    return rows

def reviewed_numeric(observed,actual,digits,label):
    require(finite(observed) and abs(observed-actual)<=0.5*10**(-digits)+1e-12,
            f"{label}: aggregate differs from all completed predeclared seed values")

def review_seed_groups(root,record,supp):
    seed=record.get("seeds")
    fields(seed,("rationale",),"seed reporting")
    require(type(seed.get("applicable")) is bool,"seed applicability required")
    groups=seed.get("groups")
    require(isinstance(groups,list),"seed groups required")
    if not seed["applicable"]:
        require(not groups,"seed groups contradict inapplicability")
        return
    require(bool(groups),"all randomized result groups required")
    require(supp is not None and supp.suffix.lower()==".zip","seed evidence requires actual supplement ZIP with per-seed rows")
    ids=set();members=set()
    with zipfile.ZipFile(supp) as z:
        for group in groups:
            fields(group,("id","metric","unit","split","arm","main_location","supplement_member","notes"),"seed group")
            require(group["id"] not in ids,"unique seed group ID required")
            ids.add(group["id"])
            plan=load(root,group.get("plan"),"predeclared seed protocol")
            require(isinstance(plan,dict),"seed plan record required")
            planned=plan.get("planned_seeds")
            unique_ids(planned,"predeclared seeds")
            rows=read_rows(load(root,group.get("raw_rows"),"complete original seed rows"),"raw seed rows")
            require({k for k,row in rows.items() if row["role"]=="predeclared"}==set(planned),
                    "raw rows must include every predeclared seed, including failures/incomplete")
            member=group["supplement_member"]
            path=PurePosixPath(member)
            require(not path.is_absolute() and path.as_posix()==member and ".." not in path.parts and
                    "\\" not in member and member not in members and z.namelist().count(member)==1,
                    "unique, existing supplemental seed member required")
            members.add(member)
            info=z.getinfo(member)
            require(info.file_size<=20_000_000,"supplemental seed evidence exceeds checker safety cap")
            shown=read_rows(json.loads(z.read(info).decode("utf-8-sig")),"supplement seed rows")
            require(rows==shown,"supplement must retain every seed, status, value and exploratory/adverse result")
            values=[rows[k]["value"] for k in planned if rows[k]["status"]=="completed"]
            n=len(values)
            summary=group.get("aggregate")
            require(isinstance(summary,dict) and type(summary.get("n")) is int and summary["n"]==n,
                    "main aggregate count differs from completed predeclared seeds")
            digits=summary.get("digits")
            require(type(digits) is int and 0<=digits<=12,"declared aggregate precision required")
            label=("no_completed_predeclared" if n==0 else "incomplete_predeclared" if n!=len(planned)
                   else "single_predeclared" if n==1 else "all_completed_predeclared")
            require(summary.get("label")==label,"single-seed or incomplete aggregate label incorrect")
            if n==0:
                require(summary.get("mean") is None,"no completed seed means no mean")
            else:
                reviewed_numeric(summary.get("mean"),statistics.mean(values),digits,"main mean")
            kind=summary.get("dispersion_kind")
            spread=summary.get("dispersion")
            if n<2:
                require(kind=="none" and spread is None,"one or no completed seed cannot estimate seed dispersion")
            elif kind=="sample_sd":
                reviewed_numeric(spread,statistics.stdev(values),digits,"sample SD")
            elif kind=="range":
                require(isinstance(spread,list) and len(spread)==2,"min/max seed range required")
                reviewed_numeric(spread[0],min(values),digits,"seed range minimum")
                reviewed_numeric(spread[1],max(values),digits,"seed range maximum")
            else:
                raise ValueError("multi-seed main result needs dispersion: sample SD or min/max range")

def validate(root,record,manuscript=None,supplement=None,*,bind_package=False):
    require(isinstance(record,dict) and type(record.get("schema")) is int and record["schema"]==1,
            "manuscript reporting schema 1 required")
    fields(record,("author_id",),"reporting record")
    require(record.get("status")=="cleared","manuscript reporting still pending")
    main=artifact(root,record.get("main"),"reporting main PDF")
    require(main.suffix.lower()==".pdf","actual manuscript PDF required")
    supp=artifact(root,record["supplement"],"reporting supplement") if record.get("supplement") is not None else None
    if manuscript is not None:
        require(record["main"]==manuscript,"reporting main differs from reviewed package")
    if bind_package:
        require(record.get("supplement")==supplement,"reporting supplement differs from reviewed package")
    review_identity(root,record,main,supp)
    review_seed_groups(root,record,supp)
    review=record.get("review")
    fields(review,("reviewer_id","execution_id","mode","notes","reviewed_digest"),"independent reporting review")
    require(review["mode"] in ("independent_agent","human") and review["reviewer_id"]!=record["author_id"],
            "independent reporting reviewer required")
    require(all(review.get(k) is True for k in ("identity_and_scope_checked","collision_and_mapping_checked",
        "actual_main_and_supplement_checked","all_runs_and_uncertainty_checked")),"independent title/seed review incomplete")
    rp=artifact(root,review.get("receipt"),"reporting review receipt")
    require(rp!=main and rp!=supp,"distinct actual independent review receipt required")
    require(review["reviewed_digest"]==digest(record),"stale manuscript reporting review")
    return digest(record)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("digest","check"))
    parser.add_argument("--root",required=True)
    parser.add_argument("--record",default="manuscript_reporting.json")
    args=parser.parse_args()
    try:
        root=Path(args.root).absolute()
        p=root/args.record
        require(root.is_dir() and p.resolve().is_relative_to(root.resolve()) and not p.is_symlink(),"private record required")
        obj=json.loads(p.read_text(encoding="utf-8-sig"))
        if args.action=="digest": print(digest(obj))
        else: print(validate(root,obj)); print("Record consistency only; not actual literature, science, or venue approval.")
    except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile) as exc:
        parser.exit(1,f"error: {exc}\n")
if __name__=="__main__": main()
