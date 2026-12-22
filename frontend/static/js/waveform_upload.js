"use strict";

const byId = (id) => document.getElementById(id);
const dashboard = byId("ecg-app");
const dataset = dashboard.dataset.dataset;
const form = byId("waveform-form");
const fields = byId("upload-fields");
const format = byId("file-format");
const file = byId("waveform-file");
const modelStatus = byId("model-status");
const resultCard = byId("result-card");
const patientView = dashboard.dataset.view === "patient";
const timePosition = byId("waveform-position");
const verticalScale = byId("waveform-scale-input");
const actions = [byId("print-result"), byId("download-result")];

const TITLES = {
  idle: "Awaiting an ECG upload",
  loading: "Analyzing waveform…",
  success: "Classification complete",
  invalid_input: "Invalid input",
  unsupported_input: "Unsupported input",
  poor_signal_quality: "Poor signal quality",
  abstention: "No label issued",
  model_unavailable: "Model unavailable",
  resource_limit: "Server busy",
  processing_timeout: "Processing timed out",
  access_denied: "Access denied",
  failure: "Processing failed",
};
const ERROR_STATES = {
  invalid_input: "invalid_input",
  unsupported_input: "unsupported_input",
  poor_signal_quality: "poor_signal_quality",
  model_unavailable: "model_unavailable",
  resource_limit: "resource_limit",
  processing_timeout: "processing_timeout",
  access_denied: "access_denied",
  internal_processing_failure: "failure",
};
const ABSTENTION_MESSAGES = {
  decision_policy_unavailable: "This checkpoint provides research scores without an active label decision.",
  no_labels_met_policy: "No label met its fitted threshold. An empty set does not establish a normal ECG or absence of disease.",
  experimental_rejection_policy: "The experimental rejection rule provides scores only.",
};
const MODE_NAMES = { record: "Complete ECG record", presegmented_beat: "Presegmented beat" };
const TIMING_NAMES = {
  declared_sample_rate: "Declared sampling rate",
  embedded_sample_rate: "Embedded sampling rate",
  validated_time_column: "Validated time column",
};

let state = { kind: "idle" };
let configuredLeads = [];
const MAX_ZOOM = 8;
let preview = { lead: 0, zoom: 1 };

function updateFormat() {
  const csv = format.value === "csv";
  file.accept = csv ? ".csv,text/csv" : ".xml,application/xml,text/xml";
  byId("unit-label").hidden = !csv;
  byId("csv-unit").disabled = !csv;
  byId("format-help").textContent = csv
    ? "Use a header of named leads, optionally preceded by time_s or time_ms. Use one sample per row."
    : "Use the urn:ecg-research:waveform:1 namespace. The XML must declare units, sampling rate and input mode.";
}

async function readResponse(response) {
  const body = await response.json();
  if (body?.schema_version !== "ecg-response-v1" || body.dataset !== dataset ||
      typeof body.request_id !== "string" || !body.request_id ||
      response.headers.get("X-Request-ID") !== body.request_id) {
    throw new Error("Unrecognized server response");
  }
  return body;
}

function resultFromResponse(body, ok, submitted) {
  const kind = body.status === "classification" ? "success" : body.status;
  if (ok && (kind === "success" || kind === "abstention")) {
    if (patientView) {
      const input = body.input;
      const rate = Number(submitted.get("sample_rate_hz"));
      const count = dataset === "ptbxl" ? 10 * rate : 200;
      if (typeof body.summary !== "string" || !body.summary || body.example_id !== submitted.get("example_id") ||
          input?.format !== submitted.get("format") || input.sample_rate_hz !== rate ||
          !validWaveform(body.waveform, input, {channels: input.model_channels, sample_rate_hz: rate,
            window_samples: count, input_mode: submitted.get("input_mode")})) throw Error("Invalid patient summary");
      return {kind, result: body};
    }
    const { model, input, waveform, decision, scores, quality, lineage } = body;
    const labels = model?.labels;
    const selected = decision?.labels;
    const validTask = (model?.task_type === "multilabel" && model.score_link === "sigmoid") ||
      (model?.task_type === "multiclass" && model.score_link === "softmax");
    if (!validTask || !["none", "temperature"].includes(model.calibration?.method) ||
        typeof model.decision_policy?.method !== "string" || typeof model.dataset?.version !== "string" ||
        typeof model.architecture !== "string" || !Number.isInteger(model.bundle_version) ||
        typeof model.checkpoint_sha256 !== "string" || typeof model.model_sha256 !== "string" ||
        !Array.isArray(labels) || labels.length === 0 ||
        labels.some((label) => typeof label !== "string" || !label) || new Set(labels).size !== labels.length ||
        !scores || Object.keys(scores).length !== labels.length ||
        labels.some((label) => !Object.hasOwn(scores, label) || !Number.isFinite(scores[label]) ||
          scores[label] < 0 || scores[label] > 1) ||
        !Array.isArray(selected) || selected.some((label) => !labels.includes(label)) ||
        new Set(selected).size !== selected.length || (kind === "success") !== (selected.length > 0) ||
        (model.task_type === "multiclass" && selected.length > 1) ||
        body.example_id !== submitted.get("example_id") || input?.format !== submitted.get("format") ||
        input?.source !== submitted.get("source") || input?.input_mode !== submitted.get("input_mode") ||
        input?.sample_rate_hz !== Number(submitted.get("sample_rate_hz")) ||
        lineage?.example_id !== body.example_id || lineage?.checkpoint_sha256 !== model.checkpoint_sha256 ||
        lineage?.model_sha256 !== model.model_sha256 ||
        quality?.status !== "passed" || !validWaveform(waveform, input, model.preprocessing)) {
      throw new Error("Inconsistent prediction response");
    }
    return { kind, result: body };
  }
  if (!ok && Object.hasOwn(ERROR_STATES, body.status) && typeof body.error?.message === "string") {
    return { kind: ERROR_STATES[body.status], message: body.error.message, requestId: body.request_id,
      quality: body.quality };
  }
  throw new Error("Unexpected prediction status");
}

function validWaveform(waveform, input, contract) {
  return Array.isArray(waveform?.channels) && waveform.channels.length > 0 &&
    Array.isArray(input.model_channels) && Array.isArray(contract?.channels) &&
    input.model_channels.length === waveform.channels.length && contract.channels.length === waveform.channels.length &&
    waveform.channels.every((lead, i) => lead === input.model_channels[i] && lead === contract.channels[i]) &&
    input.sample_rate_hz === contract.sample_rate_hz && input.input_mode === contract.input_mode &&
    input.sample_count === contract.window_samples && waveform.unit === "mV" &&
    Array.isArray(input.channels) && Array.isArray(input.units) && input.channels.length === input.units.length &&
    Array.isArray(waveform.samples) && waveform.samples.length > 1 && waveform.samples.length === input.sample_count &&
    waveform.samples.every((row) => Array.isArray(row) && row.length === waveform.channels.length &&
      row.every(Number.isFinite));
}

function transition(next) {
  if (state.kind === "loading" && state !== next) state.controller.abort();
  state = next;
  preview = { lead: 0, zoom: 1 };
  timePosition.value = "0";
  verticalScale.value = "0";
  render();
}

async function loadContract() {
  try {
    const response = await fetch(`/api/models/${dataset}`, { cache: "no-store" });
    const body = await readResponse(response);
    if (response.ok && body.status === "model_available") {
      const contract = body.model.preprocessing;
      byId("sample-rate").placeholder = `Expected ${contract.sample_rate_hz}`;
      byId("input-mode").append(new Option(MODE_NAMES[contract.input_mode], contract.input_mode));
      configuredLeads = contract.channels;
      modelStatus.textContent = `${MODE_NAMES[contract.input_mode]} · ${contract.window_samples} samples at ${contract.sample_rate_hz} Hz · Required leads ${configuredLeads.join(", ")}`;
      fields.disabled = false;
      drawWaveform();
      return;
    }
    if (body.status === "model_unavailable" && typeof body.error?.message === "string") {
      transition({ kind: "model_unavailable", message: body.error.message, requestId: body.request_id });
      modelStatus.textContent = "Upload unavailable until a compatible checkpoint is configured.";
      return;
    }
    throw new Error("Model contract unavailable");
  } catch {
    modelStatus.textContent = "Could not load the model contract. Reload the page to retry.";
    transition({ kind: "failure", message: modelStatus.textContent });
  }
}

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function describe(result) {
  const { model, decision, input, quality } = result;
  const multilabel = model.task_type === "multilabel";
  const labelList = model.labels.filter((label) => decision.labels.includes(label));
  const calibration = model.calibration.method === "temperature" ? "Temperature-scaled" : "Uncalibrated";
  const link = multilabel ? "independent sigmoid scores. There is no fixed total across labels."
    : "softmax scores across the checkpoint’s beat classes.";
  const origin = input.timing?.origin_seconds;
  const timing = TIMING_NAMES[input.timing?.basis];
  const limits = quality.limits;
  return {
    labels: labelList,
    summary: result.status === "abstention" ?
      ABSTENTION_MESSAGES[decision.code] ?? "The decision policy issued no label." :
      `${multilabel ? "Labels selected by the checkpoint" : "Predicted beat class"} — ${labelList.join(", ")}`,
    scoreDescription: `${calibration} ${link} Each score concerns a reference label.`,
    quality: "Experimental physical signal checks passed.",
    metadata: {
      "Task": multilabel ? "Multilabel classification of one ECG record" : "Multiclass classification of one presegmented beat",
      "Input mode": MODE_NAMES[input.input_mode] ?? input.input_mode,
      "Format and source": `${input.format.toUpperCase()} · ${input.source}`,
      "Samples and sampling rate": `${input.sample_count} samples at ${input.sample_rate_hz} Hz`,
      "Submitted leads and units": input.channels.map((lead, i) => `${lead} (${input.units[i]})`).join(", "),
      "Model lead order": input.model_channels.join(", "),
      ...(result.content_sha256 && { "Original file SHA-256": result.content_sha256 }),
      ...(result.lineage?.input_sha256 && { "Model input SHA-256": result.lineage.input_sha256 }),
      ...(model.candidate && { "Study candidate": model.candidate, "Benchmark SHA-256": model.report_sha256 }),
      ...(model.context && { "Context used": Object.entries(model.context).map(([key,value]) => {
        const unit = {age:"years", height:"cm", weight:"kg"}[key];
        if (value == null) return key + " unknown";
        if (key === "sex") return "recorded sex " + (value === 0 ? "male" : "female");
        return key + " " + (key === "age" && value >= 90 ? "90+" : value) + " " + unit;
      }).join(", ") }),
      ...(timing && { "Timing": [timing, input.timing.column, Number.isFinite(origin) && `origin ${origin} s`].filter(Boolean).join(" · ") }),
      "Architecture and bundle": `${model.architecture} · bundle v${model.bundle_version}`,
      "Dataset version": model.dataset.version,
      "Preprocessing": model.preprocessing.version,
      "Model SHA-256": model.model_sha256,
      "Checkpoint SHA-256": model.checkpoint_sha256,
      "Calibration": calibration,
      "Decision policy": { per_label: "Fitted per-label thresholds", argmax: "Highest-scoring beat class",
        max_score: "Experimental score rule", none: "Scores only" }[model.decision_policy.method] ?? model.decision_policy.method,
      ...(limits && {
        "Physical check limits": `Maximum magnitude ${limits.maximum_abs_mv} mV · minimum lead variation ${limits.minimum_std_mv} mV · extreme plateau ${limits.extreme_plateau_seconds} s`,
      }),
    },
    limitations: [
      "For research use. Clinical interpretation and device compatibility require separate validation.",
      multilabel ? "Multiple reference labels can apply to one recording. An empty decision does not establish a normal ECG."
        : "This result concerns one beat. Class N is a benchmark beat group and does not establish normal rhythm.",
      "The physical signal checks cover specific waveform faults. Performance under distribution shift remains unverified.",
    ],
  };
}

function drawWaveform() {
  const result = state.result;
  const leads = result?.waveform.channels ?? configuredLeads;
  const { lead, zoom } = preview;
  const name = leads[lead];
  const count = leads.length;
  byId("waveform-heading").textContent = count ? `Waveform Preview (${count} ${count === 1 ? "lead" : "leads"})` : "Waveform Preview";
  byId("lead-indicator").textContent = name ? `Lead ${lead + 1} – ${name}` : "No lead selected";
  byId("lead-navigation").textContent = count > 1 ? `Use arrows to view each lead (1–${count})` :
    count === 1 ? "Single-lead model" : "Use arrows to view each lead";
  byId("lead-previous").disabled = !result || lead === 0;
  byId("lead-next").disabled = !result || lead >= count - 1;
  const length = result?.waveform.samples.length ?? 0;
  const zoomLimit = Math.min(MAX_ZOOM, Math.max(1, length / 2));
  byId("zoom-in").disabled = !result || zoom >= zoomLimit;
  byId("zoom-out").disabled = !result || zoom <= 1;
  timePosition.disabled = !result || zoom <= 1;
  verticalScale.disabled = !result;
  byId("result-waveform").dataset.available = String(Boolean(result));
  const placeholder = byId("waveform-empty");
  placeholder.hidden = Boolean(result);
  placeholder.textContent = state.kind === "loading" ? "Analyzing waveform…" : "Upload and analyze an ECG to see its waveform.";
  const canvas = byId("waveform-plot");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  byId("waveform-scale").textContent = "";
  if (!result) return;

  const { waveform, input } = result;
  const samples = waveform.samples.map((row) => row[lead]);
  const visible = Math.max(2, Math.ceil(length / zoom));
  const start = Math.round((length - visible) * Number(timePosition.value) / 100);
  const end = start + visible - 1;
  const low = Math.min(...samples);
  const high = Math.max(...samples);
  const middle = (low + high) / 2;
  const halfRange = (high - low || 1) / (2 * 2 ** Number(verticalScale.value));
  const margin = 16;
  if (dashboard.dataset.research) drawAttribution(ctx, lead, start, end, margin);
  ctx.strokeStyle = "#235243";
  ctx.lineWidth = 2;
  ctx.beginPath();
  for (let i = start; i <= end; i += 1) {
    const x = margin + (i - start) * (canvas.width - 2 * margin) / (visible - 1);
    const y = canvas.height / 2 - (samples[i] - middle) * (canvas.height / 2 - margin) / halfRange;
    if (i === start) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  }
  ctx.stroke();
  const startSeconds = (start / input.sample_rate_hz).toFixed(3);
  const endSeconds = (end / input.sample_rate_hz).toFixed(3);
  byId("waveform-scale").textContent = `${name} · ${startSeconds}–${endSeconds} s from first sample · ${(middle - halfRange).toFixed(3)} to ${(middle + halfRange).toFixed(3)} mV · ${zoom}×`;
}

function changeLead(direction) {
  if (!state.result) return;
  const next = preview.lead + direction;
  if (next < 0 || next >= state.result.waveform.channels.length) return;
  preview.lead = next;
  drawWaveform();
}

function changeZoom(direction) {
  if (!state.result) return;
  const count = state.result.waveform.samples.length;
  const limit = Math.min(MAX_ZOOM, Math.max(1, count / 2));
  const zoom = Math.min(limit, Math.max(1, preview.zoom * 2 ** direction));
  if (zoom === preview.zoom) return;
  const oldSpan = Math.max(2, Math.ceil(count / preview.zoom));
  const newSpan = Math.max(2, Math.ceil(count / zoom));
  const center = (count - oldSpan) * Number(timePosition.value) / 100 + (oldSpan - 1) / 2;
  preview.zoom = zoom;
  timePosition.value = newSpan === count ? "0" : String(Math.round(
    100 * Math.min(1, Math.max(0, (center - (newSpan - 1) / 2) / (count - newSpan))),
  ));
  drawWaveform();
}

function render() {
  const result = state.result;
  resultCard.dataset.state = state.kind;
  byId("result-status").textContent = TITLES[state.kind];
  byId("result-details").textContent = state.message ?? "";
  byId("result-quality").textContent = state.quality?.status === "failed" ?
    "The waveform failed the experimental physical signal checks." : "";
  byId("result-request").textContent = state.requestId ? `Request ${state.requestId}` : "";
  if (patientView) {
    for (const action of actions) action.disabled = action.hidden = !result;
    if (result) {
      byId("result-details").textContent = result.summary;
      byId("result-quality").textContent = "This is a research result. A clinician can interpret your ECG in context.";
    }
    drawWaveform();
    return;
  }
  for (const id of ["result-scores", "result-provenance", "result-limitations"]) byId(id).hidden = !result;
  for (const action of actions) action.disabled = action.hidden = !result;

  const scores = byId("scores-list");
  const provenance = byId("provenance-list");
  const limitations = byId("limitations-list");
  scores.replaceChildren();
  provenance.replaceChildren();
  limitations.replaceChildren();
  byId("score-description").textContent = "";
  drawWaveform();
  if (!result) return;

  const view = describe(result);
  byId("result-details").textContent = view.summary;
  byId("result-quality").textContent = view.quality;
  byId("result-request").textContent = `Example ${result.example_id} · Request ${result.request_id}`;
  byId("score-description").textContent = view.scoreDescription;
  for (const [key, value] of Object.entries(view.metadata)) provenance.append(element("dt", key), element("dd", value));
  for (const item of view.limitations) limitations.append(element("li", item));
  for (const label of result.model.labels) {
    const row = element("tr", "");
    const name = element("th", label);
    name.scope = "row";
    const score = element("td", result.scores[label].toFixed(4));
    score.className = "score-cell";
    const bar = document.createElement("meter");
    bar.min = 0;
    bar.max = 1;
    bar.value = result.scores[label];
    bar.setAttribute("aria-label", `${label} model score`);
    score.append(bar);
    row.append(name, score, element("td", view.labels.includes(label) ? "Selected" : "—"));
    scores.append(row);
  }
}

function clearResult() {
  if (dashboard.dataset.research) clearResearch();
  if (state.kind !== "idle") transition({ kind: "idle" });
}

form.addEventListener("input", clearResult);
form.addEventListener("change", clearResult);
format.addEventListener("change", () => {
  file.value = "";
  updateFormat();
});
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (dashboard.dataset.research) return analyzeResearch();
  if (fields.disabled) return;
  const submitted = new FormData(form);
  const loading = { kind: "loading", controller: new AbortController() };
  transition(loading);
  try {
    const response = await fetch(form.action, { method: "POST", body: submitted, signal: loading.controller.signal,
      headers: {"X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content} });
    const body = await readResponse(response);
    if (state === loading) transition(resultFromResponse(body, response.ok, submitted));
  } catch {
    if (state === loading) transition({ kind: "failure", message: "Could not read a consistent server response. Try again." });
  }
});

byId("lead-previous").addEventListener("click", () => changeLead(-1));
byId("lead-next").addEventListener("click", () => changeLead(1));
byId("zoom-in").addEventListener("click", () => changeZoom(1));
byId("zoom-out").addEventListener("click", () => changeZoom(-1));
timePosition.addEventListener("input", drawWaveform);
verticalScale.addEventListener("input", drawWaveform);
byId("print-result").addEventListener("click", () => {
  if (state.result) window.print();
});
byId("download-result").addEventListener("click", () => {
  const result = state.result;
  if (!result) return;
  const { receipt, ...exported } = result;
  const view = patientView ? null : describe(result);
  const report = patientView ? {example_id: result.example_id, request_id: result.request_id, dataset,
    summary: result.summary, status: result.status, research_use_only: true} :
    { ...exported, report: { label_order: result.model.labels, selected_labels: view.labels,
    summary: view.summary, score_description: view.scoreDescription, input_and_model: view.metadata,
    limitations: view.limitations } };
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `ecg-${result.request_id}.json`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

updateFormat();
window.addEventListener?.("pageshow", event => {
  if (event.persisted) window.location.reload();
});
render();
if (!dashboard.dataset.research) loadContract();
