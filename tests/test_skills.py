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
