#!/usr/bin/env python3
"""Validate the published viewer data products.

Everything is re-derived from the public ``tables/`` copies (and, for
provenance, from the read-only source files) and compared against the JSON
payloads.  A failing check makes the process exit non-zero; the full report is
written to ``qa/data_validation.json``.

Run with the isolated interpreter, e.g.::

    python -I scripts/validate_viewer_data.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import pandas as pd

SCHEMA_VERSION = "1.0.0"
ENCODING = "utf-8-sig"

# Headline release facts quoted in the release note.  Record counts are *not*
# listed here on purpose: they are derived from the sources and cross-checked
# between JSON, tables and metadata.json.
RELEASE_CONTRACT = {
    "release_id": "R2-interactive-2026-11-30",
    "cities": 3,
    "samples_per_city": 2048,
    "framework_conditions": 24,
    "refits_per_condition": 30,
    "model_fits": 720,
    "s6_ablation_refits": 5040,
    "repeat1_only_conditions": 22,
    "guangzhou_cross_repeat_conditions": 2,
    "features_set_a": 7,
    "features_set_b": 10,
}

DATA_FILES = [
    "attribution.json",
    "ablation.json",
    "uhi.json",
    "interaction_repeat1.json",
    "interaction_guangzhou_repeats.json",
    "interaction_samples_manifest.json",
    "metadata.json",
]

REQUIRED_FIELDS = {
    "attribution": [
        "city", "scenario", "target", "framework", "feature", "group", "metric",
        "median", "p2_5", "p97_5", "n_repeats", "unit", "source_table",
    ],
    "ablation": [
        "city", "scenario", "target", "framework", "scheme", "scheme_label",
        "scheme_type", "metric", "median", "p2_5", "p97_5", "n_repeats", "unit",
        "delta_definition", "source_table",
    ],
    "uhi": [
        "city", "load", "n", "rural_mean", "uhi_mean", "delta_mean", "delta_median",
        "delta_percent", "wilcoxon_p", "signif", "unit", "source_table",
    ],
    "interaction_repeat1": [
        "city", "scenario", "target", "framework", "feature_1", "feature_2", "value",
        "n_repeats", "source_table",
    ],
    "guangzhou_repeats": [
        "framework", "repeat", "spearman_vs_repeat1", "top1_pair",
        "top3_matches_repeat1", "max_pair_deviation_rel_to_top1", "refit_r2",
        "archived_r2", "r2_diff", "source_table",
    ],
}

TOP_LEVEL_REQUIRED = {
    "attribution.json": ["schema_version", "records"],
    "ablation.json": ["schema_version", "records"],
    "uhi.json": ["schema_version", "records"],
    "interaction_repeat1.json": ["schema_version", "analysis_mode", "attribution_convention", "records"],
    "interaction_guangzhou_repeats.json": ["schema_version", "analysis_mode", "city", "scenario", "target", "records"],
    "interaction_samples_manifest.json": ["schema_version", "release_id", "generated_utc", "analysis_mode", "records"],
    "metadata.json": ["release_id", "generated_utc", "counts", "feature_order", "groups"],
}

# Representative records compared field-by-field against the published tables.
# Every dataset is covered by at least three independent records.
REPRESENTATIVES = [
    {
        "dataset": "attribution",
        "key": {"city": "Beijing", "scenario": "UHI", "target": "Cooling", "framework": "A_dimensions", "feature": "X_site", "metric": "NormalizedMeanAbsSHAP"},
        "table": "shap_importance_30_refits_summary.csv",
        "table_key": {"City": "Beijing", "Scenario": "UHI", "Target": "Cooling", "Framework": "A_dimensions", "Feature": "X_site"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Plot-scale",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Guangzhou", "scenario": "Rural", "target": "Heating", "framework": "B_metrics", "feature": "WWR", "metric": "NormalizedMeanAbsSHAP"},
        "table": "shap_importance_30_refits_summary.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "Rural", "Target": "Heating", "Framework": "B_metrics", "Feature": "WWR"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Facade-level",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Shanghai", "scenario": "Rural", "target": "Cooling", "framework": "A_dimensions", "feature": "SRFwin", "metric": "NormalizedMeanAbsSHAP"},
        "table": "shap_importance_30_refits_summary.csv",
        "table_key": {"City": "Shanghai", "Scenario": "Rural", "Target": "Cooling", "Framework": "A_dimensions", "Feature": "SRFwin"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Facade-level",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Beijing", "scenario": "Rural", "target": "Cooling", "framework": "A_dimensions", "feature": "SRFwin", "metric": "MeanAbsSHAP"},
        "table": "shap_importance_all_refits.csv",
        "table_key": {"City": "Beijing", "Scenario": "Rural", "Target": "Cooling", "Framework": "A_dimensions", "Feature": "SRFwin"},
        "recompute_column": "MeanAbsSHAP",
        "fields": {"n_repeats": "Repeat"},
        "group": "Facade-level",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Shanghai", "scenario": "UHI", "target": "Heating", "framework": "B_metrics", "feature": "BSR", "metric": "MeanAbsSHAP"},
        "table": "shap_importance_all_refits.csv",
        "table_key": {"City": "Shanghai", "Scenario": "UHI", "Target": "Heating", "Framework": "B_metrics", "Feature": "BSR"},
        "recompute_column": "MeanAbsSHAP",
        "fields": {},
        "group": "Plot-scale",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "feature": "BA", "metric": "MeanAbsSHAP"},
        "table": "shap_importance_all_refits.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Cooling", "Framework": "B_metrics", "Feature": "BA"},
        "recompute_column": "MeanAbsSHAP",
        "fields": {"n_repeats": "Repeat"},
        "group": "Building-form",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "feature": "BA", "metric": "XGBoost_gain_normalized"},
        "table": "importance_30_refits_summary.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Cooling", "Framework": "B_metrics", "Feature": "BA", "Method": "XGBoost_gain_normalized"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Building-form",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Beijing", "scenario": "Rural", "target": "Heating", "framework": "A_dimensions", "feature": "X", "metric": "XGBoost_gain_normalized"},
        "table": "importance_30_refits_summary.csv",
        "table_key": {"City": "Beijing", "Scenario": "Rural", "Target": "Heating", "Framework": "A_dimensions", "Feature": "X", "Method": "XGBoost_gain_normalized"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Building-form",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Shanghai", "scenario": "Rural", "target": "Cooling", "framework": "A_dimensions", "feature": "AH", "metric": "Permutation_delta_RMSE"},
        "table": "importance_30_refits_summary.csv",
        "table_key": {"City": "Shanghai", "Scenario": "Rural", "Target": "Cooling", "Framework": "A_dimensions", "Feature": "AH", "Method": "Permutation_delta_RMSE"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Building-form",
    },
    {
        "dataset": "attribution",
        "key": {"city": "Guangzhou", "scenario": "Rural", "target": "Heating", "framework": "B_metrics", "feature": "SVR", "metric": "Permutation_delta_RMSE"},
        "table": "importance_30_refits_summary.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "Rural", "Target": "Heating", "Framework": "B_metrics", "Feature": "SVR", "Method": "Permutation_delta_RMSE"},
        "fields": {"median": "Median", "p2_5": "P2_5", "p97_5": "P97_5", "n_repeats": "N_repeats"},
        "group": "Building-form",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Beijing", "scenario": "Rural", "target": "Cooling", "framework": "A_dimensions", "scheme": "without_WWR", "metric": "Delta_R2"},
        "table": "S6_key_results.csv",
        "table_key": {"City": "Beijing", "Scenario": "Rural", "Target": "Cooling", "Framework": "A_dimensions", "Ablation": "without_WWR"},
        "fields": {"median": "Delta_R2_Median", "p2_5": "Delta_R2_P2_5", "p97_5": "Delta_R2_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "single_feature",
        "scheme_label": "WWR removed",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Heating", "framework": "B_metrics", "scheme": "without_SVR", "metric": "Delta_RMSE"},
        "table": "S6_key_results.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Heating", "Framework": "B_metrics", "Ablation": "without_SVR"},
        "fields": {"median": "Delta_RMSE_Median", "p2_5": "Delta_RMSE_P2_5", "p97_5": "Delta_RMSE_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "single_feature",
        "scheme_label": "SVR removed",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Shanghai", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "scheme": "without_BSR", "metric": "Delta_R2"},
        "table": "S6_key_results.csv",
        "table_key": {"City": "Shanghai", "Scenario": "UHI", "Target": "Cooling", "Framework": "B_metrics", "Ablation": "without_BSR"},
        "fields": {"median": "Delta_R2_Median", "p2_5": "Delta_R2_P2_5", "p97_5": "Delta_R2_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "single_feature",
        "scheme_label": "BSR removed",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Shanghai", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "scheme": "remove_family:Facade-level", "metric": "Delta_R2"},
        "table": "Supplementary_Material_S7_family_interface_ablation.csv",
        "table_key": {"City": "Shanghai", "Scenario": "UHI", "Target": "Cooling", "Framework": "B_metrics", "Scheme": "remove_family:Facade-level"},
        "fields": {"median": "Delta_R2_median", "p2_5": "Delta_R2_P2_5", "p97_5": "Delta_R2_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "family",
        "scheme_label": "Facade-level removed",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Beijing", "scenario": "Rural", "target": "Heating", "framework": "A_dimensions", "scheme": "family_only:Plot-scale", "metric": "Delta_RMSE"},
        "table": "Supplementary_Material_S7_family_interface_ablation.csv",
        "table_key": {"City": "Beijing", "Scenario": "Rural", "Target": "Heating", "Framework": "A_dimensions", "Scheme": "family_only:Plot-scale"},
        "fields": {"median": "Delta_RMSE_median", "p2_5": "Delta_RMSE_P2_5", "p97_5": "Delta_RMSE_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "family",
        "scheme_label": "Plot-scale only",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Guangzhou", "scenario": "Rural", "target": "Cooling", "framework": "B_metrics", "scheme": "family_only:Building-form", "metric": "Share"},
        "table": "Supplementary_Material_S7_family_interface_ablation.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "Rural", "Target": "Cooling", "Framework": "B_metrics", "Scheme": "family_only:Building-form"},
        "fields": {"median": "Share_median", "p2_5": "Share_P2_5", "p97_5": "Share_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "family",
        "scheme_label": "Building-form only",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Shanghai", "scenario": "UHI", "target": "Heating", "framework": "B_metrics", "scheme": "only_interface", "metric": "Share"},
        "table": "Supplementary_Material_S7_family_interface_ablation.csv",
        "table_key": {"City": "Shanghai", "Scenario": "UHI", "Target": "Heating", "Scheme": "only_interface"},
        "fields": {"median": "Share_median", "p2_5": "Share_P2_5", "p97_5": "Share_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "interface",
        "scheme_label": "Interface trio only",
    },
    {
        "dataset": "ablation",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "scheme": "only_pure_plot", "metric": "Delta_RMSE"},
        "table": "Supplementary_Material_S7_family_interface_ablation.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Cooling", "Scheme": "only_pure_plot"},
        "fields": {"median": "Delta_RMSE_median", "p2_5": "Delta_RMSE_P2_5", "p97_5": "Delta_RMSE_P97_5", "n_repeats": "N_repeats"},
        "scheme_type": "interface",
        "scheme_label": "Pure plot-family only",
    },
    {
        "dataset": "uhi",
        "key": {"city": "Guangzhou", "load": "Cooling"},
        "table": "data_Fig_UHI_energy_shifts.csv",
        "table_key": {"City": "Guangzhou", "Load": "Cooling"},
        "fields": {"n": "N", "rural_mean": "Rural_mean", "uhi_mean": "UHI_mean", "delta_mean": "Delta_mean", "delta_median": "Delta_median", "wilcoxon_p": "Wilcoxon_p", "signif": "signif"},
    },
    {
        "dataset": "uhi",
        "key": {"city": "Beijing", "load": "Heating"},
        "table": "data_Fig_UHI_energy_shifts.csv",
        "table_key": {"City": "Beijing", "Load": "Heating"},
        "fields": {"n": "N", "rural_mean": "Rural_mean", "uhi_mean": "UHI_mean", "delta_mean": "Delta_mean", "delta_median": "Delta_median", "wilcoxon_p": "Wilcoxon_p", "signif": "signif"},
    },
    {
        "dataset": "interaction_repeat1",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Cooling", "framework": "A_dimensions", "feature_1": "X", "feature_2": "WWR"},
        "table": "interaction_pairs_repeat1_tree_path_dependent.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Cooling", "Framework": "A_dimensions", "Feature_1": "X", "Feature_2": "WWR"},
        "fields": {"value": "MeanAbsFullPairInteraction"},
    },
    {
        "dataset": "interaction_repeat1",
        "key": {"city": "Guangzhou", "scenario": "UHI", "target": "Cooling", "framework": "B_metrics", "feature_1": "WWR", "feature_2": "SRFwin"},
        "table": "interaction_pairs_repeat1_tree_path_dependent.csv",
        "table_key": {"City": "Guangzhou", "Scenario": "UHI", "Target": "Cooling", "Framework": "B_metrics", "Feature_1": "WWR", "Feature_2": "SRFwin"},
        "fields": {"value": "MeanAbsFullPairInteraction"},
    },
    {
        "dataset": "guangzhou_repeats",
        "key": {"framework": "A_dimensions", "repeat": 9},
        "table": "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv",
        "table_key": {"Framework": "A_dimensions", "Repeat": 9},
        "fields": {"spearman_vs_repeat1": "Spearman_vs_repeat1", "top1_pair": "Top1_pair", "top3_matches_repeat1": "Top3_matches_repeat1", "max_pair_deviation_rel_to_top1": "Max_pair_deviation_rel_to_top1", "refit_r2": "Refit_R2", "archived_r2": "Archived_R2", "r2_diff": "R2_diff"},
    },
    {
        "dataset": "guangzhou_repeats",
        "key": {"framework": "B_metrics", "repeat": 30},
        "table": "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv",
        "table_key": {"Framework": "B_metrics", "Repeat": 30},
        "fields": {"spearman_vs_repeat1": "Spearman_vs_repeat1", "top1_pair": "Top1_pair", "top3_matches_repeat1": "Top3_matches_repeat1", "max_pair_deviation_rel_to_top1": "Max_pair_deviation_rel_to_top1", "refit_r2": "Refit_R2", "archived_r2": "Archived_R2", "r2_diff": "R2_diff"},
    },
]

ABS_PATTERNS = [
    (re.compile(r"[A-Za-z]:[\\/]"), "windows drive path"),
    (re.compile(r"\\\\[A-Za-z0-9_.\-]+\\"), "UNC path"),
    (re.compile(r"file://", re.IGNORECASE), "file URI"),
    (re.compile(r"(?<![A-Za-z0-9_.\-])/(?:home|Users|mnt|root|tmp|var|opt)/"), "unix absolute path"),
    (re.compile(r"SCI20261108"), "internal project directory name"),
]

TOL = 1e-12
B10_TOL = 1e-6
SHARE_RATIO_TOL = 0.05


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding=ENCODING)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def quantile_triplet(values) -> tuple[float, float, float]:
    series = pd.to_numeric(pd.Series(list(values)), errors="raise")
    return (
        float(series.quantile(0.5)),
        float(series.quantile(0.025)),
        float(series.quantile(0.975)),
    )


def find_abs_paths(text: str) -> list[str]:
    hits: list[str] = []
    for pattern, label in ABS_PATTERNS:
        for match in pattern.finditer(text):
            start = max(0, match.start() - 40)
            end = min(len(text), match.end() + 40)
            snippet = text[start:end].replace("\n", " ").replace("\r", " ")
            hits.append(f"{label}: ...{snippet}...")
    return hits


def walk_strings(value, path="") -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if isinstance(value, str):
        out.append((path or "<root>", value))
    elif isinstance(value, dict):
        for key, item in value.items():
            out.extend(walk_strings(item, f"{path}.{key}" if path else str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            out.extend(walk_strings(item, f"{path}[{index}]"))
    return out


def match_rows(frame: pd.DataFrame, key: dict) -> pd.DataFrame:
    mask = pd.Series(True, index=frame.index)
    for column, value in key.items():
        if column not in frame.columns:
            return frame.iloc[0:0]
        mask &= frame[column].astype(str) == str(value)
    return frame[mask]


def numeric_equal(left, right) -> bool:
    try:
        a, b = float(left), float(right)
    except (TypeError, ValueError):
        return str(left) == str(right)
    if math.isnan(a) and math.isnan(b):
        return True
    return abs(a - b) <= TOL


def s7_row_framework(row) -> str:
    """S7 interface rows carry no Framework column: they are the Set B model."""
    value = row.get("Framework")
    if value is None:
        return "B_metrics"
    try:
        if pd.isna(value):
            return "B_metrics"
    except (TypeError, ValueError):
        return "B_metrics"
    return str(value)


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, check_id: str, description: str, passed: bool, **detail) -> bool:
        self.checks.append(
            {
                "id": check_id,
                "description": description,
                "passed": bool(passed),
                "detail": detail,
            }
        )
        return bool(passed)

    @property
    def failures(self) -> list[dict]:
        return [c for c in self.checks if not c["passed"]]


# --------------------------------------------------------------------------
# loaders
# --------------------------------------------------------------------------
def load_viewer(viewer_root: Path) -> tuple[dict, dict, dict]:
    data = {}
    for name in DATA_FILES:
        path = viewer_root / "data" / name
        with open(path, "r", encoding="utf-8") as handle:
            data[name] = json.load(handle)
    tables = {
        path.name: path for path in sorted((viewer_root / "tables").glob("*.csv"))
    }
    frames = {}
    qa_hashes_path = viewer_root / "qa" / "source_hashes.json"
    with open(qa_hashes_path, "r", encoding="utf-8") as handle:
        qa_hashes = json.load(handle)
    return data, frames, qa_hashes


def frame(tables: dict, name: str) -> pd.DataFrame:
    return read_csv(tables[name])


def data_records_of(viewer_root: Path, name: str) -> list:
    with open(viewer_root / "data" / name, "r", encoding="utf-8") as handle:
        return json.load(handle).get("records", [])


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------
def check_files(report: Report, viewer_root: Path, tables: dict) -> None:
    missing = [n for n in DATA_FILES if not (viewer_root / "data" / n).is_file()]
    report.add(
        "files.data_present",
        "All seven data JSON files exist, including the interaction sample manifest.",
        not missing,
        missing=missing,
    )
    expected_tables = {
        "shap_importance_30_refits_summary.csv",
        "shap_importance_all_refits.csv",
        "importance_30_refits_summary.csv",
        "interaction_pairs_repeat1_tree_path_dependent.csv",
        "supplementary_model_inputs.csv",
        "model_performance_all_refits.csv",
        "data_Fig_UHI_energy_shifts.csv",
        "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv",
        "interaction_repeat_consistency_B10_Guangzhou_UHI_Cooling.csv",
        "S6_condition_summary.csv",
        "S6_key_results.csv",
        "S6_all_5040_refits.csv",
        "S6_WWR_focus.csv",
        "S7_figure_data.csv",
        "S7_range_summary.csv",
        "Supplementary_Material_S7_family_interface_ablation.csv",
    }
    present = set(tables)
    report.add(
        "files.tables_present",
        "All 16 public tables are present.",
        present == expected_tables,
        missing=sorted(expected_tables - present),
        unexpected=sorted(present - expected_tables),
    )
    missing_qa = [n for n in ("source_hashes.json",) if not (viewer_root / "qa" / n).is_file()]
    report.add(
        "files.qa_present",
        "qa/source_hashes.json exists.",
        not missing_qa,
        missing=missing_qa,
    )


def check_schema(report: Report, data: dict) -> None:
    problems = []
    for name, required in TOP_LEVEL_REQUIRED.items():
        payload = data[name]
        missing = [key for key in required if key not in payload]
        if missing:
            problems.append({name: {"missing_top_level": missing}})
        if payload.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
            problems.append({name: {"schema_version": payload.get("schema_version")}})
    report.add(
        "schema.top_level_keys",
        "Every payload declares schema_version and the contract top-level keys.",
        not problems,
        problems=problems,
    )

    record_owner = {
        "attribution": ("attribution.json", "attribution"),
        "ablation": ("ablation.json", "ablation"),
        "uhi": ("uhi.json", "uhi"),
        "interaction_repeat1": ("interaction_repeat1.json", "interaction_repeat1"),
        "guangzhou_repeats": ("interaction_guangzhou_repeats.json", "guangzhou_repeats"),
    }
    problems = []
    for dataset, (filename, field_key) in record_owner.items():
        required = REQUIRED_FIELDS[dataset]
        for index, record in enumerate(data[filename]["records"]):
            if set(record) != set(required):
                problems.append(
                    {
                        "dataset": dataset,
                        "record": index,
                        "missing": sorted(set(required) - set(record)),
                        "unexpected": sorted(set(record) - set(required)),
                    }
                )
                break
    report.add(
        "schema.record_fields",
        "Record field names match the contract exactly (no missing, no extra fields).",
        not problems,
        problems=problems,
    )

    report.add(
        "schema.no_nan",
        "No NaN/Infinity token appears in any payload.",
        all(
            "NaN" not in json.dumps(data[name]) and "Infinity" not in json.dumps(data[name])
            for name in DATA_FILES
        ),
    )


def check_metadata(report: Report, data: dict, tables: dict, derived: dict) -> None:
    meta = data["metadata.json"]
    counts = meta["counts"]
    report.add(
        "metadata.release_identity",
        "release_id and generated_utc are present and well formed.",
        meta["release_id"] == RELEASE_CONTRACT["release_id"]
        and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", meta["generated_utc"])),
        release_id=meta["release_id"],
        generated_utc=meta["generated_utc"],
    )

    comparisons = {
        "cities": derived["cities"],
        "samples_per_city": derived["samples_per_city"],
        "framework_conditions": derived["conditions"],
        "refits_per_condition": derived["refits_per_condition"],
        "model_fits": derived["model_fits"],
        "s6_ablation_refits": derived["s6_refits"],
        "repeat1_only_conditions": derived["repeat1_only_conditions"],
        "guangzhou_cross_repeat_conditions": derived["gz_conditions"],
        "attribution_records_per_metric": derived["attribution_per_metric"],
        "attribution_records": len(data["attribution.json"]["records"]),
        "ablation_records": len(data["ablation.json"]["records"]),
        "interaction_repeat1_records": len(data["interaction_repeat1.json"]["records"]),
        "guangzhou_repeat_records": len(data["interaction_guangzhou_repeats.json"]["records"]),
        "uhi_records": len(data["uhi.json"]["records"]),
        "ablation_s6_records": derived["ablation_s6"],
        "ablation_s7_records": derived["ablation_s7"],
        "ablation_s7_share_records": derived["ablation_share"],
    }
    mismatches = {
        key: {"metadata": counts.get(key), "derived": value}
        for key, value in comparisons.items()
        if counts.get(key) != value
    }
    report.add(
        "metadata.counts_match_sources",
        "Every metadata count equals the value re-derived from the published tables and JSON.",
        not mismatches,
        mismatches=mismatches,
    )

    contract_map = {
        "cities": "cities",
        "samples_per_city": "samples_per_city",
        "framework_conditions": "conditions",
        "refits_per_condition": "refits_per_condition",
        "model_fits": "model_fits",
        "s6_ablation_refits": "s6_refits",
        "repeat1_only_conditions": "repeat1_only_conditions",
        "guangzhou_cross_repeat_conditions": "gz_conditions",
    }
    contracted = {
        contract_key: {"derived": derived[derived_key], "contract": RELEASE_CONTRACT[contract_key]}
        for contract_key, derived_key in contract_map.items()
        if derived[derived_key] != RELEASE_CONTRACT[contract_key]
    }
    report.add(
        "metadata.release_contract",
        "Derived headline figures match the release contract (3 cities, 2048, 24, 30, 720, 5040, 22, 2).",
        not contracted,
        mismatches=contracted,
    )

    registry = derived["registry"]
    axes = derived["axes"]
    order_problems = {}
    for key, axis in (
        ("city_order", "city"),
        ("scenario_order", "scenario"),
        ("target_order", "target"),
        ("framework_order", "framework"),
    ):
        values = meta.get(key) or []
        if len(values) != len(set(values)):
            order_problems[key] = "duplicate entries"
        elif set(values) != axes[axis]:
            order_problems[key] = {
                "missing": sorted(axes[axis] - set(values)),
                "unknown": sorted(set(values) - axes[axis]),
            }
    report.add(
        "metadata.axis_orders_cover_sources",
        "city/scenario/target/framework order lists are duplicate-free and cover exactly the observed values.",
        not order_problems,
        problems=order_problems,
        observed={axis: sorted(values) for axis, values in axes.items()},
    )

    feature_ok = meta["feature_order"] == {fw: list(v) for fw, v in registry["order"].items()}
    groups_ok = meta["groups"] == {
        fw: {g: list(f) for g, f in grp.items()} for fw, grp in registry["groups"].items()
    }
    report.add(
        "metadata.feature_order_and_groups",
        "feature_order and groups reproduce supplementary_model_inputs.csv.",
        feature_ok and groups_ok,
        feature_order_ok=feature_ok,
        groups_ok=groups_ok,
    )
    report.add(
        "metadata.evidence_notes",
        "Evidence notes cover SHAP recomputation, S6/S7 provenance, interface framework, "
        "no-zero-fill, UHI rounding and repeat-1 scope.",
        isinstance(meta.get("evidence"), list) and len(meta["evidence"]) >= 8,
        evidence_count=len(meta.get("evidence") or []),
    )


def check_attribution(report: Report, data: dict, tables: dict, registry: dict) -> None:
    records = data["attribution.json"]["records"]
    summary = frame(tables, "shap_importance_30_refits_summary.csv")
    all_refits = frame(tables, "shap_importance_all_refits.csv")
    importance = frame(tables, "importance_30_refits_summary.csv")
    keys = ["City", "Scenario", "Target", "Framework", "Feature"]

    expected_total = len(summary) * 4
    report.add(
        "attribution.row_count",
        "Attribution record count equals 4 metrics x the 204 condition-feature cells of the summary table.",
        len(records) == expected_total,
        actual=len(records),
        expected=expected_total,
    )

    per_metric = {}
    for metric in ("NormalizedMeanAbsSHAP", "MeanAbsSHAP", "XGBoost_gain_normalized", "Permutation_delta_RMSE"):
        per_metric[metric] = sum(1 for r in records if r["metric"] == metric)
    report.add(
        "attribution.per_metric_counts",
        "Each of the four metrics carries the same number of records as the summary table has rows.",
        all(value == len(summary) for value in per_metric.values()),
        per_metric=per_metric,
        summary_rows=len(summary),
    )

    seen = {}
    duplicates = []
    for index, record in enumerate(records):
        key = (
            record["city"], record["scenario"], record["target"],
            record["framework"], record["metric"], record["feature"],
        )
        if key in seen:
            duplicates.append({"key": list(key), "first": seen[key], "duplicate": index})
        seen[key] = index
    report.add(
        "attribution.unique_key",
        "city+scenario+target+framework+metric+feature is unique.",
        not duplicates,
        duplicate_count=len(duplicates),
        examples=duplicates[:5],
    )

    bad_n = [r for r in records if r["n_repeats"] != RELEASE_CONTRACT["refits_per_condition"]]
    report.add(
        "attribution.n_repeats_30",
        "Every attribution record reports n_repeats = 30.",
        not bad_n,
        violations=len(bad_n),
    )

    bad_interval = [
        r for r in records if not (r["p2_5"] <= r["median"] <= r["p97_5"])
    ]
    report.add(
        "attribution.interval_order",
        "p2_5 <= median <= p97_5 for every attribution record.",
        not bad_interval,
        violations=len(bad_interval),
        examples=[
            {"metric": r["metric"], "feature": r["feature"], "p2_5": r["p2_5"], "median": r["median"], "p97_5": r["p97_5"]}
            for r in bad_interval[:5]
        ],
    )

    conditions = {
        (r["city"], r["scenario"], r["target"], r["framework"]) for r in records
    }
    report.add(
        "attribution.conditions_24",
        "Attribution covers 24 framework-specific conditions (3 cities x 2 scenarios x 2 targets x 2 frameworks).",
        len(conditions) == RELEASE_CONTRACT["framework_conditions"],
        actual=len(conditions),
        expected=RELEASE_CONTRACT["framework_conditions"],
    )

    feature_counts = {
        fw: len({r["feature"] for r in records if r["framework"] == fw})
        for fw in registry["order"]
    }
    report.add(
        "attribution.set_a_7_set_b_10",
        "Set A carries 7 features and Set B carries 10, as registered in supplementary_model_inputs.csv.",
        feature_counts.get("A_dimensions") == RELEASE_CONTRACT["features_set_a"]
        and feature_counts.get("B_metrics") == RELEASE_CONTRACT["features_set_b"],
        feature_counts=feature_counts,
        expected={
            "A_dimensions": RELEASE_CONTRACT["features_set_a"],
            "B_metrics": RELEASE_CONTRACT["features_set_b"],
        },
    )

    order_ok = True
    group_ok = True
    for record in records:
        fw = record["framework"]
        features = registry["order"].get(fw, [])
        if record["feature"] not in features:
            order_ok = False
        if registry["group"][fw].get(record["feature"]) != record["group"]:
            group_ok = False
    report.add(
        "attribution.feature_registry",
        "Every feature belongs to its framework and every group equals Group_primary.",
        order_ok and group_ok,
        feature_known=order_ok,
        group_matches=group_ok,
    )

    units = {
        "NormalizedMeanAbsSHAP": "share",
        "MeanAbsSHAP": "kWh/m\u00b2",
        "XGBoost_gain_normalized": "share",
        "Permutation_delta_RMSE": "kWh/m\u00b2",
    }
    unit_problems = sorted(
        {r["metric"]: r["unit"] for r in records if r["unit"] != units[r["metric"]]}.items()
    )
    report.add(
        "attribution.units",
        "Units are share / kWh/m2 / share / kWh/m2 for the four metrics.",
        not unit_problems,
        mismatches=unit_problems,
    )

    source_ok = all(
        r["source_table"] in {
            "tables/shap_importance_30_refits_summary.csv",
            "tables/shap_importance_all_refits.csv",
            "tables/importance_30_refits_summary.csv",
        }
        for r in records
    )
    report.add(
        "attribution.source_tables",
        "Every record cites tables/... only.",
        source_ok,
    )

    # Full-table recomputation of the two SHAP metrics.
    index = {
        (r["city"], r["scenario"], r["target"], r["framework"], r["feature"]): r
        for r in records
        if r["metric"] == "NormalizedMeanAbsSHAP"
    }
    mismatches = []
    max_diff = 0.0
    for key, block in all_refits.groupby(keys, sort=False):
        median, low, high = quantile_triplet(block["NormalizedMeanAbsSHAP"])
        record = index.get(tuple(key))
        if record is None:
            mismatches.append({"key": list(key), "issue": "missing_normalized_record"})
            continue
        for field, expected in (("median", median), ("p2_5", low), ("p97_5", high)):
            diff = abs(record[field] - expected)
            max_diff = max(max_diff, diff)
            if diff > TOL:
                mismatches.append({"key": list(key), "field": field, "diff": diff})
    report.add(
        "attribution.shap_summary_recompute",
        "NormalizedMeanAbsSHAP reproduces the published summary from the 30 refits (all 204 cells, linear quantiles).",
        not mismatches and len(index) == len(summary),
        cells=len(index),
        max_abs_diff=max_diff,
        mismatches=mismatches[:5],
    )

    index = {
        (r["city"], r["scenario"], r["target"], r["framework"], r["feature"]): r
        for r in records
        if r["metric"] == "MeanAbsSHAP"
    }
    mismatches = []
    max_diff = 0.0
    cell_count = 0
    for key, block in all_refits.groupby(keys, sort=False):
        cell_count += 1
        median, low, high = quantile_triplet(block["MeanAbsSHAP"])
        record = index.get(tuple(key))
        if record is None:
            mismatches.append({"key": list(key), "issue": "missing_meanabsshap_record"})
            continue
        if record["n_repeats"] != int(block["Repeat"].nunique()):
            mismatches.append({"key": list(key), "issue": "n_repeats_mismatch"})
        for field, expected in (("median", median), ("p2_5", low), ("p97_5", high)):
            diff = abs(record[field] - expected)
            max_diff = max(max_diff, diff)
            if diff > TOL:
                mismatches.append({"key": list(key), "field": field, "diff": diff})
    report.add(
        "attribution.meanabsshap_recompute",
        "MeanAbsSHAP reproduces groupby(condition, feature) quantiles over the 30 refits.",
        not mismatches and cell_count == len(index),
        cells=cell_count,
        max_abs_diff=max_diff,
        mismatches=mismatches[:5],
    )

    mismatches = []
    for metric in ("XGBoost_gain_normalized", "Permutation_delta_RMSE"):
        subset = importance[importance["Method"] == metric]
        for _, row in subset.iterrows():
            record = {
                (r["city"], r["scenario"], r["target"], r["framework"], r["feature"]): r
                for r in records
                if r["metric"] == metric
            }.get((row["City"], row["Scenario"], row["Target"], row["Framework"], row["Feature"]))
            if record is None:
                mismatches.append({"metric": metric, "feature": row["Feature"], "issue": "missing"})
                continue
            for field, column in (("median", "Median"), ("p2_5", "P2_5"), ("p97_5", "P97_5")):
                if abs(record[field] - float(row[column])) > TOL:
                    mismatches.append({"metric": metric, "feature": row["Feature"], "field": field})
    report.add(
        "attribution.importance_parity",
        "XGBoost gain and permutation records match importance_30_refits_summary.csv exactly.",
        not mismatches,
        mismatches=mismatches[:5],
    )


def check_ablation(report: Report, data: dict, tables: dict, registry: dict) -> None:
    records = data["ablation.json"]["records"]
    s6 = frame(tables, "S6_key_results.csv")
    s7 = frame(tables, "Supplementary_Material_S7_family_interface_ablation.csv")

    standalone = s7[s7["Scheme"].astype(str).str.startswith(("family_only:", "only_"))]
    expected_total = len(s6) * 2 + len(s7) * 2 + len(standalone)
    report.add(
        "ablation.row_count",
        "Ablation record count equals S6 (x2 metrics) + S7 (x2 metrics) + standalone Share rows.",
        len(records) == expected_total,
        actual=len(records),
        expected=expected_total,
        s6_rows=len(s6),
        s7_rows=len(s7),
        standalone_rows=len(standalone),
    )

    seen = {}
    duplicates = []
    for index, record in enumerate(records):
        key = (
            record["city"], record["scenario"], record["target"], record["framework"],
            record["scheme"], record["metric"],
        )
        if key in seen:
            duplicates.append({"key": list(key), "first": seen[key], "duplicate": index})
        seen[key] = index
    report.add(
        "ablation.unique_key",
        "city+scenario+target+framework+scheme+metric is unique.",
        not duplicates,
        duplicate_count=len(duplicates),
        examples=duplicates[:5],
    )

    bad_n = [r for r in records if r["n_repeats"] != RELEASE_CONTRACT["refits_per_condition"]]
    report.add(
        "ablation.n_repeats_30",
        "Every ablation record reports n_repeats = 30.",
        not bad_n,
        violations=len(bad_n),
    )

    bad_interval = [r for r in records if not (r["p2_5"] <= r["median"] <= r["p97_5"])]
    report.add(
        "ablation.interval_order",
        "p2_5 <= median <= p97_5 for every ablation record.",
        not bad_interval,
        violations=len(bad_interval),
        examples=[
            {"scheme": r["scheme"], "metric": r["metric"], "p2_5": r["p2_5"], "median": r["median"], "p97_5": r["p97_5"]}
            for r in bad_interval[:5]
        ],
    )

    report.add(
        "ablation.delta_definition_present",
        "Every ablation record carries a non-empty delta_definition.",
        all(isinstance(r["delta_definition"], str) and r["delta_definition"] for r in records),
    )

    units = {"Delta_R2": "share", "Delta_RMSE": "kWh/m\u00b2", "Share": "share"}
    unit_problems = sorted(
        {r["metric"]: r["unit"] for r in records if r["unit"] != units[r["metric"]]}.items()
    )
    report.add(
        "ablation.units",
        "Delta_R2 and Share are shares; Delta_RMSE is kWh/m2.",
        not unit_problems,
        mismatches=unit_problems,
    )

    # S6: parity against the published key results.
    s6_records = [r for r in records if r["scheme_type"] == "single_feature"]
    expected_s6 = len(s6) * 2
    mismatches = []
    for _, row in s6.iterrows():
        for metric, prefix in (("Delta_R2", "Delta_R2"), ("Delta_RMSE", "Delta_RMSE")):
            hit = [
                r for r in s6_records
                if r["city"] == row["City"] and r["scenario"] == row["Scenario"]
                and r["target"] == row["Target"] and r["framework"] == row["Framework"]
                and r["scheme"] == row["Ablation"] and r["metric"] == metric
            ]
            if len(hit) != 1:
                mismatches.append({"scheme": row["Ablation"], "metric": metric, "hits": len(hit)})
                continue
            record = hit[0]
            for field, column in (("median", f"{prefix}_Median"), ("p2_5", f"{prefix}_P2_5"), ("p97_5", f"{prefix}_P97_5")):
                if abs(record[field] - float(row[column])) > TOL:
                    mismatches.append({"scheme": row["Ablation"], "metric": metric, "field": field})
    report.add(
        "ablation.s6_parity",
        "S6 Delta_R2 / Delta_RMSE match S6_key_results.csv row by row.",
        len(s6_records) == expected_s6 and not mismatches,
        records=len(s6_records),
        expected=expected_s6,
        mismatches=mismatches[:5],
    )

    # S6: independent recomputation from the 5040 per-refit rows.
    all_refits = frame(tables, "S6_all_5040_refits.csv")
    group_keys = ["City", "Scenario", "Target", "Framework", "Ablation"]
    mismatches = []
    max_diff = 0.0
    groups = 0
    lookup = {
        (r["city"], r["scenario"], r["target"], r["framework"], r["scheme"], r["metric"]): r
        for r in s6_records
    }
    for key, block in all_refits.groupby(group_keys, sort=False):
        groups += 1
        for metric, column in (("Delta_R2", "Delta_R2"), ("Delta_RMSE", "Delta_RMSE")):
            median, low, high = quantile_triplet(block[column])
            record = lookup.get(tuple(key) + (metric,))
            if record is None:
                mismatches.append({"key": list(key), "metric": metric, "issue": "missing"})
                continue
            if record["n_repeats"] != int(block["Repeat"].nunique()):
                mismatches.append({"key": list(key), "metric": metric, "issue": "n_repeats"})
            for field, expected in (("median", median), ("p2_5", low), ("p97_5", high)):
                diff = abs(record[field] - expected)
                max_diff = max(max_diff, diff)
                if diff > TOL:
                    mismatches.append({"key": list(key), "metric": metric, "field": field, "diff": diff})
    report.add(
        "ablation.s6_recompute_from_5040",
        "S6 summaries reproduce from the 5040 per-refit rows (30 refits x 168 ablation cells).",
        not mismatches and groups == len(s6),
        cells=groups,
        expected_cells=len(s6),
        max_abs_diff=max_diff,
        mismatches=mismatches[:5],
    )

    # S7: parity and taxonomy.
    s7_records = [r for r in records if r["scheme_type"] != "single_feature"]
    mismatches = []
    type_mismatches = []
    label_mismatches = []
    for _, row in s7.iterrows():
        raw_type = row.get("SchemeType")
        expected_type = (
            "interface"
            if raw_type is None or (isinstance(raw_type, float) and math.isnan(raw_type))
            else ("family" if str(raw_type) in ("family_only", "remove_family") else "interface")
        )
        expected_framework = "B_metrics" if expected_type == "interface" else row["Framework"]
        metrics = ["Delta_R2", "Delta_RMSE"]
        if str(row["Scheme"]).startswith(("family_only:", "only_")):
            metrics.append("Share")
        for metric in metrics:
            prefix = {"Delta_R2": "Delta_R2", "Delta_RMSE": "Delta_RMSE", "Share": "Share"}[metric]
            hit = [
                r for r in s7_records
                if r["city"] == row["City"] and r["scenario"] == row["Scenario"]
                and r["target"] == row["Target"] and r["framework"] == expected_framework
                and r["scheme"] == row["Scheme"] and r["metric"] == metric
            ]
            if len(hit) != 1:
                mismatches.append({"scheme": row["Scheme"], "metric": metric, "framework": expected_framework, "hits": len(hit)})
                continue
            record = hit[0]
            if record["scheme_type"] != expected_type:
                type_mismatches.append({"scheme": row["Scheme"], "json": record["scheme_type"], "expected": expected_type})
            if not record["scheme_label"] or record["scheme_label"] == record["scheme"]:
                label_mismatches.append({"scheme": row["Scheme"], "label": record["scheme_label"]})
            for field, column in (("median", f"{prefix}_median"), ("p2_5", f"{prefix}_P2_5"), ("p97_5", f"{prefix}_P97_5")):
                if abs(record[field] - float(row[column])) > TOL:
                    mismatches.append({"scheme": row["Scheme"], "metric": metric, "field": field})
    expected_s7 = len(s7) * 2 + len(standalone)
    report.add(
        "ablation.s7_parity",
        "S7 Delta_R2 / Delta_RMSE / Share match the 192-row published table row by row.",
        len(s7_records) == expected_s7 and not mismatches,
        records=len(s7_records),
        expected=expected_s7,
        mismatches=mismatches[:5],
    )
    report.add(
        "ablation.s7_scheme_type",
        "scheme_type is family for family_only/remove_family rows and interface otherwise.",
        not type_mismatches,
        mismatches=type_mismatches[:5],
    )
    report.add(
        "ablation.s7_scheme_label",
        "Every S7 record carries a readable label distinct from the raw scheme id.",
        not label_mismatches,
        mismatches=label_mismatches[:5],
    )

    share_records = [r for r in s7_records if r["metric"] == "Share"]
    share_keys = {(r["city"], r["scenario"], r["target"], r["framework"], r["scheme"]) for r in share_records}
    standalone_keys = {
        (row["City"], row["Scenario"], row["Target"], s7_row_framework(row), row["Scheme"])
        for _, row in standalone.iterrows()
    }
    non_standalone_share = [
        r for r in share_records
        if not str(r["scheme"]).startswith(("family_only:", "only_"))
    ]
    report.add(
        "ablation.share_scope",
        "Share exists for exactly the 96 standalone rows and for no removal scheme.",
        share_keys == standalone_keys and not non_standalone_share,
        share_records=len(share_records),
        standalone_rows=len(standalone_keys),
        missing=sorted(standalone_keys - share_keys)[:5],
        extra=sorted(share_keys - standalone_keys)[:5],
        non_standalone=non_standalone_share[:5],
    )

    # No zero filling for unmeasured combinations.
    zero_fill = []
    for record in records:
        if record["scheme"] in ("without_BAR", "without_PAR", "without_SA"):
            zero_fill.append({"kind": "set_b_single_descriptor", "scheme": record["scheme"]})
        if record["scheme_type"] == "interface" and record["framework"] == "A_dimensions":
            zero_fill.append({"kind": "set_a_interface", "framework": record["framework"]})
    s6_conditions = {
        (r["city"], r["scenario"], r["target"], r["framework"]) for r in s6_records
    }
    s6_features = {
        r["scheme"][len("without_"):] for r in s6_records if r["framework"] == "B_metrics"
    }
    report.add(
        "ablation.no_zero_fill",
        "No fabricated rows: no Set B BAR/PAR/SA single-descriptor removals and no Set A interface rows.",
        not zero_fill and not (s6_features & {"BAR", "PAR", "SA"}),
        violations=zero_fill[:5],
        set_b_single_descriptor_features=sorted(s6_features),
        s6_conditions=len(s6_conditions),
    )

    # S7 Share definition: source fields, standalone semantics, not Delta_R2.
    mismatches = []
    ratios = []
    for _, row in standalone.iterrows():
        framework = s7_row_framework(row)
        hit = [
            r for r in share_records
            if r["city"] == row["City"] and r["scenario"] == row["Scenario"]
            and r["target"] == row["Target"] and r["framework"] == framework
            and r["scheme"] == row["Scheme"]
        ]
        if len(hit) != 1:
            mismatches.append({"scheme": row["Scheme"], "issue": "share_record_count", "hits": len(hit)})
            continue
        record = hit[0]
        for field, column in (("median", "Share_median"), ("p2_5", "Share_P2_5"), ("p97_5", "Share_P97_5")):
            source_value = row[column]
            if pd.isna(source_value):
                mismatches.append({"scheme": row["Scheme"], "issue": f"{column}_null"})
            elif abs(record[field] - float(source_value)) > TOL:
                mismatches.append({"scheme": row["Scheme"], "field": field, "issue": "value"})
        if float(row["R2_median"]) != 0.0:
            ratios.append(abs(float(row["Share_median"]) / float(row["R2_median"]) - 1.0))
        delta = float(row["Delta_R2_median"])
        if abs(record["median"] - delta) <= 1e-6:
            mismatches.append({"scheme": row["Scheme"], "issue": "share_equals_delta_r2"})
    max_ratio = max(ratios) if ratios else float("nan")
    report.add(
        "ablation.s7_share_definition",
        "Share records come from the S7 Share_* fields and behave as standalone R2 / baseline R2 "
        "(|Share_median / R2_median - 1| <= 0.05), never as Delta_R2.",
        not mismatches and ratios and max_ratio <= SHARE_RATIO_TOL,
        rows=len(ratios),
        max_ratio_deviation=max_ratio,
        tolerance=SHARE_RATIO_TOL,
        mismatches=mismatches[:5],
    )

    condition_count = len({
        (r["city"], r["scenario"], r["target"], r["framework"])
        for r in s6_records
    })
    report.add(
        "ablation.conditions_24",
        "S6 covers the same 24 framework-specific conditions.",
        condition_count == RELEASE_CONTRACT["framework_conditions"],
        actual=condition_count,
        expected=RELEASE_CONTRACT["framework_conditions"],
    )


def check_uhi(report: Report, data: dict, tables: dict) -> None:
    records = data["uhi.json"]["records"]
    source = frame(tables, "data_Fig_UHI_energy_shifts.csv")

    report.add(
        "uhi.row_count",
        "UHI record count equals cities x loads in the source table.",
        len(records) == len(source),
        actual=len(records),
        expected=len(source),
    )

    seen = set()
    duplicates = []
    for record in records:
        key = (record["city"], record["load"])
        if key in seen:
            duplicates.append(list(key))
        seen.add(key)
    report.add(
        "uhi.unique_key",
        "city+load is unique.",
        not duplicates,
        duplicates=duplicates,
    )

    mismatches = []
    max_diff = 0.0
    for _, row in source.iterrows():
        hit = [r for r in records if r["city"] == row["City"] and r["load"] == row["Load"]]
        if len(hit) != 1:
            mismatches.append({"city": row["City"], "load": row["Load"], "hits": len(hit)})
            continue
        record = hit[0]
        for field, column in (
            ("n", "N"), ("rural_mean", "Rural_mean"), ("uhi_mean", "UHI_mean"),
            ("delta_mean", "Delta_mean"), ("delta_median", "Delta_median"),
            ("wilcoxon_p", "Wilcoxon_p"),
        ):
            if abs(float(record[field]) - float(row[column])) > TOL:
                mismatches.append({"city": row["City"], "load": row["Load"], "field": field})
        if record["signif"] != str(row["signif"]):
            mismatches.append({"city": row["City"], "load": row["Load"], "field": "signif"})
        expected_pct = 100.0 * (float(row["UHI_mean"]) - float(row["Rural_mean"])) / float(row["Rural_mean"])
        diff = abs(record["delta_percent"] - expected_pct)
        max_diff = max(max_diff, diff)
        if diff > 1e-6:
            mismatches.append({"city": row["City"], "load": row["Load"], "field": "delta_percent", "diff": diff})
    report.add(
        "uhi.parity_and_delta_percent",
        "UHI means match the source and delta_percent = 100*(UHI_mean - Rural_mean)/Rural_mean.",
        not mismatches,
        max_abs_percent_diff=max_diff,
        mismatches=mismatches[:5],
    )

    bad_n = [r for r in records if r["n"] != RELEASE_CONTRACT["samples_per_city"]]
    report.add(
        "uhi.n_2048",
        "Every UHI record reports n = 2048 samples.",
        not bad_n,
        violations=len(bad_n),
    )


def check_interaction(report: Report, data: dict, tables: dict, registry: dict) -> None:
    payload = data["interaction_repeat1.json"]
    records = payload["records"]
    source = frame(tables, "interaction_pairs_repeat1_tree_path_dependent.csv")

    report.add(
        "interaction.row_count",
        "Interaction snapshot record count equals the 792-row repeat-1 table.",
        len(records) == len(source),
        actual=len(records),
        expected=len(source),
    )

    seen = set()
    duplicates = []
    for record in records:
        key = (
            record["city"], record["scenario"], record["target"], record["framework"],
            record["feature_1"], record["feature_2"],
        )
        if key in seen:
            duplicates.append(list(key))
        seen.add(key)
    report.add(
        "interaction.unique_key",
        "city+scenario+target+framework+feature_1+feature_2 is unique.",
        not duplicates,
        duplicates=duplicates[:5],
    )

    expected_pairs = {
        (r["city"], r["scenario"], r["target"], r["framework"])
        for r in records
    }
    pair_counts = {}
    problems = []
    for key in expected_pairs:
        framework = key[3]
        n_features = len(registry["order"][framework])
        expected = n_features * (n_features - 1) // 2
        actual = sum(
            1 for r in records
            if (r["city"], r["scenario"], r["target"], r["framework"]) == key
        )
        pair_counts[framework] = expected
        if actual != expected:
            problems.append({"condition": list(key), "actual": actual, "expected": expected})
    report.add(
        "interaction.pairs_per_condition",
        "Each condition carries C(n,2) unordered pairs: 21 for Set A (7 features), 45 for Set B (10).",
        not problems,
        pairs_per_condition=pair_counts,
        problems=problems[:5],
    )

    report.add(
        "interaction.mode_and_n_repeats",
        "analysis_mode is repeat1_snapshot and every record has n_repeats = 1.",
        payload.get("analysis_mode") == "repeat1_snapshot"
        and all(r["n_repeats"] == 1 for r in records),
        analysis_mode=payload.get("analysis_mode"),
    )

    mismatches = []
    for _, row in source.iterrows():
        hit = [
            r for r in records
            if r["city"] == row["City"] and r["scenario"] == row["Scenario"]
            and r["target"] == row["Target"] and r["framework"] == row["Framework"]
            and r["feature_1"] == row["Feature_1"] and r["feature_2"] == row["Feature_2"]
        ]
        if len(hit) != 1:
            mismatches.append({"features": [row["Feature_1"], row["Feature_2"]], "hits": len(hit)})
            continue
        if abs(hit[0]["value"] - float(row["MeanAbsFullPairInteraction"])) > TOL:
            mismatches.append({"features": [row["Feature_1"], row["Feature_2"]], "field": "value"})
    report.add(
        "interaction.parity",
        "Every interaction value equals MeanAbsFullPairInteraction in the source table.",
        not mismatches,
        mismatches=mismatches[:5],
    )

    conditions = expected_pairs
    gz_payload = data["interaction_guangzhou_repeats.json"]
    gz = {
        (gz_payload["city"], gz_payload["scenario"], gz_payload["target"], record["framework"])
        for record in gz_payload["records"]
    }
    repeat1_only = len(conditions) - len(gz)
    report.add(
        "interaction.repeat1_only_conditions",
        "22 of the 24 framework conditions exist only as a repeat-1 snapshot.",
        repeat1_only == RELEASE_CONTRACT["repeat1_only_conditions"],
        actual=repeat1_only,
        expected=RELEASE_CONTRACT["repeat1_only_conditions"],
        conditions=len(conditions),
        guangzhou_conditions=len(gz),
    )


def check_guangzhou(report: Report, data: dict, tables: dict) -> None:
    payload = data["interaction_guangzhou_repeats.json"]
    records = payload["records"]
    source = frame(tables, "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv")
    b10 = frame(tables, "interaction_repeat_consistency_B10_Guangzhou_UHI_Cooling.csv")

    report.add(
        "gz.row_count",
        "Guangzhou repeat file count equals the 58-row combined Set A/Set B table.",
        len(records) == len(source),
        actual=len(records),
        source_rows=len(source),
    )

    seen = set()
    duplicates = []
    for record in records:
        key = (record["framework"], record["repeat"])
        if key in seen:
            duplicates.append(list(key))
        seen.add(key)
    report.add(
        "gz.unique_key",
        "framework+repeat is unique.",
        not duplicates,
        duplicates=duplicates,
    )

    report.add(
        "gz.header",
        "analysis_mode is repeat_consistency for Guangzhou / UHI / Cooling.",
        payload.get("analysis_mode") == "repeat_consistency"
        and payload.get("city") == "Guangzhou"
        and payload.get("scenario") == "UHI"
        and payload.get("target") == "Cooling",
    )

    repeats_ok = sorted({r["repeat"] for r in records}) == list(range(2, 31))
    report.add(
        "gz.repeats_2_to_30",
        "Both frameworks cover repeats 2-30 (repeat 1 is the reference).",
        repeats_ok,
        repeats=sorted({r["repeat"] for r in records}),
    )

    frameworks = sorted({r["framework"] for r in records})
    report.add(
        "gz.condition_count",
        "Two Guangzhou UHI Cooling conditions (Set A and Set B) have cross-repeat evidence.",
        len(frameworks) == RELEASE_CONTRACT["guangzhou_cross_repeat_conditions"],
        frameworks=frameworks,
    )

    mismatches = []
    for _, row in source.iterrows():
        hit = [
            r for r in records
            if r["framework"] == row["Framework"] and r["repeat"] == int(row["Repeat"])
        ]
        if len(hit) != 1:
            mismatches.append({"framework": row["Framework"], "repeat": int(row["Repeat"]), "hits": len(hit)})
            continue
        record = hit[0]
        for field, column in (
            ("spearman_vs_repeat1", "Spearman_vs_repeat1"),
            ("max_pair_deviation_rel_to_top1", "Max_pair_deviation_rel_to_top1"),
            ("refit_r2", "Refit_R2"),
            ("archived_r2", "Archived_R2"),
            ("r2_diff", "R2_diff"),
        ):
            if abs(record[field] - float(row[column])) > TOL:
                mismatches.append({"framework": row["Framework"], "repeat": int(row["Repeat"]), "field": field})
        if record["top1_pair"] != str(row["Top1_pair"]):
            mismatches.append({"framework": row["Framework"], "repeat": int(row["Repeat"]), "field": "top1_pair"})
        if record["top3_matches_repeat1"] != int(row["Top3_matches_repeat1"]):
            mismatches.append({"framework": row["Framework"], "repeat": int(row["Repeat"]), "field": "top3_matches_repeat1"})
    report.add(
        "gz.parity",
        "Every Guangzhou repeat record matches the 58-row source table.",
        not mismatches,
        mismatches=mismatches[:5],
    )

    # Cross-check against the separately produced B10 table.
    cross = []
    max_diff = 0.0
    for _, row in b10.iterrows():
        hit = [r for r in records if r["framework"] == "B_metrics" and r["repeat"] == int(row["Repeat"])]
        if len(hit) != 1:
            cross.append({"repeat": int(row["Repeat"]), "hits": len(hit)})
            continue
        record = hit[0]
        for field, column in (
            ("spearman_vs_repeat1", "Spearman_vs_repeat1"),
            ("max_pair_deviation_rel_to_top1", "Max_pair_deviation_rel_to_top1"),
            ("refit_r2", "Refit_R2"),
            ("archived_r2", "Archived_R2"),
            ("r2_diff", "R2_diff"),
        ):
            diff = abs(record[field] - float(row[column]))
            max_diff = max(max_diff, diff)
            if diff > B10_TOL:
                cross.append({"repeat": int(row["Repeat"]), "field": field, "diff": diff})
        if record["top1_pair"] != str(row["Top1_pair"]) or record["top3_matches_repeat1"] != int(row["Top3_matches_repeat1"]):
            cross.append({"repeat": int(row["Repeat"]), "field": "categorical"})
    report.add(
        "gz.b10_cross_check",
        "The Set B block reproduces the independent B10 table (tol 1e-6, printed rounding only).",
        not cross,
        rows=len(b10),
        max_abs_diff=max_diff,
        tolerance=B10_TOL,
        problems=cross[:5],
    )


def check_representatives(report: Report, data: dict, tables: dict) -> None:
    dataset_files = {
        "attribution": "attribution.json",
        "ablation": "ablation.json",
        "uhi": "uhi.json",
        "interaction_repeat1": "interaction_repeat1.json",
        "guangzhou_repeats": "interaction_guangzhou_repeats.json",
    }
    failures = []
    checked = 0
    for spec in REPRESENTATIVES:
        records = data[dataset_files[spec["dataset"]]]["records"]
        matches = [
            r for r in records
            if all(str(r.get(k)) == str(v) for k, v in spec["key"].items())
        ]
        if len(matches) != 1:
            failures.append({"key": spec["key"], "issue": "record_lookup", "hits": len(matches)})
            continue
        record = matches[0]
        checked += 1
        source = frame(tables, spec["table"])
        rows = match_rows(source, spec["table_key"])
        if len(rows) < 1:
            failures.append({"key": spec["key"], "issue": "table_lookup", "hits": len(rows)})
            continue
        row = rows.iloc[0]

        for field, column in spec["fields"].items():
            if column == "Repeat":
                if record[field] != int(rows["Repeat"].nunique()):
                    failures.append({"key": spec["key"], "field": field, "json": record[field]})
                continue
            if not numeric_equal(record[field], row[column]):
                failures.append(
                    {"key": spec["key"], "field": field, "json": record[field], "table": row[column]}
                )

        column = spec.get("recompute_column")
        if column:
            block = rows[column]
            median, low, high = quantile_triplet(block)
            for field, expected in (("median", median), ("p2_5", low), ("p97_5", high)):
                if abs(record[field] - expected) > TOL:
                    failures.append(
                        {"key": spec["key"], "field": field, "json": record[field], "table": expected}
                    )
            if record["n_repeats"] != int(rows["Repeat"].nunique()):
                failures.append({"key": spec["key"], "field": "n_repeats", "json": record["n_repeats"]})

        if "group" in spec and record.get("group") != spec["group"]:
            failures.append({"key": spec["key"], "field": "group", "json": record.get("group")})
        if "scheme_type" in spec and record.get("scheme_type") != spec["scheme_type"]:
            failures.append({"key": spec["key"], "field": "scheme_type", "json": record.get("scheme_type")})
        if "scheme_label" in spec and record.get("scheme_label") != spec["scheme_label"]:
            failures.append({"key": spec["key"], "field": "scheme_label", "json": record.get("scheme_label")})
        expected_table = "tables/" + spec["table"]
        if record.get("source_table") != expected_table:
            failures.append({"key": spec["key"], "field": "source_table", "json": record.get("source_table")})

    report.add(
        "records.representatives",
        "At least 12 fixed representative records match the published tables field by field.",
        not failures and checked >= 12,
        checked=checked,
        minimum=12,
        failures=failures[:10],
    )


def check_tables_and_paths(report: Report, viewer_root: Path, research_root: Path, qa_hashes: dict, tables: dict, public_only: bool = False) -> None:
    # Public payloads must not leak internal absolute paths.
    hits = []
    for name in DATA_FILES:
        text = (viewer_root / "data" / name).read_text(encoding="utf-8")
        hits.extend({"file": f"data/{name}", "hit": h} for h in find_abs_paths(text))
    for name, path in tables.items():
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = path.read_text(encoding="latin-1")
        hits.extend({"file": f"tables/{name}", "hit": h} for h in find_abs_paths(text))
    for name in ("data_validation.json", "source_hashes.json"):
        path = viewer_root / "qa" / name
        if path.is_file():
            hits.extend({"file": f"qa/{name}", "hit": h} for h in find_abs_paths(path.read_text(encoding="utf-8")))
    report.add(
        "paths.no_absolute_or_internal",
        "Public JSON and tables contain no absolute path and no internal project directory name.",
        not hits,
        violation_count=len(hits),
        examples=hits[:5],
    )

    # Every record's source_table must point at an existing published table.
    missing_refs = []
    for name in DATA_FILES:
        if name == "interaction_samples_manifest.json":
            continue
        payload = json.loads((viewer_root / "data" / name).read_text(encoding="utf-8"))
        for index, record in enumerate(payload.get("records", [])):
            reference = record.get("source_table")
            if not isinstance(reference, str) or not reference.startswith("tables/"):
                missing_refs.append({"file": f"data/{name}", "record": index, "source_table": reference})
                continue
            if not (viewer_root / reference).is_file():
                missing_refs.append({"file": f"data/{name}", "record": index, "missing": reference})
    report.add(
        "paths.source_table_refs",
        "Every record cites an existing tables/... path (never a source path or an absolute path).",
        not missing_refs,
        violations=len(missing_refs),
        examples=missing_refs[:5],
    )

    # Deep scan of JSON strings for values starting with a path separator.
    deep = []
    for name in DATA_FILES:
        payload = json.loads((viewer_root / "data" / name).read_text(encoding="utf-8"))
        for location, value in walk_strings(payload):
            if value.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", value):
                deep.append({"file": f"data/{name}", "location": location, "value": value})
    report.add(
        "paths.json_values_relative",
        "No JSON string value is an absolute path.",
        not deep,
        violations=deep[:5],
    )

    # Table copies and provenance hashes.
    recorded = {entry["table"]: entry for entry in qa_hashes.get("tables", [])}
    problems = []
    for name, path in tables.items():
        entry = recorded.get(f"tables/{name}")
        if entry is None:
            problems.append({"table": name, "issue": "missing_hash_entry"})
            continue
        digest = sha256_file(path)
        if digest != entry.get("sha256"):
            problems.append({"table": name, "issue": "hash_mismatch"})
        source_relative = entry.get("source", "")
        if not source_relative or re.match(r"^[A-Za-z]:", source_relative) or source_relative.startswith(("/", "\\")):
            problems.append({"table": name, "issue": "source_not_relative", "source": source_relative})
            continue
        if public_only:
            continue
        source_path = research_root / source_relative
        if not source_path.is_file():
            problems.append({"table": name, "issue": "source_missing", "source": source_relative})
            continue
        if sha256_file(source_path) != digest:
            problems.append({"table": name, "issue": "copy_not_identical_to_source"})
    report.add(
        "tables.hashes_and_provenance",
        "All 16 published tables match qa/source_hashes.json; original sources are also compared unless public-only mode is selected.",
        not problems and len(tables) == 16,
        tables=len(tables),
        problems=problems[:5],
    )

    # Source tables must contain the row counts the release claims.
    attribution_records = len(data_records_of(viewer_root, "attribution.json"))
    count_problems = {}
    expectations = {
        "model_performance_all_refits.csv": RELEASE_CONTRACT["model_fits"],
        "S6_all_5040_refits.csv": RELEASE_CONTRACT["s6_ablation_refits"],
        "shap_importance_30_refits_summary.csv": attribution_records // 4,
    }
    for name, expected in expectations.items():
        if name not in tables:
            count_problems[name] = "missing"
            continue
        actual = len(read_csv(tables[name]))
        if actual != expected:
            count_problems[name] = {"actual": actual, "expected": expected}
    report.add(
        "tables.row_counts",
        "Published tables carry 720 model fits, 5040 S6 refits and one SHAP cell per attribution/4 records.",
        not count_problems,
        problems=count_problems,
    )

    # S6 Selected_hyperparameters must parse with plain pandas and be valid JSON.
    try:
        s6 = read_csv(tables["S6_all_5040_refits.csv"])
        bad = 0
        for value in s6["Selected_hyperparameters"]:
            if pd.isna(value):
                bad += 1
                continue
            try:
                json.loads(str(value))
            except json.JSONDecodeError:
                bad += 1
        report.add(
            "tables.s6_hyperparameters_parse",
            "pandas reads S6_all_5040_refits.csv and every Selected_hyperparameters cell is valid JSON.",
            len(s6) == RELEASE_CONTRACT["s6_ablation_refits"] and bad == 0,
            rows=len(s6),
            unparsable=bad,
        )
    except Exception as exc:  # pragma: no cover - defensive
        report.add(
            "tables.s6_hyperparameters_parse",
            "pandas reads S6_all_5040_refits.csv and every Selected_hyperparameters cell is valid JSON.",
            False,
            error=f"{type(exc).__name__}: {exc}",
        )


def check_derived_registry(report: Report, registry: dict) -> None:
    counts = {fw: len(features) for fw, features in registry["order"].items()}
    report.add(
        "registry.feature_counts",
        "supplementary_model_inputs.csv registers 7 Set A features and 10 Set B features.",
        counts.get("A_dimensions") == RELEASE_CONTRACT["features_set_a"]
        and counts.get("B_metrics") == RELEASE_CONTRACT["features_set_b"],
        counts=counts,
    )


def check_interaction_samples(report: Report, viewer_root: Path, data: dict) -> None:
    manifest = data["interaction_samples_manifest.json"]
    records = manifest["records"]
    expected_conditions = {
        (r["city"], r["scenario"], r["target"], r["framework"])
        for r in data["interaction_repeat1.json"]["records"]
    }
    actual_conditions = {(r["city"], r["scenario"], r["target"], r["framework"]) for r in records}
    metadata_problems = []
    for record in records:
        expected_pairs = 21 if record["framework"] == "A_dimensions" else 45
        if record.get("coverage") != "all_pairs" or record.get("n_samples") != 410 or record.get("n_pairs") != expected_pairs:
            metadata_problems.append(record.get("relative_path"))
    report.add(
        "interaction_samples.manifest",
        "The sample manifest covers the same 24 conditions as the aggregate matrix, with 410 test samples and all pairs per condition.",
        len(records) == 24 and actual_conditions == expected_conditions and not metadata_problems,
        records=len(records),
        conditions=len(actual_conditions),
        problems=metadata_problems,
    )

    summary = {
        (r["city"], r["scenario"], r["target"], r["framework"], tuple(sorted((r["feature_1"], r["feature_2"])))): r["value"]
        for r in data["interaction_repeat1.json"]["records"]
    }
    hash_problems = []
    integrity_problems = []
    parity_problems = []
    max_mean_abs_diff = 0.0
    max_summary_diff = 0.0
    total_values = 0
    for record in records:
        relative = record["relative_path"]
        target = viewer_root / relative
        if not target.is_file():
            hash_problems.append({"path": relative, "issue": "missing"})
            continue
        if target.stat().st_size != record["bytes"] or sha256_file(target) != record["sha256"]:
            hash_problems.append({"path": relative, "issue": "bytes_or_sha256"})
        payload = json.loads(target.read_text(encoding="utf-8"))
        condition = (record["city"], record["scenario"], record["target"], record["framework"])
        if (payload["city"], payload["scenario"], payload["target"], payload["framework"]) != condition:
            integrity_problems.append({"path": relative, "issue": "condition_mismatch"})
        sample_ids = payload["sample_ids"]
        if len(sample_ids) != 410 or len(set(sample_ids)) != 410:
            integrity_problems.append({"path": relative, "issue": "sample_ids"})
        if len(payload["pairs"]) != record["n_pairs"]:
            integrity_problems.append({"path": relative, "issue": "pair_count"})
        for feature in payload["feature_order"]:
            if feature not in payload["features"] or len(payload["features"][feature]) != 410:
                integrity_problems.append({"path": relative, "issue": "feature_array", "feature": feature})
        for pair in payload["pairs"]:
            values = pair["values"]
            if len(values) != 410 or not all(math.isfinite(value) for value in values):
                integrity_problems.append({"path": relative, "issue": "pair_array", "pair": [pair["feature_1"], pair["feature_2"]]})
                continue
            total_values += len(values)
            mean_abs = sum(abs(value) for value in values) / len(values)
            mean_signed = sum(values) / len(values)
            max_mean_abs_diff = max(max_mean_abs_diff, abs(mean_abs - pair["mean_abs"]), abs(mean_signed - pair["mean_signed"]))
            key = (*condition, tuple(sorted((pair["feature_1"], pair["feature_2"]))))
            if key not in summary:
                parity_problems.append({"path": relative, "issue": "missing_summary", "pair": key[-1]})
                continue
            difference = abs(mean_abs - summary[key])
            max_summary_diff = max(max_summary_diff, difference)
            if difference > 1e-4:
                parity_problems.append({"path": relative, "issue": "summary_difference", "pair": key[-1], "difference": difference})
    report.add(
        "interaction_samples.payload_integrity",
        "All 24 payloads match manifest hashes and contain aligned finite 410-sample arrays.",
        not hash_problems and not integrity_problems and total_values == 324720,
        total_values=total_values,
        hash_problems=hash_problems[:5],
        integrity_problems=integrity_problems[:5],
    )
    report.add(
        "interaction_samples.aggregate_parity",
        "Every per-sample pair mean_abs and mean_signed recomputes, and every mean_abs matches the aggregate pair table within 1e-4.",
        not parity_problems and max_mean_abs_diff <= 1e-9,
        max_mean_abs_or_signed_diff=max_mean_abs_diff,
        max_abs_diff_pair_summary=max_summary_diff,
        parity_problems=parity_problems[:5],
    )


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------
def derive(research_root: Path, tables: dict, data: dict) -> dict:
    """Every headline figure, recomputed from the published tables."""
    summary = frame(tables, "shap_importance_30_refits_summary.csv")
    model_performance = frame(tables, "model_performance_all_refits.csv")
    s6_all = frame(tables, "S6_all_5040_refits.csv")
    uhi = frame(tables, "data_Fig_UHI_energy_shifts.csv")
    interaction = data["interaction_repeat1.json"]["records"]
    guangzhou = data["interaction_guangzhou_repeats.json"]["records"]
    registry = load_registry(tables)

    conditions = summary.groupby(["City", "Scenario", "Target", "Framework"]).size()
    refits = model_performance.groupby(
        ["City", "Scenario", "Target", "Framework"]
    )["Repeat"].nunique()

    interaction_conditions = {
        (r["city"], r["scenario"], r["target"], r["framework"]) for r in interaction
    }
    gz_frameworks = {r["framework"] for r in guangzhou}

    attribution = data["attribution.json"]["records"]
    ablation = data["ablation.json"]["records"]
    return {
        "cities": int(summary["City"].nunique()),
        "samples_per_city": int(uhi["N"].max()),
        "conditions": int(len(conditions)),
        "refits_per_condition": int(refits.max()),
        "model_fits": int(len(model_performance)),
        "s6_refits": int(len(s6_all)),
        "attribution_per_metric": len(attribution) // 4,
        "repeat1_only_conditions": len(interaction_conditions) - len(gz_frameworks),
        "gz_conditions": len(gz_frameworks),
        "ablation_s6": sum(1 for r in ablation if r["scheme_type"] == "single_feature"),
        "ablation_s7": sum(1 for r in ablation if r["scheme_type"] != "single_feature"),
        "ablation_share": sum(1 for r in ablation if r["metric"] == "Share"),
        "axes": {
            "city": {str(v) for v in summary["City"].unique()},
            "scenario": {str(v) for v in summary["Scenario"].unique()},
            "target": {str(v) for v in summary["Target"].unique()},
            "framework": {str(v) for v in summary["Framework"].unique()},
        },
        "registry": registry,
    }


def load_registry(tables: dict) -> dict:
    frame_ = read_csv(tables["supplementary_model_inputs.csv"])
    order: dict[str, list[str]] = {}
    group: dict[str, dict[str, str]] = {}
    groups: dict[str, dict[str, list[str]]] = {}
    index: dict[str, dict[str, int]] = {}
    for framework, block in frame_.groupby("Framework", sort=False):
        features = [str(v) for v in block["Feature"]]
        order[framework] = features
        group[framework] = dict(zip(features, [str(v) for v in block["Group_primary"]]))
        groups[framework] = {}
        for feature, primary in zip(features, [str(v) for v in block["Group_primary"]]):
            groups[framework].setdefault(primary, []).append(feature)
        index[framework] = {feature: i for i, feature in enumerate(features)}
    return {"order": order, "group": group, "groups": groups, "index": index}


def run_validation(viewer_root: Path, research_root: Path, public_only: bool = False) -> dict:
    viewer_root = Path(viewer_root).resolve()
    research_root = Path(research_root).resolve()
    report = Report()

    data, _frames, qa_hashes = load_viewer(viewer_root)
    tables = {path.name: path for path in sorted((viewer_root / "tables").glob("*.csv"))}
    registry = load_registry(tables)

    check_files(report, viewer_root, tables)
    check_schema(report, data)
    derived = derive(research_root, tables, data)
    check_derived_registry(report, registry)
    check_metadata(report, data, tables, derived)
    check_attribution(report, data, tables, registry)
    check_ablation(report, data, tables, registry)
    check_uhi(report, data, tables)
    check_interaction(report, data, tables, registry)
    check_interaction_samples(report, viewer_root, data)
    check_guangzhou(report, data, tables)
    check_representatives(report, data, tables)
    check_tables_and_paths(report, viewer_root, research_root, qa_hashes, tables, public_only=public_only)

    failures = report.failures
    return {
        "schema_version": SCHEMA_VERSION,
        "release_id": data["metadata.json"].get("release_id"),
        "generated_utc": pd.Timestamp.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "pass" if not failures else "fail",
        "provenance_scope": "published_tables_only" if public_only else "original_sources_and_published_tables",
        "summary": {
            "checks": len(report.checks),
            "passed": len(report.checks) - len(failures),
            "failed": len(failures),
            "failed_ids": [c["id"] for c in failures],
        },
        "derived": {
            key: value
            for key, value in derived.items()
            if key not in ("registry", "axes")
        },
        "record_counts": {
            "attribution": len(data["attribution.json"]["records"]),
            "ablation": len(data["ablation.json"]["records"]),
            "uhi": len(data["uhi.json"]["records"]),
            "interaction_repeat1": len(data["interaction_repeat1.json"]["records"]),
            "interaction_guangzhou_repeats": len(data["interaction_guangzhou_repeats.json"]["records"]),
        },
        "checks": report.checks,
    }


def main(argv: list[str] | None = None) -> int:
    viewer_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--research-root", default=str(viewer_root.parent))
    parser.add_argument("--viewer-root", default=str(viewer_root))
    parser.add_argument("--public-only", action="store_true", help="validate published table hashes without requiring original research files")
    args = parser.parse_args(argv)

    result = run_validation(Path(args.viewer_root), Path(args.research_root), public_only=args.public_only)
    out = Path(args.viewer_root) / "qa" / "data_validation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )

    summary = result["summary"]
    print(f"status: {result['status']}")
    print(f"checks: {summary['checks']}  passed: {summary['passed']}  failed: {summary['failed']}")
    for check in result["checks"]:
        if not check["passed"]:
            print(f"  FAIL {check['id']}: {check['description']}")
            print(f"       {json.dumps(check['detail'], ensure_ascii=False)[:400]}")
    print(f"report: {out}")
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
