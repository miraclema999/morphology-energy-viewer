# Interactive Supplementary Viewer

A static, English-language viewer for the R2 supplementary results on urban morphology, UHI and energy use. It uses native HTML/CSS/JavaScript and a locally vendored Plotly.js distribution. No backend, database, runtime CDN, model fitting or simulation is required.

## Modules

| Module | Evidence and interactions |
| --- | --- |
| Feature attribution | Normalized mean absolute SHAP, recomputed mean absolute SHAP, normalized gain and permutation ΔRMSE; city/weather/outcome/representation filters; empirical refit ranges. |
| Removal analysis | S6 single-descriptor removal and S7 family/interface experiments; ΔR², ΔRMSE and standalone R² share kept semantically separate; signed log-modulus colour scales with `vref = 0.002`. |
| UHI energy shifts | Rural/UHI means, sample sizes, absolute and relative changes for three cities and two energy-use outcomes. Only condition summaries are shown. |
| Interaction explorer | Repeat-1 matrices and strongest pairs for 24 framework-specific conditions. Click any non-diagonal cell to select a pair. The default paper-style profile uses descriptor value on x, signed 2Φ on y and the other descriptor in Viridis; an optional descriptor-space map uses matrix column/row as x/y with signed 2Φ colour. Condition labels, 410 test samples per condition, CSV/PNG downloads and Guangzhou repeats 2–30 consistency are included. |

Every module provides URL-reproducible filters, a numerical table and filtered CSV/current-chart PNG downloads. On desktop, Interaction explorer places the matrix in the left column and the selected pair chart in a sticky right column for rapid pair switching; narrow screens use a single column. The packaged guide contains 53 supplementary figures and 17 download links. Table S1.1 remains `PENDING_AUTHOR_INPUT`.

## Run locally

Serve the project directory over HTTP; opening `index.html` as a `file://` URL will not work because the browser fetches JSON files.

```bash
python -I -m http.server 8080 --bind 127.0.0.1 --directory .
```

Open `http://127.0.0.1:8080/`. All paths are relative, so the same files also work under a GitHub Pages project subpath.

## Rebuild data from the author research tree

The following commands are optional for readers: the generated JSON and public CSV files are already included.

```bash
python -I scripts/build_viewer_data.py --research-root /path/to/research-root
python -I scripts/build_guide.py --source-root /path/to/Supplementary
python -I scripts/export_interaction_samples.py --workers 8
```

`build_viewer_data.py` reads a fixed source allowlist, copies 16 public tables byte-for-byte and emits six summary JSON files. `build_guide.py` verifies the curated manifest before copying 71 supplementary payloads. `export_interaction_samples.py` loads the saved repeat-1 models without retraining and emits 24 condition-specific sample JSON files plus a manifest. Neither script writes to the source directories.

Important evidence rules:

- `NormalizedMeanAbsSHAP` is checked against all 204 cells in the published summary and the 6,120-row refit table.
- `MeanAbsSHAP` is recomputed from the 30-refit table using medians and linear 2.5th/97.5th percentiles.
- Refit ranges are empirical spreads, not confidence intervals.
- ΔR² and ΔRMSE are `ablated − baseline`; negative ΔR² and positive ΔRMSE indicate predictive loss.
- Standalone share is the median of per-refit `standalone held-out R² / paired full-model held-out R²` ratios, not independent explained variance or causal sufficiency.
- Set A has no interface experiment; Set B S6 has no BAR/PAR/SA single-descriptor removal. Missing experiments are not replaced by zero.
- The interaction overview uses repeat 1. Only the two Guangzhou/UHI/Cooling framework conditions have repeats 2–30 interaction recomputation.
- Native pair plots cover all 792 parameter pairs, with 410 held-out samples per condition. The default paper-style profile plots descriptor value against signed full-pair interaction and colours points by the other descriptor in Viridis. The optional descriptor-space map uses matrix column/row as x/y with a diverging signed-interaction colour scale.

## Validate and test

```bash
npm test
python -I -m pytest -q tests/test_viewer_data.py tests/test_release.py
python -I scripts/validate_viewer_data.py
python -I scripts/validate_static.py
```

For a public clone without the original research tree, use:

```bash
python -I scripts/validate_viewer_data.py --public-only
```

Public-only mode still re-derives the numerical checks from the published tables and verifies every table against its recorded SHA-256. It does not require the original research files. Reports are written to `qa/data_validation.json` and `qa/static_validation.json`. Browser checks are documented in `qa/ui_validation.md`.

## Create a release directory

Run both validators first, then choose a **new or empty** output directory:

```bash
python -I scripts/make_release.py --output /path/to/interactive_viewer_release
```

The packaging script uses an explicit allowlist, verifies copied hashes and writes `qa/release_manifest.json`. It clears creator/tool fields and internal source-path prefixes from release-copy XLSX/PDF files while preserving payloads; the manifest records original and sanitized hashes. It refuses to overwrite a non-empty directory by default. An intentional update can use `--refresh`, which first refuses the update if any existing release file was manually edited.

## GitHub Pages deployment

The workflow in `.github/workflows/pages.yml` runs JavaScript tests, Python tests, public-only data validation, static link/hash validation and allowlist packaging before deploying `_site`.

When the authors approve public release:

1. Complete `PUBLIC_RELEASE_CHECKLIST.md`, including the author-selected `LICENSE` and `CITATION.cff` from the supplied template.
2. Create/select the GitHub repository and push these files to `main`.
3. In **Settings → Pages**, select **GitHub Actions** as the source.
4. Run the **Validate and deploy GitHub Pages** workflow if it does not start automatically.
5. Verify the resulting project-path URL, guide, downloads and mobile layout before sharing it.

No repository, deployment, Zenodo version or Drive backup was created by the local implementation session. Manuscript Data availability should only be updated after the real URL and DOI are accessible.

## Third-party runtime

- Plotly.js **2.12.1**, bundled with Plotly.py 5.9.0, stored locally at `assets/plotly.min.js`.
- The MIT notice is retained at `assets/PLOTLY_LICENSE.txt`.

The viewer's own license and author citation metadata are intentionally pending author input; see `PUBLIC_RELEASE_CHECKLIST.md`.
