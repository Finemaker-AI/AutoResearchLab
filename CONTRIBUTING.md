# Maintenance

For every change, create a focused branch or commit. New original or properly licensed skills live in `skills/<slug>/SKILL.md` with name, description, scope, steps and verification criteria. Update `skills/index.md`, `AGENTS.md` as needed, and `CHANGELOG.md`. Add tests or a toy reproduction.

## Add or update a skill

For example, after editing `skills/my-skill/SKILL.md`, update the index and changelog. Then run:

```sh
python scripts/sync_skills.py
python scripts/sync_skills.py --check
python -m pytest -q
git add -- skills/index.md skills/my-skill/ .agents/skills/my-skill/ .claude/skills/my-skill/ CHANGELOG.md
git diff --cached --name-only
git diff --cached --check
git commit -m "Add research skill"
```

Stage any changed instructions or tests explicitly as well. Do not edit generated mirrors directly. If a skill is removed, the sync script reports stale mirror paths for review; it does not delete them automatically. Review and stage the corresponding deletions in the canonical and mirrored directories, and run the drift check again.

Review staged paths and diffs: do not commit `research/`, `runs/`, private manuscripts, unpublished ideas, personal or machine-specific data, credentials or unlicensed third-party skills. Push only to the intended repository after review and applicable permission. No force push.
