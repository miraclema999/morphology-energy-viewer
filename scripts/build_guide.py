#!/usr/bin/env python
"""Build the static supplementary guide from the curated release package."""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import shutil
from pathlib import Path

import markdown

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_ROOT = PROJECT_ROOT.parent / "文稿整理" / "Supplementary"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_manifest(source_root: Path) -> list[dict]:
    manifest_path = source_root / "MANIFEST_SHA256.csv"
    with manifest_path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("The supplementary manifest is empty")
    required = {"section", "kind", "label", "relative_path", "bytes", "sha256"}
    if not required.issubset(rows[0]):
        raise ValueError(f"Manifest columns do not include {sorted(required)}")
    return rows


def copy_payload(source_root: Path, output_root: Path, rows: list[dict]) -> list[dict]:
    public_rows = []
    for row in rows:
        relative = Path(row["relative_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unsafe supplementary path: {relative}")
        source = (source_root / relative).resolve()
        target = (output_root / relative).resolve()
        if source_root.resolve() not in source.parents or output_root.resolve() not in target.parents:
            raise ValueError(f"Supplementary path escapes its root: {relative}")
        if not source.is_file():
            raise FileNotFoundError(source)
        if sha256_file(source) != row["sha256"]:
            raise ValueError(f"Source hash mismatch: {relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if sha256_file(target) != row["sha256"]:
                raise FileExistsError(f"Refusing to overwrite a different payload: {target}")
        else:
            shutil.copy2(source, target)
        public_rows.append({
            "section": row["section"],
            "kind": row["kind"],
            "label": row["label"],
            "relative_path": relative.as_posix(),
            "bytes": int(row["bytes"]),
            "sha256": row["sha256"],
        })
    return public_rows


def build_html(source_root: Path, rows: list[dict]) -> str:
    source_text = (source_root / "Supplementary_Material_Guide_English.md").read_text(encoding="utf-8-sig")
    rewritten = re.sub(
        r"\]\((?!https?://|#|/)([^)]+)\)",
        lambda match: f"](supplementary/{match.group(1)})",
        source_text,
    )
    renderer = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists", "toc"])
    body = renderer.convert(rewritten)
    body = body.replace("<img ", '<img loading="lazy" decoding="async" ')
    figure_count = sum(row["kind"] == "figure" for row in rows)
    resource_count = sum(row["kind"] == "resource" for row in rows)
    return GUIDE_TEMPLATE.format(
        toc=renderer.toc,
        body=body,
        figure_count=figure_count,
        resource_count=resource_count,
        title=html.escape("Supplementary Material Guide"),
    )


GUIDE_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="Supplementary figures, tables and workbooks for the R2 manuscript.">
  <title>{title}</title>
  <link rel="stylesheet" href="assets/style.css">
  <style>
    .guide-header {{ background: #122d2a; color: white; }}
    .guide-header-inner {{ max-width: 1280px; margin: auto; padding: 28px 30px; display: flex; align-items: center; justify-content: space-between; gap: 20px; }}
    .guide-header h1 {{ font-size: clamp(25px, 4vw, 36px); }}
    .guide-header p {{ margin: 8px 0 0; color: #c9ddda; font-size: 12px; }}
    .guide-header .button {{ flex: 0 0 auto; }}
    .guide-layout {{ max-width: 1280px; margin: auto; padding: 28px 30px 60px; display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 24px; align-items: start; }}
    .guide-toc {{ position: sticky; top: 18px; padding: 17px; border: 1px solid var(--line); border-radius: 10px; background: white; font-size: 11px; }}
    .guide-toc > ul {{ margin: 0; padding-left: 17px; }}
    .guide-toc li {{ margin: 7px 0; }}
    .guide-toc li li {{ display: none; }}
    .guide-toc a {{ text-decoration: none; }}
    .guide-body {{ min-width: 0; padding: 25px 30px; border: 1px solid var(--line); border-radius: 12px; background: white; }}
    .guide-body h1 {{ font-size: 28px; }}
    .guide-body h2 {{ margin-top: 38px; padding-top: 20px; border-top: 1px solid var(--line); font-size: 20px; }}
    .guide-body h1 + blockquote, .guide-body h2:first-child {{ border-top: 0; }}
    .guide-body p, .guide-body li {{ font-size: 13px; line-height: 1.75; }}
    .guide-body blockquote {{ margin: 15px 0; padding: 10px 15px; border-left: 3px solid #9cc5bb; background: #f1f7f5; color: #536b65; }}
    .guide-body blockquote p {{ margin: 5px 0; font-size: 12px; }}
    .guide-body table {{ display: block; max-width: 100%; overflow-x: auto; border-collapse: collapse; font-size: 11px; }}
    .guide-body th, .guide-body td {{ padding: 8px 10px; border: 1px solid var(--line); text-align: left; }}
    .guide-body th {{ background: #f1f5f4; }}
    .guide-body img {{ display: block; width: auto; max-width: 100%; height: auto; margin: 15px auto 28px; border: 1px solid #e6ebed; border-radius: 7px; }}
    .guide-body a[download]::after {{ content: " ↓"; }}
    mark.figure-renumbered {{ padding: .08em .2em; border-radius: 3px; background: #fff1b8; color: inherit; }}
    .guide-inventory {{ margin-left: 8px; color: #a9c9c2; font-size: 11px; white-space: nowrap; }}
    @media (max-width: 800px) {{
      .guide-header-inner {{ padding: 22px 18px; display: block; }}
      .guide-header .button {{ margin-top: 15px; }}
      .guide-inventory {{ display: block; margin: 7px 0 0; }}
      .guide-layout {{ padding: 18px 14px 40px; grid-template-columns: 1fr; }}
      .guide-toc {{ position: static; }}
      .guide-body {{ padding: 19px 16px; }}
    }}
    @media print {{ .guide-toc, .guide-header .button {{ display: none; }} .guide-layout {{ display: block; }} .guide-header {{ background: white; color: var(--ink); }} }}
  </style>
</head>
<body>
  <a class="skip-link" href="#guide-content">Skip to supplementary content</a>
  <header class="guide-header"><div class="guide-header-inner">
    <div><p class="eyebrow">R2 · Packaged supplementary</p><h1>{title}</h1><p>{figure_count} figures · {resource_count} download resources · verified relative links<span class="guide-inventory">Table S1.1 remains pending author input.</span></p></div>
    <a class="button primary" href="index.html">Back to interactive viewer</a>
  </div></header>
  <main class="guide-layout" id="guide-content">
    <nav class="guide-toc" aria-label="Guide sections">{toc}</nav>
    <article class="guide-body">{body}</article>
  </main>
</body>
</html>
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    parser.add_argument("--output-root", type=Path, default=PROJECT_ROOT)
    args = parser.parse_args()
    source_root = args.source_root.resolve()
    output_root = args.output_root.resolve()
    if output_root != PROJECT_ROOT and output_root != PROJECT_ROOT.parent / "文稿整理" / "interactive_viewer_release":
        raise ValueError("Output must be the development project or its sanctioned release directory")
    rows = read_manifest(source_root)
    public_rows = copy_payload(source_root, output_root / "supplementary", rows)
    guide_html = build_html(source_root, rows)
    (output_root / "guide.html").write_text(guide_html, encoding="utf-8")
    (output_root / "supplementary" / "manifest.json").write_text(
        json.dumps({"schema_version": "1.0.0", "records": public_rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Built guide.html with {len(public_rows)} verified payload files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
