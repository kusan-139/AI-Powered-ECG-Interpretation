"use strict";

const arch = byId("architecture");
const released = arch && byId("released");
const versions = released ? JSON.parse(released.dataset.versions) : {};
function releaseVersion() {
  return versions[arch.value + "-" + rate.value];
}
const rate = byId("sample-rate");
const addContext = byId("add-context");
const optionNames = { transformer: "CNN + Transformer", resnet1d: "ResNet1D", bilstm: "CNN + BiLSTM" };
let catalog = [];
let accepted = [];
let generation = 0;
let mapGeneration = 0;
let map = null;
let sourceFile = null;

function selection(architecture, optional = false) {
  return catalog.find(item => item.architecture === architecture && item.rate === Number(rate.value) &&
    item.default === !optional);
}

function candidate(architecture) {
  return selection(architecture)?.name;
}

function labelFor(result) {
  const model = result.model;
  return (optionNames[model.architecture] || "MIT-BIH") + (model.workflow?.fields.length ? " + context" : "") +
    (model.feedback_version ? " · promoted" : "");
}

function configure() {
  for (const option of arch.options) {
    const ready = catalog.some(item => item.name === candidate(option.value) && item.available);
    option.disabled = !ready;
    option.textContent = optionNames[option.value] + (ready ? "" : " · unavailable");
  }
  if (arch.selectedOptions[0]?.disabled) arch.value = [...arch.options].find(o => !o.disabled)?.value || "";
  if (released) {
    byId("release-choice").hidden = !releaseVersion();
    if (!releaseVersion()) released.checked = false;
  }
  const optional = !patientView && !released?.checked && selection(arch.value,true);
  byId("context-switch").hidden = !optional;
  addContext.disabled = !optional?.available;
  if (!optional?.available) addContext.checked = false;
  const spec = selection(arch.value,addContext.checked);
  const names = released?.checked ? [] : spec?.fields || [];
  byId("context-fields").hidden = !names.length;
  for (const field of ["age","sex","height","weight"]) {
    byId(field).disabled = !names.includes(field);
    byId(field).closest("label").hidden = !names.includes(field);
  }
  form.querySelector('button[type="submit"]').disabled = !arch.value;
  modelStatus.textContent = arch.value ? "12 named leads · " + (Number(rate.value)*10) +
    " samples each · " + optionNames[arch.value] + (names.length ? " · ECG + " +
      names.map(f => f === "sex" ? "recorded sex" : f).join(", ") : " · ECG only") : "No verified model at this rate.";
}

function invalidateMap() {
  mapGeneration++;
  map = null;
  if (byId("explain")) byId("explain").checked = false;
  if (byId("map-status")) byId("map-status").textContent = "";
}

function clearResearch() {
  generation++;
  invalidateMap();
  accepted = [];
  sourceFile = null;
  if (byId("subject")) byId("subject").value = "";
  for (const id of ["feedback","explanation","comparison"]) if (byId(id)) byId(id).hidden = true;
}

function comparisons() {
  const box = byId("comparison");
  box.replaceChildren();
  box.hidden = !arch || !state.result;
  if (box.hidden) return;
  box.append(element("h3", "Same ECG · score / threshold / decision"));
  const table = element("table", "");
  table.className = "scores-table";
  const heading = table.insertRow();
  heading.append(element("th", "Label"));
  for (const result of accepted) {
    const cell = element("th", "");
    const select = element("button", labelFor(result));
    select.addEventListener("click", () => present(result));
    cell.append(select);
    heading.append(cell);
  }
  for (const name of state.result.model.labels) {
    const row = table.insertRow();
    row.append(element("th", name));
    for (const r of accepted) {
      const selected = r.status === "abstention" ? "Abstained" :
        r.decision.labels.includes(name) ? "Selected" : "Below threshold";
      row.insertCell().textContent = [r.scores[name].toFixed(4),
        r.model.decision_policy.parameters[name].toFixed(4), selected].join(" / ");
    }
  }
  box.append(table);
  const identities = element("div", "");
  identities.className = "comparison-identities";
  for (const item of accepted) {
    identities.append(element("p", item.model.candidate + " · request " + item.request_id +
      " · checkpoint SHA-256 " + item.model.checkpoint_sha256));
  }
  box.append(identities);
}

function reviewForm(result) {
  byId("feedback").hidden = !result.receipt;
  byId("review-choice").replaceChildren(...accepted.map(r => new Option(labelFor(r), r.request_id)));
  byId("review-choice").value = result.request_id;
  byId("review-original").textContent = labelFor(result) + " · " +
    (result.decision?.labels.join(", ") || (result.status === "abstention" ? "Abstained" :
      result.status === "poor_signal_quality" ? "Quality check failed" : result.status)) + " · " + result.request_id;
  byId("verdict").value = "";
  byId("save-status").textContent = "";
  byId("retain").checked = false;
  byId("review-labels").replaceChildren();
  const names = arch ? result.model.labels : ["beat"];
  for (const name of names) {
    const label = element("label", name);
    const input = document.createElement("select");
    input.name = name;
    input.append(new Option("Unreviewed", ""));
    for (const value of arch ? ["present","absent","uncertain"] : [...result.model.labels, "uncertain"]) {
      input.append(new Option(value[0].toUpperCase() + value.slice(1), value));
    }
    label.append(input);
    byId("review-labels").append(label);
  }
}

function present(result) {
  generation++;
  invalidateMap();
  if (arch) {
    arch.value = result.model.architecture;
    addContext.checked = selection(arch.value,true)?.name === result.model.candidate;
    configure();
    for (const field of result.model.workflow?.fields || []) byId(field).value = result.model.context[field] ?? "";
  }
  state = { kind: result.status === "classification" ? "success" : result.status, result };
  render();
  comparisons();
  reviewForm(result);
  if (!arch) return;
  const methods = result.model.methods || [];
  byId("explanation").hidden = false;
  byId("explain").disabled = !methods.length;
  byId("method").replaceChildren(...methods.map(m => new Option(
    m === "ig" ? "Integrated Gradients" : "1D Grad-CAM · across leads", m)));
  byId("target").replaceChildren(...result.model.labels.map(l => new Option(l, l)));
  if (!methods.length) byId("map-status").textContent = "Unavailable for this checkpoint after development checks.";
}

async function analyzeResearch() {
  if (fields.disabled || !file.files.length) return;
  const spec = released?.checked ? {available:true,fields:[],name:arch.value+"-"+rate.value+"-waveform-42"} :
    arch ? selection(arch.value,addContext.checked) : null;
  if (arch && (!spec?.available || !spec.fields.every(id => byId(id).reportValidity()))) return;
  const retained = state.result && sourceFile === file.files[0] ?
    { ...preview, pan: timePosition.value, scale: verticalScale.value } : null;
  clearResearch();
  const revision = generation;
  sourceFile = file.files[0];
  const submitted = new FormData(form);
  let url = form.action;
  let name;
  if (arch) {
    name = spec.name;
    url += released?.checked ? "?release=" + encodeURIComponent(releaseVersion()) :
      "?workflow=1&candidate=" + encodeURIComponent(name) + (patientView ? "" : "&compare=1");
    if (spec.fields.length) {
      const context = {};
      for (const field of spec.fields) {
        const input = byId(field);
        context[field] = input.value === "" ? null : Number(input.value);
      }
      submitted.set("context", JSON.stringify(context));
    }
  }
  const loading = { kind: "loading", controller: new AbortController() };
  transition(loading);
  try {
    const response = await fetch(url, { method: "POST", body: submitted, signal: loading.controller.signal,
      headers: {"X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content} });
    const body = await readResponse(response);
    if (revision !== generation || state !== loading) return;
    const next = resultFromResponse(body, response.ok, submitted);
    if (!next.result) {
      transition(next);
      if (body.receipt) {
        accepted = [body];
        reviewForm(body);
      }
      return;
    }
    if (arch && (patientView ? body.candidate : body.model.candidate) !== name) throw Error("Model mismatch");
    if (released?.checked && body.model.feedback_version !== releaseVersion()) throw Error("Release mismatch");
    if (patientView) {
      transition(next);
      return;
    }
    const others = body.comparisons || [];
    delete body.comparisons;
    const values = [body];
    for (const r of others) {
      if (r.lineage.raw_input_sha256 !== body.lineage.raw_input_sha256 ||
          r.lineage.input_sha256 !== body.lineage.input_sha256 || r.model.candidate !== candidate(r.model.architecture)) {
        throw Error("Comparison input mismatch");
      }
      r.waveform = body.waveform;
      values.push(resultFromResponse(r, true, submitted).result);
    }
    accepted = values;
    if (retained) {
      preview = {lead: retained.lead, zoom: retained.zoom};
      timePosition.value = retained.pan;
      verticalScale.value = retained.scale;
    }
    present(body);
  } catch {
    if (revision === generation) transition({kind:"failure", message:"Could not verify the selected result. Try again."});
  }
}

function sourceData(result) {
  const body = new FormData();
  body.set("receipt", result.receipt);
  body.set("waveform", sourceFile);
  return body;
}

async function requestMap() {
  const revision = ++mapGeneration;
  map = null;
  drawWaveform();
  const result = state.result;
  const status = byId("map-status");
  status.textContent = "";
  if (!result || !byId("explain").checked) return;
  const data = sourceData(result);
  data.set("method", byId("method").value);
  data.set("label", byId("target").value);
  status.textContent = "Computing attribution…";
  try {
    const response = await fetch("/api/explain", {method:"POST", body:data,
      headers: {"X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content}});
    const body = await response.json();
    if (revision !== mapGeneration || result !== state.result) return;
    if (!response.ok || body.request_id !== result.request_id || body.checkpoint !== result.model.checkpoint_sha256 ||
        body.label !== data.get("label") || body.method !== data.get("method") ||
        body.values.length !== (body.across_leads ? 1 : 12) ||
        body.values.some(row => row.length !== result.input.sample_count || !row.every(Number.isFinite))) {
      throw Error(body.error?.message || "Unable to verify attribution.");
    }
    map = body;
    status.textContent = body.label + (body.across_leads ? " · coarse attribution across leads" :
      " · signed attribution per lead · residual " + body.residual.toFixed(4)) +
      (body.fixed_context ? " · patient context held fixed" : "") + " · 99th percentile scale";
    drawWaveform();
  } catch (error) {
    if (revision === mapGeneration) status.textContent = error.message;
  }
}

function drawAttribution(ctx, lead, start, end, margin) {
  if (!map || map.request_id !== state.result?.request_id) return;
  const row = map.values[map.across_leads ? 0 : lead];
  const width = (ctx.canvas.width - margin*2) / (end-start);
  for (let i = start; i <= end; i++) {
    const alpha = Math.min(1, Math.abs(row[i]) / (map.scale || 1)) * .55;
    ctx.fillStyle = row[i] < 0 ? "rgba(24,95,163," + alpha + ")" : "rgba(223,111,29," + alpha + ")";
    ctx.fillRect(margin + (i-start)*width, 0, width, ctx.canvas.height);
  }
}

byId("review-choice")?.addEventListener("change", event => {
  const choice = accepted.find(r => r.request_id === event.target.value);
  if (choice?.scores) present(choice);
});
byId("save-review")?.addEventListener("click", async () => {
  const result = accepted.find(r => r.request_id === byId("review-choice").value);
  if (!result || sourceFile !== file.files[0]) return;
  const revision = generation;
  const status = byId("save-status");
  const data = sourceData(result);
  const labels = {};
  for (const input of byId("review-labels").querySelectorAll("select")) {
    if (input.value) labels[input.name] = input.value;
  }
  data.set("review", JSON.stringify({retain:byId("retain").checked, subject:byId("subject").value,
    verdict:byId("verdict").value, labels}));
  status.textContent = "Saving…";
  try {
    const response = await fetch("/api/feedback", {method:"POST", body:data,
      headers:{"X-CSRF-Token":document.querySelector('meta[name="csrf-token"]').content}});
    const body = await response.json();
    if (revision === generation && result.request_id === byId("review-choice").value) status.textContent = body.saved ?
      "Saved · " + body.status + " · review " + body.review_id : body.error?.message || "Save failed.";
  } catch {
    if (revision === generation && result.request_id === byId("review-choice").value) {
      status.textContent = "Save unconfirmed. Retry the same review.";
    }
  }
});

if (arch) {
  file.addEventListener("change", () => {
    for (const field of ["age","sex","height","weight"]) byId(field).value = "";
  });
  for (const id of ["explain","target","method"]) byId(id)?.addEventListener("change", requestMap);
  rate.addEventListener("change", () => {
    file.value = "";
    configure();
  });
  arch.addEventListener("change", () => {
    addContext.checked = false;
    configure();
    const selected = accepted.find(r => r.model.candidate === candidate(arch.value));
    if (selected?.scores) present(selected);
    else clearResult();
  });
  function contextChanged() {
    configure();
    clearResult();
  }
  if (released) released.addEventListener("change", contextChanged);
  addContext.addEventListener("change", contextChanged);
  byId("context-fields").addEventListener("input", contextChanged);
  fetch("/api/workflow").then(r => r.json()).then(items => {
    catalog = items;
    fields.disabled = false;
    byId("input-mode").replaceChildren(new Option("Complete ECG record", "record"));
    configure();
  }).catch(() => { modelStatus.textContent = "Study checkpoints unavailable."; });
} else {
  loadContract().then(() => { byId("input-mode").value = "presegmented_beat"; });
}
