"""Bind independent internal review, author revision and re-review to manuscript bytes.
This checker verifies records and artifacts, not reviewer identity, scientific truth or acceptance.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
from claim_review import artifact, nonempty, require

ROLES = ("novelty_method", "evidence_reproducibility", "writing_figures")
SEVERITIES = ("critical", "major", "minor")
MAX_ROUNDS = 3
MAX_STRONG_ROUNDS = 12
RUBRIC = "internal-five-point-v1"
RATINGS = {1:"Strong Reject",1.5:"Reject",2:"Reject",2.5:"Weak Reject",3:"Borderline",3.5:"Weak Accept",4:"Accept",4.5:"Accept",5:"Strong Accept"}

def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
        separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()

def fields(obj, names, label):
    require(isinstance(obj, dict) and all(nonempty(obj.get(k)) for k in names),
            f"{label}: missing required explanations")

def listof(obj, label):
    require(isinstance(obj, list), f"{label}: list required")
    return obj

def snapshot(root, obj):
    require(isinstance(obj, dict) and set(obj) == {"main", "supplement"}, "reviewed snapshot required")
    main = artifact(root, obj["main"], "reviewed main PDF")
    require(main.suffix.lower() == ".pdf", "actual PDF required")
    if obj["supplement"] is not None:
        supp = artifact(root, obj["supplement"], "reviewed supplement")
        require(supp != main and supp.suffix.lower() in (".zip", ".pdf"), "distinct supplement required")
    return {k: (obj[k]["sha256"].lower() if obj[k] is not None else None) for k in obj}

def rating(obj,label):
    value=obj.get("rating")
    fields(value,("recommendation","reason"),label+" rating")
    score=value.get("score")
    require(type(score) in (int,float) and score in RATINGS and RATINGS[score]==value["recommendation"],
            label+": fixed five-point recommendation required")
    return score

def validate(root, record, manuscript=None, supplement=None, *, bind_package=False, require_strong=False):
    require(isinstance(record, dict) and type(record.get("schema")) is int and record["schema"] in (1,2),
            "peer-review schema 1 (historical) or 2 required")
    strong=record["schema"]==2
    require(not require_strong or strong,"new manuscripts require Strong Accept peer-review schema 2")
    fields(record, ("author_id", "ac_id"), "review roles")
    require(record["author_id"] != record["ac_id"], "AC must be distinct from author")
    require(record.get("status") == "cleared", "peer review still pending")
    if strong:
        require(record.get("rubric")==RUBRIC and record.get("target")=="Strong Accept","fixed Strong Accept rubric required")
        fields(record,("campaign_budget","stop_rules"),"bounded campaign")
    limit=MAX_STRONG_ROUNDS if strong else MAX_ROUNDS
    require(type(record.get("max_rounds")) is int and 1 <= record["max_rounds"] <= limit,
            "bounded peer-review rounds required")
    rounds = listof(record.get("rounds"), "rounds")
    require(1 <= len(rounds) <= record["max_rounds"], "missing or excess review rounds")
    actors = {record["author_id"], record["ac_id"]}
    receipts = set()
    snapshot_paths = set()
    diff_paths = set()
    receipt_hashes = set()
    executions = set()
    seen_issues = set()
    carry = {}
    previous = None
    outstanding = {}
    previous_reviewers=None
    progress_hashes=set()
    def receipt(obj, label):
        p = artifact(root, obj.get("receipt"), label)
        h = obj["receipt"]["sha256"].lower()
        require(p not in receipts and h not in receipt_hashes, f"{label}: distinct actual receipt required")
        receipts.add(p); receipt_hashes.add(h)
        return p
    def issue(obj):
        fields(obj, ("id", "location", "evidence", "requested_change"), "review issue")
        require(obj.get("severity") in SEVERITIES, "invalid issue severity")
        return obj
    def reviewer(obj, label, ids, input_digest):
        fields(obj, ("reviewer_id", "execution_id", "strengths", "weaknesses", "confidence",
                     "limitations"), label)
        require(obj.get("mode") in ("human", "independent_agent"), f"{label}: genuine independent review required")
        require(obj["reviewer_id"] not in actors and obj["reviewer_id"] not in ids,
                f"{label}: author, AC or repeated reviewer")
        require(obj["execution_id"] not in executions, f"{label}: duplicate execution")
        require(obj.get("reviewed_digest") == input_digest, f"{label}: stale snapshot")
        ids.add(obj["reviewer_id"]); executions.add(obj["execution_id"])
        receipt(obj, label)
        if strong: rating(obj,label)
    def replacements(old,new,rows):
        require(isinstance(rows,list),"reviewer replacement ledger required")
        expected={role:(old[role],new[role]) for role in ROLES if old[role]!=new[role]} if old is not None else {}
        require(len(rows)==len(expected) and {r.get("role") for r in rows}==set(expected),
                "every reviewer replacement must be explained; no score resampling")
        for row in rows:
            fields(row,("role","from","to","reason"),"reviewer replacement")
            require((row["from"],row["to"])==expected[row["role"]] and row.get("basis") in ("expertise","unavailability")
                    and row.get("approved_by")==record["ac_id"],"reviewer replacement requires independent AC and expertise/unavailability")
            receipt(row,"reviewer replacement approval")
    for n, rnd in enumerate(rounds, 1):
        require(isinstance(rnd, dict) and type(rnd.get("round")) is int and rnd["round"] == n,
                "rounds must be sequential")
        draft = snapshot(root, rnd.get("draft"))
        snapshot_paths.update(artifact(root,e,"draft snapshot") for e in rnd["draft"].values() if e is not None)
        require(previous is None or previous == draft, "round chain differs from previous revision")
        reviews = listof(rnd.get("reviews"), "reviews")
        require(len(reviews) == len(ROLES) and {r.get("role") for r in reviews} == set(ROLES),
                "all three specialist reviews required")
        ids = set(); issues = {}; byrole = {}
        for r in reviews:
            reviewer(r, "specialist review", ids, digest(draft))
            require(r.get("isolated_context") is True, "reviewers must use isolated context")
            if n == 1:
                require(r.get("blind_first_round") is True, "first round must be blind")
            require(r.get("workflow_prose_checked") is True and r.get("material_limits_checked") is True,
                    "review must check scientific prose and transparent material limitations")
            role = r["role"]; byrole[role] = set()
            for item in listof(r.get("issues"), "issues"):
                item = issue(item); key = item["id"]
                require(key not in issues, "duplicate issue ID")
                require(key not in seen_issues or carry.get(key) == item, "issue reused or altered")
                if key in carry:
                    require(carry[key] == item, "carried issue altered or downgraded")
                issues[key] = item; byrole[role].add(key); seen_issues.add(key)
        require(set(carry) <= set(issues), "unresolved issues disappeared")
        if strong:
            current={r["role"]:r["reviewer_id"] for r in reviews}
            replacements(previous_reviewers,current,rnd.get("initial_replacements"))
        ac = rnd.get("ac")
        fields(ac, ("summary", "priorities", "disagreements"), "AC synthesis")
        require(ac.get("actor_id") == record["ac_id"], "wrong AC identity")
        require(sorted(listof(ac.get("issue_ids"), "AC issue IDs")) == sorted(issues), "AC must cover every issue exactly")
        require(ac.get("reviewed_digest") == digest(reviews), "stale AC synthesis")
        receipt(ac, "AC synthesis")
        if strong: rating(ac,"AC synthesis")
        revision = rnd.get("revision")
        require(isinstance(revision, dict), "author revision required")
        require(revision.get("author_id") == record["author_id"], "wrong author identity")
        revised = snapshot(root, revision.get("snapshot"))
        snapshot_paths.update(artifact(root,e,"revised snapshot") for e in revision["snapshot"].values() if e is not None)
        changes = artifact(root, revision.get("diff"), "revision diff")
        require(changes not in receipts and changes not in diff_paths, "distinct revision diff required")
        diff_paths.add(changes)
        require(revision.get("reviewed_digest") == digest({"reviews":reviews,"ac":ac}), "stale author response")
        require(revision.get("no_unapproved_experiments") is True and revision.get("all_material_evidence_retained") is True,
                "author must preserve material evidence and authorization")
        responses = listof(revision.get("responses"), "responses")
        require(len(responses) == len(issues) and {r.get("issue_id") for r in responses} == set(issues),
                "every issue needs exactly one explicit author response")
        for r in responses:
            fields(r, ("issue_id", "response", "change_location"), "author response")
            require(r.get("action") in ("revised","clarified","declined","deferred"), "invalid response action")
            ev = listof(r.get("evidence"), "response evidence")
            require(bool(ev), "author response evidence required")
            for e in ev: artifact(root,e,"author response evidence")
        if strong:
            fields(revision,("material_progress","research_or_revision_evidence"),"author substantive progress")
            already_strong=(n==1 and not issues and rating(ac,"AC synthesis")==5
                            and all(rating(r,"specialist review")==5 for r in reviews))
            require(draft!=revised or already_strong,"Strong Accept review must not resample unchanged manuscript")
            progress=listof(revision.get("progress_evidence"),"substantive revision evidence")
            if draft!=revised:
                require(bool(progress),"substantive revision requires actual new progress evidence")
            prior_hashes=set(progress_hashes)
            for item in progress:
                path=artifact(root,item,"actual substantive progress evidence")
                require(path not in snapshot_paths and path not in receipts,"progress evidence cannot be manuscript or review alone")
                progress_hashes.add(item["sha256"].lower())
            if draft!=revised:
                require(bool(progress_hashes-prior_hashes),"no new substantive evidence; do not re-review merely to change score")
        if any(r["action"] == "revised" for r in responses):
            require(draft != revised, "claimed revision did not change reviewed bytes")
        rechecks = listof(rnd.get("rechecks"), "rechecks")
        require(len(rechecks) == len(ROLES) and {r.get("role") for r in rechecks} == set(ROLES),
                "all three independent rechecks required")
        target_digest = digest(revision)
        ids=set(); outstanding={}; new_ids=set()
        for r in rechecks:
            reviewer(r, "independent recheck", ids, target_digest)
            require(r.get("workflow_prose_checked") is True and r.get("material_limits_checked") is True,
                    "recheck must check prose and transparent limitations")
            decisions = listof(r.get("decisions"), "issue decisions")
            required = byrole[r["role"]]
            require(len(decisions) == len(required) and {d.get("issue_id") for d in decisions} == required,
                    "recheck must address each assigned issue")
            for d in decisions:
                fields(d, ("issue_id", "evidence", "reason"), "recheck decision")
                require(d.get("status") in ("resolved","unresolved"), "invalid disposition")
                if d["status"] == "unresolved":
                    outstanding[d["issue_id"]] = issues[d["issue_id"]]
            for item in listof(r.get("new_issues"), "new issues"):
                item=issue(item); key=item["id"]
                require(key not in seen_issues and key not in new_ids, "new issue ID must be unique")
                new_ids.add(key); outstanding[key]=item; seen_issues.add(key)
        if strong:
            checked={r["role"]:r["reviewer_id"] for r in rechecks}
            replacements(current,checked,rnd.get("recheck_replacements"))
            previous_reviewers=checked
            final_ac=rnd.get("final_ac")
            fields(final_ac,("summary","disagreements","decision_reason"),"final AC synthesis")
            require(final_ac.get("actor_id")==record["ac_id"],"wrong final AC identity")
            require(final_ac.get("reviewed_digest")==digest({"revision":revision,"rechecks":rechecks}),
                    "stale final AC synthesis")
            receipt(final_ac,"final AC synthesis")
            ac_score=rating(final_ac,"final AC")
            require(all(final_ac.get(k) is True for k in ("dissent_retained","science_and_gates_checked")),
                    "final AC must consider dissent and actual science")
            target=(ac_score==5 and all(rating(r,"independent recheck")==5 for r in rechecks)
                    and not any(i["severity"] in ("critical","major") for i in outstanding.values()))
            if n<len(rounds):
                require(not target and final_ac.get("decision")=="continue","continued review needs genuine unmet target")
                fields(final_ac,("next_action",),"next substantive review action")
            else:
                require(target and final_ac.get("decision")=="strong_accept","Strong Accept target not reached; remain pending or parked")
        carry=outstanding.copy(); previous=revised
    require(not (receipts & (snapshot_paths | diff_paths)), "review receipts must be distinct from snapshots and diff")
    require(not any(i["severity"] in ("critical","major") for i in outstanding.values()),
            "unresolved critical or major issue")
    pending=listof(record.get("pending_minor"),"disclosed minor issues")
    require(sorted(pending)==sorted(outstanding), "unresolved minor issues must be disclosed exactly")
    fields(record,("final_note",),"final internal review note")
    if manuscript is not None:
        artifact(root,manuscript,"final manuscript")
        require(previous["main"]==manuscript["sha256"].lower(), "peer review differs from final manuscript")
    if bind_package:
        if supplement is not None: artifact(root,supplement,"final supplement")
        require(previous["supplement"]==(supplement["sha256"].lower() if supplement else None),
                "peer review differs from final supplement")
    return {"digest":digest(record),"rounds":len(rounds),"pending_minor":pending,
            "final_snapshot":previous}

def template():
    return {"schema":2,"status":"pending","author_id":"","ac_id":"","max_rounds":4,
            "rubric":RUBRIC,"target":"Strong Accept","campaign_budget":"","stop_rules":"",
            "rounds":[],"pending_minor":[],"final_note":""}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("init","check"))
    p.add_argument("--root",required=True)
    p.add_argument("--record",default="peer_review_revision.json")
    a=p.parse_args()
    try:
        root=Path(a.root).absolute(); rel=PurePosixPath(a.record)
        require(root.is_dir() and not root.is_symlink(),"private project root required")
        require(not rel.is_absolute() and rel.as_posix()==a.record and ".." not in rel.parts
                and "\\" not in a.record and ":" not in a.record,"normalized relative record required")
        path=root.joinpath(*rel.parts)
        require(path.resolve().is_relative_to(root.resolve()) and not any(x.is_symlink() for x in [path,*path.parents] if x.is_relative_to(root)),"invalid record path")
        if a.action=="init":
            with path.open("x",encoding="utf-8") as f: json.dump(template(),f,indent=2)
            print("Created pending record; obtain actual separate human or agent reviews. No clearance.")
        else:
            result=validate(root,json.loads(path.read_text(encoding="utf-8-sig")))
            print(json.dumps(result,indent=2))
            print("Internal record consistency only; not scientific approval or conference acceptance.")
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        p.exit(1,f"error: {exc}\n")

if __name__=="__main__": main()
