import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import research

def test_init_manifest_verify(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "ROOT", tmp_path)
    path = research.project("sample")
    research.init(path, "Does the baseline improve error?")
    assert (path/"evidence_readiness_required.json").exists()
    assert (path/"manuscript_reporting_required.json").exists()
    result = path / "evidence" / "result.json"
    result.write_text('{"score": 1}', encoding="utf-8")
    expected = research.manifest(path)
    assert research.verify(path) == expected
    result.write_text('{"score": 2}', encoding="utf-8")
    with pytest.raises(ValueError, match="manifest mismatch"):
        research.verify(path)
    with pytest.raises(FileExistsError):
        research.init(path, "overwrite")

@pytest.mark.parametrize("slug", ["../secret", "a/b", "", "a\\b", "."])
def test_bad_slug(slug):
    with pytest.raises(ValueError):
        research.project(slug)
