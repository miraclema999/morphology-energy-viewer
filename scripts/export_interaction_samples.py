# -*- coding: utf-8 -*-
"""Export per-sample signed full-pair SHAP interactions for all 24 conditions.

This script loads the repeat-1 refit models read-only (no retraining) and
recomputes the tree-path-dependent SHAP interaction tensor for the 410
Repeat-1 Test samples of every condition (3 cities x 2 weather scenarios x
2 loads x 2 frameworks).  Every unordered feature pair i < j is exported as
the signed full-pair interaction ``iv[:, i, j] + iv[:, j, i]``.

The data preparation and attribution logic mirrors
``analysis_workspace_updated_radiation/scripts/make_revision_main_figures.py``
(``_city_frame``, Repeat-1 Test split, model naming, TreeExplainer with
``feature_perturbation="tree_path_dependent"``), which is the archived source
of the 24 interaction panels and the pair summary table.

Outputs
-------
data/interaction_samples/<city>_<scenario>_<target>_<framework>.json  (x24)
data/interaction_samples_manifest.json
qa/interaction_samples_validation.json

Run with the isolated interpreter::

    C:/Users/mirac/anaconda3/python.exe -I \
        D:/SCI20261108/interactive_viewer/scripts/export_interaction_samples.py

Use ``--verify-only`` to re-run validation against the existing JSON files
without loading models or recomputing SHAP.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# Contract constants
# ---------------------------------------------------------------------------
SCHEMA_VERSION = "1.0.0"
RELEASE_ID = "R2-interactive-2026-11-30"
ANALYSIS_MODE = "repeat1_per_sample"
ATTRIBUTION_CONVENTION = "tree_path_dependent; full pair=2*offdiagonal"
UNIT = "kWh/m²"
SAMPLE_SET = "Test"
REPEAT = 1
N_SAMPLES_EXPECTED = 410
BACKGROUND_SIZE = 100
SEED = 20260423

# ---------------------------------------------------------------------------
# Paths (derived from this file, never written into payloads)
# ---------------------------------------------------------------------------
VIEWER_ROOT = Path(__file__).resolve().parents[1]
RESEARCH_ROOT = VIEWER_ROOT.parent
WORKSPACE = RESEARCH_ROOT / "analysis_workspace_updated_radiation"
BASELINE = WORKSPACE / "results" / "baseline"
TABLES = BASELINE / "tables"
MODELS = BASELINE / "models"
DATA_ROOT = WORKSPACE / "data_root"
S4_DIR = WORKSPACE / "results" / "figures" / "interaction_panels_2x2"

DATA_OUT = VIEWER_ROOT / "data" / "interaction_samples"
MANIFEST_PATH = VIEWER_ROOT / "data" / "interaction_samples_manifest.json"
QA_PATH = VIEWER_ROOT / "qa" / "interaction_samples_validation.json"

CITIES = ["Beijing", "Shanghai", "Guangzhou"]
SCENARIOS = ["Rural", "UHI"]
TARGETS = ["Heating", "Cooling"]
FRAMEWORKS = ["A_dimensions", "B_metrics"]
PAIR_COUNTS = {"A_dimensions": 21, "B_metrics": 45}
FEATURE_COUNTS = {"A_dimensions": 7, "B_metrics": 10}

# Column order used by the archived analysis for header-less CSVs.
_P13 = [
    "SampleID", "X", "Y", "X_site", "Y_site", "FAR", "BD",
    "ShadingDepth", "ShadingCount", "WWR", "floor_num", "AH", "PAR",
]
_R6 = ["SampleID", "FloorID", "NorthRad", "WestRad", "SouthRad", "EastRad"]

ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[A-Za-z0-9_.\-]+\\|file://|SCI20261108)"
)
NON_FINITE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])(NaN|Infinity|-Infinity)(?![A-Za-z0-9_])")

# Per-process cache of the city descriptor frame.
_FRAME_CACHE: dict[str, pd.DataFrame] = {}


# ---------------------------------------------------------------------------
# Descriptor frame and split (exact logic of make_revision_main_figures.py)
# ---------------------------------------------------------------------------
def _read_schema(path, cols):
    raw = pd.read_csv(path, header=None)
    if str(raw.iloc[0, 0]).strip().lower() in ("sampleid", "buildingid"):
        df = pd.read_csv(path)
        df.columns = [str(c).strip() for c in df.columns]
        return df.rename(columns={"BuildingID": "SampleID"})
    raw.columns = cols
    return raw


def _city_frame(city):
    d = DATA_ROOT / city
    p = (
        _read_schema(d / "Paramdata.csv", _P13)
        .dropna(subset=_P13[:10])
        .drop_duplicates()
    )
    p["SampleID"] = p["SampleID"].round().astype(int)
    dc = ["NorthRad", "WestRad", "SouthRad", "EastRad"]
    rad = _read_schema(d / "Raddata.csv", _R6)
    rad["SampleID"] = rad["SampleID"].round().astype(int)
    rad = rad.groupby("SampleID", as_index=False)[dc].sum()
    rad["total_rad"] = rad[dc].sum(axis=1)
    ns = _read_schema(next(d.glob("RaddataNoshade*.csv")), _R6)
    ns["SampleID"] = ns["SampleID"].round().astype(int)
    ns = ns.groupby("SampleID", as_index=False)[dc].sum()
    ns["total_rad0"] = ns[dc].sum(axis=1)
    df = p.merge(rad[["SampleID", "total_rad"]], on="SampleID").merge(
        ns[["SampleID", "total_rad0"]], on="SampleID"
    )
    df["SA"] = df["X_site"] * df["Y_site"]
    df["BA"] = df["X"] * df["Y"]
    df["BAR"] = df["X"] / df["Y"]
    df["surface_area"] = 2.0 * (df["X"] + df["Y"]) * df["AH"] + df["BA"]
    df["volume"] = df["BA"] * df["AH"]
    df["SVR"] = df["surface_area"] / df["volume"]
    df["BSR"] = df["surface_area"] / df["SA"]
    df["window_area"] = 2.0 * (df["X"] + df["Y"]) * df["AH"] * df["WWR"]
    df["RIwin"] = df["total_rad"] / df["window_area"]
    df["RIwin0"] = df["total_rad0"] / df["window_area"]
    df["SRFwin"] = (df["RIwin0"] - df["RIwin"]) / df["RIwin0"]
    return df.sort_values("SampleID").reset_index(drop=True)


def city_frame(city: str) -> pd.DataFrame:
    if city not in _FRAME_CACHE:
        _FRAME_CACHE[city] = _city_frame(city)
    return _FRAME_CACHE[city]


def load_feature_orders() -> dict[str, list[str]]:
    """Feature order exactly as listed in supplementary_model_inputs.csv."""
    path = TABLES / "supplementary_model_inputs.csv"
    table = pd.read_csv(path, encoding="utf-8-sig")
    orders: dict[str, list[str]] = {}
    for framework in FRAMEWORKS:
        features = [
            str(value) for value in table.loc[table["Framework"] == framework, "Feature"]
        ]
        if len(features) != len(set(features)):
            raise ValueError(f"duplicate feature in {framework}")
        if len(features) != FEATURE_COUNTS[framework]:
            raise ValueError(f"unexpected feature count for {framework}: {len(features)}")
        if len(features) * (len(features) - 1) // 2 != PAIR_COUNTS[framework]:
            raise ValueError(f"pair count mismatch for {framework}")
        orders[framework] = features
    # Cross-check against the archived run manifest.
    manifest_path = BASELINE / "analysis_manifest.json"
    if manifest_path.is_file():
        archived = json.loads(manifest_path.read_text(encoding="utf-8"))["frameworks"]
        for framework in FRAMEWORKS:
            if list(archived[framework]) != orders[framework]:
                raise ValueError(
                    f"feature order differs from analysis_manifest.json for {framework}"
                )
    return orders


def load_split_ids() -> tuple[np.ndarray, np.ndarray]:
    """Repeat-1 Test and Train SampleIDs (sorted, unique)."""
    splits = pd.read_csv(TABLES / "paired_split_ids.csv", encoding="utf-8-sig")
    r1 = splits[splits["Repeat"] == REPEAT]
    test_ids = np.sort(
        r1.loc[r1["Set"] == SAMPLE_SET, "SampleID"].astype(int).unique()
    )
    train_ids = np.sort(
        r1.loc[r1["Set"] == "Train", "SampleID"].astype(int).unique()
    )
    if len(test_ids) != N_SAMPLES_EXPECTED:
        raise ValueError(
            f"expected {N_SAMPLES_EXPECTED} Repeat-1 Test samples, got {len(test_ids)}"
        )
    return test_ids, train_ids


def condition_stem(city: str, scenario: str, target: str, framework: str) -> str:
    return f"{city.lower()}_{scenario.lower()}_{target.lower()}_{framework.lower()}"


def expected_conditions(feature_orders: dict[str, list[str]]) -> list[dict]:
    conditions = []
    for city in CITIES:
        for scenario in SCENARIOS:
            for target in TARGETS:
                for framework in FRAMEWORKS:
                    conditions.append(
                        {
                            "city": city,
                            "scenario": scenario,
                            "target": target,
                            "framework": framework,
                            "n_pairs": PAIR_COUNTS[framework],
                            "stem": condition_stem(city, scenario, target, framework),
                            "feature_order": feature_orders[framework],
                        }
                    )
    return conditions


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# JSON I/O
# ---------------------------------------------------------------------------
def write_json(path: Path, payload, compact: bool = False) -> bytes:
    if compact:
        text = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        )
    else:
        text = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2)
    data = text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return data


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Per-condition computation (runs in worker processes)
# ---------------------------------------------------------------------------
def compute_condition(job: dict) -> dict:
    """Compute one condition and write its compact JSON atomically."""
    import joblib
    import shap

    started = time.perf_counter()
    city = job["city"]
    scenario = job["scenario"]
    target = job["target"]
    framework = job["framework"]
    features = job["feature_order"]
    test_ids = np.asarray(job["test_ids"], dtype=int)
    train_ids = np.asarray(job["train_ids"], dtype=int)

    df = city_frame(city)
    test = (
        df[df["SampleID"].isin(test_ids)]
        .sort_values("SampleID")
        .reset_index(drop=True)
    )
    train = (
        df[df["SampleID"].isin(train_ids)]
        .sort_values("SampleID")
        .reset_index(drop=True)
    )
    if len(test) != N_SAMPLES_EXPECTED:
        raise ValueError(f"{city}: expected 410 test rows, got {len(test)}")

    model_path = MODELS / f"r01_{city}_{scenario}_{target}_{framework}.joblib"
    if not model_path.is_file():
        raise FileNotFoundError(f"missing model: {model_path.name}")
    model = joblib.load(model_path)

    bg = train[features].sample(BACKGROUND_SIZE, random_state=SEED).reset_index(drop=True)
    explainer = shap.TreeExplainer(
        model, bg, feature_perturbation="tree_path_dependent"
    )
    iv = explainer.shap_interaction_values(test[features])
    if isinstance(iv, list):
        iv = iv[0]
    iv = np.asarray(iv, dtype=np.float64)
    expected_shape = (len(test), len(features), len(features))
    if iv.shape != expected_shape:
        raise ValueError(f"{city}/{framework}: interaction shape {iv.shape} != {expected_shape}")

    sample_ids = [int(v) for v in test["SampleID"].to_numpy()]
    feature_values = {
        feature: [float(v) for v in test[feature].to_numpy(dtype=float)]
        for feature in features
    }
    for feature, values in feature_values.items():
        if not np.isfinite(np.asarray(values, dtype=float)).all():
            raise ValueError(f"non-finite descriptor values: {city}/{framework}/{feature}")

    pair_records = []
    for i in range(len(features)):
        for j in range(i + 1, len(features)):
            signed = iv[:, i, j] + iv[:, j, i]
            if not np.isfinite(signed).all():
                raise ValueError(
                    f"non-finite interaction values: {city}/{framework}/"
                    f"{features[i]}x{features[j]}"
                )
            pair_records.append(
                {
                    "feature_1": features[i],
                    "feature_2": features[j],
                    "mean_abs": float(np.mean(np.abs(signed))),
                    "mean_signed": float(np.mean(signed)),
                    "values": [float(v) for v in signed],
                }
            )
    if len(pair_records) != PAIR_COUNTS[framework]:
        raise ValueError(f"{framework}: exported {len(pair_records)} pairs")

    payload = {
        "schema_version": SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generated_utc": job["generated_utc"],
        "analysis_mode": ANALYSIS_MODE,
        "city": city,
        "scenario": scenario,
        "target": target,
        "framework": framework,
        "repeat": REPEAT,
        "sample_set": SAMPLE_SET,
        "n_samples": len(sample_ids),
        "attribution_convention": ATTRIBUTION_CONVENTION,
        "unit": UNIT,
        "feature_order": list(features),
        "sample_ids": sample_ids,
        "features": feature_values,
        "pairs": pair_records,
    }

    out_path = DATA_OUT / f"{job['stem']}.json"
    data = write_json(out_path, payload, compact=True)
    return {
        "index": job["index"],
        "city": city,
        "scenario": scenario,
        "target": target,
        "framework": framework,
        "coverage": "all_pairs",
        "n_samples": len(sample_ids),
        "n_pairs": len(pair_records),
        "relative_path": f"data/interaction_samples/{out_path.name}",
        "bytes": len(data),
        "sha256": sha256_bytes(data),
        "elapsed_seconds": time.perf_counter() - started,
    }


def run_export(workers: int) -> dict:
    feature_orders = load_feature_orders()
    test_ids, train_ids = load_split_ids()
    conditions = expected_conditions(feature_orders)
    generated_utc = utc_now()
    DATA_OUT.mkdir(parents=True, exist_ok=True)

    jobs = []
    for index, condition in enumerate(conditions):
        jobs.append(
            {
                "index": index,
                "generated_utc": generated_utc,
                "test_ids": test_ids.tolist(),
                "train_ids": train_ids.tolist(),
                **condition,
            }
        )

    started = time.perf_counter()
    results: list[dict] = []
    failures: list[str] = []
    with ProcessPoolExecutor(max_workers=workers) as executor:
        futures = {executor.submit(compute_condition, job): job for job in jobs}
        for future in as_completed(futures):
            job = futures[future]
            stem = job["stem"]
            try:
                record = future.result()
            except Exception as exc:  # noqa: BLE001 - report every condition failure
                failures.append(f"{stem}: {type(exc).__name__}: {exc}")
                print(f"FAIL {stem}: {type(exc).__name__}: {exc}", flush=True)
                continue
            results.append(record)
            print(
                f"[{len(results) + len(failures)}/{len(jobs)}] ok {stem} "
                f"({record['n_pairs']} pairs, {record['elapsed_seconds']:.1f}s)",
                flush=True,
            )
    if failures:
        raise RuntimeError(f"{len(failures)} condition(s) failed: {failures[:3]}")
    if len(results) != len(conditions):
        raise RuntimeError(f"expected {len(conditions)} results, got {len(results)}")

    results.sort(key=lambda record: record["index"])
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generated_utc": generated_utc,
        "analysis_mode": ANALYSIS_MODE,
        "records": [
            {
                "city": record["city"],
                "scenario": record["scenario"],
                "target": record["target"],
                "framework": record["framework"],
                "coverage": record["coverage"],
                "n_samples": record["n_samples"],
                "n_pairs": record["n_pairs"],
                "relative_path": record["relative_path"],
                "bytes": record["bytes"],
                "sha256": record["sha256"],
            }
            for record in results
        ],
    }
    write_json(MANIFEST_PATH, manifest, compact=False)
    elapsed = time.perf_counter() - started
    print(
        f"exported {len(results)} conditions in {elapsed:.1f}s "
        f"(max per-condition {max(r['elapsed_seconds'] for r in results):.1f}s)",
        flush=True,
    )
    return {"records": results, "elapsed_seconds": elapsed, "generated_utc": generated_utc}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
def _new_check(checks, check_id, description, passed, detail):
    checks.append(
        {
            "id": check_id,
            "description": description,
            "passed": bool(passed),
            "detail": detail,
        }
    )


def validate_outputs() -> dict:
    feature_orders = load_feature_orders()
    conditions = expected_conditions(feature_orders)
    test_ids, _ = load_split_ids()
    checks: list[dict] = []

    # --- manifest presence / contract -------------------------------------
    manifest = None
    if MANIFEST_PATH.is_file():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            manifest = None
            manifest_error = f"{type(exc).__name__}: {exc}"
        else:
            manifest_error = ""
    else:
        manifest_error = "missing"
    _new_check(
        checks,
        "manifest.present_and_parsable",
        "data/interaction_samples_manifest.json exists and is valid JSON.",
        manifest is not None,
        {"error": manifest_error},
    )
    if manifest is None:
        return _finish_report(checks, {}, [], manifest)

    expected_manifest_keys = {
        "schema_version",
        "release_id",
        "generated_utc",
        "analysis_mode",
        "records",
    }
    _new_check(
        checks,
        "manifest.keys",
        "Manifest has exactly the contracted top-level keys.",
        set(manifest) == expected_manifest_keys,
        {"keys": sorted(manifest)},
    )
    records = manifest.get("records", [])
    _new_check(
        checks,
        "manifest.release_metadata",
        "schema_version/release_id/analysis_mode match the contract.",
        manifest.get("schema_version") == SCHEMA_VERSION
        and manifest.get("release_id") == RELEASE_ID
        and manifest.get("analysis_mode") == ANALYSIS_MODE,
        {
            "schema_version": manifest.get("schema_version"),
            "release_id": manifest.get("release_id"),
            "analysis_mode": manifest.get("analysis_mode"),
        },
    )
    _new_check(
        checks,
        "manifest.record_count",
        "Manifest contains 24 records.",
        len(records) == 24,
        {"count": len(records)},
    )

    record_by_key = {}
    duplicate_keys = []
    for record in records:
        key = (
            record.get("city"),
            record.get("scenario"),
            record.get("target"),
            record.get("framework"),
        )
        if key in record_by_key:
            duplicate_keys.append("/".join(str(part) for part in key))
        record_by_key[key] = record
    _new_check(
        checks,
        "manifest.unique_conditions",
        "No duplicate condition records.",
        not duplicate_keys,
        {"duplicates": duplicate_keys},
    )

    # --- per-condition payload checks -------------------------------------
    payload_keys = {
        "schema_version",
        "release_id",
        "generated_utc",
        "analysis_mode",
        "city",
        "scenario",
        "target",
        "framework",
        "repeat",
        "sample_set",
        "n_samples",
        "attribution_convention",
        "unit",
        "feature_order",
        "sample_ids",
        "features",
        "pairs",
    }
    test_id_list = [int(v) for v in test_ids]

    missing_files = []
    byte_mismatches = []
    hash_mismatches = []
    contract_failures = []
    sample_id_failures = []
    length_failures = []
    finite_failures = []
    pair_order_failures = []
    mean_failures = []
    abs_path_hits = []
    non_finite_tokens = []

    payloads: dict[tuple, dict] = {}
    pair_lookup: dict[tuple, dict] = {}
    total_pairs = 0
    total_values = 0
    total_bytes = 0
    max_mean_abs_recompute = 0.0
    max_mean_signed_recompute = 0.0

    for condition in conditions:
        key = (
            condition["city"],
            condition["scenario"],
            condition["target"],
            condition["framework"],
        )
        stem = condition["stem"]
        expected_pairs = condition["n_pairs"]
        features = condition["feature_order"]
        record = record_by_key.get(key)
        if record is None:
            contract_failures.append(f"{stem}: missing manifest record")
            continue
        if record.get("coverage") != "all_pairs":
            contract_failures.append(f"{stem}: coverage != all_pairs")
        if record.get("n_samples") != N_SAMPLES_EXPECTED:
            contract_failures.append(f"{stem}: n_samples != 410")
        if record.get("n_pairs") != expected_pairs:
            contract_failures.append(f"{stem}: n_pairs != {expected_pairs}")
        expected_relative = f"data/interaction_samples/{stem}.json"
        if record.get("relative_path") != expected_relative:
            contract_failures.append(f"{stem}: unexpected relative_path")

        path = VIEWER_ROOT / record.get("relative_path", "")
        if not path.is_file():
            missing_files.append(stem)
            continue
        raw = path.read_bytes()
        total_bytes += len(raw)
        if len(raw) != record.get("bytes"):
            byte_mismatches.append(stem)
        if sha256_bytes(raw) != record.get("sha256"):
            hash_mismatches.append(stem)
        text = raw.decode("utf-8")
        if ABS_PATH_RE.search(text):
            abs_path_hits.append(stem)
        if NON_FINITE_TOKEN_RE.search(text):
            non_finite_tokens.append(stem)

        try:
            payload = json.loads(text)
        except Exception as exc:  # noqa: BLE001
            contract_failures.append(f"{stem}: invalid JSON ({type(exc).__name__})")
            continue
        payloads[key] = payload

        if set(payload) != payload_keys:
            contract_failures.append(
                f"{stem}: payload keys differ ({sorted(set(payload) ^ payload_keys)})"
            )
        for field, expected in (
            ("schema_version", SCHEMA_VERSION),
            ("release_id", RELEASE_ID),
            ("generated_utc", manifest.get("generated_utc")),
            ("analysis_mode", ANALYSIS_MODE),
            ("city", condition["city"]),
            ("scenario", condition["scenario"]),
            ("target", condition["target"]),
            ("framework", condition["framework"]),
            ("repeat", REPEAT),
            ("sample_set", SAMPLE_SET),
            ("n_samples", N_SAMPLES_EXPECTED),
            ("attribution_convention", ATTRIBUTION_CONVENTION),
            ("unit", UNIT),
        ):
            if payload.get(field) != expected:
                contract_failures.append(
                    f"{stem}: {field}={payload.get(field)!r} != {expected!r}"
                )
        if payload.get("feature_order") != features:
            contract_failures.append(f"{stem}: feature_order mismatch")
        if payload.get("sample_ids") != test_id_list:
            sample_id_failures.append(stem)
        feature_block = payload.get("features", {})
        if list(feature_block) != features:
            contract_failures.append(f"{stem}: features keys/order mismatch")
        for feature in features:
            values = feature_block.get(feature, [])
            if len(values) != N_SAMPLES_EXPECTED:
                length_failures.append(f"{stem}:features.{feature}={len(values)}")
            if not np.isfinite(np.asarray(values, dtype=float)).all():
                finite_failures.append(f"{stem}:features.{feature}")

        pairs = payload.get("pairs", [])
        if len(pairs) != expected_pairs:
            length_failures.append(f"{stem}:pairs={len(pairs)}")
        expected_pair_order = [
            (features[i], features[j])
            for i in range(len(features))
            for j in range(i + 1, len(features))
        ]
        actual_pair_order = [
            (pair.get("feature_1"), pair.get("feature_2")) for pair in pairs
        ]
        if actual_pair_order != expected_pair_order:
            pair_order_failures.append(stem)
        for pair in pairs:
            f1, f2 = pair.get("feature_1"), pair.get("feature_2")
            values = pair.get("values", [])
            if len(values) != N_SAMPLES_EXPECTED:
                length_failures.append(f"{stem}:{f1}x{f2}={len(values)}")
            arr = np.asarray(values, dtype=float)
            if not np.isfinite(arr).all():
                finite_failures.append(f"{stem}:{f1}x{f2}")
            recomputed_abs = float(np.mean(np.abs(arr)))
            recomputed_signed = float(np.mean(arr))
            diff_abs = abs(recomputed_abs - float(pair.get("mean_abs", np.nan)))
            diff_signed = abs(recomputed_signed - float(pair.get("mean_signed", np.nan)))
            max_mean_abs_recompute = max(max_mean_abs_recompute, diff_abs)
            max_mean_signed_recompute = max(max_mean_signed_recompute, diff_signed)
            if diff_abs > 1e-9 or diff_signed > 1e-9:
                mean_failures.append(f"{stem}:{f1}x{f2}")
            pair_lookup[(key, f1, f2)] = pair
            total_pairs += 1
            total_values += len(values)

    _new_check(
        checks,
        "payload.contract",
        "All 24 payloads carry the contracted keys and metadata values.",
        not contract_failures,
        {"failures": contract_failures[:20], "count": len(contract_failures)},
    )
    _new_check(
        checks,
        "files.present",
        "All 24 condition JSON files exist.",
        not missing_files,
        {"missing": missing_files},
    )
    _new_check(
        checks,
        "files.bytes_and_sha256",
        "Manifest bytes and sha256 match every file.",
        not byte_mismatches and not hash_mismatches,
        {"byte_mismatches": byte_mismatches, "hash_mismatches": hash_mismatches},
    )
    _new_check(
        checks,
        "payload.sample_ids_aligned",
        "sample_ids equals the Repeat-1 Test SampleID vector in every file.",
        not sample_id_failures,
        {"failures": sample_id_failures},
    )
    _new_check(
        checks,
        "payload.array_lengths",
        "Every feature and pair array has 410 values.",
        not length_failures,
        {"failures": length_failures[:20], "count": len(length_failures)},
    )
    _new_check(
        checks,
        "payload.finite_numbers",
        "All descriptor and interaction values are finite.",
        not finite_failures,
        {"failures": finite_failures[:20], "count": len(finite_failures)},
    )
    _new_check(
        checks,
        "payload.pair_order",
        "Pairs are exactly (i, j) with i < j in feature_order.",
        not pair_order_failures,
        {"failures": pair_order_failures},
    )
    _new_check(
        checks,
        "payload.means_match_values",
        "mean_abs == mean(abs(values)) and mean_signed == mean(values).",
        not mean_failures,
        {
            "failures": mean_failures[:20],
            "count": len(mean_failures),
            "max_abs_diff_mean_abs": max_mean_abs_recompute,
            "max_abs_diff_mean_signed": max_mean_signed_recompute,
        },
    )
    _new_check(
        checks,
        "payload.counts",
        "24 conditions, 410 samples, 792 pairs and 324720 values.",
        len(payloads) == 24
        and total_pairs == 792
        and total_values == 324720
        and all(
            len(payload.get("sample_ids", [])) == N_SAMPLES_EXPECTED
            for payload in payloads.values()
        ),
        {
            "conditions": len(payloads),
            "pairs": total_pairs,
            "values": total_values,
            "samples_per_condition": N_SAMPLES_EXPECTED,
        },
    )
    _new_check(
        checks,
        "payload.no_absolute_paths",
        "No absolute path token appears in any payload or the manifest.",
        not abs_path_hits,
        {"hits": abs_path_hits},
    )
    _new_check(
        checks,
        "payload.no_nan_infinity_tokens",
        "No non-finite numeric JSON tokens appear in any payload.",
        not non_finite_tokens,
        {"hits": non_finite_tokens},
    )

    # --- pair summary table ------------------------------------------------
    pair_table_path = TABLES / "interaction_pairs_repeat1_tree_path_dependent.csv"
    max_pair_diff = None
    pair_diff_worst = None
    if not pair_table_path.is_file():
        _new_check(
            checks,
            "source.pair_summary_available",
            "Archived pair summary table is available.",
            False,
            {"error": "missing"},
        )
    else:
        table = pd.read_csv(pair_table_path, encoding="utf-8-sig")
        table_map = {}
        for row in table.itertuples(index=False):
            table_map[
                (
                    (row.City, row.Scenario, row.Target, row.Framework),
                    row.Feature_1,
                    row.Feature_2,
                )
            ] = float(row.MeanAbsFullPairInteraction)
        missing_pairs = sorted(set(table_map) - set(pair_lookup))
        extra_pairs = sorted(set(pair_lookup) - set(table_map))
        max_pair_diff = 0.0
        for lookup_key, pair in pair_lookup.items():
            if lookup_key not in table_map:
                continue
            diff = abs(float(pair["mean_abs"]) - table_map[lookup_key])
            if diff > max_pair_diff:
                max_pair_diff = diff
                pair_diff_worst = {
                    "condition": condition_stem(*lookup_key[0]),
                    "pair": f"{lookup_key[1]} x {lookup_key[2]}",
                    "abs_diff": diff,
                }
        _new_check(
            checks,
            "source.pair_summary",
            "All 792 mean_abs values match the archived pair summary within 1e-4.",
            not missing_pairs
            and not extra_pairs
            and len(pair_lookup) == 792
            and max_pair_diff <= 1e-4,
            {
                "pairs_compared": len(pair_lookup),
                "missing": len(missing_pairs),
                "extra": len(extra_pairs),
                "tolerance": 1e-4,
                "max_abs_diff": max_pair_diff,
                "worst": pair_diff_worst,
            },
        )

    # --- Top-3 per-sample CSV comparison -----------------------------------
    max_top3_diff = None
    top3_worst = None
    top3_failures = []
    top3_columns = 0
    top3_conditions = 0
    missing_top3 = []
    for condition in conditions:
        key = (
            condition["city"],
            condition["scenario"],
            condition["target"],
            condition["framework"],
        )
        payload = payloads.get(key)
        if payload is None:
            continue
        suffix = (
            "SetA_dimensions"
            if condition["framework"] == "A_dimensions"
            else "SetB_indicators"
        )
        csv_name = (
            f"data_Fig_Interaction2x2_{condition['city']}_{condition['scenario']}_"
            f"{condition['target']}_{suffix}.csv"
        )
        csv_path = S4_DIR / csv_name
        if not csv_path.is_file():
            missing_top3.append(csv_name)
            continue
        top3_conditions += 1
        frame = pd.read_csv(csv_path)
        csv_ids = [int(v) for v in frame["SampleID"].tolist()]
        if csv_ids != payload["sample_ids"]:
            top3_failures.append(f"{condition['stem']}:SampleID order")
            continue
        matched_here = 0
        for pair in payload["pairs"]:
            column = (
                f"{pair['feature_1']}_x_{pair['feature_2']}"
                "__signed_full_pair_interaction"
            )
            if column not in frame.columns:
                continue
            matched_here += 1
            top3_columns += 1
            csv_values = frame[column].to_numpy(dtype=float)
            json_values = np.asarray(pair["values"], dtype=float)
            if len(csv_values) != len(json_values):
                top3_failures.append(f"{condition['stem']}:{column}:length")
                continue
            diff = float(np.max(np.abs(csv_values - json_values)))
            if max_top3_diff is None or diff > max_top3_diff:
                max_top3_diff = diff
                top3_worst = {
                    "condition": condition["stem"],
                    "pair": f"{pair['feature_1']} x {pair['feature_2']}",
                    "abs_diff": diff,
                }
            if diff > 1e-6:
                top3_failures.append(f"{condition['stem']}:{column}:{diff:.3g}")
        if matched_here != 3:
            top3_failures.append(f"{condition['stem']}:matched {matched_here} of 3")
    _new_check(
        checks,
        "source.top3_csv",
        "All 72 Top-3 per-sample values match the archived S4 CSVs within 1e-6.",
        not missing_top3
        and not top3_failures
        and top3_columns == 72
        and top3_conditions == 24
        and (max_top3_diff is not None and max_top3_diff <= 1e-6),
        {
            "conditions_compared": top3_conditions,
            "pairs_compared": top3_columns,
            "missing": missing_top3,
            "failures": top3_failures[:20],
            "tolerance": 1e-6,
            "max_abs_diff": max_top3_diff,
            "worst": top3_worst,
        },
    )

    report = _finish_report(
        checks,
        {
            "conditions": len(payloads),
            "samples_per_condition": N_SAMPLES_EXPECTED,
            "pairs": total_pairs,
            "values": total_values,
            "files": len(records),
            "total_bytes": total_bytes,
            "max_abs_diff_pair_summary": max_pair_diff,
            "max_abs_diff_top3": max_top3_diff,
            "max_abs_diff_mean_abs_recompute": max_mean_abs_recompute,
            "max_abs_diff_mean_signed_recompute": max_mean_signed_recompute,
        },
        records,
        manifest,
    )
    return report


def _finish_report(checks, summary, records, manifest) -> dict:
    failed = [check for check in checks if not check["passed"]]
    status = "PASS" if checks and not failed else "FAIL"
    return {
        "schema_version": SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generated_utc": (manifest or {}).get("generated_utc", utc_now()),
        "status": status,
        "analysis_mode": ANALYSIS_MODE,
        "summary": {
            "conditions": summary.get("conditions", 0),
            "samples_per_condition": summary.get(
                "samples_per_condition", N_SAMPLES_EXPECTED
            ),
            "pairs": summary.get("pairs", 0),
            "values": summary.get("values", 0),
            "files": summary.get("files", len(records)),
            "total_bytes": summary.get("total_bytes", 0),
            "max_abs_diff_pair_summary": summary.get("max_abs_diff_pair_summary"),
            "max_abs_diff_top3": summary.get("max_abs_diff_top3"),
            "max_abs_diff_mean_abs_recompute": summary.get(
                "max_abs_diff_mean_abs_recompute"
            ),
            "max_abs_diff_mean_signed_recompute": summary.get(
                "max_abs_diff_mean_signed_recompute"
            ),
        },
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workers",
        type=int,
        default=min(8, os.cpu_count() or 1),
        help="Worker processes for the 24 SHAP conditions (default: min(8, CPUs)).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip SHAP recomputation and validate existing JSON outputs.",
    )
    args = parser.parse_args(argv)

    started = time.perf_counter()
    if not args.verify_only:
        export_info = run_export(max(1, args.workers))
    else:
        export_info = {}

    report = validate_outputs()
    write_json(QA_PATH, report, compact=False)
    elapsed = time.perf_counter() - started

    summary = report["summary"]
    print("\n=== interaction samples validation ===")
    print(f"status                : {report['status']}")
    print(f"conditions            : {summary['conditions']}")
    print(f"pairs / values        : {summary['pairs']} / {summary['values']}")
    print(f"files / total bytes   : {summary['files']} / {summary['total_bytes']}")
    print(f"max diff pair summary : {summary['max_abs_diff_pair_summary']}")
    print(f"max diff Top-3 CSV    : {summary['max_abs_diff_top3']}")
    print(f"elapsed seconds       : {elapsed:.1f}")
    if report["status"] != "PASS":
        for check in report["checks"]:
            if not check["passed"]:
                print(f"FAILED CHECK {check['id']}: {check['detail']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
