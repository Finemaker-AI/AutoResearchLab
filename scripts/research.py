"""Initialize a private project and verify its file integrity."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

def project(slug):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", slug):
        raise ValueError("invalid project slug")
    base = ROOT / "research"
    path = base / slug
    if base.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
        raise ValueError("invalid project path")
    return path

def init(path, question):
    if not question.strip():
        raise ValueError("question cannot be empty")
    path.mkdir(parents=True, exist_ok=False)
    for name in ("experiments", "evidence", "paper"):
        (path / name).mkdir()
    (path / "question.md").write_text("# Research question\n\n" + question + "\n", encoding="utf-8")
    (path / "protocol.md").write_text("# Protocol\n\nHypothesis:\n\nPrior work:\n\nData/splits/licenses:\n\nBaseline:\n\nMetrics and seeds:\n\nBudget and stop criteria:\n", encoding="utf-8")
    (path / "queue_protocol.md").write_text(
        "# Research launch admission\n\nUse ResearchQueue for new jobs and claims; "
        "declare research_job_schema=1, workload and native_generation_full_training. "
        "For a full native-generation workload, bind a verified probe summary and arm "
        "as described in skills/research-experience/SKILL.md. "
        "Admission is not execution permission or scientific evidence.\n", encoding="utf-8")
    (path / "peer_review_required.json").write_text('{"schema": 2, "required": true}\n', encoding="utf-8")
    (path / "evidence_readiness_required.json").write_text('{"schema": 3, "required": true}\n', encoding="utf-8")
    (path / "manuscript_reporting_required.json").write_text('{"schema": 4, "required": true}\n', encoding="utf-8")
    (path / "decisions.md").write_text("# Decision log\n\nRecord protocol changes and negative results.\n", encoding="utf-8")

def hashes(path):
    if not path.is_dir():
        raise ValueError("project not initialized")
    files = {}
    for f in sorted(path.rglob("*")):
        if f.is_symlink():
            raise ValueError("symlinks not allowed")
        if f.is_file() and f != path / "manifest.json":
            digest = hashlib.sha256()
            with f.open("rb") as h:
                for b in iter(lambda: h.read(1048576), b""):
                    digest.update(b)
            files[f.relative_to(path).as_posix()] = digest.hexdigest()
    return {"schema": 1, "algorithm": "sha256", "files": files}

def manifest(path):
    value = hashes(path)
    (path / "manifest.json").write_text(json.dumps(value, indent=2, sort_keys=True)+"\n", encoding="utf-8")
    return value

def verify(path):
    actual = hashes(path)
    expected = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    if actual != expected:
        raise ValueError("manifest mismatch")
    return actual

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "manifest", "verify"):
        cmd = sub.add_parser(action)
        cmd.add_argument("slug")
        if action == "init":
            cmd.add_argument("--question", required=True)
    args = parser.parse_args()
    try:
        path = project(args.slug)
        if args.action == "init":
            init(path, args.question)
            print("Initialized", path.relative_to(ROOT))
        else:
            data = (manifest if args.action == "manifest" else verify)(path)
            print(args.action, len(data["files"]), "files")
    except (ValueError, OSError) as err:
        parser.exit(1, f"error: {err}\n")

if __name__ == "__main__":
    main()
