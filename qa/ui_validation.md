# UI and figure-comparison validation

Date: 2026-12-01 (paper-style profile update; initial viewer validation 2026-11-30)  
Release: `R2-interactive-2026-11-30`  
Result: **PASS in the tested Chromium environment, with the limitations noted below.**

## Test environment

- Local static HTTP server, `http://127.0.0.1:8080/`.
- ZCode in-app Chromium browser.
- Desktop viewport: 1280 × 720.
- Mobile viewport: 390 × 844.
- Saved screenshots: `qa/screenshots/desktop_attribution.png`, `mobile_attribution.png`, `mobile_removal_controls.png`, `desktop_native_pair.png`, `desktop_paper_profile.png`, and `desktop_two_column_interaction.png`.

This was not a Firefox or Safari test. No claim is made for browsers that were not exercised.

## Functional checks

| Check | Observed result | Status |
| --- | --- | --- |
| Initial data load | Six summary JSON requests plus the interaction-sample manifest completed; condition-specific sample files load only when needed. Attribution displayed 14 estimates and no initialization notice. | PASS |
| Attribution metrics | Normalized SHAP and absolute SHAP have separate labels/units. Absolute SHAP axis reads `Mean absolute SHAP (kWh/m²)`. | PASS |
| Attribution hover | X_site/Rural displayed median 0.342170, P2.5 0.309841, P97.5 0.405363, n=30, Plot-scale, Beijing/Rural/Heating. | PASS |
| S6 removal | Default Set B/UHI/Cooling view displayed 21 cells as a 7 × 3 heatmap. | PASS |
| S7 family removal | Family view displayed 18 cells. | PASS |
| Standalone share | Family standalone schemes displayed 9 cells with a separate linear Viridis scale and the ratio definition. | PASS |
| Missing Set A interface | Explicit explanation shown; chart hidden; CSV and PNG buttons disabled; no zero-filled cells. | PASS |
| UHI Cooling | Three city summaries and n=2,048 per scenario; table values match the JSON/source table. | PASS |
| Guangzhou Heating | 0.422 Rural, 0.326 UHI, −0.096 absolute, −22.7488% relative, p < 0.001; small-mean warning visible. | PASS |
| Interaction matrix | Set B displayed 45 unique pairs in a 10 × 10 matrix; all ten diagonal entries are null/N/A. | PASS |
| Native pair selection | Clicking an off-diagonal matrix cell selects the pair; real coordinate clicks produced `SRFwin × BA`, symmetric cells highlight and the native plot renders 410 points. Diagonal N/A cells leave selection unchanged. | PASS |
| Two-column interaction layout | At 1280px the matrix and selected pair chart share the viewport in left/right columns (589px each). The pair card is sticky at 16px; clicking the left matrix updates the right chart without scrolling to the page bottom. At 390px the layout returns to one static column with no horizontal overflow. | PASS |
| Paper-style profile | Default view uses Viridis and the S4 semantics: more continuous descriptor on x, signed 2Φ on y and the other descriptor as colour. Beijing/Rural/Cooling/Set A/WWR×SRFwin showed condition text and mean abs 0.198161. SampleID 9 matched the source CSV exactly: WWR 0.461277223, signed 0.014825024, SRFwin 0.181389667. | PASS |
| Descriptor-space map | Optional view retains matrix column = x, matrix row = y and diverging signed-interaction colour. Switching writes `i_view=map`; default profile is `i_view=profile`. | PASS |
| Condition identification | Pair cards explicitly display city, weather, outcome and framework. The earlier visual discrepancy involved Guangzhou/Set B (0.273869) versus the paper's Beijing/Rural/Cooling/Set A condition, as well as different plot semantics. | PASS |
| Arbitrary pair coverage | SA×PAR, outside the condition's Top 3, rendered 410 native points with mean abs 0.00531419 and mean signed −0.000524803. | PASS |
| Pair dropdowns and URL | Dropdown selection produced BA×SRFwin; Plotly click produced WWR×SRFwin. Refresh restored the exact x/y direction and all 410 points. Rapid consecutive clicks retained only the final pair. | PASS |
| Condition changes | Beijing/Set B and Beijing/Set A loaded their own 410-sample files. Set A showed a 7 × 7 matrix and fell back to the current condition's strongest pair. | PASS |
| Pair CSV | Captured Blob for SA×PAR contained 410 sample rows, condition/direction columns and UTF-8 BOM; SampleID spans 9–2042. | PASS |
| Pair PNG | Native pair chart exported successfully at 1155 × 470 with 2× scaling and no error. | PASS |
| Local failure handling | A simulated missing sample file left the 45-pair matrix usable while the pair card showed a scoped error and disabled downloads; no global failure notice appeared. | PASS |
| Repeat consistency | Guangzhou Set B displayed 29 repeats and 0.908959 median Spearman correlation. Counts are 23/29, 24/30, 6/30 and 29/29 under the definitions below. | PASS |
| Non-Guangzhou consistency | Beijing retained its repeat-1 matrix; repeat-consistency area showed a scoped empty state and disabled downloads. | PASS |
| URL state | Refresh restored the selected module, city, representation and all other module states. Invalid/empty combinations normalize to valid URL values. | PASS |
| Reset | Changing UHI to Heating and resetting restored Cooling in both the control and URL. | PASS |
| Keyboard handler | ArrowRight moved UHI → Interaction, updated `aria-selected`, focus and URL. The automation backend's `press` did not deliver a key, so the handler was verified with a bubbling `KeyboardEvent`. | PASS |
| Filtered CSV | Download event fired. Captured Blob contained 45 Beijing/Set B pair rows and the expected columns; raw bytes `EF BB BF` confirm UTF-8 BOM. | PASS |
| Current PNG | Matrix PNG download event fired for the 1155 × 655 current chart with `scale: 2`; no export error. | PASS |
| Supplementary guide | S1–S7 headings, 53 images with lazy loading, 17 download links, and the Table S1.1 pending notice were present. | PASS |
| Runtime isolation | No external resource requests were observed in the four modules or guide. No backend/API request is used. | PASS |
| Desktop overflow | `body.scrollWidth == body.clientWidth`; heatmap and matrix remain inside their containers. | PASS |
| Mobile overflow | All four modules had `body.scrollWidth == body.clientWidth == 375`; the matrix and native pair chart were 307.33 px wide. Desktop ↔ mobile switches now rerender charts so internal SVG widths also update. | PASS |
| Mobile data table | UHI table and rows switch to block/card layout at 390 px; table width 307.33 px. | PASS |

### Consistency denominator definitions

- **23/29:** repeats 2–30 led by BA×WWR.
- **24/30:** BA×WWR leads after including the archived repeat-1 reference.
- **6/30:** WWR×SRFwin leads after including repeat 1; it does not lead repeat 1 itself.
- **29/29:** repeats 2–30 with at least two of the repeat-1 top-three pairs in the current top three. The manuscript additionally reports that BA×WWR and WWR×SRFwin both remain in the top three in all 29 recomputations.

The viewer does not describe these values as proof of cross-repeat stability for the other 22 framework-specific conditions.

## Representative comparison with current figures

Exact values below come from the viewer JSON and were independently checked against the public CSV tables by `validate_viewer_data.py`. The figure column records the visible printed value or axis-level visual reading of the current figure. SHAP and UHI figures do not print full-precision labels, so their comparison is at the figure's visual precision rather than an invented pixel-to-data conversion.

| # | Current figure and cell | Viewer value | Figure display / visual reading | Status |
| --- | --- | ---: | ---: | --- |
| 1 | `Fig_GlobalSHAP_SetA_dimensions.png`, Beijing/Rural/Heating, X_site | 0.0768384 | ≈0.077 | PASS |
| 2 | Same, Beijing/UHI/Cooling, WWR | 0.2103700 | ≈0.210 | PASS |
| 3 | `Fig_GlobalSHAP_SetB_indicators.png`, Guangzhou/Rural/Heating, SVR | 0.3612610 | ≈0.361 | PASS |
| 4 | Same, Guangzhou/UHI/Cooling, WWR | 0.3075060 | ≈0.308 | PASS |
| 5 | `Fig_AblationCost_DeltaRMSE_expanded.png`, UHI/Cooling, Set B WWR removed, Beijing | 1.1102636 | 1.11 | PASS |
| 6 | Same, Shanghai | 1.0733470 | 1.07 | PASS |
| 7 | Same, Guangzhou | 2.1920250 | 2.19 | PASS |
| 8 | Same panel, Set A WWR removed, Guangzhou | 2.2412625 | 2.24 | PASS |
| 9 | `Fig_FamilyAblation_DeltaR2.png`, UHI/Cooling, Set B façade-level removed, Beijing | −0.5662158 | −0.566 | PASS |
| 10 | Same, Shanghai | −0.7638295 | −0.764 | PASS |
| 11 | Same, Guangzhou | −0.5942874 | −0.594 | PASS |
| 12 | Same figure, UHI/Heating, Set A plot-scale removed, Guangzhou | +0.000246812 | +0.0002 | PASS |
| 13 | `Fig_UHI_energy_shifts_violin.png`, Cooling, Beijing, Rural/UHI means | 39.306 / 41.370 | ≈39.3 / 41.4 | PASS |
| 14 | Same, Shanghai | 61.018 / 61.762 | ≈61.0 / 61.8 | PASS |
| 15 | Same, Guangzhou | 110.107 / 114.055 | ≈110 / 114 | PASS |
| 16 | Same figure, Heating, Beijing / Shanghai / Guangzhou Rural means | 13.848 / 5.956 / 0.422 | ≈13.8 / 6.0 / 0.4 | PASS |
| 17 | `Fig_Interaction2x2_Guangzhou_UHI_Cooling_SetB_indicators.png`, three leading pairs | BA×WWR 0.333407; WWR×SRFwin 0.273869; BD×BSR 0.149514 | Labels/order match; ≈0.333, 0.274, 0.150 | PASS |

This exceeds the required minimum of 12 representative comparisons and covers attribution, single-descriptor removal, family removal, UHI and interaction evidence.

## Tool limitations and unchanged evidence boundaries

- The in-app browser fired CSV/PNG download events but could not return a temporary path for a Blob download. CSV content was therefore verified by capturing the exact Blob generated by the download handler and reading its bytes. No claim is made about a browser-specific download-directory location.
- Coordinate scrolling and full-page tiling were unstable in the automation backend. Layout was verified with viewport measurements and targeted screenshots; the page itself remained usable after reload.
- UHI source files contain six condition summaries, not sample-level data. The interactive page intentionally shows means and deltas rather than reconstructing violin distributions.
- Interaction source files contain non-diagonal pairs only. Diagonal cells are N/A, not zero. Original S4 PNGs remain available in the Supplementary guide but are no longer embedded in Interaction explorer; all pair plots there are native Plotly visualizations.
- No public GitHub repository, Pages deployment, Zenodo DOI or Drive backup was created. Author licensing and citation metadata remain release gates.

## Release-package verification

- Final automated suites: **64/64 Python tests**, **21/21 JavaScript tests**, **68/68 full-source data checks**, and **31/31 static checks** passed.
- The release directory contains 156 allowlisted payload/source files plus `qa/release_manifest.json`; there are no cache files, missing files or extra files. Every release hash matches the manifest.
- The 24 condition-specific interaction-sample JSON files contain 792 pairs and 324,720 signed values. Validation found `max_abs_diff_pair_summary = 1.1041e-07` and `max_abs_diff_top3 = 9.0739e-08`; all arrays align with the 410 Repeat-1 Test SampleIDs and contain finite values only.
- All 71 original curated Supplementary payloads still match their original SHA-256 manifest. Only release copies were transformed.
- Six XLSX/PDF release copies were sanitized. Office creator fields, the PDF producer field, Excel last-save locations and internal source-path prefixes were cleared. The supplementary manifest records `source_sha256`, sanitized `sha256`, byte count and `metadata_transform`.
- Workbook comparison found no changed ZIP entries outside the allowed core-properties, last-save workbook metadata and Sources string sheets. The 154-page PDF's extracted text is byte-for-byte identical before and after sanitization (536,695 bytes).
- Release text, workbook XML, PDF metadata and PNG metadata scans found no local username, internal drive path or local API endpoint. Release-only data and static validation also passed 68/68 and 31/31 checks respectively.
- The packaged release was also served under the project-style subpath `/interactive_viewer_release/`. Attribution loaded 14 estimates and the guide loaded 53 figures/17 downloads; native SA×PAR selection rendered 410 points, and no resource request escaped the project subpath.

