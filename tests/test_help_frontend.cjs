const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

function element() {
  return {
    children: [], listeners: {}, value: "", textContent: "",
    append(...items) { this.children.push(...items); },
    replaceChildren() { this.children = []; },
    addEventListener(event, fn) { this.listeners[event] = fn; },
    focus() {},
    classList: { contains: name => name === "guide-passage" },
    get childElementCount() { return this.children.length; },
    get firstElementChild() { return {remove: () => this.children.shift()}; },
  };
}
const chat = element(), field = element(), button = element(), output = element(), status = element();
const nodes = {"help-chat":chat,"help-thread":output,"help-status":status,"help-clear":element(),uploads:element()};
chat.elements = {question:field,csrf:{value:"session-token"}};
chat.querySelector = () => button;
const document = {getElementById:id=>nodes[id],createElement:element,querySelectorAll:()=>[]};
const window = element();
const send = () => { field.value = "CSV upload"; return chat.listeners.submit({preventDefault(){}}); };
const pending = [];
function fetch(url, options) {
  assert.equal(url, "/api/chat");
  assert.equal(options.headers["X-CSRF-Token"],"session-token");
  assert.deepEqual(JSON.parse(options.body),{question:"CSV upload"});
  return new Promise(resolve=>pending.push(resolve));
}
vm.runInNewContext(fs.readFileSync("frontend/static/js/help.js","utf8"),
  { document, window, location:{hash:""}, fetch, AbortController, setTimeout, clearTimeout });
const response = {ok:true,status:200,json:async()=>({answer:"<b>Text only</b>",mode:"Local",
  sources:[{url:"/help#uploads",title:"Upload"},{url:"javascript:alert(1)",title:"Blocked"}]})};
(async()=>{
  let done = send();
  assert.ok(button.disabled);
  await send();
  assert.equal(pending.length,1);
  nodes["help-clear"].listeners.click();
  pending.shift()(response);
  await done;
  assert.equal(output.childElementCount,0);
  for(let i=0;i<6;i++){
    done = send();
    pending.shift()(response);
    await done;
  }
  assert.equal(output.childElementCount,5);
  const item=output.children[0];
  assert.equal(item.childElementCount,4);
  assert.equal(item.children[2].textContent,"<b>Text only</b>");
  item.children[3].listeners.click();
  assert.equal(nodes.uploads.open,true);
  done=send();
  pending.shift()({status:429,headers:{get:()=>"22"}});
  await done;
  assert.match(status.textContent,/22 seconds/);
  window.listeners.pagehide();
  assert.equal(output.childElementCount,0);
  assert.equal(field.value,"");
  console.log("Chat text, citation filtering, time-of-response checks, history bound, clear and 429 handling passed.");
})().catch(error=>{console.error(error);process.exitCode=1;});
