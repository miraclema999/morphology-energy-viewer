#!/usr/bin/env python
"""Validate static links, runtime boundaries and supplementary payload hashes."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ResourceParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: list[str] = []
        self.images = 0
        self.lazy_images = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        for attribute in (("src",) if tag == "script" else ("href",) if tag == "link" else ("src", "href") if tag == "a" else ("src",) if tag == "img" else ()):
            value = values.get(attribute)
            if value:
                self.references.append(value)
        if tag == "img":
            self.images += 1
            self.lazy_images += values.get("loading") == "lazy"


def validate(root: Path) -> dict:
    root = root.resolve()
    checks = []

    def check(name: str, condition: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(condition), "detail": detail})

    required = [
        "index.html", "guide.html", ".nojekyll", "assets/app.js", "assets/filters.js",
        "assets/charts.js", "assets/style.css", "assets/plotly.min.js", "assets/PLOTLY_LICENSE.txt",
        "data/metadata.json", "data/attribution.json", "data/ablation.json", "data/uhi.json",
        "data/interaction_repeat1.json", "data/interaction_guangzhou_repeats.json",
        "data/interaction_samples_manifest.json", "supplementary/manifest.json",
    ]
    for relative in required:
        check(f"required.{relative}", (root / relative).is_file(), relative)

    missing_links = []
    root_relative_links = []
    image_counts = {}
    for html_name in ("index.html", "guide.html"):
        parser = ResourceParser()
        parser.feed((root / html_name).read_text(encoding="utf-8"))
        image_counts[html_name] = {"images": parser.images, "lazy": parser.lazy_images}
        for reference in parser.references:
            parts = urlsplit(reference)
            if parts.scheme or reference.startswith("#") or reference.startswith("data:"):
                continue
            if reference.startswith("/"):
                root_relative_links.append(f"{html_name}: {reference}")
                continue
            target = (root / html_name).parent / unquote(parts.path)
            if not target.is_file():
                missing_links.append(f"{html_name}: {reference}")
    check("links.no_missing_static_targets", not missing_links, "; ".join(missing_links) or "All HTML resources and downloads exist")
    check("links.no_root_relative_urls", not root_relative_links, "; ".join(root_relative_links) or "Project subpaths are supported")
    check("guide.53_lazy_figures", image_counts.get("guide.html") == {"images": 53, "lazy": 53}, str(image_counts.get("guide.html")))

    runtime_files = [root / "index.html", root / "guide.html"]
    runtime_files += [root / "assets" / name for name in ("app.js", "filters.js", "charts.js", "style.css")]
    runtime_files += sorted((root / "data").rglob("*.json"))
    runtime_files.append(root / "supplementary" / "manifest.json")
    forbidden = []
    external_runtime = []
    for path in runtime_files:
        text = path.read_text(encoding="utf-8")
        relative = path.relative_to(root).as_posix()
        for pattern in (r"/api/(?:resource|figure|document|config)", r"[A-Za-z]:[\\/]", r"file://"):
            if re.search(pattern, text, flags=re.IGNORECASE):
                forbidden.append(f"{relative}: {pattern}")
        if path.suffix in {".html", ".js"}:
            for url in re.findall(r"(?:src|href)=[\"'](https?://[^\"']+)|fetch\([\"'](https?://[^\"']+)", text):
                external_runtime.append(f"{relative}: {url}")
    check("runtime.no_internal_absolute_paths", not forbidden, "; ".join(forbidden) or "No drive paths, file URLs or local API endpoints")
    check("runtime.no_external_script_or_fetch", not external_runtime, "; ".join(external_runtime) or "No external runtime dependency")

    manifest_path = root / "supplementary" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = manifest["records"]
    bad_payloads = []
    for record in records:
        target = root / "supplementary" / record["relative_path"]
        if not target.is_file() or target.stat().st_size != record["bytes"] or sha256_file(target) != record["sha256"]:
            bad_payloads.append(record["relative_path"])
    check("supplementary.71_payloads", len(records) == 71, f"{len(records)} records")
    check("supplementary.payload_hashes", not bad_payloads, "; ".join(bad_payloads) or "All payload sizes and SHA-256 hashes match")
    check("supplementary.53_figures", sum(row["kind"] == "figure" for row in records) == 53, "53 figures")
    check("supplementary.18_resources", sum(row["kind"] == "resource" for row in records) == 18, "18 resources")

    sample_manifest = json.loads((root / "data" / "interaction_samples_manifest.json").read_text(encoding="utf-8"))
    sample_records = sample_manifest["records"]
    bad_samples = []
    for record in sample_records:
        target = root / record["relative_path"]
        if not target.is_file() or target.stat().st_size != record["bytes"] or sha256_file(target) != record["sha256"]:
            bad_samples.append(record["relative_path"])
    check("interaction_samples.24_conditions", len(sample_records) == 24, f"{len(sample_records)} conditions")
    check("interaction_samples.full_coverage", all(record["coverage"] == "all_pairs" and record["n_samples"] == 410 and record["n_pairs"] == (21 if record["framework"] == "A_dimensions" else 45) for record in sample_records), "24 conditions × 410 samples with all pairs")
    check("interaction_samples.payload_hashes", not bad_samples, "; ".join(bad_samples) or "All 24 sample payloads match bytes and SHA-256")

    guide_text = (root / "guide.html").read_text(encoding="utf-8")
    check("guide.pending_table_retained", "PENDING_AUTHOR_INPUT" in guide_text, "Table S1.1 is not presented as a completed resource")
    check("guide.download_count", len(re.findall(r"\.(?:xlsx|csv|pdf)(?:\"|')", guide_text)) >= 17, "At least 17 download links")

    return {
        "schema_version": "1.0.0",
        "root": ".",
        "status": "PASS" if all(item["passed"] for item in checks) else "FAIL",
        "checks_passed": sum(item["passed"] for item in checks),
        "checks_total": len(checks),
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    report_path = args.report or root / "qa" / "static_validation.json"
    report = validate(root)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Static validation: {report['status']} ({report['checks_passed']}/{report['checks_total']})")
    for check in report["checks"]:
        if not check["passed"]:
            print(f"FAIL {check['name']}: {check['detail']}")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
