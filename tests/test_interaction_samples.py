# -*- coding: utf-8 -*-
"""Tests for the per-sample interaction export (repeat-1, all pairs).

The tests read the generated JSON payloads only; they never load models or
recompute SHAP.  Run with the isolated interpreter::

    C:/Users/mirac/anaconda3/python.exe -I -m pytest \
        D:/SCI20261108/interactive_viewer/tests/test_interaction_samples.py -q
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import statistics
from pathlib import Path

import pytest

VIEWER_ROOT = Path(__file__).resolve().parents[1]
RESEARCH_ROOT = VIEWER_ROOT.parent
WORKSPACE = RESEARCH_ROOT / "analysis_workspace_updated_radiation"
TABLES = WORKSPACE / "results" / "baseline" / "tables"
S4_DIR = WORKSPACE / "results" / "figures" / "interaction_panels_2x2"

DATA_DIR = VIEWER_ROOT / "data" / "interaction_samples"
MANIFEST_PATH = VIEWER_ROOT / "data" / "interaction_samples_manifest.json"
QA_PATH = VIEWER_ROOT / "qa" / "interaction_samples_validation.json"

SCHEMA_VERSION = "1.0.0"
RELEASE_ID = "R2-interactive-2026-11-30"
ANALYSIS_MODE = "repeat1_per_sample"
ATTRIBUTION_CONVENTION = "tree_path_dependent; full pair=2*offdiagonal"
UNIT = "kWh/m²"
N_SAMPLES = 410
N_CONDITIONS = 24
N_PAIRS = 792
N_VALUES = 324720

CITIES = ["Beijing", "Shanghai", "Guangzhou"]
SCENARIOS = ["Rural", "UHI"]
TARGETS = ["Heating", "Cooling"]
FRAMEWORKS = ["A_dimensions", "B_metrics"]
FEATURES = {
    "A_dimensions": ["X_site", "Y_site", "X", "Y", "AH", "WWR", "SRFwin"],
    "B_metrics": ["SA", "PAR", "FAR", "BD", "BSR", "SVR", "BAR", "BA", "WWR", "SRFwin"],
}
N_PAIRS_BY_FRAMEWORK = {"A_dimensions": 21, "B_metrics": 45}

PAYLOAD_KEYS = {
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
MANIFEST_KEYS = {"schema_version", "release_id", "generated_utc", "analysis_mode", "records"}
RECORD_KEYS = {
    "city",
    "scenario",
    "target",
    "framework",
    "coverage",
    "n_samples",
    "n_pairs",
    "relative_path",
    "bytes",
    "sha256",
}
FILE_RE = re.compile(
    r"^(beijing|shanghai|guangzhou)_(rural|uhi)_(heating|cooling)_"
    r"(a_dimensions|b_metrics)\.json$"
)
ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\[A-Za-z0-9_.\-]+\\|file://|SCI20261108)")
NON_FINITE_RE = re.compile(r"(?<![A-Za-z0-9_])(NaN|Infinity|-Infinity)(?![A-Za-z0-9_])")


def condition_key(city, scenario, target, framework):
    return (city, scenario, target, framework)


def stem_for(city, scenario, target, framework):
    return f"{city.lower()}_{scenario.lower()}_{target.lower()}_{framework.lower()}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pair_order(features):
    return [
        (features[i], features[j])
        for i in range(len(features))
        for j in range(i + 1, len(features))
    ]


@pytest.fixture(scope="session")
def manifest():
    assert MANIFEST_PATH.is_file(), "missing data/interaction_samples_manifest.json"
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def payloads():
    loaded = {}
    for city in CITIES:
        for scenario in SCENARIOS:
            for target in TARGETS:
                for framework in FRAMEWORKS:
                    path = DATA_DIR / f"{stem_for(city, scenario, target, framework)}.json"
                    assert path.is_file(), f"missing payload {path.name}"
                    loaded[condition_key(city, scenario, target, framework)] = json.loads(
                        path.read_text(encoding="utf-8")
                    )
    return loaded


@pytest.fixture(scope="session")
def test_ids():
    if not (TABLES / "paired_split_ids.csv").is_file():
        return None
    with (TABLES / "paired_split_ids.csv").open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    ids = sorted(
        {
            int(row["SampleID"])
            for row in rows
            if row["Repeat"] == "1" and row["Set"] == "Test"
        }
    )
    return ids


# ---------------------------------------------------------------------------
# Manifest
# ---------------------------------------------------------------------------
def test_manifest_contract(manifest):
    assert set(manifest) == MANIFEST_KEYS
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["release_id"] == RELEASE_ID
    assert manifest["analysis_mode"] == ANALYSIS_MODE
    assert manifest["generated_utc"].endswith("Z")

    records = manifest["records"]
    assert len(records) == N_CONDITIONS
    seen = set()
    for record in records:
        assert set(record) == RECORD_KEYS
        key = condition_key(
            record["city"], record["scenario"], record["target"], record["framework"]
        )
        assert key not in seen
        seen.add(key)
        assert record["coverage"] == "all_pairs"
        assert record["n_samples"] == N_SAMPLES
        assert record["n_pairs"] == N_PAIRS_BY_FRAMEWORK[record["framework"]]
        expected_name = f"{stem_for(*key)}.json"
        assert record["relative_path"] == f"data/interaction_samples/{expected_name}"
        assert FILE_RE.match(expected_name)
        assert isinstance(record["bytes"], int) and record["bytes"] > 0
        assert re.fullmatch(r"[0-9a-f]{64}", record["sha256"])

    expected = {
        condition_key(city, scenario, target, framework)
        for city in CITIES
        for scenario in SCENARIOS
        for target in TARGETS
        for framework in FRAMEWORKS
    }
    assert seen == expected


def test_manifest_hashes_and_sizes(manifest):
    for record in manifest["records"]:
        path = VIEWER_ROOT / record["relative_path"]
        data = path.read_bytes()
        assert path.stat().st_size == record["bytes"]
        assert sha256_bytes(data) == record["sha256"]


# ---------------------------------------------------------------------------
# Payload contract
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("framework", FRAMEWORKS)
def test_payload_contract(payloads, manifest, city, scenario, target, framework):
    key = condition_key(city, scenario, target, framework)
    payload = payloads[key]
    assert set(payload) == PAYLOAD_KEYS
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["release_id"] == RELEASE_ID
    assert payload["generated_utc"] == manifest["generated_utc"]
    assert payload["analysis_mode"] == ANALYSIS_MODE
    assert payload["city"] == city
    assert payload["scenario"] == scenario
    assert payload["target"] == target
    assert payload["framework"] == framework
    assert payload["repeat"] == 1
    assert payload["sample_set"] == "Test"
    assert payload["n_samples"] == N_SAMPLES
    assert payload["attribution_convention"] == ATTRIBUTION_CONVENTION
    assert payload["unit"] == UNIT
    assert payload["feature_order"] == FEATURES[framework]
    assert list(payload["features"]) == FEATURES[framework]

    sample_ids = payload["sample_ids"]
    assert len(sample_ids) == N_SAMPLES
    assert sample_ids == sorted(sample_ids)
    assert len(set(sample_ids)) == N_SAMPLES
    assert all(isinstance(value, int) for value in sample_ids)

    features = FEATURES[framework]
    for feature in features:
        values = payload["features"][feature]
        assert len(values) == N_SAMPLES
        assert all(isinstance(value, float) for value in values)

    assert len(payload["pairs"]) == N_PAIRS_BY_FRAMEWORK[framework]
    assert [
        (pair["feature_1"], pair["feature_2"]) for pair in payload["pairs"]
    ] == pair_order(features)
    for pair in payload["pairs"]:
        assert set(pair) == {"feature_1", "feature_2", "mean_abs", "mean_signed", "values"}
        assert len(pair["values"]) == N_SAMPLES
        assert all(isinstance(value, float) for value in pair["values"])


def test_sample_ids_aligned(payloads, test_ids):
    first = None
    for payload in payloads.values():
        ids = payload["sample_ids"]
        assert len(ids) == N_SAMPLES
        if first is None:
            first = ids
        assert ids == first
    if test_ids is not None:
        assert first == test_ids


def test_counts_and_lengths(payloads):
    total_pairs = 0
    total_values = 0
    for payload in payloads.values():
        features = payload["feature_order"]
        for feature in features:
            assert len(payload["features"][feature]) == N_SAMPLES
        for pair in payload["pairs"]:
            assert len(pair["values"]) == N_SAMPLES
            total_pairs += 1
            total_values += len(pair["values"])
        assert len(payload["sample_ids"]) == N_SAMPLES
    assert len(payloads) == N_CONDITIONS
    assert total_pairs == N_PAIRS
    assert total_values == N_VALUES


def test_values_are_finite(payloads):
    for key, payload in payloads.items():
        label = "/".join(key)
        for feature, values in payload["features"].items():
            assert all(math.isfinite(value) for value in values), f"{label}:{feature}"
        for pair in payload["pairs"]:
            assert all(
                math.isfinite(value) for value in pair["values"]
            ), f"{label}:{pair['feature_1']}x{pair['feature_2']}"
            assert math.isfinite(pair["mean_abs"])
            assert math.isfinite(pair["mean_signed"])


def test_means_match_values(payloads):
    for key, payload in payloads.items():
        for pair in payload["pairs"]:
            values = pair["values"]
            mean_abs = statistics.fmean(abs(value) for value in values)
            mean_signed = statistics.fmean(values)
            assert pair["mean_abs"] == pytest.approx(mean_abs, abs=1e-9), (
                key,
                pair["feature_1"],
                pair["feature_2"],
            )
            assert pair["mean_signed"] == pytest.approx(mean_signed, abs=1e-9), (
                key,
                pair["feature_1"],
                pair["feature_2"],
            )


def test_no_absolute_paths_or_non_finite_tokens(manifest):
    paths = [MANIFEST_PATH] + [
        VIEWER_ROOT / record["relative_path"] for record in manifest["records"]
    ]
    if QA_PATH.is_file():
        paths.append(QA_PATH)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not ABS_PATH_RE.search(text), path.name
        assert not NON_FINITE_RE.search(text), path.name
        assert "\\u0000" not in text


# ---------------------------------------------------------------------------
# QA report
# ---------------------------------------------------------------------------
def test_qa_report_is_pass():
    assert QA_PATH.is_file()
    report = json.loads(QA_PATH.read_text(encoding="utf-8"))
    assert report["status"] == "PASS", [
        check for check in report["checks"] if not check["passed"]
    ]
    summary = report["summary"]
    assert summary["conditions"] == N_CONDITIONS
    assert summary["samples_per_condition"] == N_SAMPLES
    assert summary["pairs"] == N_PAIRS
    assert summary["values"] == N_VALUES
    assert summary["files"] == N_CONDITIONS
    assert summary["max_abs_diff_pair_summary"] <= 1e-4
    assert summary["max_abs_diff_top3"] <= 1e-6


# ---------------------------------------------------------------------------
# Archived-source cross-checks (skipped when the research tree is unavailable)
# ---------------------------------------------------------------------------
def test_pair_summary_agreement(payloads):
    path = TABLES / "interaction_pairs_repeat1_tree_path_dependent.csv"
    if not path.is_file():
        pytest.skip("archived pair summary table is not available")
    table = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            key = (
                condition_key(row["City"], row["Scenario"], row["Target"], row["Framework"]),
                row["Feature_1"],
                row["Feature_2"],
            )
            table[key] = float(row["MeanAbsFullPairInteraction"])

    exported = {}
    for condition, payload in payloads.items():
        for pair in payload["pairs"]:
            exported[(condition, pair["feature_1"], pair["feature_2"])] = pair["mean_abs"]

    assert len(table) == N_PAIRS
    assert set(table) == set(exported)
    max_diff = 0.0
    for key, value in table.items():
        max_diff = max(max_diff, abs(value - exported[key]))
    assert max_diff <= 1e-4


def _top3_name(condition):
    city, scenario, target, framework = condition
    suffix = "SetA_dimensions" if framework == "A_dimensions" else "SetB_indicators"
    return f"data_Fig_Interaction2x2_{city}_{scenario}_{target}_{suffix}.csv"


def test_top3_csv_agreement(payloads):
    if not S4_DIR.is_dir():
        pytest.skip("archived interaction panel directory is not available")
    compared = 0
    max_diff = 0.0
    for condition, payload in payloads.items():
        path = S4_DIR / _top3_name(condition)
        assert path.is_file(), path.name
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert [int(row["SampleID"]) for row in rows] == payload["sample_ids"]
        matched = 0
        for pair in payload["pairs"]:
            column = (
                f"{pair['feature_1']}_x_{pair['feature_2']}"
                "__signed_full_pair_interaction"
            )
            if column not in rows[0]:
                continue
            matched += 1
            compared += 1
            csv_values = [float(row[column]) for row in rows]
            assert len(csv_values) == N_SAMPLES
            for csv_value, json_value in zip(csv_values, pair["values"]):
                max_diff = max(max_diff, abs(csv_value - json_value))
        assert matched == 3, condition
    assert compared == 72
    assert max_diff <= 1e-6
