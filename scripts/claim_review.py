"""Check private manuscript claim-review records, not scientific correctness."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

FACT_KEYS = ("comparator", "split", "metric", "unit", "independent_unit",
             "denominator", "uncertainty", "values", "scope")

def require(ok, label):
    if not ok:
        raise ValueError(label)

def nonempty(x):
    return isinstance(x, str) and bool(x.strip())

def artifact(root, entry, label):
    require(isinstance(entry, dict), f"{label}: missing artifact")
    name = entry.get("path")
    require(nonempty(name) and "\\" not in name and ":" not in name, f"{label}: invalid path")
    rel = PurePosixPath(name)
    require(not rel.is_absolute() and rel.as_posix() == name and ".." not in rel.parts,
            f"{label}: normalized relative path required")
    p = root.joinpath(*rel.parts)
    require(p.resolve().is_relative_to(root.resolve()) and
            not any(x.is_symlink() for x in [p,*p.parents] if x.is_relative_to(root)),
            f"{label}: path escapes root or uses symlink")
    require(p.is_file(), f"{label}: artifact not found")
    sha = entry.get("sha256")
    require(isinstance(sha, str) and re.fullmatch(r"[0-9a-fA-F]{64}", sha),
            f"{label}: SHA-256 required")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for part in iter(lambda:f.read(1048576), b""):
            h.update(part)
    require(h.hexdigest() == sha.lower(), f"{label}: stale artifact hash")
    return p

def norm(s):
    return " ".join(s.split())

def claim_digest(claim):
    """Candidate digest for reviewer comparison; never writes approval."""
    payload = {
        "id": claim["id"], "kind": claim["kind"],
        "source_path": claim["source"]["path"],
        "text": norm(claim["text"]), "facts": claim["facts"],
        "evidence": sorted(({"path": e["path"], "sha256": e["sha256"].lower()}
                            for e in claim["evidence"]), key=lambda x:x["path"]),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                    separators=(",",":"), allow_nan=False).encode("utf-8")).hexdigest()

def validate(root, record, required_ids=(), manuscript=None, artifact_check=artifact, *, approvals=True):
    require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] == 1,
            "claim-review schema 1 required")
    pdf = artifact_check(root, record.get("manuscript"), "claim-reviewed manuscript")
    require(pdf.suffix.lower() == ".pdf", "claim-reviewed manuscript must be compiled PDF")
    if manuscript is not None:
        require(record["manuscript"] == manuscript, "claim-reviewed manuscript differs from final package")
    claims = record.get("claims")
    require(isinstance(claims,list) and bool(claims), "nonempty claim map required")
    require(isinstance(required_ids,(tuple,list)) and all(nonempty(x) for x in required_ids)
            and len(set(required_ids)) == len(required_ids), "unique required claim IDs needed")
    digests = {}
    for c in claims:
        require(isinstance(c,dict) and nonempty(c.get("id")) and c["id"] not in digests,
                "unique nonempty claim ID required")
        label = c["id"]
        require(c.get("kind") in ("quantitative","narrative"), f"{label}: claim kind required")
        path = artifact_check(root,c.get("source"),label+" claim source")
        span = c.get("lines")
        require(isinstance(span,list) and len(span)==2 and all(type(x) is int for x in span)
                and 1<=span[0]<=span[1], f"{label}: source line span required")
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        text = c.get("text")
        require(span[1]<=len(lines) and nonempty(text) and
                norm("\n".join(lines[span[0]-1:span[1]])) == norm(text),
                f"{label}: claim wording differs from source; re-review required")
        facts = c.get("facts")
        keys = FACT_KEYS if c["kind"]=="quantitative" else ("scope",)
        require(isinstance(facts,dict) and all(nonempty(facts.get(k)) for k in keys) and
                all(nonempty(k) and nonempty(v) for k,v in facts.items()),
                f"{label}: explicit claim facts required")
        refs = c.get("evidence")
        require(isinstance(refs,list) and bool(refs), f"{label}: evidence required")
        evidence = [artifact_check(root,e,label+" evidence") for e in refs]
        require(len(set(evidence))==len(evidence) and not ({path,pdf} & set(evidence)),
                f"{label}: distinct external evidence artifacts required")
        digest = claim_digest(c)
        if approvals:
            review = c.get("review")
            require(isinstance(review,dict) and review.get("mode") in ("independent_agent","human")
                    and nonempty(review.get("reviewer")) and nonempty(review.get("notes")),
                    f"{label}: independent evidence review required")
            require(review.get("reviewed_digest")==digest,
                    f"{label}: stale claim/evidence approval; fresh review required")
        digests[label] = digest
    require(set(required_ids)<=set(digests), "required claim review missing")
    return digests

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("digest","check"))
    p.add_argument("--root",required=True)
    p.add_argument("--record",default="claim_review.json")
    args=p.parse_args()
    try:
        root=Path(args.root).absolute()
        require(root.is_dir() and not root.is_symlink(),"existing project directory required")
        rel=PurePosixPath(args.record)
        require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in args.record
                and ":" not in args.record,"relative review record required")
        f=root.joinpath(*rel.parts)
        require(f.resolve().is_relative_to(root.resolve()) and not f.is_symlink(),"invalid record path")
        result=validate(root,json.loads(f.read_text(encoding="utf-8-sig")),approvals=args.action=="check")
        if args.action=="digest":
            print(json.dumps(result,indent=2))
            print("Candidate digests only; no approval written.")
        else:
            print(f"{len(result)} claim review records consistent; scientific truth and coverage are not established.")
    except (OSError,ValueError,KeyError) as e:
        p.exit(1,f"claim gate: {e}\n")
if __name__=="__main__":
    main()
