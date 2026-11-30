#!/usr/bin/env python
"""Copy the validated viewer into a new, empty release directory."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = PROJECT_ROOT.parent / "文稿整理" / "interactive_viewer_release"


def load_sanitizer():
    path = PROJECT_ROOT / "scripts" / "sanitize_release_metadata.py"
    spec = importlib.util.spec_from_file_location("release_metadata_sanitizer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.sanitize_tree


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def release_allowlist(project_root: Path) -> list[str]:
    files = {
        "index.html", "guide.html", ".nojekyll", "README.md", "requirements.txt", "package.json",
        "CITATION.cff.template", "PUBLIC_RELEASE_CHECKLIST.md", ".github/workflows/pages.yml",
        "assets/app.js", "assets/filters.js", "assets/charts.js", "assets/style.css",
        "assets/plotly.min.js", "assets/PLOTLY_LICENSE.txt",
        "scripts/build_viewer_data.py", "scripts/validate_viewer_data.py", "scripts/build_guide.py",
        "scripts/validate_static.py", "scripts/make_release.py", "scripts/sanitize_release_metadata.py",
        "scripts/export_interaction_samples.py",
        "qa/data_validation.json", "qa/source_hashes.json", "qa/static_validation.json", "qa/ui_validation.md",
        "qa/interaction_samples_validation.json",
        "tests/test_viewer_data.py", "tests/test_release.py", "tests/filters.test.js", "tests/test_interaction_samples.py",
        "supplementary/manifest.json",
    }
    for name in ("metadata", "attribution", "ablation", "uhi", "interaction_repeat1", "interaction_guangzhou_repeats", "interaction_samples_manifest"):
        files.add(f"data/{name}.json")
    metadata = json.loads((project_root / "data" / "metadata.json").read_text(encoding="utf-8"))
    for source in metadata["sources"]:
        published = source["published_table"]
        if not published.startswith("tables/") or ".." in Path(published).parts:
            raise ValueError(f"Unsafe published table path: {published}")
        files.add(published)
    supplementary = json.loads((project_root / "supplementary" / "manifest.json").read_text(encoding="utf-8"))
    for record in supplementary["records"]:
        relative = record["relative_path"]
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError(f"Unsafe supplementary path: {relative}")
        files.add(f"supplementary/{relative}")
    sample_manifest = json.loads((project_root / "data" / "interaction_samples_manifest.json").read_text(encoding="utf-8"))
    for record in sample_manifest["records"]:
        relative = record["relative_path"]
        if not relative.startswith("data/interaction_samples/") or Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError(f"Unsafe interaction sample path: {relative}")
        files.add(relative)
    for optional in ("LICENSE", "CITATION.cff"):
        if (project_root / optional).is_file():
            files.add(optional)
    screenshot_dir = project_root / "qa" / "screenshots"
    if screenshot_dir.is_dir():
        for path in screenshot_dir.glob("*.png"):
            files.add(path.relative_to(project_root).as_posix())
    return sorted(files)


def make_release(output: Path, project_root: Path = PROJECT_ROOT, refresh: bool = False) -> dict:
    project_root = project_root.resolve()
    output = output.resolve()
    if output == project_root:
        raise ValueError("Release output cannot be the development root")
    for name in ("data_validation.json", "static_validation.json"):
        report_path = project_root / "qa" / name
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if str(report.get("status", "")).upper() != "PASS":
            raise ValueError(f"Cannot package while {name} is not PASS")
    if output.exists() and not output.is_dir():
        raise FileExistsError(f"Release output is not a directory: {output}")
    if output.exists() and any(output.iterdir()):
        if not refresh:
            raise FileExistsError(f"Release output must be a new or empty directory: {output}")
        previous_path = output / "qa" / "release_manifest.json"
        if not previous_path.is_file():
            raise FileExistsError("Refresh requires an existing release manifest")
        previous = json.loads(previous_path.read_text(encoding="utf-8"))
        edited = [record["path"] for record in previous["files"]
                  if (output / record["path"]).is_file()
                  and sha256_file(output / record["path"]) != record["sha256"]]
        if edited:
            raise FileExistsError(f"Refusing to overwrite edited release files: {edited[:5]}")
    output.mkdir(parents=True, exist_ok=True)

    files = release_allowlist(project_root)
    for relative in files:
        source = (project_root / relative).resolve()
        target = (output / relative).resolve()
        if project_root not in source.parents or output not in target.parents:
            raise ValueError(f"Release path escapes its root: {relative}")
        if not source.is_file():
            raise FileNotFoundError(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if sha256_file(target) != sha256_file(source):
            raise OSError(f"Copy verification failed: {relative}")
    metadata_changes = load_sanitizer()(output)

    records = []
    for relative in files:
        target = output / relative
        records.append({"path": relative, "bytes": target.stat().st_size, "sha256": sha256_file(target)})
    manifest = {
        "schema_version": "1.0.0",
        "release_id": json.loads((project_root / "data" / "metadata.json").read_text(encoding="utf-8"))["release_id"],
        "files": records,
        "file_count": len(records),
        "total_bytes": sum(record["bytes"] for record in records),
        "metadata_sanitization": metadata_changes,
    }
    manifest_path = output / "qa" / "release_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--refresh", action="store_true", help="update an unchanged release after verifying its existing manifest")
    args = parser.parse_args()
    manifest = make_release(args.output, refresh=args.refresh)
    print(f"Release created: {args.output.resolve()}")
    print(f"{manifest['file_count']} files, {manifest['total_bytes']} bytes; qa/release_manifest.json written")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
