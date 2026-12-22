// Exercise the shipped form scripts without network calls or browser dependencies.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function run(file, document) {
  const src = path.join(__dirname, "../frontend/static/js", file);
  vm.runInNewContext(fs.readFileSync(src, "utf8"), { document });
}

function selector(value) {
  return {
    value,
    addEventListener(event, fn) {
      assert.equal(event, "change");
      this.change = fn;
    },
    choose(next) {
      this.value = next;
      this.change();
    },
  };
}

const role = selector("patient");
const inputs = Array.from({ length: 4 }, () => ({}));
const fields = { querySelectorAll: () => inputs };
run("credentials.js", { querySelector: () => role, getElementById: () => fields });
assert.ok(fields.hidden && fields.disabled && inputs.every(i => !i.required));
role.choose("researcher");
assert.ok(!fields.hidden && !fields.disabled && inputs.every(i => i.required));
role.choose("patient");
assert.ok(fields.disabled && inputs.every(i => !i.required));

function decision() {
  const choice = selector("");
  const controls = ["correction", "active_match", "institutional_contact identity_proof",
    "confirmed_mismatch license_suspended"].map((actions, i) => ({
      dataset: { for: actions },
      input: { type: i ? "checkbox" : "select-one" },
      querySelector() { return this.input; },
    }));
  return { choice, controls, elements: { namedItem: () => choice }, querySelectorAll: () => controls };
}

const first = decision(), second = decision();
run("credential_decisions.js", { querySelectorAll: () => [first, second] });
for (const [idx, control] of first.controls.entries()) {
  for (const action of control.dataset.for.split(" ")) {
    first.choice.choose(action);
    first.controls.forEach(({ input, hidden }, i) => {
      assert.equal(hidden, i !== idx);
      assert.equal(input.disabled, i !== idx);
      assert.equal(input.required, i === idx);
    });
    if (idx) control.input.checked = true;
    else control.input.value = "registration_id";
    first.choice.choose("ambiguous");
    assert.equal(idx ? control.input.checked : control.input.value, idx ? false : "");
    assert.ok(second.controls.every(c => c.hidden && c.input.disabled));
  }
}
console.log("Credential registration, conditional confirmations and independent review forms passed");
