import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  DEFAULT_STATE,
  filterRecords,
  findInteractionPair,
  formatNumber,
  interactionCriteria,
  logmod,
  logmodTicks,
  median,
  parseUrlState,
  recordsToCsv,
  removalSchemeOptions,
  resolveInteractionPair,
  stateToSearch,
  validateState,
} from "../assets/filters.js";

const readJson = (name) => JSON.parse(readFileSync(new URL(`../data/${name}.json`, import.meta.url), "utf8"));
const data = {
  metadata: readJson("metadata"),
  attribution: readJson("attribution").records,
  ablation: readJson("ablation").records,
  uhi: readJson("uhi").records,
  interaction: readJson("interaction_repeat1").records,
};

test("default state survives URL serialization without losing a filter", () => {
  const { state } = parseUrlState(stateToSearch(DEFAULT_STATE));
  assert.deepEqual(state, DEFAULT_STATE);
});

test("URL encoding preserves schemes, metrics and spaces", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.view = "removal";
  input.removal.scheme = "family_only:Plot-scale";
  input.removal.scheme_type = "family";
  input.removal.metric = "Share";
  const roundtrip = parseUrlState(stateToSearch(input)).state;
  assert.equal(roundtrip.removal.scheme, "family_only:Plot-scale");
  assert.equal(roundtrip.removal.metric, "Share");
  assert.equal(roundtrip.view, "removal");
});

test("invalid URL values fall back to valid dependent options", () => {
  const parsed = parseUrlState("?view=unknown&a_city=Nowhere&r_set=A_dimensions&r_type=interface&r_metric=Share");
  const { state, warnings } = validateState(parsed.state, data);
  assert.equal(state.view, "attribution");
  assert.equal(state.attribution.city, "Beijing");
  assert.equal(state.removal.framework, "A_dimensions");
  assert.equal(state.removal.scheme_type, "interface");
  assert.ok(warnings.length > 0);
});

test("filterRecords treats All and Compare as non-restrictive only for their field", () => {
  const rows = [{ city: "Beijing", scenario: "Rural" }, { city: "Shanghai", scenario: "UHI" }];
  assert.equal(filterRecords(rows, { city: "All", scenario: "Compare" }).length, 2);
  assert.deepEqual(filterRecords(rows, { city: "Beijing", scenario: "Compare" }), [rows[0]]);
  assert.deepEqual(filterRecords(rows, { city: "All", scenario: "UHI" }), [rows[1]]);
});

test("CSV serialization quotes commas, quotes and newlines and preserves null as empty", () => {
  const csv = recordsToCsv([{ a: "x,y", b: 'say "hello"', c: "line 1\nline 2", d: null }]);
  assert.equal(csv, 'a,b,c,d\r\n"x,y","say ""hello""","line 1\nline 2",');
});

test("log-modulus is signed, zero anchored and has nonlinear tick positions", () => {
  assert.equal(logmod(0), 0);
  assert.equal(logmod(-0.002), -Math.log10(2));
  assert.equal(logmod(0.002), Math.log10(2));
  assert.ok(Math.abs(logmod(-0.2) + logmod(0.2)) < 1e-12);
  const ticks = logmodTicks([{ median: -0.2 }, { median: 0 }, { median: 0.002 }]);
  assert.deepEqual(ticks.ticktext, ["-0.2", "-0.05", "-0.01", "-0.002", "0", "0.002"]);
  assert.notEqual(ticks.tickvals[1] - ticks.tickvals[0], ticks.tickvals.at(-1) - ticks.tickvals.at(-2));
});

test("logmod rejects a non-positive reference and non-finite values", () => {
  assert.throws(() => logmod(1, 0), RangeError);
  assert.ok(Number.isNaN(logmod("not a number")));
});

test("real attribution data provides four metrics with distinct condition records", () => {
  const filtered = filterRecords(data.attribution, DEFAULT_STATE.attribution);
  assert.equal(filtered.length, 14);
  assert.deepEqual([...new Set(filtered.map((row) => row.scenario))].sort(), ["Rural", "UHI"]);
  assert.equal(new Set(data.attribution.map((row) => row.metric)).size, 4);
});

test("Set A interface remains an explicit empty state", () => {
  const records = filterRecords(data.ablation, { framework: "A_dimensions", scheme_type: "interface" });
  assert.equal(records.length, 0);
});

test("Set B S6 options do not invent BAR, PAR or SA removal", () => {
  const schemes = removalSchemeOptions(data.ablation, "B_metrics", "single_feature");
  assert.equal(schemes.length, 8);
  assert.ok(!schemes.includes("without_BAR"));
  assert.ok(!schemes.includes("without_PAR"));
  assert.ok(!schemes.includes("without_SA"));
});

test("Share is unavailable for single-feature removal and validator switches to Delta R2", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.removal.metric = "Share";
  const { state } = validateState(input, data);
  assert.equal(state.removal.metric, "Delta_R2");
});

test("an empty interface combination cannot leave Share in the URL while showing Delta R2", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.removal.framework = "A_dimensions";
  input.removal.scheme_type = "interface";
  input.removal.metric = "Share";
  const { state } = validateState(input, data);
  assert.equal(state.removal.metric, "Delta_R2");
  assert.match(stateToSearch(state), /r_metric=Delta_R2/);
});

test("standalone Share remains available for family schemes", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.removal.scheme_type = "family";
  input.removal.scheme = "family_only:Plot-scale";
  input.removal.metric = "Share";
  const { state } = validateState(input, data);
  assert.equal(state.removal.metric, "Share");
  assert.ok(filterRecords(data.ablation, state.removal).length > 0);
});

test("median and number formatting handle even counts, zero and small values", () => {
  assert.equal(median([4, 1, 3, 2]), 2.5);
  assert.equal(median([1, 2, 9]), 2);
  assert.equal(formatNumber(0), "0");
  assert.equal(formatNumber(undefined), "N/A");
  assert.match(formatNumber(0.000001), /e/);
});

test("metadata keeps manuscript feature order", () => {
  assert.deepEqual(data.metadata.feature_order.A_dimensions, ["X_site", "Y_site", "X", "Y", "AH", "WWR", "SRFwin"]);
  assert.deepEqual(data.metadata.feature_order.B_metrics, ["SA", "PAR", "FAR", "BD", "BSR", "SVR", "BAR", "BA", "WWR", "SRFwin"]);
});

test("interaction criteria excludes axis fields and returns the default 45 pairs", () => {
  const selection = { ...DEFAULT_STATE.interaction, feature_x: "WWR", feature_y: "BA" };
  assert.deepEqual(interactionCriteria(selection), {
    city: "Guangzhou", scenario: "UHI", target: "Cooling", framework: "B_metrics",
  });
  assert.equal(filterRecords(data.interaction, interactionCriteria(selection)).length, 45);
});

test("default and reversed pair selections preserve matrix x/y direction", () => {
  const initial = validateState(DEFAULT_STATE, data).state.interaction;
  assert.equal(initial.feature_x, "BA");
  assert.equal(initial.feature_y, "WWR");
  const reversed = { ...DEFAULT_STATE.interaction, feature_x: "WWR", feature_y: "BA" };
  const resolved = resolveInteractionPair(reversed, data.interaction);
  assert.deepEqual(resolved, { feature_x: "WWR", feature_y: "BA" });
  const validated = validateState({ ...DEFAULT_STATE, interaction: reversed }, data).state.interaction;
  assert.deepEqual({ feature_x: validated.feature_x, feature_y: validated.feature_y }, { feature_x: "WWR", feature_y: "BA" });
  const otherPair = validateState({ ...DEFAULT_STATE, interaction: { ...DEFAULT_STATE.interaction, feature_x: "BA", feature_y: "SRFwin" } }, data).state.interaction;
  assert.deepEqual({ feature_x: otherPair.feature_x, feature_y: otherPair.feature_y }, { feature_x: "BA", feature_y: "SRFwin" });
  assert.equal(findInteractionPair(data.interaction, "WWR", "BA").value, findInteractionPair(data.interaction, "BA", "WWR").value);
});

test("invalid, diagonal and cross-framework pairs fall back to the strongest current pair", () => {
  for (const [feature_x, feature_y] of [["BA", "BA"], ["unknown", "WWR"], ["X", "WWR"]]) {
    const input = structuredClone(DEFAULT_STATE);
    input.interaction.feature_x = feature_x;
    input.interaction.feature_y = feature_y;
    const { state } = validateState(input, data);
    assert.equal(state.interaction.feature_x, "BA");
    assert.equal(state.interaction.feature_y, "WWR");
  }
  const input = structuredClone(DEFAULT_STATE);
  input.interaction.city = "Beijing";
  input.interaction.framework = "A_dimensions";
  const { state } = validateState(input, data);
  const candidates = filterRecords(data.interaction, interactionCriteria(input.interaction));
  const strongest = [...candidates].sort((a, b) => b.value - a.value)[0];
  assert.equal(state.interaction.feature_x, strongest.feature_1);
  assert.equal(state.interaction.feature_y, strongest.feature_2);
});

test("pair direction survives URL serialization", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.interaction.feature_x = "WWR";
  input.interaction.feature_y = "BA";
  const search = stateToSearch(input);
  assert.match(search, /i_fx=WWR/);
  assert.match(search, /i_fy=BA/);
  const roundtrip = parseUrlState(search).state;
  assert.equal(roundtrip.interaction.feature_x, "WWR");
  assert.equal(roundtrip.interaction.feature_y, "BA");
});

test("plot mode defaults to the paper profile and survives URL serialization", () => {
  const input = structuredClone(DEFAULT_STATE);
  input.interaction.plot_mode = "map";
  const search = stateToSearch(input);
  assert.match(search, /i_view=map/);
  const roundtrip = parseUrlState(search).state;
  assert.equal(roundtrip.interaction.plot_mode, "map");
  const invalid = structuredClone(input);
  invalid.interaction.plot_mode = "unknown";
  assert.equal(validateState(invalid, data).state.interaction.plot_mode, "profile");
});

test("sample manifest registers all 24 conditions with full pair coverage", () => {
  const manifest = JSON.parse(readFileSync(new URL("../data/interaction_samples_manifest.json", import.meta.url), "utf8"));
  assert.equal(manifest.records.length, 24);
  for (const record of manifest.records) {
    assert.equal(record.coverage, "all_pairs");
    assert.equal(record.n_samples, 410);
    assert.equal(record.n_pairs, record.framework === "A_dimensions" ? 21 : 45);
    assert.ok(record.relative_path.startsWith("data/interaction_samples/"));
  }
});
