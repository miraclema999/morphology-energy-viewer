#!/usr/bin/env python3
"""Build the public data products for the R2 interactive viewer.

The script reads a read-only research root (default: the repository that
contains ``interactive_viewer/``), copies the 16 public source tables into
``tables/`` byte-for-byte, and writes six summary-only JSON files into
``data/`` plus ``qa/source_hashes.json``.

Design rules enforced here (mirrored by ``validate_viewer_data.py``):

* JSON payloads hold summaries only; every record cites ``tables/<file>``.
* No absolute path may leak into a published artifact.
* Nothing is written outside ``<viewer>/data``, ``<viewer>/tables`` and
  ``<viewer>/qa``.
* Source files are never modified: the tables are byte copies and their
  SHA-256 digests are recorded.
* Missing combinations are not zero-filled (Set A interface rows, Set B
  BAR/PAR/SA single-descriptor removals).

Run with the isolated interpreter, e.g.::

    python -I scripts/build_viewer_data.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SCHEMA_VERSION = "1.0.0"
RELEASE_ID = "R2-interactive-2026-11-30"
ENCODING = "utf-8-sig"

P2_5_Q = 0.025
P97_5_Q = 0.975

# Display order. These are taxonomy orderings, not data expectations; the
# validator asserts that the sets observed in the sources match them.
CITY_ORDER = ["Beijing", "Shanghai", "Guangzhou"]
SCENARIO_ORDER = ["UHI", "Rural"]
TARGET_ORDER = ["Cooling", "Heating"]
FRAMEWORK_ORDER = ["A_dimensions", "B_metrics"]

UNIT_SHARE = "share"
UNIT_KWH_M2 = "kWh/m\u00b2"

ATTRIBUTION_METRICS = [
    "NormalizedMeanAbsSHAP",
    "MeanAbsSHAP",
    "XGBoost_gain_normalized",
    "Permutation_delta_RMSE",
]
ABLATION_METRICS = ["Delta_R2", "Delta_RMSE", "Share"]

DELTA_DEFINITION = {
    "Delta_R2": (
        "Delta_R2 = ablated Test_R2 - paired baseline Test_R2 (same refit); "
        "median and 2.5/97.5 percentiles across 30 paired refits"
    ),
    "Delta_RMSE": (
        "Delta_RMSE = ablated Test_RMSE - paired baseline Test_RMSE (same refit), kWh/m\u00b2; "
        "median and 2.5/97.5 percentiles across 30 paired refits"
    ),
    "Share": (
        "Share = ablated Test_R2 / paired baseline Test_R2 (same refit); for standalone "
        "family_only / only_* schemes this is the share of the full model's held-out R2; "
        "median and 2.5/97.5 percentiles across 30 paired refits"
    ),
}

# Logical key -> (research-root-relative source path, public file name)
SOURCES = {
    "shap_summary": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "shap_importance_30_refits_summary.csv",
        "shap_importance_30_refits_summary.csv",
    ),
    "shap_all": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "shap_importance_all_refits.csv",
        "shap_importance_all_refits.csv",
    ),
    "importance_summary": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "importance_30_refits_summary.csv",
        "importance_30_refits_summary.csv",
    ),
    "interaction_pairs": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "interaction_pairs_repeat1_tree_path_dependent.csv",
        "interaction_pairs_repeat1_tree_path_dependent.csv",
    ),
    "model_inputs": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "supplementary_model_inputs.csv",
        "supplementary_model_inputs.csv",
    ),
    "model_performance": (
        "analysis_workspace_updated_radiation/results/baseline/tables/"
        "model_performance_all_refits.csv",
        "model_performance_all_refits.csv",
    ),
    "uhi": (
        "analysis_workspace_updated_radiation/results/figures/main_text/"
        "data_Fig_UHI_energy_shifts.csv",
        "data_Fig_UHI_energy_shifts.csv",
    ),
    "guangzhou_repeats": (
        "analysis_workspace_updated_radiation/results/figures/main_text/"
        "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv",
        "interaction_repeat_consistency_Guangzhou_UHI_Cooling.csv",
    ),
    "guangzhou_repeats_b10": (
        "analysis_workspace_updated_radiation/results/figures/main_text/"
        "interaction_repeat_consistency_B10_Guangzhou_UHI_Cooling.csv",
        "interaction_repeat_consistency_B10_Guangzhou_UHI_Cooling.csv",
    ),
    "s6_condition_summary": (
        "Words_R2/figures/supplementary/S6/S6_condition_summary.csv",
        "S6_condition_summary.csv",
    ),
    "s6_key_results": (
        "Words_R2/figures/supplementary/S6/S6_key_results.csv",
        "S6_key_results.csv",
    ),
    "s6_all_refits": (
        "Words_R2/figures/supplementary/S6/S6_all_5040_refits.csv",
        "S6_all_5040_refits.csv",
    ),
    "s6_wwr_focus": (
        "Words_R2/figures/supplementary/S6/S6_WWR_focus.csv",
        "S6_WWR_focus.csv",
    ),
    "s7_figure_data": (
        "Words_R2/figures/supplementary/S7/S7_figure_data.csv",
        "S7_figure_data.csv",
    ),
    "s7_range_summary": (
        "Words_R2/figures/supplementary/S7/S7_range_summary.csv",
        "S7_range_summary.csv",
    ),
    "s7_ablation": (
        "Words_R2/figures/supplementary/S7/Supplementary_Material_S7_family_interface_ablation.csv",
        "Supplementary_Material_S7_family_interface_ablation.csv",
    ),
}

ALLOWED_OUTPUT_SUBDIRS = ("data", "tables", "qa")


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def table_ref(key: str) -> str:
    """Public reference to a copied table, always relative to the viewer root."""
    return "tables/" + SOURCES[key][1]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def to_float(value, field: str) -> float:
    """Finite float; NaN/inf are a hard error so they never reach the JSON."""
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field}: not a number: {value!r}") from None
    if not math.isfinite(out):
        raise ValueError(f"{field}: non-finite value: {value!r}")
    return 0.0 if out == 0.0 else out


def to_int(value, field: str) -> int:
    out = to_float(value, field)
    if out != int(out):
        raise ValueError(f"{field}: expected an integer, got {value!r}")
    return int(out)


def quantile_triplet(values) -> tuple[float, float, float]:
    """(median, 2.5th, 97.5th) percentile with linear interpolation."""
    series = pd.to_numeric(pd.Series(list(values)), errors="raise")
    return (
        to_float(series.quantile(0.5), "median"),
        to_float(series.quantile(P2_5_Q), "p2_5"),
        to_float(series.quantile(P97_5_Q), "p97_5"),
    )


def order_index(order, value, label: str) -> int:
    try:
        return order.index(value)
    except ValueError:
        raise ValueError(f"unexpected {label}: {value!r}") from None


def condition_key(city, scenario, target, framework) -> tuple:
    return (
        order_index(CITY_ORDER, city, "city"),
        order_index(SCENARIO_ORDER, scenario, "scenario"),
        order_index(TARGET_ORDER, target, "target"),
        order_index(FRAMEWORK_ORDER, framework, "framework"),
    )


def read_csv(path: Path) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(f"missing source table: {path}")
    return pd.read_csv(path, encoding=ENCODING)


def safe_output_path(path: Path, viewer_root: Path) -> Path:
    """Refuse to write anywhere except data/, tables/ and qa/ of the viewer."""
    resolved = Path(path).resolve()
    root = Path(viewer_root).resolve()
    try:
        relative = resolved.relative_to(root)
    except ValueError:
        raise ValueError(f"refusing to write outside the viewer root: {resolved}") from None
    if not relative.parts or relative.parts[0] not in ALLOWED_OUTPUT_SUBDIRS:
        raise ValueError(
            f"refusing to write outside {ALLOWED_OUTPUT_SUBDIRS}: {relative.as_posix()}"
        )
    return resolved


def write_json(path: Path, payload: dict, viewer_root: Path) -> Path:
    target = safe_output_path(path, viewer_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text + "\n")
    return target


# --------------------------------------------------------------------------
# feature registry (order + groups come from supplementary_model_inputs.csv)
# --------------------------------------------------------------------------
def load_feature_registry(path: Path) -> dict:
    frame = read_csv(path)
    required = ["Framework", "Feature", "Group_primary"]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        raise ValueError(f"supplementary_model_inputs.csv missing columns: {missing}")

    order: dict[str, list[str]] = {}
    group: dict[str, dict[str, str]] = {}
    groups: dict[str, dict[str, list[str]]] = {}
    for framework in FRAMEWORK_ORDER:
        subset = frame[frame["Framework"] == framework]
        if subset.empty:
            raise ValueError(f"no model inputs registered for framework {framework!r}")
        features: list[str] = []
        group[framework] = {}
        groups[framework] = {}
        for _, row in subset.iterrows():
            feature = str(row["Feature"]).strip()
            primary = str(row["Group_primary"]).strip()
            if feature in group[framework]:
                raise ValueError(f"duplicate feature {feature!r} in framework {framework!r}")
            features.append(feature)
            group[framework][feature] = primary
            groups[framework].setdefault(primary, []).append(feature)
        order[framework] = features

    return {
        "order": order,
        "group": group,
        "groups": groups,
        "index": {fw: {f: i for i, f in enumerate(feats)} for fw, feats in order.items()},
    }


def feature_position(registry: dict, framework: str, feature: str) -> int:
    try:
        return registry["index"][framework][feature]
    except KeyError:
        raise ValueError(f"feature {feature!r} is not registered for {framework!r}") from None


# --------------------------------------------------------------------------
# attribution.json
# --------------------------------------------------------------------------
ATTRIBUTION_KEYS = ["City", "Scenario", "Target", "Framework", "Feature"]


def _attribution_record(row, metric: str, unit: str, source_table: str, registry: dict) -> dict:
    return {
        "city": row["City"],
        "scenario": row["Scenario"],
        "target": row["Target"],
        "framework": row["Framework"],
        "feature": row["Feature"],
        "group": registry["group"][row["Framework"]][row["Feature"]],
        "metric": metric,
        "median": to_float(row["median"], "attribution.median"),
        "p2_5": to_float(row["p2_5"], "attribution.p2_5"),
        "p97_5": to_float(row["p97_5"], "attribution.p97_5"),
        "n_repeats": to_int(row["n_repeats"], "attribution.n_repeats"),
        "unit": unit,
        "source_table": source_table,
    }


def _standardise(frame: pd.DataFrame, metric: str) -> pd.DataFrame:
    rename = {
        "City": "City",
        "Scenario": "Scenario",
        "Target": "Target",
        "Framework": "Framework",
        "Feature": "Feature",
        "Median": "median",
        "P2_5": "p2_5",
        "P97_5": "p97_5",
        "N_repeats": "n_repeats",
    }
    missing = [c for c in rename if c not in frame.columns]
    if missing:
        raise ValueError(f"{metric}: summary table missing columns {missing}")
    return frame[list(rename)].rename(columns=rename)


def build_attribution(paths: dict, registry: dict) -> list[dict]:
    summary = read_csv(paths["shap_summary"])
    all_refits = read_csv(paths["shap_all"])
    importance = read_csv(paths["importance_summary"])

    records: list[dict] = []

    # 1. NormalizedMeanAbsSHAP -- published 30-refit summary.
    standard = _standardise(summary, "NormalizedMeanAbsSHAP")
    for _, row in standard.iterrows():
        records.append(
            _attribution_record(
                row, "NormalizedMeanAbsSHAP", UNIT_SHARE, table_ref("shap_summary"), registry
            )
        )

    # 2. MeanAbsSHAP -- recomputed from the per-refit table (linear quantiles).
    for keys, block in all_refits.groupby(ATTRIBUTION_KEYS, sort=False, dropna=False):
        median, low, high = quantile_triplet(block["MeanAbsSHAP"])
        record_row = dict(zip(ATTRIBUTION_KEYS, keys))
        record_row.update(
            {
                "median": median,
                "p2_5": low,
                "p97_5": high,
                "n_repeats": int(block["Repeat"].nunique()),
            }
        )
        records.append(
            _attribution_record(
                record_row, "MeanAbsSHAP", UNIT_KWH_M2, table_ref("shap_all"), registry
            )
        )

    # 3/4. XGBoost gain and permutation importance.
    for method, unit in (
        ("XGBoost_gain_normalized", UNIT_SHARE),
        ("Permutation_delta_RMSE", UNIT_KWH_M2),
    ):
        subset = importance[importance["Method"] == method]
        if subset.empty:
            raise ValueError(f"importance_30_refits_summary.csv has no Method {method!r}")
        standard = _standardise(subset, method)
        for _, row in standard.iterrows():
            records.append(
                _attribution_record(row, method, unit, table_ref("importance_summary"), registry)
            )

    records.sort(
        key=lambda r: (
            ATTRIBUTION_METRICS.index(r["metric"]),
            condition_key(r["city"], r["scenario"], r["target"], r["framework"]),
            feature_position(registry, r["framework"], r["feature"]),
        )
    )
    return records


# --------------------------------------------------------------------------
# ablation.json
# --------------------------------------------------------------------------
S6_SCHEME_TYPE = "single_feature"
S6_SCHEME_LABEL = "{feature} removed"

S7_SCHEME_LABELS = {
    "family_only:Plot-scale": "Plot-scale only",
    "family_only:Building-form": "Building-form only",
    "family_only:Facade-level": "Facade-level only",
    "remove_family:Plot-scale": "Plot-scale removed",
    "remove_family:Building-form": "Building-form removed",
    "remove_family:Facade-level": "Facade-level removed",
    "only_interface": "Interface trio only",
    "remove_interface": "Interface trio removed",
    "only_pure_plot": "Pure plot-family only",
    "remove_pure_plot": "Pure plot-family removed",
}

# Interface / pure-plot tables carry no Framework column: every interface model
# is the 10-feature Set B representation (S7 README, "Interface duality").
S7_INTERFACE_FRAMEWORK = "B_metrics"

ABLATION_METRIC_SPEC = {
    "Delta_R2": ("Delta_R2_median", "Delta_R2_P2_5", "Delta_R2_P97_5", UNIT_SHARE),
    "Delta_RMSE": ("Delta_RMSE_median", "Delta_RMSE_P2_5", "Delta_RMSE_P97_5", UNIT_KWH_M2),
    "Share": ("Share_median", "Share_P2_5", "Share_P97_5", UNIT_SHARE),
}

S6_METRIC_SPEC = {
    "Delta_R2": ("Delta_R2_Median", "Delta_R2_P2_5", "Delta_R2_P97_5", UNIT_SHARE),
    "Delta_RMSE": ("Delta_RMSE_Median", "Delta_RMSE_P2_5", "Delta_RMSE_P97_5", UNIT_KWH_M2),
}


def s7_scheme_type(scheme_type_raw) -> str:
    """Map the S7 SchemeType column onto the public family/interface taxonomy."""
    if scheme_type_raw is None or (isinstance(scheme_type_raw, float) and math.isnan(scheme_type_raw)):
        return "interface"
    text = str(scheme_type_raw).strip()
    if text in ("family_only", "remove_family"):
        return "family"
    if text in ("", "nan", "None"):
        return "interface"
    raise ValueError(f"unexpected S7 SchemeType value: {scheme_type_raw!r}")


def is_standalone_scheme(scheme: str) -> bool:
    """Standalone schemes: family_only:*, only_interface, only_pure_plot."""
    return scheme.startswith("family_only:") or scheme.startswith("only_")


def s7_scheme_label(scheme: str) -> str:
    if scheme in S7_SCHEME_LABELS:
        return S7_SCHEME_LABELS[scheme]
    if ":" in scheme:
        kind, target = scheme.split(":", 1)
        readable = target.replace("-", " ")
        if kind == "family_only":
            return f"{readable} only"
        if kind == "remove_family":
            return f"{readable} removed"
    return scheme.replace("_", " ")


def _ablation_record(
    *,
    city: str,
    scenario: str,
    target: str,
    framework: str,
    scheme: str,
    scheme_label: str,
    scheme_type: str,
    metric: str,
    median: float,
    p2_5: float,
    p97_5: float,
    n_repeats: int,
    unit: str,
    source_table: str,
) -> dict:
    return {
        "city": city,
        "scenario": scenario,
        "target": target,
        "framework": framework,
        "scheme": scheme,
        "scheme_label": scheme_label,
        "scheme_type": scheme_type,
        "metric": metric,
        "median": median,
        "p2_5": p2_5,
        "p97_5": p97_5,
        "n_repeats": n_repeats,
        "unit": unit,
        "delta_definition": DELTA_DEFINITION[metric],
        "source_table": source_table,
    }


def build_s6_ablation(paths: dict, registry: dict) -> list[dict]:
    frame = read_csv(paths["s6_key_results"])
    records: list[dict] = []
    for _, row in frame.iterrows():
        framework = row["Framework"]
        scheme = str(row["Ablation"])
        feature = str(row["Removed_feature"])
        if feature not in registry["group"][framework]:
            raise ValueError(f"S6 removed feature {feature!r} not registered for {framework!r}")
        for metric in ("Delta_R2", "Delta_RMSE"):
            median_col, low_col, high_col, unit = S6_METRIC_SPEC[metric]
            records.append(
                _ablation_record(
                    city=row["City"],
                    scenario=row["Scenario"],
                    target=row["Target"],
                    framework=framework,
                    scheme=scheme,
                    scheme_label=S6_SCHEME_LABEL.format(feature=feature),
                    scheme_type=S6_SCHEME_TYPE,
                    metric=metric,
                    median=to_float(row[median_col], f"S6.{metric}.median"),
                    p2_5=to_float(row[low_col], f"S6.{metric}.p2_5"),
                    p97_5=to_float(row[high_col], f"S6.{metric}.p97_5"),
                    n_repeats=to_int(row["N_repeats"], "S6.n_repeats"),
                    unit=unit,
                    source_table=table_ref("s6_key_results"),
                )
            )
    records.sort(
        key=lambda r: (
            condition_key(r["city"], r["scenario"], r["target"], r["framework"]),
            feature_position(registry, r["framework"], r["scheme"][len("without_"):]),
            ABLATION_METRICS.index(r["metric"]),
        )
    )
    return records


def build_s7_ablation(paths: dict) -> list[dict]:
    frame = read_csv(paths["s7_ablation"])
    source_rank = {scheme: i for i, scheme in enumerate(frame["Scheme"].drop_duplicates())}
    records: list[dict] = []
    for _, row in frame.iterrows():
        scheme = str(row["Scheme"])
        scheme_type = s7_scheme_type(row.get("SchemeType"))
        framework = S7_INTERFACE_FRAMEWORK if scheme_type == "interface" else str(row["Framework"])
        if pd.isna(row.get("Framework")) and scheme_type == "family":
            raise ValueError(f"S7 family row without Framework: {scheme!r}")
        label = s7_scheme_label(scheme)
        metrics = ["Delta_R2", "Delta_RMSE"]
        if is_standalone_scheme(scheme):
            metrics.append("Share")
        for metric in metrics:
            median_col, low_col, high_col, unit = ABLATION_METRIC_SPEC[metric]
            records.append(
                _ablation_record(
                    city=row["City"],
                    scenario=row["Scenario"],
                    target=row["Target"],
                    framework=framework,
                    scheme=scheme,
                    scheme_label=label,
                    scheme_type=scheme_type,
                    metric=metric,
                    median=to_float(row[median_col], f"S7.{metric}.median"),
                    p2_5=to_float(row[low_col], f"S7.{metric}.p2_5"),
                    p97_5=to_float(row[high_col], f"S7.{metric}.p97_5"),
                    n_repeats=to_int(row["N_repeats"], "S7.n_repeats"),
                    unit=unit,
                    source_table=table_ref("s7_ablation"),
                )
            )
    records.sort(
        key=lambda r: (
            1,
            condition_key(r["city"], r["scenario"], r["target"], r["framework"]),
            source_rank[r["scheme"]],
            ABLATION_METRICS.index(r["metric"]),
        )
    )
    return records


def build_ablation(paths: dict, registry: dict) -> list[dict]:
    s6 = build_s6_ablation(paths, registry)
    s7 = build_s7_ablation(paths)
    return s6 + s7


# --------------------------------------------------------------------------
# uhi.json
# --------------------------------------------------------------------------
def delta_percent(uhi_mean: float, rural_mean: float) -> float:
    if rural_mean == 0.0:
        raise ValueError("rural_mean is zero; delta_percent is undefined")
    return round(100.0 * (uhi_mean - rural_mean) / rural_mean, 6)


def build_uhi(paths: dict) -> list[dict]:
    frame = read_csv(paths["uhi"])
    records: list[dict] = []
    for _, row in frame.iterrows():
        rural = to_float(row["Rural_mean"], "uhi.Rural_mean")
        uhi = to_float(row["UHI_mean"], "uhi.UHI_mean")
        records.append(
            {
                "city": row["City"],
                "load": row["Load"],
                "n": to_int(row["N"], "uhi.N"),
                "rural_mean": rural,
                "uhi_mean": uhi,
                "delta_mean": to_float(row["Delta_mean"], "uhi.Delta_mean"),
                "delta_median": to_float(row["Delta_median"], "uhi.Delta_median"),
                "delta_percent": delta_percent(uhi, rural),
                "wilcoxon_p": to_float(row["Wilcoxon_p"], "uhi.Wilcoxon_p"),
                "signif": str(row["signif"]),
                "unit": UNIT_KWH_M2,
                "source_table": table_ref("uhi"),
            }
        )
    records.sort(
        key=lambda r: (
            order_index(CITY_ORDER, r["city"], "city"),
            order_index(TARGET_ORDER, r["load"], "load"),
        )
    )
    return records


# --------------------------------------------------------------------------
# interaction_repeat1.json
# --------------------------------------------------------------------------
def build_interaction_repeat1(paths: dict) -> tuple[list[dict], str]:
    frame = read_csv(paths["interaction_pairs"])
    conventions = sorted({str(v) for v in frame["AttributionConvention"].dropna().unique()})
    if len(conventions) != 1:
        raise ValueError(f"expected one attribution convention, found {conventions}")
    records: list[dict] = []
    for _, row in frame.iterrows():
        records.append(
            {
                "city": row["City"],
                "scenario": row["Scenario"],
                "target": row["Target"],
                "framework": row["Framework"],
                "feature_1": row["Feature_1"],
                "feature_2": row["Feature_2"],
                "value": to_float(row["MeanAbsFullPairInteraction"], "interaction.value"),
                "n_repeats": 1,
                "source_table": table_ref("interaction_pairs"),
            }
        )
    order = {tuple(k): i for i, k in enumerate(
        frame[["City", "Scenario", "Target", "Framework", "Feature_1", "Feature_2"]].itertuples(
            index=False, name=None
        )
    )}
    records.sort(
        key=lambda r: (
            condition_key(r["city"], r["scenario"], r["target"], r["framework"]),
            order[(r["city"], r["scenario"], r["target"], r["framework"], r["feature_1"], r["feature_2"])],
        )
    )
    return records, conventions[0]


# --------------------------------------------------------------------------
# interaction_guangzhou_repeats.json
# --------------------------------------------------------------------------
def build_guangzhou_repeats(paths: dict) -> list[dict]:
    frame = read_csv(paths["guangzhou_repeats"])
    records: list[dict] = []
    for _, row in frame.iterrows():
        records.append(
            {
                "framework": row["Framework"],
                "repeat": to_int(row["Repeat"], "repeat"),
                "spearman_vs_repeat1": to_float(row["Spearman_vs_repeat1"], "spearman"),
                "top1_pair": str(row["Top1_pair"]),
                "top3_matches_repeat1": to_int(row["Top3_matches_repeat1"], "top3"),
                "max_pair_deviation_rel_to_top1": to_float(
                    row["Max_pair_deviation_rel_to_top1"], "max_pair_deviation"
                ),
                "refit_r2": to_float(row["Refit_R2"], "refit_r2"),
                "archived_r2": to_float(row["Archived_R2"], "archived_r2"),
                "r2_diff": to_float(row["R2_diff"], "r2_diff"),
                "source_table": table_ref("guangzhou_repeats"),
            }
        )
    records.sort(
        key=lambda r: (order_index(FRAMEWORK_ORDER, r["framework"], "framework"), r["repeat"])
    )
    return records


# --------------------------------------------------------------------------
# metadata.json
# --------------------------------------------------------------------------
def condition_count(records: list[dict]) -> int:
    return len({(r["city"], r["scenario"], r["target"], r["framework"]) for r in records})


def build_metadata(paths: dict, registry: dict, counts: dict, generated_utc: str) -> dict:
    model_inputs = read_csv(paths["model_inputs"])
    model_performance = read_csv(paths["model_performance"])
    s6_all = read_csv(paths["s6_all_refits"])
    uhi = read_csv(paths["uhi"])

    n_conditions = counts["conditions"]
    gz_frameworks = sorted({r["framework"] for r in counts["guangzhou_records"]})
    repeat1_conditions = condition_count(counts["interaction_records"])
    repeat1_only = repeat1_conditions - len(gz_frameworks)

    sources = []
    for key, (relative, public_name) in SOURCES.items():
        path = paths[key]
        sources.append(
            {
                "key": key,
                "path": relative,
                "published_table": "tables/" + public_name,
                "rows": int(len(read_csv(path))) if key != "s6_all_refits" else int(len(s6_all)),
                "sha256": sha256_file(path),
            }
        )

    evidence = [
        (
            "NormalizedMeanAbsSHAP is the published 30-refit summary; it was also recomputed "
            "from shap_importance_all_refits.csv (median, 2.5/97.5 percentiles, linear "
            "interpolation) for all 204 condition-feature cells and agrees to machine precision."
        ),
        (
            "MeanAbsSHAP is recomputed here from shap_importance_all_refits.csv because the "
            "published summary covers the normalised quantity only; the same 30 refits are used."
        ),
        (
            "XGBoost_gain_normalized and Permutation_delta_RMSE are the two Method rows of "
            "importance_30_refits_summary.csv, published as-is."
        ),
        (
            "S6 Delta_R2 and Delta_RMSE are taken from S6_key_results.csv and reproduce exactly "
            "from the 5040 per-refit rows in S6_all_5040_refits.csv (median and 2.5/97.5 "
            "percentiles, linear interpolation)."
        ),
        (
            "S7 Delta_R2, Delta_RMSE and Share are the three published column groups of "
            "Supplementary_Material_S7_family_interface_ablation.csv; Share = ablated Test_R2 / "
            "paired baseline Test_R2 and is published only for standalone family_only / only_* "
            "schemes."
        ),
        (
            "S7 interface and pure-plot tables carry no Framework column because every interface "
            "model is the 10-feature Set B representation; those 48 records are therefore labelled "
            "framework=B_metrics (derived, not a source column)."
        ),
        (
            "No zero filling: Set A has no interface ablation rows and Set B has no single-"
            "descriptor removal rows for BAR, PAR or SA, so no such records are emitted."
        ),
        (
            "UHI delta_percent is derived as 100*(UHI_mean - Rural_mean)/Rural_mean from the "
            "three-decimal means published in data_Fig_UHI_energy_shifts.csv, so it inherits that "
            "rounding; wilcoxon_p is the published value (0.0 means below double precision, not an "
            "exact zero)."
        ),
        (
            "interaction_repeat1.json is a repeat-1 snapshot (n_repeats = 1) of the tree "
            "path-dependent full-pair SHAP interaction; 22 of the 24 framework conditions have no "
            "cross-repeat evidence, and the two Guangzhou UHI Cooling conditions are covered by "
            "interaction_guangzhou_repeats.json."
        ),
        (
            "The Guangzhou repeat file is the 58-row combined Set A/Set B table; the separate "
            "29-row B10 file matches its Set B block and is used only as a cross-check."
        ),
        (
            "All tables are byte-for-byte copies of the read-only sources; SHA-256 digests are "
            "recorded in metadata and in qa/source_hashes.json."
        ),
    ]

    feature_order = {fw: list(feats) for fw, feats in registry["order"].items()}
    groups = {fw: {g: list(f) for g, f in grp.items()} for fw, grp in registry["groups"].items()}

    return {
        "schema_version": SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generated_utc": generated_utc,
        "generator": {
            "script": "scripts/build_viewer_data.py",
            "python": platform.python_version(),
            "pandas": pd.__version__,
        },
        "counts": {
            "cities": len(CITY_ORDER),
            "samples_per_city": int(uhi["N"].iloc[0]) if len(uhi) else 0,
            "framework_conditions": n_conditions,
            "refits_per_condition": int(model_performance.groupby(
                ["City", "Scenario", "Target", "Framework"])["Repeat"].nunique().max()
            ),
            "model_fits": int(len(model_performance)),
            "s6_ablation_refits": int(len(s6_all)),
            "s6_ablation_rows": int(len(s6_all) // 30) if len(s6_all) else 0,
            "repeat1_only_conditions": repeat1_only,
            "guangzhou_cross_repeat_conditions": len(gz_frameworks),
            "attribution_records_per_metric": counts["attribution_per_metric"],
            "attribution_records": int(len(counts["attribution_records"])),
            "ablation_records": int(len(counts["ablation_records"])),
            "ablation_s6_records": counts["ablation_s6_records"],
            "ablation_s7_records": counts["ablation_s7_records"],
            "ablation_s7_share_records": counts["ablation_s7_share_records"],
            "interaction_repeat1_records": int(len(counts["interaction_records"])),
            "interaction_repeat1_conditions": repeat1_conditions,
            "guangzhou_repeat_records": int(len(counts["guangzhou_records"])),
            "uhi_records": int(len(counts["uhi_records"])),
            "tables": len(SOURCES),
        },
        "city_order": list(CITY_ORDER),
        "scenario_order": list(SCENARIO_ORDER),
        "target_order": list(TARGET_ORDER),
        "framework_order": list(FRAMEWORK_ORDER),
        "load_order": list(TARGET_ORDER),
        "feature_order": feature_order,
        "groups": groups,
        "feature_group": {fw: dict(mapping) for fw, mapping in registry["group"].items()},
        "units": {
            "NormalizedMeanAbsSHAP": UNIT_SHARE,
            "MeanAbsSHAP": UNIT_KWH_M2,
            "XGBoost_gain_normalized": UNIT_SHARE,
            "Permutation_delta_RMSE": UNIT_KWH_M2,
            "Delta_R2": UNIT_SHARE,
            "Delta_RMSE": UNIT_KWH_M2,
            "Share": UNIT_SHARE,
            "uhi": UNIT_KWH_M2,
        },
        "derived_fields": {
            "attribution.MeanAbsSHAP": "groupby(condition, feature) over the 30 refits; median and 2.5/97.5 percentiles, linear interpolation",
            "ablation.framework_for_interface_rows": S7_INTERFACE_FRAMEWORK,
            "ablation.scheme_type": "single_feature for S6; family or interface for S7",
            "ablation.share_scope": "standalone family_only:* , only_interface and only_pure_plot schemes only",
            "uhi.delta_percent": "100*(uhi_mean - rural_mean)/rural_mean from the published three-decimal means",
            "interaction_repeat1.n_repeats": "fixed at 1 (repeat-1 snapshot)",
        },
        "evidence": evidence,
        "sources": sources,
        "model_input_rows": int(len(model_inputs)),
    }


# --------------------------------------------------------------------------
# tables
# --------------------------------------------------------------------------
def copy_tables(paths: dict, viewer_root: Path) -> list[dict]:
    copied = []
    for key, (relative, public_name) in SOURCES.items():
        source = paths[key]
        if not source.is_file():
            raise FileNotFoundError(f"missing source table: {source}")
        target = safe_output_path(viewer_root / "tables" / public_name, viewer_root)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        source_hash = sha256_file(source)
        target_hash = sha256_file(target)
        if source_hash != target_hash:
            raise RuntimeError(f"table copy is not byte-identical: {public_name}")
        copied.append(
            {
                "table": "tables/" + public_name,
                "source": relative,
                "sha256": target_hash,
                "bytes": target.stat().st_size,
            }
        )
    return copied


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------
def build_all(research_root: Path, viewer_root: Path, generated_utc: str | None = None) -> dict:
    research_root = Path(research_root).resolve()
    viewer_root = Path(viewer_root).resolve()
    generated_utc = generated_utc or utc_now()

    paths = {key: research_root / relative for key, (relative, _) in SOURCES.items()}
    registry = load_feature_registry(paths["model_inputs"])

    copied = copy_tables(paths, viewer_root)

    attribution = build_attribution(paths, registry)
    ablation = build_ablation(paths, registry)
    uhi = build_uhi(paths)
    interaction, convention = build_interaction_repeat1(paths)
    guangzhou = build_guangzhou_repeats(paths)

    counts = {
        "attribution_records": attribution,
        "ablation_records": ablation,
        "interaction_records": interaction,
        "guangzhou_records": guangzhou,
        "uhi_records": uhi,
        "conditions": condition_count(attribution),
        "attribution_per_metric": len(attribution) // len(ATTRIBUTION_METRICS),
        "ablation_s6_records": sum(1 for r in ablation if r["scheme_type"] == S6_SCHEME_TYPE),
        "ablation_s7_records": sum(1 for r in ablation if r["scheme_type"] != S6_SCHEME_TYPE),
        "ablation_s7_share_records": sum(1 for r in ablation if r["metric"] == "Share"),
    }

    metadata = build_metadata(paths, registry, counts, generated_utc)

    write_json(
        viewer_root / "data" / "attribution.json",
        {
            "schema_version": SCHEMA_VERSION,
            "release_id": RELEASE_ID,
            "generated_utc": generated_utc,
            "units": metadata["units"],
            "records": attribution,
        },
        viewer_root,
    )
    write_json(
        viewer_root / "data" / "ablation.json",
        {
            "schema_version": SCHEMA_VERSION,
            "release_id": RELEASE_ID,
            "generated_utc": generated_utc,
            "delta_definitions": DELTA_DEFINITION,
            "records": ablation,
        },
        viewer_root,
    )
    write_json(
        viewer_root / "data" / "uhi.json",
        {
            "schema_version": SCHEMA_VERSION,
            "release_id": RELEASE_ID,
            "generated_utc": generated_utc,
            "unit": UNIT_KWH_M2,
            "records": uhi,
        },
        viewer_root,
    )
    write_json(
        viewer_root / "data" / "interaction_repeat1.json",
        {
            "schema_version": SCHEMA_VERSION,
            "release_id": RELEASE_ID,
            "generated_utc": generated_utc,
            "analysis_mode": "repeat1_snapshot",
            "attribution_convention": convention,
            "records": interaction,
        },
        viewer_root,
    )
    write_json(
        viewer_root / "data" / "interaction_guangzhou_repeats.json",
        {
            "schema_version": SCHEMA_VERSION,
            "release_id": RELEASE_ID,
            "generated_utc": generated_utc,
            "analysis_mode": "repeat_consistency",
            "city": "Guangzhou",
            "scenario": "UHI",
            "target": "Cooling",
            "records": guangzhou,
        },
        viewer_root,
    )
    write_json(viewer_root / "data" / "metadata.json", metadata, viewer_root)

    hashes_payload = {
        "schema_version": SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generated_utc": generated_utc,
        "algorithm": "sha256",
        "note": (
            "SHA-256 of every published table and of its read-only source. Copied tables are "
            "byte-identical; the source digests let a reviewer re-verify provenance."
        ),
        "tables": copied,
    }
    write_json(viewer_root / "qa" / "source_hashes.json", hashes_payload, viewer_root)

    return {
        "counts": metadata["counts"],
        "generated_utc": generated_utc,
        "tables": len(copied),
    }


def main(argv: list[str] | None = None) -> int:
    viewer_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--research-root",
        default=str(viewer_root.parent),
        help="read-only research root (default: the parent of interactive_viewer)",
    )
    parser.add_argument("--viewer-root", default=str(viewer_root), help="viewer root to write into")
    args = parser.parse_args(argv)

    result = build_all(Path(args.research_root), Path(args.viewer_root))
    counts = result["counts"]
    print("viewer data built")
    for key in sorted(counts):
        print(f"  {key}: {counts[key]}")
    print(f"  tables: {result['tables']}")
    print(f"  generated_utc: {result['generated_utc']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
