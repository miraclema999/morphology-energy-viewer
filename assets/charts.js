import { CITIES, METRIC_LABELS, formatNumber, logmod, logmodTicks } from "./filters.js";

const FONT = "Segoe UI, Helvetica Neue, Arial, sans-serif";
const CONFIG = {
  responsive: true,
  displaylogo: false,
  scrollZoom: false,
  modeBarButtonsToRemove: ["lasso2d", "select2d"],
  toImageButtonOptions: { format: "png", scale: 2 },
};

function plotly() {
  if (!window.Plotly) throw new Error("The local Plotly library did not load.");
  return window.Plotly;
}

function layoutBase(height) {
  return {
    height,
    autosize: true,
    paper_bgcolor: "#ffffff",
    plot_bgcolor: "#ffffff",
    font: { family: FONT, color: "#202830", size: 12 },
    hoverlabel: { font: { family: FONT, size: 11 }, align: "left" },
    margin: { l: 90, r: 30, t: 35, b: 70, pad: 3 },
  };
}

export function purgeChart(id) {
  const node = document.getElementById(id);
  if (node && window.Plotly) window.Plotly.purge(node);
  if (node) node.replaceChildren();
}

export async function renderAttribution(id, records, features, scenario) {
  const scenarios = scenario === "Compare" ? ["Rural", "UHI"] : [scenario];
  const traces = scenarios.map((name) => {
    const rows = records.filter((record) => record.scenario === name);
    const byFeature = new Map(rows.map((record) => [record.feature, record]));
    const ordered = features.map((feature) => byFeature.get(feature)).filter(Boolean);
    const unit = ordered[0]?.unit || "";
    return {
      type: "scatter",
      mode: "markers",
      name,
      x: ordered.map((record) => record.median),
      y: ordered.map((record) => record.feature),
      error_x: {
        type: "data",
        symmetric: false,
        array: ordered.map((record) => Math.max(0, record.p97_5 - record.median)),
        arrayminus: ordered.map((record) => Math.max(0, record.median - record.p2_5)),
        color: name === "Rural" ? "#2b6cb0" : "#c44e52",
        thickness: 1.3,
        width: 4,
      },
      marker: {
        color: name === "Rural" ? "#2b6cb0" : "#c44e52",
        symbol: name === "Rural" ? "circle" : "diamond",
        size: 10,
        line: { color: "#ffffff", width: 1 },
      },
      customdata: ordered.map((record) => [
        record.median,
        record.p2_5,
        record.p97_5,
        record.unit,
        record.n_repeats,
        record.group,
        `${record.city} · ${record.scenario} · ${record.target}`,
      ]),
      hovertemplate: `<b>%{y}</b> · ${name}<br>Median %{customdata[0]:.6f} ${unit}<br>P2.5 %{customdata[1]:.6f} · P97.5 %{customdata[2]:.6f}<br>n = %{customdata[4]} refits · %{customdata[5]}<br>%{customdata[6]}<extra></extra>`,
    };
  });
  const metric = records[0]?.metric || "";
  const unit = records[0]?.unit || "";
  const narrow = document.getElementById(id).clientWidth < 560;
  const layout = {
    ...layoutBase(Math.max(420, features.length * 48 + 155)),
    font: { family: FONT, color: "#202830", size: narrow ? 10 : 12 },
    margin: narrow ? { l: 68, r: 16, t: 48, b: 82, pad: 2 } : { l: 100, r: 32, t: 25, b: 78, pad: 4 },
    legend: { orientation: "h", y: 1.09, x: 0, traceorder: "normal" },
    xaxis: {
      title: { text: `${METRIC_LABELS[metric] || metric}${unit ? ` (${unit})` : ""}`, standoff: 18 },
      zeroline: true,
      zerolinecolor: "#cbd5d9",
      gridcolor: "#e8edef",
      fixedrange: false,
    },
    yaxis: {
      categoryorder: "array",
      categoryarray: [...features].reverse(),
      fixedrange: true,
      automargin: true,
    },
    hovermode: "closest",
  };
  await plotly().react(id, traces, layout, CONFIG);
}

function schemeRank(scheme, features) {
  if (scheme.startsWith("without_")) {
    const index = features.indexOf(scheme.slice(8));
    return [0, index < 0 ? 999 : index, scheme];
  }
  const order = [
    "family_only:Plot-scale", "family_only:Building-form", "family_only:Facade-level",
    "remove_family:Plot-scale", "remove_family:Building-form", "remove_family:Facade-level",
    "only_interface", "only_pure_plot", "remove_interface", "remove_pure_plot",
  ];
  const index = order.indexOf(scheme);
  return [1, index < 0 ? 999 : index, scheme];
}

export async function renderRemoval(id, records, features) {
  const schemes = [...new Set(records.map((record) => record.scheme))]
    .sort((a, b) => {
      const ar = schemeRank(a, features);
      const br = schemeRank(b, features);
      return ar[0] - br[0] || ar[1] - br[1] || ar[2].localeCompare(br[2]);
    });
  const cities = CITIES.filter((city) => records.some((record) => record.city === city));
  const lookup = new Map(records.map((record) => [`${record.scheme}|${record.city}`, record]));
  const narrow = document.getElementById(id).clientWidth < 560;
  const labels = schemes.map((scheme) => {
    const label = records.find((record) => record.scheme === scheme)?.scheme_label || scheme;
    return narrow ? label.replace(" ", "<br>") : label;
  });
  const metric = records[0]?.metric || "Delta_R2";
  const isDelta = metric !== "Share";
  const z = [];
  const text = [];
  const customdata = [];
  for (const scheme of schemes) {
    const zRow = [];
    const textRow = [];
    const dataRow = [];
    for (const city of cities) {
      const record = lookup.get(`${scheme}|${city}`);
      if (!record) {
        zRow.push(null);
        textRow.push("");
        dataRow.push(["", "", "", "", "", "No experiment", ""]);
        continue;
      }
      zRow.push(isDelta ? logmod(record.median) : record.median);
      textRow.push(formatNumber(record.median, 4));
      dataRow.push([record.median, record.p2_5, record.p97_5, record.n_repeats, record.unit, record.scheme_label, record.delta_definition]);
    }
    z.push(zRow);
    text.push(textRow);
    customdata.push(dataRow);
  }
  const numericZ = z.flat().filter(Number.isFinite);
  const maxAbs = Math.max(logmod(0.002), ...numericZ.map((value) => Math.abs(value)));
  const ticks = isDelta ? logmodTicks(records) : { tickvals: undefined, ticktext: undefined };
  const colorscale = metric === "Delta_R2"
    ? [[0, "#b2182b"], [0.5, "#f7f7f7"], [1, "#2166ac"]]
    : metric === "Delta_RMSE"
      ? [[0, "#2166ac"], [0.5, "#f7f7f7"], [1, "#b2182b"]]
      : "Viridis";
  const trace = {
    type: "heatmap",
    x: cities,
    y: labels,
    z,
    text,
    customdata,
    zsmooth: false,
    colorscale,
    zmin: isDelta ? -maxAbs : Math.min(...numericZ),
    zmax: isDelta ? maxAbs : Math.max(...numericZ),
    texttemplate: "%{text}",
    textfont: { family: FONT, size: narrow ? 8 : cities.length === 1 ? 12 : 10 },
    hovertemplate: "<b>%{customdata[5]}</b><br>%{x} · %{y}<br>Median %{customdata[0]:.6f} %{customdata[4]}<br>P2.5 %{customdata[1]:.6f} · P97.5 %{customdata[2]:.6f}<br>n = %{customdata[3]} refits<extra></extra>",
    colorbar: {
      title: { text: isDelta && !narrow ? `${METRIC_LABELS[metric]}<br>log-modulus · vref = 0.002` : METRIC_LABELS[metric], side: "right", font: { size: narrow ? 9 : 12 } },
      tickvals: ticks.tickvals,
      ticktext: ticks.ticktext,
      tickfont: { size: narrow ? 8 : 12 },
      len: narrow ? 0.65 : 0.78,
      thickness: narrow ? 10 : 15,
      outlinewidth: 0,
    },
  };
  const layout = {
    ...layoutBase(Math.max(440, schemes.length * 43 + 185)),
    font: { family: FONT, color: "#202830", size: narrow ? 9 : 12 },
    margin: narrow ? { l: 82, r: 42, t: 66, b: 55, pad: 2 } : { l: 185, r: 105, t: 62, b: 55, pad: 4 },
    xaxis: { side: "top", fixedrange: true, automargin: true },
    yaxis: { autorange: "reversed", fixedrange: true, automargin: true },
  };
  await plotly().react(id, [trace], layout, CONFIG);
}

export async function renderUhi(id, records) {
  const ordered = [...records].sort((a, b) => CITIES.indexOf(a.city) - CITIES.indexOf(b.city) || a.load.localeCompare(b.load));
  const labels = ordered.map((record) => `${record.city} · ${record.load}`);
  const lineX = [];
  const lineY = [];
  for (const [index, record] of ordered.entries()) {
    lineX.push(record.rural_mean, record.uhi_mean, null);
    lineY.push(labels[index], labels[index], null);
  }
  const customdata = ordered.map((record) => [record.n, record.delta_mean, record.delta_percent, record.delta_median, record.city, record.load]);
  const lines = {
    type: "scatter",
    mode: "lines",
    x: lineX,
    y: lineY,
    line: { color: "#b8c4c8", width: 3 },
    hoverinfo: "skip",
    showlegend: false,
  };
  const marker = (scenario) => ({
    type: "scatter",
    mode: "markers",
    name: scenario,
    x: ordered.map((record) => scenario === "Rural" ? record.rural_mean : record.uhi_mean),
    y: labels,
    marker: {
      color: scenario === "Rural" ? "#2b6cb0" : "#c44e52",
      symbol: scenario === "Rural" ? "circle" : "diamond",
      size: 12,
      line: { color: "white", width: 1 },
    },
    customdata,
    hovertemplate: `<b>%{customdata[4]} · %{customdata[5]} · ${scenario}</b><br>Mean %{x:.6f} kWh/m²<br>n = %{customdata[0]}<br>Δmean %{customdata[1]:.6f} kWh/m² · %{customdata[2]:.4f}%<extra></extra>`,
  });
  const narrow = document.getElementById(id).clientWidth < 560;
  const layout = {
    ...layoutBase(Math.max(350, ordered.length * 66 + 155)),
    font: { family: FONT, color: "#202830", size: narrow ? 10 : 12 },
    margin: narrow ? { l: 105, r: 18, t: 45, b: 75, pad: 2 } : { l: 160, r: 35, t: 30, b: 75, pad: 4 },
    legend: { orientation: "h", y: 1.1, x: 0 },
    xaxis: { title: { text: "Mean energy use (kWh/m²)", standoff: 16 }, gridcolor: "#e8edef", zerolinecolor: "#cbd5d9" },
    yaxis: { categoryorder: "array", categoryarray: [...labels].reverse(), fixedrange: true, automargin: true },
  };
  await plotly().react(id, [lines, marker("Rural"), marker("UHI")], layout, CONFIG);
}

export async function renderInteraction(id, records, features, selectedPair = {}) {
  const values = new Map();
  for (const record of records) {
    values.set(`${record.feature_1}|${record.feature_2}`, record.value);
    values.set(`${record.feature_2}|${record.feature_1}`, record.value);
  }
  const z = features.map((row) => features.map((column) => row === column ? null : values.get(`${row}|${column}`) ?? null));
  const text = features.map((row) => features.map((column) => row === column ? "N/A" : ""));
  const customdata = features.map((row) => features.map((column) => [column, row, row === column ? null : values.get(`${row}|${column}`) ?? null]));
  const trace = {
    type: "heatmap",
    x: features,
    y: features,
    z,
    text,
    customdata,
    texttemplate: "%{text}",
    textfont: { family: FONT, size: 9, color: "#697580" },
    colorscale: "Viridis",
    zmin: 0,
    zsmooth: false,
    hovertemplate: "<b>%{y} × %{x}</b><br>Mean |full pair interaction| %{z:.6f}<extra>repeat 1 · click to select</extra>",
    colorbar: { title: { text: document.getElementById(id).clientWidth < 560 ? "|pair|" : "Mean |full pair|", side: "right" }, len: 0.78, thickness: document.getElementById(id).clientWidth < 560 ? 10 : 15, outlinewidth: 0 },
  };
  const narrow = document.getElementById(id).clientWidth < 560;
  const traces = [trace];
  const { x: featureX, y: featureY } = selectedPair;
  if (featureX && featureY && featureX !== featureY && values.has(`${featureY}|${featureX}`)) {
    traces.push({
      type: "scatter",
      mode: "markers",
      x: [featureX, featureY],
      y: [featureY, featureX],
      marker: { symbol: "square-open", size: narrow ? 25 : 33, color: "#111827", line: { color: "#111827", width: 2 } },
      hoverinfo: "skip",
      showlegend: false,
    });
  }
  const layout = {
    ...layoutBase(Math.max(520, features.length * 47 + 185)),
    font: { family: FONT, color: "#202830", size: narrow ? 9 : 12 },
    margin: narrow ? { l: 52, r: 42, t: 30, b: 85, pad: 2 } : { l: 95, r: 95, t: 30, b: 110, pad: 4 },
    xaxis: { tickangle: -45, fixedrange: true, automargin: true },
    yaxis: { autorange: "reversed", fixedrange: true, automargin: true },
  };
  await plotly().react(id, traces, layout, CONFIG);
}

export function bindInteractionSelection(id, handler) {
  const graph = document.getElementById(id);
  if (!graph?.on) return;
  if (graph.__interactionSelectionHandler && graph.removeListener) {
    graph.removeListener("plotly_click", graph.__interactionSelectionHandler);
  }
  graph.__interactionSelectionHandler = (event) => {
    const point = event?.points?.[0];
    if (!point || point.data?.type !== "heatmap" || point.x === point.y || point.z == null) return;
    handler(String(point.x), String(point.y));
  };
  graph.on("plotly_click", graph.__interactionSelectionHandler);
}

export async function renderPairInteraction(id, payload, pair, featureX, featureY, mode = "profile") {
  const signedValues = pair.values;
  const narrow = document.getElementById(id).clientWidth < 560;
  let trace;
  let xTitle;
  let yTitle;
  let shapes = [];
  if (mode === "profile") {
    const first = pair.feature_1;
    const second = pair.feature_2;
    const xFeature = new Set(payload.features[second]).size > new Set(payload.features[first]).size ? second : first;
    const colorFeature = xFeature === first ? second : first;
    const colorValues = payload.features[colorFeature];
    trace = {
      type: "scatter",
      mode: "markers",
      x: payload.features[xFeature],
      y: signedValues,
      marker: {
        size: narrow ? 7 : 9,
        opacity: 0.82,
        color: colorValues,
        colorscale: "Viridis",
        showscale: true,
        colorbar: { title: { text: colorFeature, side: "right" }, len: 0.8, thickness: narrow ? 11 : 15, outlinewidth: 0 },
      },
      customdata: payload.sample_ids.map((sampleId, index) => [sampleId, signedValues[index], colorValues[index]]),
      hovertemplate: `<b>Sample %{customdata[0]}</b><br>${xFeature} = %{x:.6g}<br>signed 2Φ = %{y:.6f} ${payload.unit}<br>${colorFeature} = %{customdata[2]:.6g}<extra></extra>`,
    };
    xTitle = `${xFeature} (descriptor value)`;
    yTitle = `2Φ (${xFeature} × ${colorFeature})`;
    shapes = [{ type: "line", x0: 0, x1: 1, xref: "paper", y0: 0, y1: 0, line: { color: "#808080", width: 1 } }];
  } else {
    const maxAbs = Math.max(1e-12, ...signedValues.map((value) => Math.abs(value)));
    trace = {
      type: "scatter",
      mode: "markers",
      x: payload.features[featureX],
      y: payload.features[featureY],
      marker: {
        size: narrow ? 7 : 9,
        opacity: 0.82,
        color: signedValues,
        colorscale: "RdBu",
        cmin: -maxAbs,
        cmax: maxAbs,
        showscale: true,
        colorbar: { title: { text: `signed 2Φ<br>${payload.unit}`, side: "right" }, len: 0.8, thickness: narrow ? 11 : 15, outlinewidth: 0 },
      },
      customdata: payload.sample_ids.map((sampleId, index) => [sampleId, signedValues[index]]),
      hovertemplate: `<b>Sample %{customdata[0]}</b><br>${featureX} = %{x:.6g}<br>${featureY} = %{y:.6g}<br>signed 2Φ = %{customdata[1]:.6f} ${payload.unit}<extra></extra>`,
    };
    xTitle = `${featureX} (matrix column)`;
    yTitle = `${featureY} (matrix row)`;
  }
  const layout = {
    ...layoutBase(470),
    font: { family: FONT, color: "#202830", size: narrow ? 10 : 12 },
    margin: narrow ? { l: 58, r: 48, t: 28, b: 72, pad: 2 } : { l: 85, r: 85, t: 28, b: 72, pad: 4 },
    xaxis: { title: { text: xTitle, standoff: 15 }, gridcolor: "#e8edef", zerolinecolor: "#cbd5d9" },
    yaxis: { title: { text: yTitle, standoff: 12 }, gridcolor: "#e8edef", zerolinecolor: "#cbd5d9" },
    shapes,
    showlegend: false,
  };
  await plotly().react(id, [trace], layout, CONFIG);
}

export async function renderConsistency(id, records) {
  const ordered = [...records].sort((a, b) => a.repeat - b.repeat);
  const trace = {
    type: "scatter",
    mode: "lines+markers",
    x: ordered.map((record) => record.repeat),
    y: ordered.map((record) => record.spearman_vs_repeat1),
    line: { color: "#236b63", width: 2 },
    marker: { color: "#236b63", size: 7 },
    customdata: ordered.map((record) => [record.top1_pair, record.top3_matches_repeat1, record.refit_r2, record.max_pair_deviation_rel_to_top1]),
    hovertemplate: "<b>Repeat %{x}</b><br>Spearman vs repeat 1 %{y:.6f}<br>Top pair %{customdata[0]}<br>Top-3 matches %{customdata[1]}<br>Held-out R² %{customdata[2]:.6f}<extra></extra>",
  };
  const narrow = document.getElementById(id).clientWidth < 560;
  const layout = {
    ...layoutBase(390),
    font: { family: FONT, color: "#202830", size: narrow ? 10 : 12 },
    margin: narrow ? { l: 54, r: 18, t: 30, b: 68, pad: 2 } : { l: 80, r: 30, t: 30, b: 70, pad: 4 },
    xaxis: { title: { text: "Repeat (repeat 1 is the reference)", standoff: 15 }, dtick: 3, gridcolor: "#e8edef" },
    yaxis: { title: { text: "Spearman rank correlation" }, gridcolor: "#e8edef", zerolinecolor: "#cbd5d9" },
    showlegend: false,
  };
  await plotly().react(id, [trace], layout, CONFIG);
}
