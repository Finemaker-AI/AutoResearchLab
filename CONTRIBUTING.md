# Maintenance
For every change, create a focused branch or commit. New original or properly licensed skills live in skills/<slug>/SKILL.md with name, description, scope, steps and verification criteria. Update skills/index.md, AGENTS.md as needed, and CHANGELOG.md. Add tests or a toy reproduction and run pytest.
Review staged paths and diff: do not commit research/, runs/, private manuscripts, unpublished ideas, personal or machine-specific data, credentials or unlicensed third-party skills.
Example: `git add skills/index.md skills/my-skill/SKILL.md && git commit -m "Add research skill"`. Push only to the intended repository after review and applicable permission. No force push.

After any skill change, run `python scripts/sync_skills.py` then `python scripts/sync_skills.py --check`. Review and stage the canonical and mirrored files together. If a skill was removed, the tool reports stale mirror paths for explicit review; it never deletes files automatically.
