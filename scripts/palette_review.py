"""Check a declared manuscript palette, visual coverage and independent review record."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from claim_review import artifact, nonempty, require

ROLES = ("primary", "comparison", "accent", "negative", "neutral_background", "neutral_text")
CHECKS = ("color_pdf", "grayscale_pdf", "color_vision", "semantic_consistency", "visual_readability")

def color(value):
    require(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value),
            "explicit #RRGGBB color required")
    return value.upper()

def luminance(value):
    c = color(value)
    rgb = [int(c[i:i+2], 16)/255 for i in (1, 3, 5)]
    linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in rgb]
    return sum(a*b for a,b in zip(linear, (.2126,.7152,.0722)))

def contrast(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high+.05)/(low+.05)

def strings(obj, names, label):
    require(isinstance(obj, dict) and all(nonempty(obj.get(k)) for k in names),
            f"{label}: explicit explanation required")

def validate_plan(plan):
    require(isinstance(plan, dict) and type(plan.get("schema")) is int and plan["schema"] == 1,
            "palette plan schema 1 required")
    strings(plan, ("theme", "source_context", "paper_wide_rationale", "accessibility_plan"),
            "paper-specific palette")
    roles = plan.get("roles")
    require(isinstance(roles, dict) and set(roles) == set(ROLES), "six semantic roles required")
    for role, spec in roles.items():
        strings(spec, ("hex", "meaning"), role)
        color(spec["hex"])
    require(contrast(roles["neutral_background"]["hex"], roles["neutral_text"]["hex"]) >= 4.5,
            "neutral text/background contrast must be >= 4.5")
    entities = plan.get("entities")
    require(isinstance(entities, dict) and bool(entities), "semantic entities required")
    for key, item in entities.items():
        require(nonempty(key), "semantic entity ID required")
        strings(item, ("role", "cue"), "entity role and noncolor cue")
        require(item["role"] in roles, "unknown semantic role")
    checks = plan.get("contrast_checks")
    require(isinstance(checks, list) and bool(checks), "declared text/graphic contrast checks required")
    for item in checks:
        strings(item, ("foreground", "background", "kind", "context"), "declared contrast")
        require(item["kind"] in ("text", "graphic"), "contrast kind must be text or graphic")
        threshold = 4.5 if item["kind"] == "text" else 3.
        require(contrast(item["foreground"], item["background"]) >= threshold,
                f"insufficient declared contrast: {item['context']}")
    ids = plan.get("visual_ids")
    require(isinstance(ids, list) and bool(ids) and all(nonempty(x) for x in ids)
            and len(set(ids)) == len(ids), "unique planned visual IDs required")
    return roles, entities, set(ids)

def digest(record):
    payload = {k:v for k,v in record.items() if k != "review"}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def validate(root, record, manuscript=None, required_visuals=None, *, approvals=True):
    require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] == 1,
            "palette review schema 1 required")
    pdf = artifact(root, record.get("manuscript"), "palette manuscript")
    require(pdf.suffix.lower() == ".pdf", "compiled PDF required")
    if manuscript is not None:
        require(record["manuscript"] == manuscript, "palette manuscript differs from final package")
    plan_file = artifact(root, record.get("plan"), "palette plan")
    roles, entities, ids = validate_plan(json.loads(plan_file.read_text(encoding="utf-8-sig")))
    visuals = record.get("visuals")
    require(isinstance(visuals, list) and bool(visuals), "visual palette audit required")
    seen = {}
    used = set()
    for item in visuals:
        strings(item, ("id", "notes"), "individual visual")
        require(item["id"] not in seen, "duplicate visual ID")
        render = artifact(root, item.get("render"), "visual render")
        require(render != pdf and render != plan_file, "distinct visual or rendered page required")
        seen[item["id"]] = item["render"]
        mapping = item.get("mapping")
        require(isinstance(mapping, list), "visual semantic mapping required")
        if not mapping:
            require(nonempty(item.get("no_semantic_color_reason")), "uncolored visual needs rationale")
        local = set()
        for mark in mapping:
            strings(mark, ("entity", "hex", "cue"), "visual entity")
            key = mark["entity"]
            require(key in entities and key not in local, "unknown or duplicate visual entity")
            local.add(key)
            used.add(key)
            expected = color(roles[entities[key]["role"]]["hex"])
            observed = color(mark["hex"])
            if expected != observed or mark["cue"] != entities[key]["cue"]:
                require(nonempty(mark.get("variation_reason")), "unexplained palette or cue variation")
                require(mark.get("same_semantics") is True, "local palette variation must preserve semantics")
    require(set(seen) == ids, "palette audit must cover every planned visual")
    if required_visuals is not None:
        require(isinstance(required_visuals, dict), "required visual mapping must be a dictionary")
        for key, render in required_visuals.items():
            require(key in seen and (render is None or seen[key] == render),
                    "palette audit missing required visual or exact render")
    unused = record.get("unused_entities", {})
    require(isinstance(unused, dict) and set(unused) == set(entities)-used
            and all(nonempty(x) for x in unused.values()), "explain each unused planned entity")
    value = digest(record)
    if approvals:
        review = record.get("review")
        strings(review, ("mode", "reviewer", "notes", "reviewed_digest"), "independent palette review")
        require(review["mode"] in ("human", "independent_agent"), "independent palette review required")
        require(all(review.get(k) is True for k in CHECKS), "failed color/gray/accessibility review")
        receipt = artifact(root, review.get("receipt"), "palette review receipt")
        require(receipt not in (pdf, plan_file), "distinct independent review receipt required")
        require(review["reviewed_digest"] == value, "stale palette review")
    return value

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "digest", "check"))
    parser.add_argument("--root", required=True)
    parser.add_argument("--record")
    args = parser.parse_args()
    try:
        root = Path(args.root).absolute()
        rel = PurePosixPath(args.record or ("palette_plan.json" if args.action == "plan" else "palette_review.json"))
        require(root.is_dir() and not root.is_symlink() and not rel.is_absolute()
                and ".." not in rel.parts and "\\" not in str(rel) and ":" not in str(rel),
                "private root and normalized relative record required")
        path = root.joinpath(*rel.parts)
        require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(), "invalid record path")
        record = json.loads(path.read_text(encoding="utf-8-sig"))
        if args.action == "plan":
            validate_plan(record)
            print("Palette plan consistent; inspect real contrast and color-vision alternatives.")
        else:
            result = validate(root, record, approvals=args.action == "check")
            print(result if args.action == "digest" else "Palette record consistent; real independent review still required.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")
if __name__ == "__main__":
    main()
