const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const script = fs.readFileSync("frontend/static/js/waveform_upload.js", "utf8");

function harness(dataset, available = true, view = "clinical") {
  const nodes = new Map();
  const calls = [];
  const exports = [];
  let prints = 0;
  const mode = dataset === "mitbih" ? "presegmented_beat" : "record";
  const rate = dataset === "mitbih" ? 360 : 100;
  const contract = { input_mode: mode, sample_rate_hz: rate, window_samples: 8, channels: ["MLII", "V1"], version: "physical-ecg-v2" };
  function element(id) {
    return {
      listeners: new Map(), children: [], value: "", hidden: false, disabled: true,
      width: 840, height: 250, dataset: { dataset, view }, action: `/api/predict_ecg_${dataset}`,
      addEventListener(event, handler) { this.listeners.set(event, handler); },
      replaceChildren(...children) { this.children = children; if (children[0]?.value != null) this.value = children[0].value; },
      append(...children) { this.children.push(...children); },
      setAttribute(name, value) { this[name] = value; },
      getContext() { return { clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {} }; },
      click() { if (id === "a") exports.at(-1).name = this.download; },
    };
  }
  function get(id) {
    if (!nodes.has(id)) nodes.set(id, element(id));
    return nodes.get(id);
  }
  function envelope(status, id, fields = {}) {
    return { schema_version: "ecg-response-v1", dataset, request_id: id, status, quality: {status: "not_checked"}, ...fields };
  }
  function reply(body, ok = true, id = body.request_id) {
    return {ok, json: async () => body, headers: {get: () => id}};
  }
  function result(id, exampleId, selected) {
    const labels = dataset === "ptbxl" ? ["NORM", "MI", "CD", "HYP", "STTC"] : ["N", "S", "V", "F", "Q"];
    return envelope(selected.length ? "classification" : "abstention", id, {
      example_id: exampleId, quality: {status: "passed", limits: {maximum_abs_mv: 50, minimum_std_mv: 0.005, extreme_plateau_seconds: 0.1}},
      decision: {code: selected.length ? "labels_selected" : "no_labels_met_policy", labels: selected},
      waveform: {samples: Array.from({length: 8}, (_, i) => [i, -i]), channels: contract.channels, unit: "mV"},
      input: {sample_rate_hz: rate, input_mode: mode, format: get("file-format").value, source: "research_export",
        channels: ["V1", "MLII"], units: ["mV", "uV"], model_channels: contract.channels, sample_count: 8,
        timing: {basis: "validated_time_column", column: "time_ms", origin_seconds: 0}},
      model: {checkpoint_sha256: `checkpoint-${id}`, model_sha256: `model-${id}`, bundle_version: 1, architecture: "cnn",
        task_type: dataset === "mitbih" ? "multiclass" : "multilabel", score_link: dataset === "mitbih" ? "softmax" : "sigmoid",
        calibration: {method: dataset === "mitbih" ? "none" : "temperature"}, decision_policy: {method: "per_label"},
        dataset: {version: dataset === "mitbih" ? "1.0.0" : "1.0.3"}, preprocessing: contract, labels},
      lineage: {example_id: exampleId, checkpoint_sha256: `checkpoint-${id}`, model_sha256: `model-${id}`},
      scores: Object.fromEntries([...labels].sort().map((label) => [label, label === "CD" ? 0.88 : 0.2])),
    });
  }
  const format = get("file-format");
  format.value = "csv";
  get("example").value = "example";
  const form = get("waveform-form");
  vm.runInNewContext(script, {
    document: {getElementById: get, createElement: element, querySelector: () => ({content:"fixture-csrf"})},
    fetch: (url, options) => {
      if (url === `/api/models/${dataset}`) {
        const body = available ? envelope("model_available", "contract", {model: {preprocessing: contract}}) :
          envelope("model_unavailable", "contract", {error: {message: "Checkpoint unavailable"}});
        return Promise.resolve(reply(body, available));
      }
      return new Promise((resolve, reject) => calls.push({ url, options, resolve, reject }));
    },
    Option: function(label, value) { this.label = label; this.value = value; },
    FormData: function(formNode) {
      assert.equal(formNode, form);
      const values = { format: format.value, source: "research_export", sample_rate_hz: get("sample-rate").value,
        input_mode: get("input-mode").value, example_id: get("example").value };
      if (!get("csv-unit").disabled) values.unit = get("csv-unit").value;
      this.get = (key) => values[key];
    },
    AbortController, Blob, URL: {createObjectURL(data) { exports.push({ data }); return "blob:test"; }, revokeObjectURL() {}},
    window: {print() { prints += 1; }}, setTimeout(callback) { callback(); },
  });
  return { get, format, form, calls, exports, prints: () => prints, reply, result, envelope,
    submit: () => form.listeners.get("submit")({preventDefault() {}}) };
}

const tick = () => new Promise(resolve => setImmediate(resolve));
function assertUnavailable(get, kind) {
  assert.equal(get("result-card").dataset.state, kind);
  for (const id of ["print-result", "download-result"]) {
    assert.equal(get(id).disabled, true);
    get(id).listeners.get("click")();
  }
  for (const id of ["result-scores", "result-provenance"]) assert.equal(get(id).hidden, true);
  assert.equal(get("result-waveform").hidden, false);
  assert.equal(get("waveform-empty").hidden, false);
  for (const id of ["lead-previous", "lead-next", "zoom-in", "zoom-out", "waveform-position", "waveform-scale-input"]) {
    assert.equal(get(id).disabled, true);
  }
  assert.equal(get("scores-list").children.length, 0);
}

(async () => {
  const {get, format, form, calls, exports, prints, reply, result, envelope, submit} = harness("ptbxl");
  assertUnavailable(get, "idle");
  await tick();
  assert.equal(get("upload-fields").disabled, false);
  assert.equal(get("sample-rate").placeholder, "Expected 100");
  assert.equal(get("sample-rate").value, "");
  assert.equal(get("input-mode").value, "");
  assert.equal(get("input-mode").children[0].value, "record");
  get("sample-rate").value = "100";
  get("input-mode").value = "record";
  assert.equal(get("waveform-heading").textContent, "Waveform Preview (2 leads)");
  assert.equal(get("lead-indicator").textContent, "Lead 1 – MLII");
  format.value = "xml";
  format.listeners.get("change")();
  assert.equal(get("csv-unit").disabled, true);
  assert.match(get("waveform-file").accept, /xml/);
  const old = submit();
  assertUnavailable(get, "loading");
  get("example").value = "second";
  form.listeners.get("input")();
  assertUnavailable(get, "idle");
  assert.equal(calls[0].options.signal.aborted, true);
  const next = submit();
  const body = calls[1].options.body;
  assert.equal(body.get("format"), "xml");
  assert.equal(body.get("source"), "research_export");
  assert.equal(body.get("sample_rate_hz"), "100");
  assert.equal(body.get("input_mode"), "record");
  assert.equal(body.get("unit"), undefined);

  const current = result("new-result", "second", ["CD", "MI"]);
  calls[1].resolve(reply(current));
  await next;
  calls[0].resolve(reply(result("stale-result", "example", ["NORM"])));
  await old;
  assert.equal(get("result-card").dataset.state, "success");
  assert.equal(get("waveform-empty").hidden, true);
  assert.equal(get("lead-previous").disabled, true);
  get("lead-next").listeners.get("click")();
  assert.equal(get("lead-indicator").textContent, "Lead 2 – V1");
  assert.equal(get("lead-next").disabled, true);
  get("zoom-in").listeners.get("click")();
  assert.match(get("waveform-scale").textContent, /0\.020–0\.050 s.*2×/);
  get("waveform-position").value = "100";
  get("waveform-position").listeners.get("input")();
  assert.match(get("waveform-scale").textContent, /0\.040–0\.070 s/);
  get("waveform-scale-input").value = "1";
  get("waveform-scale-input").listeners.get("input")();
  assert.match(get("waveform-scale").textContent, /-5\.250 to -1\.750 mV/);
  get("zoom-out").listeners.get("click")();
  assert.match(get("waveform-scale").textContent, /0\.000–0\.070 s.*1×/);
  get("lead-previous").listeners.get("click")();
  assert.equal(get("lead-indicator").textContent, "Lead 1 – MLII");
  assert.equal(get("result-card").dataset.state, "success");
  assert.equal(get("result-details").textContent, "Labels selected by the checkpoint — MI, CD");
  assert.match(get("result-request").textContent, /new-result/);
  assert.doesNotMatch(get("result-request").textContent, /stale/);
  assert.deepEqual(get("scores-list").children.map(row => row.children[0].textContent), current.model.labels);
  assert.equal(get("scores-list").children[2].children[1].textContent, "0.8800");
  assert.match(get("score-description").textContent, /Temperature-scaled independent sigmoid scores/);
  assert.equal(get("print-result").disabled, false);
  get("print-result").listeners.get("click")();
  assert.equal(prints(), 1);
  get("download-result").listeners.get("click")();
  const exported = JSON.parse(await exports[0].data.text());
  assert.equal(exports[0].name, "ecg-new-result.json");
  assert.deepEqual(exported.report.selected_labels, ["MI", "CD"]);
  assert.deepEqual(exported.report.label_order, current.model.labels);
  assert.equal(exported.report.input_and_model["Checkpoint SHA-256"], "checkpoint-new-result");
  assert.equal(exported.report.input_and_model.Timing, "Validated time column · time_ms · origin 0 s");

  const later = submit();
  assertUnavailable(get, "loading");
  calls.at(-1).resolve(reply(result("abstention", "second", [])));
  await later;
  assert.equal(get("result-card").dataset.state, "abstention");
  assert.match(get("result-details").textContent, /does not establish a normal ECG/);

  for (const [status, kind] of [
    ["invalid_input", "invalid_input"], ["unsupported_input", "unsupported_input"],
    ["poor_signal_quality", "poor_signal_quality"], ["model_unavailable", "model_unavailable"],
    ["resource_limit", "resource_limit"], ["processing_timeout", "processing_timeout"], ["access_denied", "access_denied"],
    ["internal_processing_failure", "failure"],
  ]) {
    const pending = submit();
    calls.at(-1).resolve(reply(envelope(status, status, {error: {message: "Server detail"}, scores: current.scores}), false));
    await pending;
    assertUnavailable(get, kind);
    assert.equal(get("result-details").textContent, "Server detail");
  }

  for (const [body, requestId] of [
    [{...current, example_id: "different"}, current.request_id],
    [{...current, scores: {class_0: 0.9}}, current.request_id],
    [{...current, decision: {labels: ["class_0"]}}, current.request_id],
    [current, "wrong-header"],
  ]) {
    const pending = submit();
    calls.at(-1).resolve(reply(body, true, requestId));
    await pending;
    assertUnavailable(get, "failure");
  }
  const rejected = submit();
  calls.at(-1).reject(new Error("network"));
  await rejected;
  assertUnavailable(get, "failure");
  assert.equal(prints(), 1);
  assert.equal(exports.length, 1);

  const beat = harness("mitbih");
  await tick();
  beat.get("sample-rate").value = "360";
  beat.get("input-mode").value = "presegmented_beat";
  const beatRequest = beat.submit();
  beat.calls[0].resolve(beat.reply(beat.result("beat", "example", ["N"])));
  await beatRequest;
  assert.equal(beat.get("result-details").textContent, "Predicted beat class — N");
  assert.match(beat.get("limitations-list").children[1].textContent, /does not establish normal rhythm/);
  assert.match(beat.get("score-description").textContent, /Uncalibrated softmax/);
  const patient = harness("mitbih", true, "patient");
  await tick();
  patient.get("sample-rate").value = "360";
  patient.get("input-mode").value = "presegmented_beat";
  const summary = "The model placed this single beat in the common beat group.";
  const simple = patient.result("patient-result","example",["N"]);
  for (const key of ["model","scores","lineage","decision"]) delete simple[key];
  simple.summary = summary;
  simple.input.sample_count = 200;
  simple.waveform.samples = Array.from({length:200},(_,i)=>[i,-i]);
  const patientRequest = patient.submit();
  patient.calls[0].resolve(patient.reply(simple));
  await patientRequest;
  assert.equal(patient.get("result-details").textContent,summary);
  patient.get("download-result").listeners.get("click")();
  const download = JSON.parse(await patient.exports[0].data.text());
  assert.equal(download.summary,summary);
  assert.equal(download.scores,undefined);
  const missing = harness("mitbih", false);
  await tick();
  assertUnavailable(missing.get, "model_unavailable");
  assert.equal(missing.get("upload-fields").disabled, true);
  console.log("Frontend state, metadata, checkpoint label order, abstention, failure, export and request-race tests passed.");
})().catch(error => { console.error(error); process.exitCode = 1; });
