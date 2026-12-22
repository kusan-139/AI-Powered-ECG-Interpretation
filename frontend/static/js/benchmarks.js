"use strict";

const find = id => document.getElementById(id);
const output = find("evidence");
const modes = {waveform:"Waveform only", metadata:"Age and sex only", age_sex:"ECG + age and sex",
  height:"ECG + age, sex, height", weight:"ECG + age, sex, weight", both:"ECG + all four fields",
  estimated:"ECG + experimental estimates"};
let revision = 0;
function node(tag, text) {
  const result = document.createElement(tag);
  if (text !== undefined) result.textContent = text;
  return result;
}
function number(value) {
  if (value == null) return "Undefined";
  return typeof value === "number" && !Number.isInteger(value) ? value.toFixed(4) : String(value);
}
function table(parent, headings, rows, caption) {
  const box = node("div");
  box.className = "study-scroll";
  const t = node("table");
  if (caption) t.append(node("caption", caption));
  t.insertRow().append(...headings.map(label => node("th",label)));
  for (const values of rows) t.insertRow().append(...values.map(value => node("td", number(value))));
  box.append(t);
  parent.append(box);
}
function details(title) {
  const detail = node("details");
  detail.append(node("summary",title));
  output.append(detail);
  return detail;
}
function show(report) {
  const m = report.metrics;
  const labels = Object.entries(m.per_label);
  const c = m.calibration;
  const cohort = report.cohort;
  output.replaceChildren();
  const paragraph = text => output.append(node("p", text));
  const [architecture, rate, mode] = report.config;
  const names = {transformer:"CNN + Transformer", resnet1d:"ResNet1D", bilstm:"CNN + BiLSTM"};
  paragraph(names[architecture] + " · " + rate + " Hz · " + modes[mode] + " · seed " + report.seed);
  paragraph(report.parameters.toLocaleString() + " parameters · " + report.epochs + " epochs · selected epoch " +
    report.selected + " by " + report.criterion + " · report v" + report.version);
  paragraph("Checkpoint SHA-256 " + report.checkpoint);
  paragraph(m.examples + " ECGs from " + m.patients + " patients · " + (cohort.records - cohort.paired) +
    " excluded from the paired cohort · " + number(100*cohort.coverage) + "% paired coverage · " +
    m.abstentions + " abstentions · " + number(100*m.coverage) + "% of eligible ECGs issued a label");
  const aucs = labels.map(([,v]) => v.roc_auc).filter(Number.isFinite);
  const macroAuc = aucs.length ? aucs.reduce((a,b) => a + b, 0) / aucs.length : null;
  table(output, ["Exact match","Per-label accuracy","Macro F1","Micro F1","Macro AP","Micro AP","Macro AUROC ("+aucs.length+"/5)","Log loss","Brier","Macro ECE"],
    [[m.exact_match_accuracy,m.labelwise_accuracy,m.macro.f1,m.micro.f1,m.macro.average_precision,
      m.micro.average_precision,macroAuc,c.log_loss,c.brier_score,c.ece_macro_classwise]]);
  paragraph("Exact match requires all five decisions to agree. Per-label accuracy averages correct presence and absence decisions. An abstention counts as an empty prediction.");
  table(output, ["Label","Positive ECGs","Positive patients","Accuracy","Precision","Recall","F1","AP","AUROC","FPR"],
    labels.map(([label,v]) => [label + (v.sparse ? " · sparse" : ""),v.positive_examples,v.positive_patients,
      v.accuracy,v.precision,v.recall,v.f1,v.average_precision,v.roc_auc,v.false_positive_rate]));
  const matrices = node("div");
  matrices.className = "matrices";
  for (const [label, v] of labels) {
    table(matrices, ["Reference","Predicted −","Predicted +"], [["Absent",v.tn,v.fp],["Present",v.fn,v.tp]],label);
  }
  output.append(matrices);
  const ranges = Object.entries({...(report.intervals ? {"Selected estimate":report.intervals} : {}),...report.paired_differences});
  const ci = v => v.ci95?.map(number).join(" to ") || "Undefined";
  if (ranges.length) table(details("Patient bootstrap · 95% intervals and paired differences"), ["Selected minus comparator","Macro AP","Log loss","Valid draws"],
    ranges.map(([name,d]) => [name,ci(d.macro_ap),ci(d.log_loss),d.macro_ap.valid]));
  const calibration = details("Reliability by label · 15 equal-width bins");
  for (const [label,v] of Object.entries(c.classwise)) {
    table(calibration, ["Lower","Upper","Count","Mean score","Observed fraction"],
      v.bins.map(b => [b.lower,b.upper,b.count,b.mean_score,b.observed_fraction]),label + " · ECE " + number(v.ece));
  }
  if (report.slices && report.masked) table(details("Patient groups, measured fields and deliberate masking"),["Group","Patients","ECGs","Macro AP","Log loss","Macro ECE","Coverage"],
    [...Object.entries(report.slices),...Object.entries(report.masked).map(([k,v])=>["Masked "+k,v])].map(([k,v])=>
      [k + (v.sparse ? " · sparse" : ""),v.patients,v.examples,v.macro?.average_precision,
        v.calibration?.log_loss,v.calibration?.ece_macro_classwise,v.coverage]));
  const excluded = details("Rate-specific eligibility");
  for (const hz of ["100","500"]) {
    table(excluded,["Status","Count or proportion"],Object.entries(cohort[hz]),hz + " Hz");
  }
  const link = node("a","Open the complete versioned report");
  link.href = (report.workflow ? "/api/workflow/" : "/api/study/") + [...report.config,report.seed].join("-");
  output.append(link);
}
let catalogRequest;
async function refresh() {
  const current = ++revision;
  const arch = find("bench-arch").value;
  const rate = find("bench-rate").value;
  const mode = find("bench-mode");
  const previous = mode.value;
  const collection = find("bench-collection").value;
  const seed = find("bench-seed");
  seed.disabled = collection === "workflow";
  if (seed.disabled) seed.value = "42";
  output.textContent = "Checking checkpoint and report…";
  try {
    let choices;
    if (collection === "workflow") {
      catalogRequest ??= fetch("/api/workflow").then(r => {
        if (!r.ok) throw Error();
        return r.json();
      }).catch(err => { catalogRequest = null; throw err; });
      const catalog = await catalogRequest;
      choices = catalog.filter(c => c.architecture === arch && c.rate === Number(rate))
        .map(c => [c.mode, modes[c.mode] + (c.default ? "" : " · opt-in research")]);
    } else {
      choices = Object.entries(modes).filter(([k]) => k === "waveform" || (arch === "transformer" && rate === "100"));
    }
    if (current !== revision) return;
    mode.replaceChildren(...choices.map(([k,title]) => new Option(title,k)));
    if (choices.some(([k]) => k === previous)) mode.value = previous;
    const name = [arch,rate,mode.value,seed.value].join("-");
    const response = await fetch("/api/" + collection + "/" + name);
    if (!response.ok) throw Error();
    const body = await response.json();
    if (current === revision) show(body);
  } catch {
    if (current === revision) output.textContent = "Unavailable · missing or mismatched checkpoint evidence.";
  }
}
for (const input of document.querySelectorAll(".study-controls select")) input.addEventListener("change",refresh);
refresh();
