"""Check a private narrative brief and its claim ledger; not a scientific reviewer."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
from claim_review import artifact, require, nonempty, validate as validate_claims

ABSTRACT = ("problem", "gap", "mechanism", "evidence", "implication")
SPINE = ("problem", "gap", "claim", "mechanism", "decisive_evidence", "strong_alternative", "implication")
BRIEF = ("why_now", "what", "why", "so_what", "one_sentence", "selection_reason",
         "strongest_objection", "response_or_boundary", "negative_results_and_limits")
HOOK = ("problem", "insight", "transformation", "output", "example_provenance", "arrow_plan")

def fields(obj, keys, label):
    require(isinstance(obj, dict) and all(nonempty(obj.get(k)) for k in keys),
            f"{label}: missing explicit fields")

def digest(record):
    payload = {k: v for k, v in record.items() if k != "review"}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()

def validate(root, record, manuscript=None, claim_ledger=None, *, approvals=True):
    require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] == 1,
            "narrative schema 1 required")
    pdf = artifact(root, record.get("manuscript"), "narrative manuscript")
    require(pdf.suffix.lower() == ".pdf", "compiled PDF required")
    if manuscript is not None:
        require(record["manuscript"] == manuscript, "narrative manuscript differs from final package")
    ledger = artifact(root, record.get("claim_review"), "narrative claim ledger")
    if claim_ledger is not None:
        require(record["claim_review"] == claim_ledger, "narrative claim ledger differs from final package")
    claims = validate_claims(root, json.loads(ledger.read_text(encoding="utf-8-sig")),
                             manuscript=record["manuscript"])
    alternatives = record.get("candidates")
    require(isinstance(alternatives, list) and 2 <= len(alternatives) <= 4,
            "two to four distinct candidate spines required")
    ids = set()
    texts = set()
    for alt in alternatives:
        fields(alt, ("id",) + SPINE, "candidate spine")
        spine = tuple(alt[k].strip() for k in SPINE)
        require(alt["id"] not in ids and spine not in texts,
                "candidate IDs and spines must be distinct")
        ids.add(alt["id"])
        texts.add(spine)
    require(record.get("chosen") in ids if isinstance(record.get("chosen"), str) else False,
            "chosen candidate must exist")
    fields(record, BRIEF, "narrative brief")
    require(isinstance(record.get("primary_claim_id"), str) and record["primary_claim_id"] in claims,
            "primary claim must reference reviewed claim ID")
    fields(record.get("abstract"), ABSTRACT, "five abstract functions")
    aligns = record.get("alignment")
    figures = record.get("figure_jobs")
    require(isinstance(aligns, list) and bool(aligns), "introduction-results alignment required")
    require(isinstance(figures, list) and bool(figures), "figure evidence jobs required")
    seen = set()
    covered = set()
    for item in aligns:
        fields(item, ("question_id", "intro_question", "results_answer", "claim_id"), "alignment")
        require(item["question_id"] not in seen and item["claim_id"] in claims,
                "unique question and reviewed claim ID required")
        seen.add(item["question_id"])
        covered.add(item["claim_id"])
    require(record["primary_claim_id"] in covered, "primary claim missing from introduction-results alignment")
    fields(record.get("figure1"), HOOK, "visual hook")
    seen = set()
    for item in figures:
        fields(item, ("id", "job", "claim_id", "caveat"), "figure job")
        require(item["id"] not in seen and item["claim_id"] in claims,
                "unique figure and reviewed claim ID required")
        seen.add(item["id"])
    require("fig1" in seen, "fig1 evidence/overview job required")
    value = digest(record)
    if approvals:
        review = record.get("review")
        fields(review, ("mode", "reviewer", "retold_claim", "objection", "notes", "reviewed_digest"),
               "independent narrative review")
        require(review["mode"] in ("human", "independent_agent"), "independent narrative review required")
        receipt = artifact(root, review.get("receipt"), "narrative review receipt")
        require(receipt not in (pdf, ledger), "distinct narrative review receipt required")
        require(review["reviewed_digest"] == value, "stale narrative review; repeat independent review")
    return value

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("digest", "check"))
    parser.add_argument("--root", required=True)
    parser.add_argument("--record", default="narrative_review.json")
    args = parser.parse_args()
    try:
        root = Path(args.root).absolute()
        require(root.is_dir() and not root.is_symlink(), "existing private project directory required")
        rel = PurePosixPath(args.record)
        require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in args.record
                and ":" not in args.record, "relative narrative review path required")
        path = root.joinpath(*rel.parts)
        require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),
                "invalid narrative record path")
        result = validate(root, json.loads(path.read_text(encoding="utf-8-sig")),
                          approvals=args.action == "check")
        print(result if args.action == "digest" else "Narrative record consistent; scientific and independent review still must be real.")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")

if __name__ == "__main__":
    main()
