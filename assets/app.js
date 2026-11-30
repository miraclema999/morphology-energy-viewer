import {
  CITIES,
  DEFAULT_STATE,
  FRAMEWORK_LABELS,
  METRIC_LABELS,
  SCHEME_TYPE_LABELS,
  SCENARIOS,
  TARGETS,
  VIEW_IDS,
  filterRecords,
  findInteractionPair,
  formatNumber,
  interactionCriteria,
  median,
  parseUrlState,
  recordsToCsv,
  removalSchemeOptions,
  slugify,
  stateToSearch,
  uniqueValues,
  validateState,
} from "./filters.js";
import {
  bindInteractionSelection,
  purgeChart,
  renderAttribution,
  renderConsistency,
  renderInteraction,
  renderPairInteraction,
  renderRemoval,
  renderUhi,
} from "./charts.js";

const $ = (id) => document.getElementById(id);
const number = (value) => formatNumber(value, 6);
const pValue = (value) => Number(value) === 0 ? "<0.001" : formatNumber(value, 4);
const currentDownloads = { attribution: null, removal: null, uhi: null, interaction: null, consistency: null, pair: null };
const interactionSampleCache = new Map();
const pngFilenames = new Map();
let data;
let state;
let renderSequence = 0;
let interactionSelectionSequence = 0;
let toastTimer;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function showToast(message, error = false) {
  const toast = $("toast");
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, error ? 5200 : 2600);
}

async function fetchRelativeJson(path) {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`Unable to load ${path} (HTTP ${response.status}).`);
  return response.json();
}

async function fetchJson(name) {
  return fetchRelativeJson(`data/${name}.json`);
}

async function waitForPlotly(timeoutMs = 8000) {
  const start = Date.now();
  while (!window.Plotly) {
    if (Date.now() - start > timeoutMs) throw new Error("Local Plotly.js could not be loaded.");
    await new Promise((resolve) => setTimeout(resolve, 40));
  }
}

function setGlobalNotice(message, error = false) {
  const notice = $("global-notice");
  notice.textContent = message;
  notice.classList.toggle("error", error);
  notice.hidden = !message;
}

function syncUrl() {
  const url = new URL(window.location.href);
  url.search = stateToSearch(state);
  window.history.replaceState({ viewer: true }, "", url);
}

function optionLabel(key, value) {
  if (value === "All") return key === "scheme" ? "All schemes" : "All cities";
  if (value === "Compare") return "Compare Rural vs UHI";
  if (key === "framework") return FRAMEWORK_LABELS[value] || value;
  if (key === "metric") return METRIC_LABELS[value] || value;
  if (key === "scheme_type") return SCHEME_TYPE_LABELS[value] || value;
  if (key === "scheme" && value !== "All") {
    return data.ablation.find((record) => record.scheme === value)?.scheme_label || value;
  }
  return value;
}

const FIELD_DEFS = {
  attribution: [
    ["city", "City"], ["scenario", "Weather"], ["target", "Energy-use outcome"],
    ["framework", "Representation"], ["metric", "Attribution metric"],
  ],
  removal: [
    ["city", "City"], ["scenario", "Weather"], ["target", "Energy-use outcome"],
    ["framework", "Representation"], ["scheme_type", "Experiment"], ["scheme", "Scheme"], ["metric", "Metric"],
  ],
  uhi: [["city", "City"], ["load", "Energy-use outcome"]],
  interaction: [
    ["city", "City"], ["scenario", "Weather"], ["target", "Energy-use outcome"], ["framework", "Representation"],
  ],
};

function fieldOptions(view, key) {
  if (key === "city") return view === "attribution" || view === "interaction" ? CITIES : ["All", ...CITIES];
  if (key === "scenario") return view === "attribution" ? ["Compare", ...SCENARIOS] : SCENARIOS;
  if (key === "target" || key === "load") return TARGETS;
  if (key === "framework") return ["A_dimensions", "B_metrics"];
  if (key === "scheme_type") return ["single_feature", "family", "interface"];
  if (key === "scheme") return removalSchemeOptions(data.ablation, state.removal.framework, state.removal.scheme_type);
  if (key === "metric") {
    if (view === "attribution") return ["NormalizedMeanAbsSHAP", "MeanAbsSHAP", "XGBoost_gain_normalized", "Permutation_delta_RMSE"];
    const applicable = data.ablation.filter((record) =>
      record.framework === state.removal.framework &&
      record.scheme_type === state.removal.scheme_type &&
      (state.removal.scheme === "All" || record.scheme === state.removal.scheme)
    );
    const available = uniqueValues(applicable, "metric", ["Delta_R2", "Delta_RMSE", "Share"]);
    return available.length ? available : ["Delta_R2", "Delta_RMSE"];
  }
  return [];
}

function buildFilterForm(view) {
  const form = $(`${view}-filters`);
  const selected = state[view];
  const fields = FIELD_DEFS[view].map(([key, label]) => {
    const wrapper = element("div", "filter-field");
    const id = `${view}-filter-${key}`;
    const labelNode = element("label", "", label);
    labelNode.htmlFor = id;
    const select = element("select");
    select.id = id;
    select.dataset.key = key;
    for (const value of fieldOptions(view, key)) {
      const option = element("option", "", optionLabel(key, value));
      option.value = value;
      option.selected = selected[key] === value;
      select.appendChild(option);
    }
    wrapper.append(labelNode, select);
    return wrapper;
  });
  form.replaceChildren(...fields);
}

function setActions(key, records, chartId) {
  document.querySelectorAll(`[data-download-csv="${key}"]`).forEach((button) => { button.disabled = !records?.length; });
  if (chartId) {
    document.querySelectorAll(`[data-download-png="${chartId}"]`).forEach((button) => { button.disabled = !records?.length; });
  }
}

function showEmpty(view, message, chartId = `${view}-chart`) {
  purgeChart(chartId);
  $(chartId).hidden = true;
  const empty = $(`${view}-empty`);
  empty.replaceChildren(element("strong", "", "No data for this selection"), document.createTextNode(message));
  empty.hidden = false;
}

function showChart(view, chartId = `${view}-chart`) {
  $(`${view}-empty`).hidden = true;
  $(chartId).hidden = false;
}

function renderTable(id, records, columns, caption = "Current filtered records") {
  const container = $(id);
  if (!records.length) {
    container.replaceChildren(element("p", "chart-note", "No tabular records are available for this selection."));
    return;
  }
  const table = element("table", "data-table");
  table.appendChild(element("caption", "", `${caption} · ${records.length} row${records.length === 1 ? "" : "s"}`));
  const thead = document.createElement("thead");
  const header = document.createElement("tr");
  for (const column of columns) header.appendChild(element("th", "", column.label));
  thead.appendChild(header);
  const tbody = document.createElement("tbody");
  for (const record of records) {
    const row = document.createElement("tr");
    for (const column of columns) {
      const raw = column.value ? column.value(record) : record[column.key];
      const value = column.format ? column.format(raw, record) : raw;
      const cell = element("td", column.numeric ? "number" : "", value);
      cell.dataset.label = column.label;
      row.appendChild(cell);
    }
    tbody.appendChild(row);
  }
  table.append(thead, tbody);
  container.replaceChildren(table);
}

const estimateColumns = [
  { key: "feature", label: "Feature" },
  { key: "scenario", label: "Weather" },
  { key: "group", label: "Group" },
  { key: "median", label: "Median", format: number, numeric: true },
  { key: "p2_5", label: "P2.5", format: number, numeric: true },
  { key: "p97_5", label: "P97.5", format: number, numeric: true },
  { key: "n_repeats", label: "Refits", numeric: true },
  { key: "unit", label: "Unit" },
];

async function attributionView(token) {
  const selection = state.attribution;
  const records = filterRecords(data.attribution, selection);
  const features = data.metadata.feature_order[selection.framework];
  records.sort((a, b) => features.indexOf(a.feature) - features.indexOf(b.feature) || SCENARIOS.indexOf(a.scenario) - SCENARIOS.indexOf(b.scenario));
  currentDownloads.attribution = { records, filename: slugify(`attribution-${selection.city}-${selection.scenario}-${selection.target}-${selection.framework}-${selection.metric}`) };
  setActions("attribution", records, "attribution-chart");
  $("attribution-status").textContent = `${records.length} estimates · ${selection.city} · ${selection.target}`;
  $("attribution-chart-title").textContent = `${METRIC_LABELS[selection.metric]} · ${FRAMEWORK_LABELS[selection.framework]}`;
  renderTable("attribution-table", records, estimateColumns, "Feature attribution");
  if (!records.length) {
    showEmpty("attribution", "The selected attribution metric and condition are not present in the verified summary.");
    return;
  }
  showChart("attribution");
  await renderAttribution("attribution-chart", records, features, selection.scenario);
  if (token !== renderSequence) return;
}

const removalColumns = [
  { key: "scheme_label", label: "Scheme" },
  { key: "city", label: "City" },
  { key: "scenario", label: "Weather" },
  { key: "target", label: "Outcome" },
  { key: "metric", label: "Metric", format: (value) => METRIC_LABELS[value] || value },
  { key: "median", label: "Median", format: number, numeric: true },
  { key: "p2_5", label: "P2.5", format: number, numeric: true },
  { key: "p97_5", label: "P97.5", format: number, numeric: true },
  { key: "n_repeats", label: "Refits", numeric: true },
];

async function removalView(token) {
  const selection = state.removal;
  const records = filterRecords(data.ablation, selection);
  const features = data.metadata.feature_order[selection.framework];
  records.sort((a, b) => CITIES.indexOf(a.city) - CITIES.indexOf(b.city) || a.scheme_label.localeCompare(b.scheme_label));
  currentDownloads.removal = { records, filename: slugify(`removal-${selection.city}-${selection.scenario}-${selection.target}-${selection.framework}-${selection.scheme_type}-${selection.scheme}-${selection.metric}`) };
  setActions("removal", records, "removal-chart");
  $("removal-status").textContent = `${records.length} cells · ${SCHEME_TYPE_LABELS[selection.scheme_type]}`;
  $("removal-chart-title").textContent = `${METRIC_LABELS[selection.metric]} · ${FRAMEWORK_LABELS[selection.framework]}`;
  $("removal-chart-note").textContent = selection.metric === "Share"
    ? "Standalone share = standalone held-out R² / paired full-model held-out R², summarized across refits. It is not independent explained variance or causal sufficiency; this colour scale is linear."
    : selection.metric === "Delta_R2"
      ? "ΔR² = ablated − baseline; negative values indicate performance loss. Colour uses signed log-modulus with vref = 0.002 and nonlinear ticks; hover shows the untransformed values."
      : "ΔRMSE = ablated − baseline; positive values indicate performance loss, in kWh/m². Colour uses signed log-modulus with vref = 0.002 and nonlinear ticks; hover shows untransformed values.";
  renderTable("removal-table", records, removalColumns, "Removal and standalone ablation");
  if (!records.length) {
    let message = "The selected experiment was not run for this condition; unavailable cells are not replaced by zero.";
    if (selection.framework === "A_dimensions" && selection.scheme_type === "interface") message = "Interface ablation is defined for the 10-feature Set B representation only. No Set A interface experiment was run.";
    else if (selection.metric === "Share") message = "Standalone R² share is available only for family_only, only_interface and only_pure_plot schemes, not for removal-only schemes.";
    else if (selection.scheme_type === "single_feature" && selection.framework === "B_metrics") message = "Set B single-descriptor removal covers seven descriptors. BAR, PAR and SA have no S6 single-descriptor removal records.";
    showEmpty("removal", message);
    return;
  }
  showChart("removal");
  await renderRemoval("removal-chart", records, features);
  if (token !== renderSequence) return;
}

async function uhiView(token) {
  const selection = state.uhi;
  const records = filterRecords(data.uhi, selection);
  records.sort((a, b) => CITIES.indexOf(a.city) - CITIES.indexOf(b.city) || TARGETS.indexOf(a.load) - TARGETS.indexOf(b.load));
  currentDownloads.uhi = { records, filename: slugify(`uhi-energy-shifts-${selection.city}-${selection.load}`) };
  setActions("uhi", records, "uhi-chart");
  $("uhi-status").textContent = `${records.length} condition summaries · n = 2,048 per scenario`;
  renderTable("uhi-table", records, [
    { key: "city", label: "City" }, { key: "load", label: "Outcome" }, { key: "n", label: "n / scenario", numeric: true },
    { key: "rural_mean", label: "Rural mean", format: number, numeric: true },
    { key: "uhi_mean", label: "UHI mean", format: number, numeric: true },
    { key: "delta_mean", label: "Δmean (kWh/m²)", format: number, numeric: true },
    { key: "delta_percent", label: "Δmean (%)", format: (value) => `${number(value)}%`, numeric: true },
    { key: "delta_median", label: "Δmedian", format: number, numeric: true },
    { key: "wilcoxon_p", label: "Wilcoxon p", format: pValue, numeric: true },
  ], "UHI energy shifts");
  if (!records.length) {
    showEmpty("uhi", "No Rural–UHI summary is available for this city and energy-use outcome.");
    return;
  }
  showChart("uhi");
  await renderUhi("uhi-chart", records);
  if (token !== renderSequence) return;
}

function renderConsistencySummary(records, firstPair, secondPair) {
  const container = $("consistency-summary");
  if (!records.length) {
    container.replaceChildren();
    return;
  }
  const firstLeads = records.filter((record) => record.top1_pair === firstPair).length;
  const secondLeads = records.filter((record) => record.top1_pair === secondPair).length;
  const atLeastTwoTop3 = records.filter((record) => Number(record.top3_matches_repeat1) >= 2).length;
  const cards = [
    [number(median(records.map((record) => record.spearman_vs_repeat1)), 5), "Median Spearman correlation, repeats 2–30"],
    [`${firstLeads}/29`, `Repeats 2–30 led by ${firstPair}`],
    [`${firstLeads + 1}/30`, `${firstPair} leads including the repeat-1 reference itself`],
    [`${secondLeads}/30`, `${secondPair} leads including repeat 1; it does not lead the repeat-1 reference`],
    [`${atLeastTwoTop3}/29`, "Repeats 2–30 with at least two of the repeat-1 top three pairs in the current top three"],
  ];
  container.replaceChildren(...cards.map(([value, label]) => {
    const card = element("div", "summary-item");
    card.append(element("strong", "", value), element("span", "", label));
    return card;
  }));
}

function interactionConditionKey(selection) {
  return `${selection.city}|${selection.scenario}|${selection.target}|${selection.framework}`;
}

function updatePairSelectors(features, selection) {
  for (const [axis, key] of [["x", "feature_x"], ["y", "feature_y"]]) {
    const select = $(`interaction-feature-${axis}`);
    const options = features.map((feature) => {
      const option = element("option", "", feature);
      option.value = feature;
      option.selected = selection[key] === feature;
      return option;
    });
    select.replaceChildren(...options);
  }
}

async function loadInteractionSamples(selection) {
  const key = interactionConditionKey(selection);
  if (interactionSampleCache.has(key)) return interactionSampleCache.get(key);
  const manifestRecord = data.interactionSamples.get(key);
  if (!manifestRecord) throw new Error("No per-sample interaction file is registered for this condition.");
  const request = fetchRelativeJson(manifestRecord.relative_path).then((payload) => {
    if (payload.n_samples !== 410 || payload.sample_ids?.length !== 410) throw new Error("The interaction sample file has an invalid sample count.");
    return payload;
  }).catch((error) => {
    interactionSampleCache.delete(key);
    throw error;
  });
  interactionSampleCache.set(key, request);
  return request;
}

function pairMessage(title, message) {
  purgeChart("interaction-pair-chart");
  $("interaction-pair-chart").hidden = true;
  const empty = $("interaction-pair-empty");
  empty.replaceChildren(element("strong", "", title), document.createTextNode(message));
  empty.hidden = false;
}

async function renderPairDetails(selection, records, sequence) {
  const featureX = selection.feature_x;
  const featureY = selection.feature_y;
  const summary = findInteractionPair(records, featureX, featureY);
  currentDownloads.pair = null;
  setActions("pair", [], "interaction-pair-chart");
  $("interaction-pair-title").textContent = summary ? `${featureX} × ${featureY}` : "Selected interaction pair";
  renderTable("interaction-pair-table", [], []);
  if (!summary) {
    $("interaction-pair-status").textContent = "No aggregate pair value";
    pairMessage("No data for this selection", "The selected parameter pair is not present in the repeat-1 summary.");
    return;
  }
  $("interaction-pair-status").textContent = `mean |2Φ| ${number(summary.value)} · loading 410 test samples…`;
  pairMessage("Loading selected pair…", "Fetching the condition-specific native interaction data.");
  try {
    const payload = await loadInteractionSamples(selection);
    if (sequence !== interactionSelectionSequence) return;
    const pair = payload.pairs.find((record) =>
      (record.feature_1 === featureX && record.feature_2 === featureY) ||
      (record.feature_1 === featureY && record.feature_2 === featureX)
    );
    if (!pair) throw new Error("The selected pair is not present in the per-sample payload.");
    const rows = payload.sample_ids.map((sampleId, index) => ({
      city: selection.city,
      scenario: selection.scenario,
      target: selection.target,
      framework: selection.framework,
      feature_x: featureX,
      feature_y: featureY,
      sample_id: sampleId,
      x_value: payload.features[featureX][index],
      y_value: payload.features[featureY][index],
      signed_full_pair_interaction: pair.values[index],
    }));
    currentDownloads.pair = {
      records: rows,
      filename: slugify(`interaction-samples-${selection.city}-${selection.scenario}-${selection.target}-${selection.framework}-${featureX}-${featureY}`),
    };
    pngFilenames.set("interaction-pair-chart", slugify(`interaction-pair-${selection.city}-${selection.scenario}-${selection.target}-${selection.framework}-${featureX}-${featureY}`));
    setActions("pair", rows, "interaction-pair-chart");
    $("interaction-pair-status").textContent = `mean |2Φ| ${number(pair.mean_abs)} · mean signed ${number(pair.mean_signed)} · n = 410 test samples · repeat 1`;
    renderTable("interaction-pair-table", rows, [
      { key: "sample_id", label: "SampleID", numeric: true },
      { key: "x_value", label: `${featureX} (x)`, format: number, numeric: true },
      { key: "y_value", label: `${featureY} (y)`, format: number, numeric: true },
      { key: "signed_full_pair_interaction", label: "signed 2Φ", format: number, numeric: true },
    ], `${featureX} × ${featureY} · Repeat-1 test samples`);
    $("interaction-pair-empty").hidden = true;
    $("interaction-pair-chart").hidden = false;
    await renderPairInteraction("interaction-pair-chart", payload, pair, featureX, featureY, selection.plot_mode);
  } catch (error) {
    if (sequence !== interactionSelectionSequence) return;
    console.error(error);
    currentDownloads.pair = null;
    setActions("pair", [], "interaction-pair-chart");
    $("interaction-pair-status").textContent = `mean |2Φ| ${number(summary.value)} · per-sample data unavailable`;
    pairMessage("Per-sample data unavailable", `${error.message} The aggregate matrix remains available.`);
  }
}

async function renderInteractionSelection(selection, records, sequence) {
  const features = data.metadata.feature_order[selection.framework];
  $("interaction-pair-condition").textContent = `${selection.city} · ${selection.scenario} · ${selection.target} · ${FRAMEWORK_LABELS[selection.framework]}`;
  $("interaction-plot-mode").value = selection.plot_mode;
  $("interaction-pair-note").textContent = selection.plot_mode === "profile"
    ? "Paper-style view: the more continuously varying descriptor is on x, signed 2Φ is on y, and the other descriptor is shown in Viridis. Click a non-diagonal matrix cell to select a pair."
    : "Descriptor-space view: matrix column = x, matrix row = y, and colour = signed 2Φ on a diverging scale. Paper-style signed profile is also available.";
  updatePairSelectors(features, selection);
  if (!records.length) {
    pairMessage("No data for this selection", "No repeat-1 interaction pairs are available for this condition.");
    return;
  }
  await renderInteraction("interaction-chart", records, features, { x: selection.feature_x, y: selection.feature_y });
  bindInteractionSelection("interaction-chart", selectInteractionPair);
  await renderPairDetails(selection, records, sequence);
}

async function selectInteractionPair(featureX, featureY) {
  if (featureX === featureY) {
    showToast("Select two different descriptors; diagonal cells do not define a pair.", true);
    updatePairSelectors(data.metadata.feature_order[state.interaction.framework], state.interaction);
    return;
  }
  state.interaction.feature_x = featureX;
  state.interaction.feature_y = featureY;
  const validated = validateState(state, data);
  state = validated.state;
  syncUrl();
  const records = filterRecords(data.interaction, interactionCriteria(state.interaction));
  const sequence = ++interactionSelectionSequence;
  await renderInteractionSelection(state.interaction, records, sequence);
}

async function selectPlotMode(mode) {
  state.interaction.plot_mode = mode;
  const validated = validateState(state, data);
  state = validated.state;
  syncUrl();
  const records = filterRecords(data.interaction, interactionCriteria(state.interaction));
  const sequence = ++interactionSelectionSequence;
  await renderInteractionSelection(state.interaction, records, sequence);
}

async function interactionView(token) {
  const selection = state.interaction;
  const selectionSequence = ++interactionSelectionSequence;
  const records = filterRecords(data.interaction, interactionCriteria(selection));
  const pairs = [...records].sort((a, b) => b.value - a.value);
  currentDownloads.interaction = { records: pairs, filename: slugify(`interaction-repeat1-${selection.city}-${selection.scenario}-${selection.target}-${selection.framework}`) };
  setActions("interaction", records, "interaction-chart");
  $("interaction-status").textContent = `${records.length} unique pairs · repeat 1`;
  $("interaction-convention").textContent = `${data.interaction_convention || "Tree-path-dependent; full pair = 2 × off-diagonal"}. Exploratory attribution, not causal identification. Diagonal main effects are not present in the source table and are marked N/A.`;
  const pairColumns = [
    { key: "feature_1", label: "Feature 1" }, { key: "feature_2", label: "Feature 2" },
    { key: "value", label: "Mean |full pair|", format: number, numeric: true },
  ];
  renderTable("interaction-pairs", pairs.slice(0, 10).map((record, index) => ({ ...record, rank: index + 1 })), [
    { key: "rank", label: "Rank", numeric: true }, ...pairColumns,
  ], "Strongest repeat-1 interaction pairs");
  renderTable("interaction-table", pairs, pairColumns, "All repeat-1 interaction pairs");
  if (!records.length) {
    showEmpty("interaction", "No repeat-1 interaction pairs are available for this condition.");
    pairMessage("No data for this selection", "No per-sample interaction data are available for this condition.");
  } else {
    showChart("interaction");
    await renderInteractionSelection(selection, records, selectionSequence);
  }
  if (token !== renderSequence) return;

  const isGuangzhouCase = selection.city === "Guangzhou" && selection.scenario === "UHI" && selection.target === "Cooling";
  const consistency = isGuangzhouCase ? data.guangzhouRepeats.filter((record) => record.framework === selection.framework) : [];
  currentDownloads.consistency = { records: consistency, filename: slugify(`interaction-repeat-consistency-guangzhou-uhi-cooling-${selection.framework}`) };
  setActions("consistency", consistency, "consistency-chart");
  $("consistency-status").textContent = consistency.length ? `${consistency.length} recomputed refits · repeats 2–30` : "Not recomputed for this condition";
  renderTable("consistency-table", consistency, [
    { key: "repeat", label: "Repeat", numeric: true },
    { key: "spearman_vs_repeat1", label: "Spearman", format: number, numeric: true },
    { key: "top1_pair", label: "Top pair" },
    { key: "top3_matches_repeat1", label: "Top-3 matches", numeric: true },
    { key: "refit_r2", label: "Refit R²", format: number, numeric: true },
    { key: "r2_diff", label: "R² difference", format: number, numeric: true },
  ], "Guangzhou/UHI/Cooling repeat consistency");
  if (!consistency.length) {
    $("consistency-summary").replaceChildren();
    showEmpty("consistency", "Full repeats 2–30 interaction recomputation is available only for Guangzhou/UHI/Cooling. The matrix above remains a repeat-1 snapshot.", "consistency-chart");
    return;
  }
  const referencePair = pairs.length ? `${pairs[0].feature_1}x${pairs[0].feature_2}` : "the repeat-1 reference";
  const secondPair = pairs.length > 1 ? `${pairs[1].feature_1}x${pairs[1].feature_2}` : "the second repeat-1 pair";
  renderConsistencySummary(consistency, referencePair, secondPair);
  showChart("consistency", "consistency-chart");
  await renderConsistency("consistency-chart", consistency);
}

const RENDERERS = { attribution: attributionView, removal: removalView, uhi: uhiView, interaction: interactionView };

async function renderCurrent({ focusId = "" } = {}) {
  const token = ++renderSequence;
  for (const view of VIEW_IDS) {
    const active = view === state.view;
    $(`panel-${view}`).hidden = !active;
    const tab = $(`tab-${view}`);
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
  }
  buildFilterForm(state.view);
  document.title = `${$(`tab-${state.view}`).textContent.replace(/^\d+\s*/, "").trim()} · Interactive Supplementary Viewer`;
  try {
    await RENDERERS[state.view](token);
    if (focusId && token === renderSequence) $(focusId)?.focus();
  } catch (error) {
    console.error(error);
    showGlobalRenderError(error);
  }
}

function showGlobalRenderError(error) {
  setGlobalNotice(`The view could not be rendered: ${error.message}`, true);
  showToast(error.message, true);
}

async function selectView(view, focusTab = false) {
  if (!VIEW_IDS.includes(view)) return;
  state.view = view;
  syncUrl();
  await renderCurrent();
  if (focusTab) $(`tab-${view}`).focus();
}

function downloadCsv(key) {
  const download = currentDownloads[key];
  if (!download?.records.length) {
    showToast("No filtered records are available to download.", true);
    return;
  }
  const blob = new Blob(["\ufeff", recordsToCsv(download.records)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `${download.filename}.csv`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`Downloaded ${download.records.length} filtered rows.`);
}

async function downloadPng(chartId) {
  const graph = $(chartId);
  if (!graph || graph.hidden || !graph.data?.length) {
    showToast("No current chart is available to download.", true);
    return;
  }
  try {
    showToast("Preparing the current chart as PNG…");
    await window.Plotly.downloadImage(graph, {
      format: "png",
      filename: pngFilenames.get(chartId) || slugify(chartId.replace(/-chart$/, "")),
      width: graph.clientWidth,
      height: graph.clientHeight,
      scale: 2,
    });
  } catch (error) {
    console.error(error);
    showToast(`PNG export failed: ${error.message}`, true);
  }
}

function bindEvents() {
  document.querySelectorAll("[role='tab']").forEach((tab) => {
    tab.addEventListener("click", () => selectView(tab.dataset.view));
    tab.addEventListener("keydown", (event) => {
      const index = VIEW_IDS.indexOf(state.view);
      let next;
      if (event.key === "ArrowRight") next = (index + 1) % VIEW_IDS.length;
      else if (event.key === "ArrowLeft") next = (index - 1 + VIEW_IDS.length) % VIEW_IDS.length;
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = VIEW_IDS.length - 1;
      else return;
      event.preventDefault();
      selectView(VIEW_IDS[next], true);
    });
  });
  for (const view of VIEW_IDS) {
    $(`${view}-filters`).addEventListener("change", async (event) => {
      const key = event.target.dataset.key;
      if (!key) return;
      const focusId = event.target.id;
      state[view][key] = event.target.value;
      const validated = validateState(state, data);
      state = validated.state;
      syncUrl();
      await renderCurrent({ focusId });
    });
  }
  $("interaction-plot-mode").addEventListener("change", () => {
    selectPlotMode($("interaction-plot-mode").value);
  });
  for (const axis of ["x", "y"]) {
    $(`interaction-feature-${axis}`).addEventListener("change", () => {
      selectInteractionPair($("interaction-feature-x").value, $("interaction-feature-y").value);
    });
  }
  document.querySelectorAll("[data-reset]").forEach((button) => {
    button.addEventListener("click", async () => {
      const view = button.dataset.reset;
      state[view] = { ...DEFAULT_STATE[view] };
      const validated = validateState(state, data);
      state = validated.state;
      syncUrl();
      await renderCurrent();
      showToast("Filters reset for this module.");
    });
  });
  document.querySelectorAll("[data-download-csv]").forEach((button) => {
    button.addEventListener("click", () => downloadCsv(button.dataset.downloadCsv));
  });
  document.querySelectorAll("[data-download-png]").forEach((button) => {
    button.addEventListener("click", () => downloadPng(button.dataset.downloadPng));
  });
  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (!window.Plotly || !data || !state) return;
      renderCurrent();
    }, 180);
  });
}

async function init() {
  document.querySelectorAll("[data-download-csv], [data-download-png]").forEach((button) => { button.disabled = true; });
  bindEvents();
  try {
    const [loaded] = await Promise.all([
      Promise.all(["metadata", "attribution", "ablation", "uhi", "interaction_repeat1", "interaction_guangzhou_repeats", "interaction_samples_manifest"].map(fetchJson)),
      waitForPlotly(),
    ]);
    const [metadata, attribution, ablation, uhi, interaction, guangzhouRepeats, interactionSamples] = loaded;
    data = {
      metadata,
      attribution: attribution.records,
      ablation: ablation.records,
      uhi: uhi.records,
      interaction: interaction.records,
      interaction_convention: interaction.attribution_convention,
      guangzhouRepeats: guangzhouRepeats.records,
      interactionSamples: new Map(interactionSamples.records.map((record) => [
        `${record.city}|${record.scenario}|${record.target}|${record.framework}`,
        record,
      ])),
    };
    const parsed = parseUrlState(window.location.search);
    const validated = validateState(parsed.state, data);
    state = validated.state;
    const warnings = [...parsed.unknown, ...validated.warnings];
    if (warnings.length) setGlobalNotice(warnings.join(" "));
    syncUrl();
    $("release-badge").textContent = metadata.release_id;
    $("release-metadata").textContent = `${metadata.release_id} · ${metadata.counts.framework_conditions} framework-specific conditions · ${metadata.counts.refits_per_condition} refits · ${metadata.counts.tables} source tables with SHA-256 provenance. No simulation, model fitting or SHAP computation is performed by this static page.`;
    $("loading").hidden = true;
    await renderCurrent();
  } catch (error) {
    console.error(error);
    $("loading").hidden = true;
    setGlobalNotice(`Viewer initialization failed: ${error.message} Serve this directory over HTTP rather than opening index.html as a file.`, true);
  }
}

init();
