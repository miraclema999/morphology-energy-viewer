#!/usr/bin/env python
"""Clear creator/tool metadata from release-copy XLSX and PDF payloads."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

import pikepdf

PROJECT_ROOT = Path(__file__).resolve().parents[1]
XSLX_CORE = "docProps/core.xml"
NAMESPACES = {
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "dcmitype": "http://purl.org/dc/dcmitype/",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}
for prefix, namespace in NAMESPACES.items():
    ET.register_namespace(prefix, namespace)
CREATOR_TAGS = (
    f"{{{NAMESPACES['dc']}}}creator",
    f"{{{NAMESPACES['cp']}}}lastModifiedBy",
)
XMP_CREATOR_KEYS = (
    "dc:creator", "xmp:CreatorTool", "pdf:Producer",
    "xmp:CreateDate", "xmp:ModifyDate", "xmp:MetadataDate",
)
INTERNAL_SOURCE_PREFIX = re.compile(
    r"[A-Za-z]:[\\/](?:[^<>\"]+?[\\/])?(?=(?:analysis_workspace_updated_radiation|Words_R2)[\\/])"
)
ABS_PATH_URL = re.compile(r'(<[^>]*\babsPath[^>]*\burl=")[^"]*(")', re.IGNORECASE)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sanitize_xlsx(path: Path) -> None:
    temporary = path.with_name(path.name + ".sanitizing")
    try:
        with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(temporary, "w") as target:
            for info in source.infolist():
                payload = source.read(info.filename)
                if info.filename == XSLX_CORE:
                    root = ET.fromstring(payload)
                    for element in root.iter():
                        if element.tag in CREATOR_TAGS:
                            element.text = ""
                    payload = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                if info.filename.endswith(".xml"):
                    text = ABS_PATH_URL.sub(r"\1\2", payload.decode("utf-8"))
                    payload = INTERNAL_SOURCE_PREFIX.sub("", text).encode("utf-8")
                target.writestr(info, payload)
        with zipfile.ZipFile(temporary, "r") as archive:
            if archive.testzip() is not None:
                raise ValueError(f"Corrupt sanitized workbook: {path.name}")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sanitize_pdf(path: Path) -> None:
    temporary = path.with_name(path.name + ".sanitizing")
    try:
        with pikepdf.open(path) as document:
            page_count = len(document.pages)
            for key in list(document.docinfo.keys()):
                del document.docinfo[key]
            document.docinfo["/Producer"] = ""
            with document.open_metadata() as metadata:
                for key in XMP_CREATOR_KEYS:
                    if key in metadata:
                        del metadata[key]
            document.save(temporary)
        # pikepdf always writes its own Producer on save. Replace that exact
        # metadata token with equal-length spaces so xref offsets stay valid.
        producer = f"pikepdf {pikepdf.__version__}".encode("ascii")
        payload = temporary.read_bytes()
        temporary.write_bytes(payload.replace(producer, b" " * len(producer)))
        with pikepdf.open(temporary) as document:
            if len(document.pages) != page_count:
                raise ValueError(f"PDF page count changed during sanitization: {path.name}")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def update_supplementary_manifest(root: Path, changes: list[dict]) -> None:
    manifest_path = root / "supplementary" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_path = {change["relative_path"]: change for change in changes}
    for record in manifest["records"]:
        relative = record["relative_path"]
        if relative not in by_path:
            continue
        change = by_path[relative]
        record["source_sha256"] = record["sha256"]
        record["sha256"] = change["sha256"]
        record["bytes"] = change["bytes"]
        record["metadata_transform"] = "creator_fields_and_internal_source_prefixes_cleared"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sanitize_tree(root: Path) -> list[dict]:
    root = root.resolve()
    if not (root / "data" / "metadata.json").is_file() or not (root / "supplementary" / "manifest.json").is_file():
        raise ValueError("Sanitization is only allowed inside a viewer release tree")
    changes = []
    supplementary = root / "supplementary"
    for path in sorted(supplementary.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".xlsx", ".pdf"}:
            continue
        before = sha256_file(path)
        if path.suffix.lower() == ".xlsx":
            sanitize_xlsx(path)
        else:
            sanitize_pdf(path)
        after = sha256_file(path)
        if after == before:
            raise ValueError(f"Metadata sanitization did not change {path.name}")
        changes.append({
            "relative_path": path.relative_to(supplementary).as_posix(),
            "source_sha256": before,
            "sha256": after,
            "bytes": path.stat().st_size,
        })
    update_supplementary_manifest(root, changes)
    return changes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    changes = sanitize_tree(args.root)
    print(f"Sanitized {len(changes)} release-copy Office/PDF payloads")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
