import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync_skills

def test_release_mirrors():
    assert sync_skills.sync(sync_skills.ROOT, check=True) >= 3

def test_mirror_drift_and_sync(tmp_path):
    skill = tmp_path / "skills" / "demo"
    skill.mkdir(parents=True)
    f = skill / "SKILL.md"
    f.write_text("---\nname: demo\ndescription: demo\n---\n# Demo\n", encoding="utf-8")
    sync_skills.sync(tmp_path)
    assert sync_skills.sync(tmp_path, check=True) == 1
    f.write_text("---\nname: demo\ndescription: new\n---\n# Demo\n", encoding="utf-8")
    with pytest.raises(ValueError, match="out of date"):
        sync_skills.sync(tmp_path, check=True)
    sync_skills.sync(tmp_path)
    assert sync_skills.sync(tmp_path, check=True) == 1


def test_canonical_skills_are_discoverable_through_index():
    import re
    root=sync_skills.ROOT
    index=(root/"skills/index.md").read_text(encoding="utf-8")
    indexed={m for m in re.findall(r"\]\(([a-z0-9-]+/SKILL\.md)\)",index)}
    canonical={p.relative_to(root/"skills").as_posix() for p in (root/"skills").glob("*/SKILL.md")}
    assert indexed == canonical
    for rel in indexed:
        assert (root/"skills"/rel).is_file()

def test_experience_skill_routes_to_real_specialist_skills():
    import re
    root=sync_skills.ROOT
    entry=root/"skills/research-experience/SKILL.md"
    links=re.findall(r"\]\((\.\./[a-z0-9-]+/SKILL\.md)\)",entry.read_text(encoding="utf-8"))
    assert len(links)>=5
    for link in links:
        assert (entry.parent/link).resolve().is_file()
    assert entry.relative_to(root).as_posix() in (root/"AGENTS.md").read_text(encoding="utf-8")

def test_narrative_routes_to_real_claim_gate():
    root=sync_skills.ROOT
    assert (root/'scripts/narrative_review.py').is_file()
    assert (root/'docs/NARRATIVE_REVIEW.md').is_file()
    for skill in ('research-experience','paper-and-figures'):
        assert '../research-narrative/SKILL.md' in (root/'skills'/skill/'SKILL.md').read_text(encoding='utf-8')

def test_revision_experience_is_routed_and_has_receipt_checklist():
    root=sync_skills.ROOT
    path=root/"docs/MANUSCRIPT_REVISION_EXPERIENCE.md"
    content=path.read_text(encoding="utf-8")
    for slug in ("research-experience","paper-and-figures","feedback-to-skill"):
        assert "MANUSCRIPT_REVISION_EXPERIENCE.md" in (root/"skills"/slug/"SKILL.md").read_text(encoding="utf-8")
    for section in ("Question, novelty", "Argument and figure design", "Typography", "Versioned handoff", "Checklist for existing stage receipts"):
        assert section in content

def test_submission_skill_routes_to_real_gate():
    root=sync_skills.ROOT
    assert (root/"scripts/submission_preflight.py").is_file()
    assert (root/"docs/SUBMISSION_PREFLIGHT.md").is_file()
    for slug in ("research-experience","paper-and-figures","figure-review"):
        assert "../submission-package/SKILL.md" in (root/"skills"/slug/"SKILL.md").read_text(encoding="utf-8")

def test_multi_example_design_lesson_routes_without_hardcoded_count():
    root=sync_skills.ROOT
    text=(root/"docs/MECHANISM_VISUAL_REVIEW.md").read_text(encoding="utf-8")
    for term in ("single shared visual trunk","native aspect ratio","There is no fixed sample count",
                 "user-accepted design does not substitute","2509.13768","yue_icme_2026.png"):
        assert term in text
    for slug in ("figure-review","paper-and-figures","research-experience"):
        t=(root/"skills"/slug/"SKILL.md").read_text(encoding="utf-8")
        assert "single shared visual trunk" in t and "MECHANISM_VISUAL_REVIEW.md" in t
