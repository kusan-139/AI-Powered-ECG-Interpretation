"use strict";
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const nodes = new Map();
function byId(id) {
  if (id === "architecture") return null;
  if (!nodes.has(id)) nodes.set(id, { value:"", checked:false, addEventListener() {} });
  return nodes.get(id);
}
const pending = [];
const result = id => ({request_id:id,receipt:id,model:{checkpoint_sha256:"hash"},input:{sample_count:2}});
const context = vm.createContext({
  byId, state:{result:result("first")}, loadContract:async()=>{}, drawWaveform:()=>{},
  document: {querySelector: () => ({content:"fixture-csrf"})},
  FormData: class extends Map {},
  fetch:()=>new Promise(resolve => pending.push(resolve))
});
vm.runInContext(fs.readFileSync("frontend/static/js/research.js","utf8"),context);
const start = () => vm.runInContext("requestMap()",context);
const current = () => vm.runInContext("map?.request_id",context);
const reply = (id,label) => ({ok:true,json:async()=>({request_id:id,checkpoint:"hash",label,
  method:"ig",values:Array.from({length:12},()=>[0,1]),across_leads:false,residual:0})});
(async()=>{
  byId("explain").checked=true;
  byId("target").value="CD";
  byId("method").value="ig";
  const old = start();
  byId("target").value="MI";
  const latest = start();
  pending[1](reply("first","MI"));
  await latest;
  assert.equal(current(),"first");
  pending[0](reply("first","CD"));
  await old;
  assert.equal(vm.runInContext("map.label",context),"MI");
  const stale = start();
  vm.runInContext("clearResearch()",context);
  context.state.result=result("second");
  pending[2](reply("first","MI"));
  await stale;
  assert.equal(current(),undefined);
  console.log("Stale label and input attribution responses were discarded.");
})().catch(error=>{ console.error(error); process.exitCode=1; });
