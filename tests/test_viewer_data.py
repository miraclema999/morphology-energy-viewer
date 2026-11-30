"""Tests for the viewer data pipeline (build + validation + release boundary).

Run with the isolated interpreter::

    python -I -m pytest tests -q
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

VIEWER_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = VIEWER_ROOT / "scripts"
RESEARCH_ROOT = VIEWER_ROOT.parent

DATA_FILES = [
    "attribution.json",
    "ablation.json",
    "uhi.json",
    "interaction_repeat1.json",
    "interaction_guangzhou_repeats.json",
    "metadata.json",
]

ABS_RE = re.compile(r"[A-Za-z]:[\\/]|\\\\[A-Za-z0-9_.\-]+\\|file://|SCI20261108")


def _load(name: str, filename: str):
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def build():
    return _load("viewer_build", "build_viewer_data.py")


@pytest.fixture(scope="session")
def validate():
    return _load("viewer_validate", "validate_viewer_data.py")


@pytest.fixture(scope="session")
def built_viewer(tmp_path_factory):
    if not (RESEARCH_ROOT / "analysis_workspace_updated_radiation").is_dir():
        pytest.skip("read-only research root is not available")
    module = _load("viewer_build", "build_viewer_data.py")
    root = tmp_path_factory.mktemp("viewer")
    module.build_all(RESEARCH_ROOT, root, generated_utc="2026-11-30T00:00:00Z")
    shutil.copy2(
        VIEWER_ROOT / "data" / "interaction_samples_manifest.json",
        root / "data" / "interaction_samples_manifest.json",
    )
    shutil.copytree(
        VIEWER_ROOT / "data" / "interaction_samples",
        root / "data" / "interaction_samples",
    )
    return root


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


# --------------------------------------------------------------------------
# numeric helpers
# --------------------------------------------------------------------------
def test_quantile_triplet_matches_pandas_linear(build):
    values = [3.0, 1.0, 2.0, 5.0, 4.0, 0.5, 9.0]
    median, low, high = build.quantile_triplet(values)
    series = pd.Series(values)
    assert median == pytest.approx(series.quantile(0.5))
    assert low == pytest.approx(series.quantile(0.025))
    assert high == pytest.approx(series.quantile(0.975))
    assert low <= median <= high


def test_quantile_triplet_constant_series(build):
    assert build.quantile_triplet([2.5] * 30) == (2.5, 2.5, 2.5)


def test_to_float_normalises_and_rejects(build):
    assert build.to_float(-0.0, "x") == 0.0
    assert str(build.to_float(-0.0, "x")) == "0.0"
    with pytest.raises(ValueError):
        build.to_float(float("nan"), "x")
    with pytest.raises(ValueError):
        build.to_float(float("inf"), "x")
    with pytest.raises(ValueError):
        build.to_float("not-a-number", "x")


def test_to_int_rejects_fraction(build):
    assert build.to_int(30.0, "n") == 30
    with pytest.raises(ValueError):
        build.to_int(30.5, "n")


def test_delta_percent(build):
    assert build.delta_percent(41.370, 39.306) == pytest.approx(5.251107, abs=1e-6)
    assert build.delta_percent(11.485, 13.848) == pytest.approx(-17.063836, abs=1e-6)
    with pytest.raises(ValueError):
        build.delta_percent(1.0, 0.0)


def test_order_index_rejects_unknown(build):
    assert build.order_index(["a", "b"], "b", "label") == 1
    with pytest.raises(ValueError):
        build.order_index(["a", "b"], "c", "label")


# --------------------------------------------------------------------------
# scheme taxonomy
# --------------------------------------------------------------------------
def test_s7_scheme_type_mapping(build):
    assert build.s7_scheme_type("family_only") == "family"
    assert build.s7_scheme_type("remove_family") == "family"
    assert build.s7_scheme_type(float("nan")) == "interface"
    assert build.s7_scheme_type(None) == "interface"
    with pytest.raises(ValueError):
        build.s7_scheme_type("unexpected")


def test_standalone_scheme_detection(build):
    assert build.is_standalone_scheme("family_only:Plot-scale")
    assert build.is_standalone_scheme("only_interface")
    assert build.is_standalone_scheme("only_pure_plot")
    assert not build.is_standalone_scheme("remove_family:Plot-scale")
    assert not build.is_standalone_scheme("remove_interface")
    assert not build.is_standalone_scheme("remove_pure_plot")


def test_s7_scheme_labels(build):
    assert build.s7_scheme_label("family_only:Building-form") == "Building-form only"
    assert build.s7_scheme_label("remove_family:Facade-level") == "Facade-level removed"
    assert build.s7_scheme_label("only_interface") == "Interface trio only"
    assert build.s7_scheme_label("remove_pure_plot") == "Pure plot-family removed"
    # Every label must be readable, i.e. differ from the raw identifier.
    for scheme in build.S7_SCHEME_LABELS:
        assert build.s7_scheme_label(scheme) != scheme


# --------------------------------------------------------------------------
# release boundary
# --------------------------------------------------------------------------
def test_safe_output_path_allows_only_public_subdirs(build, tmp_path):
    for sub in ("data", "tables", "qa"):
        assert build.safe_output_path(tmp_path / sub / "x.json", tmp_path) == (
            tmp_path / sub / "x.json"
        ).resolve()
    for bad in (
        tmp_path / "x.json",
        tmp_path / "assets" / "x.json",
        tmp_path / "scripts" / "x.json",
        tmp_path / "release" / "x.json",
    ):
        with pytest.raises(ValueError):
            build.safe_output_path(bad, tmp_path)
    with pytest.raises(ValueError):
        build.safe_output_path(tmp_path / "data" / ".." / "escape.json", tmp_path)


def test_safe_output_path_rejects_outside_root(build, tmp_path):
    with pytest.raises(ValueError):
        build.safe_output_path(tmp_path.parent / "outside.json", tmp_path)


def test_find_abs_paths(validate):
    assert validate.find_abs_paths(r"D:/research-root-private/x.csv")
    assert validate.find_abs_paths(r"D:\research-root-private\data.csv")
    assert validate.find_abs_paths("/home/user/data.csv")
    assert validate.find_abs_paths(r"\\server\share\data.csv")
    assert validate.find_abs_paths("file:///tmp/x")
    assert validate.find_abs_paths("SCI20261108/interactive_viewer")
    clean = [
        "tables/shap_importance_all_refits.csv",
        "analysis_workspace_updated_radiation/results/baseline/tables/x.csv",
        "kWh/m\u00b2",
        "2.5/97.5 percentiles",
        "Share = ablated Test_R2 / paired baseline Test_R2",
    ]
    for text in clean:
        assert not validate.find_abs_paths(text), text


def test_numeric_equal_helper(validate):
    assert validate.numeric_equal(1.0, 1.0 + 1e-15)
    assert not validate.numeric_equal(1.0, 1.0 + 1e-6)
    assert validate.numeric_equal("a", "a")
    assert not validate.numeric_equal("a", "b")


# --------------------------------------------------------------------------
# build products
# --------------------------------------------------------------------------
def test_build_counts(built_viewer, build):
    meta = json.loads((built_viewer / "data" / "metadata.json").read_text(encoding="utf-8"))
    counts = meta["counts"]
    s7_rows = len(
        pd.read_csv(
            built_viewer / "tables" / "Supplementary_Material_S7_family_interface_ablation.csv",
            encoding="utf-8-sig",
        )
    )
    # Derived from the sources, not from the release-note wording.
    assert counts["attribution_records"] == counts["attribution_records_per_metric"] * 4
    assert counts["ablation_records"] == (
        counts["ablation_s6_records"] + counts["ablation_s7_records"]
    )
    assert counts["ablation_s7_records"] == counts["ablation_s7_share_records"] + s7_rows * 2
    assert counts["s6_ablation_rows"] * counts["refits_per_condition"] == counts["s6_ablation_refits"]
    assert counts["framework_conditions"] == (
        len(meta["city_order"])
        * len(meta["scenario_order"])
        * len(meta["target_order"])
        * len(meta["framework_order"])
    )
    assert counts["repeat1_only_conditions"] == (
        counts["interaction_repeat1_conditions"] - counts["guangzhou_cross_repeat_conditions"]
    )
    assert counts["tables"] == len(build.SOURCES)


def test_build_is_deterministic(build, tmp_path):
    left = tmp_path / "a"
    right = tmp_path / "b"
    stamp = "2026-11-30T00:00:00Z"
    build.build_all(RESEARCH_ROOT, left, generated_utc=stamp)
    build.build_all(RESEARCH_ROOT, right, generated_utc=stamp)
    for name in DATA_FILES:
        assert (left / "data" / name).read_bytes() == (right / "data" / name).read_bytes(), name


def test_build_does_not_modify_sources(build, tmp_path):
    sources = [RESEARCH_ROOT / relative for relative, _ in build.SOURCES.values()]
    before = {path: sha256(path) for path in sources}
    build.build_all(RESEARCH_ROOT, tmp_path / "viewer", generated_utc="2026-11-30T00:00:00Z")
    after = {path: sha256(path) for path in sources}
    assert before == after


def test_build_writes_only_public_subdirs(build, tmp_path):
    root = tmp_path / "viewer"
    build.build_all(RESEARCH_ROOT, root, generated_utc="2026-11-30T00:00:00Z")
    top_level = {p.name for p in root.iterdir()}
    assert top_level == {"data", "tables", "qa"}


def test_tables_are_byte_identical_copies(build, built_viewer):
    hashes = json.loads((built_viewer / "qa" / "source_hashes.json").read_text(encoding="utf-8"))
    assert len(hashes["tables"]) == 16
    for entry in hashes["tables"]:
        source = RESEARCH_ROOT / entry["source"]
        published = built_viewer / entry["table"]
        assert published.is_file()
        assert sha256(source) == sha256(published) == entry["sha256"]
        assert not entry["source"].startswith(("/", "\\"))
        assert not re.match(r"^[A-Za-z]:", entry["source"])


def test_s6_hyperparameters_parse_with_pandas(built_viewer):
    frame = pd.read_csv(
        built_viewer / "tables" / "S6_all_5040_refits.csv", encoding="utf-8-sig"
    )
    assert len(frame) == 5040
    assert frame["Selected_hyperparameters"].notna().all()
    for value in frame["Selected_hyperparameters"]:
        parsed = json.loads(value)
        assert set(parsed) == {
            "colsample_bytree",
            "learning_rate",
            "max_depth",
            "n_estimators",
            "subsample",
        }
        assert all(isinstance(parsed[key], (int, float)) for key in parsed)


def test_public_payloads_have_no_absolute_paths(built_viewer):
    for name in DATA_FILES:
        text = (built_viewer / "data" / name).read_text(encoding="utf-8")
        assert not ABS_RE.search(text), name
    for path in (built_viewer / "tables").glob("*.csv"):
        text = path.read_text(encoding="utf-8-sig")
        assert not ABS_RE.search(text), path.name


def test_record_shapes_and_instants(built_viewer, build):
    attribution = json.loads((built_viewer / "data" / "attribution.json").read_text(encoding="utf-8"))
    expected = {
        "city", "scenario", "target", "framework", "feature", "group", "metric",
        "median", "p2_5", "p97_5", "n_repeats", "unit", "source_table",
    }
    assert set(attribution["records"][0]) == expected
    assert {r["metric"] for r in attribution["records"]} == set(build.ATTRIBUTION_METRICS)
    ablation = json.loads((built_viewer / "data" / "ablation.json").read_text(encoding="utf-8"))
    share = [r for r in ablation["records"] if r["metric"] == "Share"]
    assert share, "expected standalone Share records"
    assert all(
        r["scheme"].startswith(("family_only:", "only_")) for r in share
    ), "Share must be limited to standalone schemes"
    assert not [
        r for r in ablation["records"]
        if r["scheme"] in ("without_BAR", "without_PAR", "without_SA")
    ], "no zero-filled BAR/PAR/SA single-descriptor removals"
    assert not [
        r for r in ablation["records"]
        if r["scheme_type"] == "interface" and r["framework"] == "A_dimensions"
    ], "Set A must not carry fabricated interface rows"


def test_uhi_delta_percent_is_consistent(built_viewer):
    payload = json.loads((built_viewer / "data" / "uhi.json").read_text(encoding="utf-8"))
    for record in payload["records"]:
        expected = 100.0 * (record["uhi_mean"] - record["rural_mean"]) / record["rural_mean"]
        assert record["delta_percent"] == pytest.approx(expected, abs=1e-6)
        assert record["n"] == 2048


# --------------------------------------------------------------------------
# validation behaviour
# --------------------------------------------------------------------------
def test_validation_passes_on_built_viewer(built_viewer, validate):
    result = validate.run_validation(built_viewer, RESEARCH_ROOT)
    assert result["status"] == "pass", result["summary"]
    assert result["summary"]["checks"] >= 60


def test_validation_catches_tampered_value(built_viewer, validate, tmp_path):
    tampered = tmp_path / "tampered"
    shutil.copytree(built_viewer, tampered)
    path = tampered / "data" / "attribution.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"][0]["median"] *= 1.5
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result = validate.run_validation(tampered, RESEARCH_ROOT)
    assert result["status"] == "fail"
    failed = set(result["summary"]["failed_ids"])
    assert failed & {"attribution.shap_summary_recompute", "records.representatives"}


def test_validation_catches_absolute_path(built_viewer, validate, tmp_path):
    tampered = tmp_path / "leaky"
    shutil.copytree(built_viewer, tampered)
    path = tampered / "data" / "uhi.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["records"][0]["source_table"] = "D:/research-root-private/secret.csv"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    result = validate.run_validation(tampered, RESEARCH_ROOT)
    assert result["status"] == "fail"
    assert "paths.no_absolute_or_internal" in result["summary"]["failed_ids"]


def test_validation_catches_table_tampering(built_viewer, validate, tmp_path):
    tampered = tmp_path / "table_tampered"
    shutil.copytree(built_viewer, tampered)
    path = tampered / "tables" / "data_Fig_UHI_energy_shifts.csv"
    text = path.read_text(encoding="utf-8-sig")
    path.write_text(text.replace("39.306", "40.306", 1), encoding="utf-8-sig")

    result = validate.run_validation(tampered, RESEARCH_ROOT)
    assert result["status"] == "fail"
    assert "tables.hashes_and_provenance" in result["summary"]["failed_ids"]
