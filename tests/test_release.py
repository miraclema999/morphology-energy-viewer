from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

import pikepdf
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    path = PROJECT_ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = load_script("make_release.py")
static = load_script("validate_static.py")
data_validator = load_script("validate_viewer_data.py")


def test_release_allowlist_is_bounded_and_complete():
    files = release.release_allowlist(PROJECT_ROOT)
    assert "index.html" in files
    assert "guide.html" in files
    assert ".github/workflows/pages.yml" in files
    assert sum(name.startswith("tables/") for name in files) == 16
    assert sum(name.startswith("supplementary/") and name != "supplementary/manifest.json" for name in files) == 71
    assert sum(name.startswith("data/interaction_samples/") for name in files) == 24
    assert "data/interaction_samples_manifest.json" in files
    assert "scripts/export_interaction_samples.py" in files
    assert "qa/interaction_samples_validation.json" in files
    assert all(not Path(name).is_absolute() and ".." not in Path(name).parts for name in files)
    forbidden = ("Simu/", "data_root/", "manuscript_R2", "review_backups/", "__pycache__")
    assert all(not any(token in name for token in forbidden) for name in files)


def test_static_validation_passes():
    report = static.validate(PROJECT_ROOT)
    assert report["status"] == "PASS", [check for check in report["checks"] if not check["passed"]]


def test_public_only_validation_does_not_require_research_tree(tmp_path):
    report = data_validator.run_validation(PROJECT_ROOT, tmp_path / "not-a-research-tree", public_only=True)
    assert report["status"] == "pass", [check for check in report["checks"] if not check["passed"]]
    assert report["provenance_scope"] == "published_tables_only"


def test_release_package_hashes_and_nonempty_guard(tmp_path):
    output = tmp_path / "release"
    manifest = release.make_release(output, PROJECT_ROOT)
    assert manifest["file_count"] == len(release.release_allowlist(PROJECT_ROOT))
    assert (output / "qa" / "release_manifest.json").is_file()
    for record in manifest["files"]:
        path = output / record["path"]
        assert path.is_file()
        assert path.stat().st_size == record["bytes"]
    release_static = static.validate(output)
    assert release_static["status"] == "PASS"
    assert len(manifest["metadata_sanitization"]) == 6
    for path in output.glob("supplementary/**/*.xlsx"):
        with zipfile.ZipFile(path) as archive:
            core = ET.fromstring(archive.read("docProps/core.xml"))
            creator_values = [element.text for element in core.iter()
                              if element.tag.endswith("creator") or element.tag.endswith("lastModifiedBy")]
            assert all(not value or not value.strip() for value in creator_values)
            for name in archive.namelist():
                if name.endswith(".xml"):
                    text = archive.read(name).decode("utf-8")
                    assert not re.search(r"(?<![A-Za-z])[A-Za-z]:[\\/]", text), (path.name, name)
    pdf = output / "supplementary" / "S2_Surrogate_search_and_performance" / "Supplementary_Material_S2_printready.pdf"
    with pikepdf.open(pdf) as document:
        assert len(document.pages) == 154
        assert all(not str(document.docinfo[key]).strip() for key in document.docinfo.keys())
    with pytest.raises(FileExistsError):
        release.make_release(output, PROJECT_ROOT)
    refreshed = release.make_release(output, PROJECT_ROOT, refresh=True)
    assert refreshed["file_count"] == manifest["file_count"]
    (output / "README.md").write_text("manual edit", encoding="utf-8")
    with pytest.raises(FileExistsError):
        release.make_release(output, PROJECT_ROOT, refresh=True)
