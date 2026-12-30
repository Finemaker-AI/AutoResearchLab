"""Mirror canonical skills into documented agent discovery directories."""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
MIRRORS = (".agents/skills", ".claude/skills")

def files_under(root):
    if root.is_symlink():
        raise ValueError(f"symlink not allowed: {root}")
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink not allowed: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    return result

def canonical(root):
    result = {}
    for folder in sorted((root / "skills").iterdir()):
        if not folder.is_dir():
            continue
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", folder.name):
            raise ValueError(f"invalid skill folder: {folder.name}")
        entries = files_under(folder)
        if "SKILL.md" not in entries:
            raise ValueError(f"missing SKILL.md: {folder.name}")
        body = entries["SKILL.md"].decode("utf-8").replace("\r\n", "\n")
        if not body.startswith("---\n") or f"name: {folder.name}\n" not in body or "description:" not in body.split("---", 2)[1]:
            raise ValueError(f"invalid frontmatter: {folder.name}")
        for rel, data in entries.items():
            if any(p.startswith(".") or p == "__pycache__" for p in Path(rel).parts) or rel.endswith(".pyc"):
                raise ValueError(f"unexpected private/cache file in skill: {folder.name}/{rel}")
            result[f"{folder.name}/{rel}"] = data
    return result

def sync(root, check=False):
    expected = canonical(root)
    for loc in MIRRORS:
        target = root / loc
        if any(part.is_symlink() for part in (target, target.parent)):
            raise ValueError(f"refusing symlink: {target}")
        actual = files_under(target) if target.exists() else {}
        stale = set(actual) - set(expected)
        if stale:
            raise ValueError(f"stale generated files in {loc}; review and remove: {sorted(stale)}")
        if check:
            if actual != expected:
                raise ValueError(f"skill mirror out of date: {loc}; run scripts/sync_skills.py")
            continue
        for rel, data in expected.items():
            if actual.get(rel) != data:
                dest = target / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
    return len(expected)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    try:
        print(f"skill files: {sync(ROOT, args.check)}; mirrors synchronized")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"error: {exc}\n")
