export const VIEW_IDS = ["attribution", "removal", "uhi", "interaction"];
export const CITIES = ["Beijing", "Shanghai", "Guangzhou"];
export const SCENARIOS = ["Rural", "UHI"];
export const TARGETS = ["Heating", "Cooling"];
export const FRAMEWORKS = ["A_dimensions", "B_metrics"];
export const FRAMEWORK_LABELS = {
  A_dimensions: "Set A · dimensions",
  B_metrics: "Set B · metrics",
};
export const METRIC_LABELS = {
  NormalizedMeanAbsSHAP: "Normalized mean |SHAP|",
  MeanAbsSHAP: "Mean absolute SHAP",
  XGBoost_gain_normalized: "Normalized XGBoost gain",
  Permutation_delta_RMSE: "Permutation ΔRMSE",
  Delta_R2: "ΔR²",
  Delta_RMSE: "ΔRMSE",
  Share: "Standalone R² share",
};
export const SCHEME_TYPE_LABELS = {
  single_feature: "Single descriptor",
  family: "Family",
  interface: "Interface",
};

export const DEFAULT_STATE = Object.freeze({
  view: "attribution",
  attribution: {
    city: "Beijing",
    scenario: "Compare",
    target: "Heating",
    framework: "A_dimensions",
    metric: "NormalizedMeanAbsSHAP",
  },
  removal: {
    city: "All",
    scenario: "UHI",
    target: "Cooling",
    framework: "B_metrics",
    scheme_type: "single_feature",
    scheme: "All",
    metric: "Delta_R2",
  },
  uhi: { city: "All", load: "Cooling" },
  interaction: {
    city: "Guangzhou",
    scenario: "UHI",
    target: "Cooling",
    framework: "B_metrics",
    feature_x: "",
    feature_y: "",
    plot_mode: "profile",
  },
});

const URL_MAP = {
  attribution: { city: "a_city", scenario: "a_weather", target: "a_load", framework: "a_set", metric: "a_metric" },
  removal: { city: "r_city", scenario: "r_weather", target: "r_load", framework: "r_set", scheme_type: "r_type", scheme: "r_scheme", metric: "r_metric" },
  uhi: { city: "u_city", load: "u_load" },
  interaction: { city: "i_city", scenario: "i_weather", target: "i_load", framework: "i_set", feature_x: "i_fx", feature_y: "i_fy", plot_mode: "i_view" },
};

function freshDefaults() {
  return {
    view: DEFAULT_STATE.view,
    attribution: { ...DEFAULT_STATE.attribution },
    removal: { ...DEFAULT_STATE.removal },
    uhi: { ...DEFAULT_STATE.uhi },
    interaction: { ...DEFAULT_STATE.interaction },
  };
}

export function parseUrlState(search = "") {
  const params = new URLSearchParams(search);
  const state = freshDefaults();
  const unknown = [];
  if (params.has("view")) {
    const view = params.get("view");
    if (VIEW_IDS.includes(view)) state.view = view;
    else unknown.push(`view=${view}`);
  }
  for (const [view, fields] of Object.entries(URL_MAP)) {
    for (const [field, parameter] of Object.entries(fields)) {
      if (!params.has(parameter)) continue;
      const value = params.get(parameter) || "";
      state[view][field] = value;
    }
  }
  return { state, unknown };
}

export function stateToSearch(state) {
  const params = new URLSearchParams();
  params.set("view", VIEW_IDS.includes(state.view) ? state.view : "attribution");
  for (const [view, fields] of Object.entries(URL_MAP)) {
    for (const [field, parameter] of Object.entries(fields)) {
      params.set(parameter, String(state[view]?.[field] ?? DEFAULT_STATE[view][field]));
    }
  }
  return params.toString();
}

export function uniqueValues(records, key, preferredOrder = []) {
  const values = [...new Set(records.map((record) => record[key]).filter((value) => value !== undefined && value !== null))];
  const rank = new Map(preferredOrder.map((value, index) => [value, index]));
  return values.sort((a, b) => {
    const ar = rank.has(a) ? rank.get(a) : 1000;
    const br = rank.has(b) ? rank.get(b) : 1000;
    return ar - br || String(a).localeCompare(String(b));
  });
}

function allowed(value, options) {
  return options.includes(value) ? value : options[0];
}

export function removalSchemeOptions(records, framework, schemeType) {
  return ["All", ...uniqueValues(
    records.filter((record) => record.framework === framework && record.scheme_type === schemeType),
    "scheme",
  )];
}

export function interactionCriteria(selection) {
  return {
    city: selection.city,
    scenario: selection.scenario,
    target: selection.target,
    framework: selection.framework,
  };
}

export function findInteractionPair(records, featureX, featureY) {
  return records.find((record) =>
    (record.feature_1 === featureX && record.feature_2 === featureY) ||
    (record.feature_1 === featureY && record.feature_2 === featureX)
  );
}

export function resolveInteractionPair(selection, records) {
  const candidates = filterRecords(records, interactionCriteria(selection));
  if (selection.feature_x !== selection.feature_y) {
    const selected = findInteractionPair(candidates, selection.feature_x, selection.feature_y);
    if (selected) return { feature_x: selection.feature_x, feature_y: selection.feature_y };
  }
  const strongest = [...candidates].sort((a, b) => b.value - a.value)[0];
  return strongest
    ? { feature_x: strongest.feature_1, feature_y: strongest.feature_2 }
    : { feature_x: "", feature_y: "" };
}

export function validateState(input, data) {
  const state = freshDefaults();
  const warnings = [];
  state.view = VIEW_IDS.includes(input?.view) ? input.view : "attribution";
  if (input?.view && state.view !== input.view) warnings.push(`Unknown view “${input.view}”; using Feature attribution.`);

  const attr = input?.attribution || {};
  state.attribution.city = allowed(attr.city, CITIES);
  state.attribution.scenario = allowed(attr.scenario, ["Compare", ...SCENARIOS]);
  state.attribution.target = allowed(attr.target, TARGETS);
  state.attribution.framework = allowed(attr.framework, FRAMEWORKS);
  state.attribution.metric = allowed(attr.metric, ["NormalizedMeanAbsSHAP", "MeanAbsSHAP", "XGBoost_gain_normalized", "Permutation_delta_RMSE"]);

  const removal = input?.removal || {};
  state.removal.city = allowed(removal.city, ["All", ...CITIES]);
  state.removal.scenario = allowed(removal.scenario, SCENARIOS);
  state.removal.target = allowed(removal.target, TARGETS);
  state.removal.framework = allowed(removal.framework, FRAMEWORKS);
  state.removal.scheme_type = allowed(removal.scheme_type, ["single_feature", "family", "interface"]);
  const schemeOptions = removalSchemeOptions(data.ablation || [], state.removal.framework, state.removal.scheme_type);
  state.removal.scheme = allowed(removal.scheme, schemeOptions);
  const metricOptions = ["Delta_R2", "Delta_RMSE", "Share"];
  state.removal.metric = allowed(removal.metric, metricOptions);
  const applicable = (data.ablation || []).filter((record) =>
    record.framework === state.removal.framework &&
    record.scheme_type === state.removal.scheme_type &&
    (state.removal.scheme === "All" || record.scheme === state.removal.scheme)
  );
  const availableMetrics = uniqueValues(applicable, "metric", metricOptions);
  if (availableMetrics.length && !availableMetrics.includes(state.removal.metric)) {
    warnings.push(`${METRIC_LABELS[state.removal.metric]} is unavailable for this scheme; using ${METRIC_LABELS[availableMetrics[0]]}.`);
    state.removal.metric = availableMetrics[0];
  }
  if (!availableMetrics.length && !["Delta_R2", "Delta_RMSE"].includes(state.removal.metric)) {
    state.removal.metric = "Delta_R2";
  }
  if (state.removal.scheme_type === "single_feature" && state.removal.metric === "Share") {
    state.removal.metric = "Delta_R2";
  }

  const uhi = input?.uhi || {};
  state.uhi.city = allowed(uhi.city, ["All", ...CITIES]);
  state.uhi.load = allowed(uhi.load, TARGETS);

  const interaction = input?.interaction || {};
  state.interaction.city = allowed(interaction.city, CITIES);
  state.interaction.scenario = allowed(interaction.scenario, SCENARIOS);
  state.interaction.target = allowed(interaction.target, TARGETS);
  state.interaction.framework = allowed(interaction.framework, FRAMEWORKS);
  state.interaction.plot_mode = allowed(interaction.plot_mode, ["profile", "map"]);
  state.interaction.feature_x = interaction.feature_x ?? "";
  state.interaction.feature_y = interaction.feature_y ?? "";
  const resolvedPair = resolveInteractionPair(state.interaction, data.interaction || []);
  state.interaction.feature_x = resolvedPair.feature_x;
  state.interaction.feature_y = resolvedPair.feature_y;

  for (const view of VIEW_IDS) {
    for (const [key, value] of Object.entries(input?.[view] || {})) {
      if (!(key in DEFAULT_STATE[view])) continue;
      if (view === "interaction" && (key === "feature_x" || key === "feature_y") && value === "") continue;
      if (state[view][key] !== value && !warnings.length) {
        warnings.push("Some URL filters were unavailable and have been reset to valid options.");
      }
    }
  }
  return { state, warnings };
}

export function filterRecords(records, criteria) {
  return records.filter((record) => Object.entries(criteria).every(([key, value]) => {
    if (value === undefined || value === null || value === "All" || value === "Compare") return true;
    return record[key] === value;
  }));
}

export function recordsToCsv(records, columns) {
  const fields = columns?.length ? columns : [...new Set(records.flatMap((record) => Object.keys(record)))];
  const escape = (value) => {
    if (value === undefined || value === null) return "";
    const text = String(value);
    return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  const rows = [fields.map(escape).join(",")];
  for (const record of records) rows.push(fields.map((field) => escape(record[field])).join(","));
  return rows.join("\r\n");
}

export function logmod(value, vref = 0.002) {
  if (!(vref > 0)) throw new RangeError("vref must be positive");
  const number = Number(value);
  return Number.isFinite(number) ? Math.sign(number) * Math.log10(1 + Math.abs(number) / vref) : NaN;
}

export function logmodTicks(records, vref = 0.002) {
  const values = records.map((record) => Number(record.median)).filter(Number.isFinite);
  if (!values.length) return { tickvals: [], ticktext: [] };
  const min = Math.min(...values);
  const max = Math.max(...values);
  const candidates = [-2, -1, -0.5, -0.2, -0.05, -0.01, -0.002, 0, 0.002, 0.01, 0.05, 0.2, 0.5, 1, 2];
  const ticks = candidates.filter((value) => value >= min && value <= max);
  if (!ticks.length || ticks[0] !== min) ticks.unshift(min);
  if (ticks[ticks.length - 1] !== max) ticks.push(max);
  return {
    tickvals: ticks.map((value) => logmod(value, vref)),
    ticktext: ticks.map((value) => formatNumber(value, 4)),
  };
}

export function formatNumber(value, significantDigits = 6) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "N/A";
  if (number === 0) return "0";
  const abs = Math.abs(number);
  if (abs >= 100000 || abs < 0.0001) return number.toExponential(3);
  return new Intl.NumberFormat("en-US", {
    maximumSignificantDigits: significantDigits,
    maximumFractionDigits: 8,
  }).format(number);
}

export function slugify(value) {
  return String(value).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

export function median(values) {
  const numbers = values.map(Number).filter(Number.isFinite).sort((a, b) => a - b);
  if (!numbers.length) return NaN;
  const middle = Math.floor(numbers.length / 2);
  return numbers.length % 2 ? numbers[middle] : (numbers[middle - 1] + numbers[middle]) / 2;
}
