"""Reviewer-driven scientific evidence records; consistency only, not scientific approval."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from claim_review import artifact, nonempty, require

AXES = (
    "novelty_closest_prior", "strong_and_simple_comparators", "direct_mechanism",
    "matched_controls", "practical_cost_and_scope", "denominator_and_coverage",
    "independent_selection_and_generalization", "uncertainty_and_all_runs",
    "output_validity_and_failure_modes", "reproducibility",
)
REQUIRED = {"novelty_closest_prior", "strong_and_simple_comparators",
            "direct_mechanism", "practical_cost_and_scope", "reproducibility"}

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

def fields(obj, names, label):
    require(isinstance(obj, dict) and all(nonempty(obj.get(k)) for k in names),
            f"{label}: missing explanations")

def string_ids(values, label):
    require(isinstance(values, list) and bool(values) and all(nonempty(v) for v in values)
            and len(set(values)) == len(values), f"{label}: unique nonempty IDs required")

def plan_digest(plan):
    return digest({k:v for k,v in plan.items() if k != "lock"})

def result_digest(record):
    return digest({k:v for k,v in record.items() if k != "review"})

def validate_plan(root, plan):
    require(isinstance(plan, dict) and type(plan.get("schema")) is int and plan["schema"] == 1,
            "evidence-readiness plan schema 1 required")
    fields(plan, ("question", "contribution", "author_id", "scope", "decision_rule"),
           "evidence-readiness plan")
    string_ids(plan.get("claim_ids"), "planned central claims")
    axes=plan.get("axes")
    require(isinstance(axes,dict) and set(axes)==set(AXES), "all evidence-readiness axes required")
    for axis,row in axes.items():
        fields(row, ("rationale","required_evidence","pass_rule"), axis)
        require(type(row.get("applicable")) is bool, f"{axis}: applicability required")
        require(axis not in REQUIRED or row["applicable"], f"{axis}: core evidence axis cannot be waived")
    lock=plan.get("lock")
    fields(lock, ("reviewer_id","execution_id","notes","plan_digest"), "prospective plan review")
    require(lock.get("mode") in ("human","independent_agent") and lock["reviewer_id"]!=plan["author_id"],
            "independent prospective plan review required")
    require(lock.get("before_outcome_access") is True and lock["plan_digest"]==plan_digest(plan),
            "plan requires independent prospectively locked digest")
    artifact(root,lock.get("receipt"),"prospective plan review receipt")
    return plan

def validate(root, record, manuscript=None, supplement=None, *, expected_plan=None, bind_package=False):
    require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"]==1,
            "evidence-readiness schema 1 required")
    require(record.get("status")=="cleared", "evidence-readiness pending")
    if expected_plan is not None:
        require(record.get("plan")==expected_plan,"final evidence-readiness plan differs from locked plan")
    plan_path=artifact(root,record.get("plan"),"evidence-readiness locked plan")
    plan=validate_plan(root,json.loads(plan_path.read_text(encoding="utf-8-sig")))
    main=artifact(root,record.get("main"),"evidence-readiness main PDF")
    require(main.suffix.lower()==".pdf","evidence-readiness main PDF required")
    if manuscript is not None:
        require(record["main"]==manuscript,"evidence-readiness main differs from final package")
    supp=record.get("supplement")
    sp=artifact(root,supp,"evidence-readiness supplement") if supp is not None else None
    require(sp is None or (sp!=main and sp.suffix.lower() in (".zip",".pdf")), "distinct actual supplement required")
    if bind_package:
        require(supp==supplement,"evidence-readiness supplement differs from final package")
    string_ids(record.get("claim_ids"),"final central claims")
    require(set(record["claim_ids"])==set(plan["claim_ids"]),"claim coverage differs from plan; replan prospectively")
    rows=record.get("results")
    require(isinstance(rows,dict) and set(rows)==set(AXES),"all evidence-readiness result axes required")
    lock_path=artifact(root,plan["lock"]["receipt"],"prospective plan receipt")
    protected={plan_path,main,lock_path}
    if sp is not None: protected.add(sp)
    raw=set()
    for axis,row in rows.items():
        fields(row, ("finding","location","decision_explanation"), axis)
        expected="demonstrated" if plan["axes"][axis]["applicable"] else "not_applicable"
        require(row.get("status")==expected, f"{axis}: unresolved or unsupported evidence")
        refs=row.get("evidence")
        require(isinstance(refs,list) and bool(refs),f"{axis}: actual evidence or applicability justification receipt required")
        paths=[artifact(root,ref,f"{axis} evidence") for ref in refs]
        require(len(set(paths))==len(paths) and not protected.intersection(paths),
                f"{axis}: distinct source evidence needed, not manuscript/plan alone")
        raw.update(paths)
    review=record.get("review")
    fields(review,("reviewer_id","execution_id","notes","reviewed_digest"),"independent evidence review")
    require(review.get("mode") in ("human","independent_agent") and review["reviewer_id"]!=plan["author_id"]
            and review["execution_id"]!=plan["lock"]["execution_id"],"independent final evidence review required")
    checked=review.get("axis_decisions")
    require(isinstance(checked,dict) and set(checked)==set(AXES)
            and all(checked[a]==rows[a]["status"] for a in AXES),
            "independent review must resolve every evidence axis")
    require(review.get("all_material_evidence_retained") is True and review.get("claims_supported") is True,
            "independent reviewer must verify claims and full material evidence")
    rp=artifact(root,review.get("receipt"),"independent final evidence receipt")
    require(rp not in raw|protected,"distinct final evidence-review receipt required")
    require(review["reviewed_digest"]==result_digest(record),"stale evidence-readiness review")
    return result_digest(record)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("plan","plan-digest","digest","check"))
    parser.add_argument("--root",required=True)
    parser.add_argument("--record",required=True)
    args=parser.parse_args()
    try:
        root=Path(args.root).absolute()
        p=root/args.record
        require(root.is_dir() and p.resolve().is_relative_to(root.resolve()) and not p.is_symlink(),"private record required")
        obj=json.loads(p.read_text(encoding="utf-8-sig"))
        if args.action=="plan-digest": print(plan_digest(obj))
        elif args.action=="digest": print(result_digest(obj))
        elif args.action=="plan": validate_plan(root,obj); print("Plan record consistent; independently verify chronology and feasibility.")
        else: print(validate(root,obj)); print("Evidence record consistency only; not scientific or venue approval.")
    except (OSError,ValueError,KeyError,TypeError) as exc:
        parser.exit(1,f"error: {exc}\n")
if __name__=="__main__": main()
