"""Check a recorded visual-review gate; does not inspect images or perform independent review."""
import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
from research import project
from plot_execution import validate_plot_execution

RUBRIC = ("clarity", "composition", "consistency", "professional_polish")
CHECKS = ("semantic_correctness", "final_size_legibility", "no_overlap_or_clipping",
          "contrast_and_grayscale", "data_and_caption_fidelity")
MODES = {"independent_agent", "human"}
MAIN_CHECKS = ("mechanism_first", "clear_visual_hierarchy", "diagram_not_table_substitute",
               "reviewed_alternatives", "user_feedback_resolved")

def require(ok, label):
    if not ok:
        raise ValueError(label)

def artifact(root, item, label):
    require(isinstance(item, dict), f"{label}: missing artifact record")
    name = item.get("path")
    require(isinstance(name, str) and bool(name) and "\\" not in name and ":" not in name,
            f"{label}: invalid relative path")
    rel = PurePosixPath(name)
    require(not rel.is_absolute() and all(c not in ("..", ".") for c in rel.parts)
            and name == rel.as_posix(), f"{label}: path must be normalized and relative")
    path = root.joinpath(*rel.parts)
    require(path.resolve().is_relative_to(root.resolve()), f"{label}: path escapes project")
    require(not any(p.is_symlink() for p in [path, *path.parents] if p.is_relative_to(root)),
            f"{label}: symlinks disallowed")
    require(path.is_file(), f"{label}: artifact missing")
    sha = item.get("sha256")
    require(isinstance(sha,str) and re.fullmatch(r"[0-9a-fA-F]{64}",sha) is not None,
            f"{label}: SHA-256 required")
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            h.update(block)
    require(h.hexdigest()==sha.lower(), f"{label}: stale artifact hash")
    return path

from palette_review import validate as validate_palette_review
from mechanism_visual_review import validate as validate_mechanism_review

def validate(root, rec):
    require(isinstance(rec,dict) and type(rec.get("schema")) is int and rec["schema"] in (3,4,5),
            "review schema 3, 4 or 5 required; do not invent historical fields")
    paper=artifact(root,rec.get("manuscript"),"manuscript")
    require(paper.suffix.lower()==".pdf","manuscript: compiled PDF required")
    review=rec.get("review")
    require(isinstance(review,dict),"missing review")
    require(review.get("mode") in MODES,"independent visual review or human review required")
    require(isinstance(review.get("reviewer"),str) and bool(review["reviewer"].strip()),
            "reviewer label required")
    require(type(review.get("round")) is int and review["round"]>=1,"review round required")
    require(review.get("inspected_compiled_pdf") is True,"final compiled PDF must be inspected")
    figures=rec.get("figures")
    require(isinstance(figures,list) and bool(figures),"no figures recorded")
    require(all(isinstance(f,dict) for f in figures),"invalid figure entries")
    require(sum(f.get("role")=="main_pipeline" for f in figures)==1,
            "exactly one main_pipeline (method or conceptual workflow) required")
    ids=set()
    for fig in figures:
        fid=fig.get("id")
        require(isinstance(fid,str) and bool(fid.strip()) and fid not in ids,
                "figure IDs must be nonempty and unique")
        ids.add(fid)
        require(isinstance(fig.get("role"),str) and bool(fig["role"].strip()),f"{fid}: role required")
        source=artifact(root,fig.get("source"),fid+" editable source")
        artifact(root,fig.get("render"),fid+" reviewed render")
        validate_plot_execution(root, fig, artifact)
        width=fig.get("reviewed_width_mm")
        require(type(width) in (int,float) and math.isfinite(width) and 0<width<=500,
                f"{fid}: actual reviewed width in mm required")
        require(type(fig.get("paper_page")) is int and fig["paper_page"]>=1,
                f"{fid}: page number required")
        require(fig.get("inspected_at_final_size") is True, f"{fid}: final-size visual inspection required")
        scores=fig.get("scores")
        require(isinstance(scores,dict) and all(type(scores.get(k)) is int and 4<=scores[k]<=5 for k in RUBRIC),
                f"{fid}: each visual rubric score must be 4 or 5")
        if fig["role"] == "main_pipeline":
            require(scores["composition"] == 5 and scores["professional_polish"] == 5,
                    f"{fid}: main pipeline composition and professional polish must be excellent (5)")
            workflow=fig.get("authoring")
            require(isinstance(workflow,dict),f"{fid}: authoring workflow required")
            status=workflow.get("skill_status")
            require(status in ("used","unavailable","not_applicable"),f"{fid}: skill status required")
            required=workflow.get("skill_required")
            require(type(required) is bool,f"{fid}: skill requirement must be explicit")
            require(not required or status=="used",f"{fid}: required architecture skill must be used")
            if status=="used":
                require(isinstance(workflow.get("skill_name"),str) and bool(workflow["skill_name"].strip()),
                        f"{fid}: used skill name required")
            else:
                require(isinstance(workflow.get("fallback_reason"),str) and bool(workflow["fallback_reason"].strip()),
                        f"{fid}: fallback rationale required")
            require(isinstance(workflow.get("render_method"),str) and bool(workflow["render_method"].strip()),
                    f"{fid}: actual render method required")
            suffix=workflow.get("required_source_suffix")
            if suffix is not None:
                require(isinstance(suffix,str) and re.fullmatch(r"\.[a-zA-Z0-9]+",suffix) is not None
                        and source.suffix.lower()==suffix.lower(),
                        f"{fid}: required editable source format not provided")
            variants=fig.get("design_alternatives")
            require(isinstance(variants,list) and len(variants)>=2,
                    f"{fid}: at least two rendered design alternatives required")
            variant_paths=[artifact(root,v,f"{fid} design alternative") for v in variants]
            require(len(set(variant_paths))==len(variants) and
                    len({v["sha256"].lower() for v in variants})==len(variants),
                    f"{fid}: design alternatives must be distinct artifacts and content")
            require(fig.get("selected_design") in [v["path"] for v in variants],
                    f"{fid}: selected design must be one of the alternatives")
            main_checks=fig.get("main_checks")
            require(isinstance(main_checks,dict) and all(main_checks.get(k) is True for k in MAIN_CHECKS),
                    f"{fid}: main pipeline visual comparison or user-feedback gate failed")
            comparison=fig.get("comparison")
            require(isinstance(comparison,dict) and comparison.get("blind_to_producer_preference") is True,
                    f"{fid}: independent comparison without producer preference required")
            require(isinstance(comparison.get("notes"),str) and bool(comparison["notes"].strip()),
                    f"{fid}: concrete comparison notes required")
            if comparison.get("reference") is not None:
                artifact(root,comparison["reference"],fid+" accepted visual reference")
                require(comparison.get("matches_reference_quality") is True,
                        f"{fid}: accepted reference visual quality not met")
            else:
                require(isinstance(comparison.get("no_reference_reason"),str) and
                        bool(comparison["no_reference_reason"].strip()),
                        f"{fid}: reference availability must be recorded")
            examples=fig.get("example_review")
            require(isinstance(examples,dict),f"{fid}: example visual review required")
            applicable=examples.get("applicable")
            real_required=examples.get("real_sample_required")
            require(type(applicable) is bool and type(real_required) is bool,
                    f"{fid}: example applicability and real sample requirement must be explicit")
            require(not real_required or applicable,f"{fid}: real sample cannot be excluded")
            if applicable:
                require(type(examples.get("aesthetic_score")) is int and examples["aesthetic_score"]==5,
                        f"{fid}: example visual aesthetics must be excellent (5)")
                require(examples.get("task_relevant") is True and examples.get("truthful_representation") is True,
                        f"{fid}: example task relevance or truthfulness failed")
                require(isinstance(examples.get("reviewer_notes"),str) and bool(examples["reviewer_notes"].strip()),
                        f"{fid}: concrete example visual criticism and selection notes required")
                assets=examples.get("assets")
                require(isinstance(assets,list) and bool(assets),f"{fid}: example assets required")
                asset_paths=[]
                for asset in assets:
                    asset_paths.append(artifact(root,asset,f"{fid} example asset"))
                    require(asset.get("kind") in ("real","illustration"),f"{fid}: example asset kind required")
                    require(all(isinstance(asset.get(k),str) and bool(asset[k].strip())
                                for k in ("origin","license_or_permission","description")),
                            f"{fid}: example asset provenance and license required")
                    require(asset.get("permission_confirmed") is True,
                            f"{fid}: example asset permission not confirmed")
                require(len(set(asset_paths))==len(asset_paths),f"{fid}: example assets must be distinct")
                require(not real_required or any(a["kind"]=="real" for a in assets),
                        f"{fid}: real sample required; toy-only illustration not acceptable")
            else:
                require(isinstance(examples.get("not_applicable_reason"),str) and
                        bool(examples["not_applicable_reason"].strip()),
                        f"{fid}: justification required for no representative visual example")
        checks=fig.get("checks")
        require(isinstance(checks,dict) and all(checks.get(k) is True for k in CHECKS),
                f"{fid}: a technical check is missing or failed")
        require(fig.get("blockers")==[],f"{fid}: unresolved blockers")
        require(isinstance(fig.get("notes"),str) and bool(fig["notes"].strip()),
                f"{fid}: specific reviewer notes required")
    palette = rec.get("palette_review")
    require(rec["schema"] == 3 or palette is not None, "required palette review missing")
    if palette is not None:
        path = artifact(root,palette,"palette review record")
        validate_palette_review(root,json.loads(path.read_text(encoding="utf-8-sig")),
                                rec["manuscript"],{f["id"]:f["render"] for f in figures})
    mechanism = rec.get("mechanism_visual_review")
    require(rec["schema"] != 5 or mechanism is not None, "required mechanism visual review missing")
    if mechanism is not None:
        path = artifact(root,mechanism,"mechanism visual review record")
        mrec=json.loads(path.read_text(encoding="utf-8-sig"))
        main_fig=next(f for f in figures if f["role"]=="main_pipeline")
        require(mrec.get("figure_id")==main_fig["id"],"mechanism figure ID differs from reviewed main figure")
        validate_mechanism_review(root,mrec,rec["manuscript"],main_fig["render"])
    return len(figures)

def template():
    return {"schema":5,"mechanism_visual_review":None,"manuscript":{"path":"","sha256":""},
            "review":{"mode":"unverified","reviewer":"","round":0,"inspected_compiled_pdf":False},
            "figures":[{"id":"fig1","role":"main_pipeline",
                        "source":{"path":"","sha256":""},"render":{"path":"","sha256":""},
                        "reviewed_width_mm":0,"paper_page":0,"inspected_at_final_size":False,
                        "scores":{k:0 for k in RUBRIC},"checks":{k:False for k in CHECKS},
                        "authoring":{"skill_status":"","skill_required":None,"skill_name":"",
                                     "fallback_reason":"","render_method":"","required_source_suffix":None},
                        "design_alternatives":[],"selected_design":"",
                        "main_checks":{k:False for k in MAIN_CHECKS},
                        "comparison":{"blind_to_producer_preference":False,"notes":"",
                                      "reference":None,"no_reference_reason":"",
                                      "matches_reference_quality":False},
                        "example_review":{"applicable":None,"real_sample_required":None,
                                          "assets":[],"aesthetic_score":0,"task_relevant":False,
                                          "truthful_representation":False,"reviewer_notes":"",
                                          "not_applicable_reason":""},
                        "blockers":["unreviewed"],"notes":""}]}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("init","check"))
    p.add_argument("slug")
    args=p.parse_args()
    try:
        root=project(args.slug)
        require(root.is_dir(),"project must be initialized")
        record=root/"figure_review.json"
        require(not record.is_symlink(),"review record symlink disallowed")
        if args.action=="init":
            with record.open("x",encoding="utf-8") as f:
                json.dump(template(),f,indent=2)
                f.write("\n")
            print("Created unreviewed figure_review.json; complete using actual reviewed artifacts")
        else:
            n=validate(root,json.loads(record.read_text(encoding="utf-8")))
            print(f"Record consistent: {n} figures. Human/agent assessments not independently verified by this checker.")
    except (OSError,ValueError) as exc:
        p.exit(1,f"figure gate: {exc}\n")

if __name__=="__main__":
    main()
