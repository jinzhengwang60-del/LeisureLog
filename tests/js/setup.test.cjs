const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(
  path.join(__dirname, "../../src/leisurelog/api/static/setup.js"), "utf8"
);

test("first launch checks ActivityWatch only on explicit request", async () => {
  const requests = [];
  const elements = new Map();
  function getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      addEventListener(name, listener) { this[name] = listener; },
      replaceChildren(...items) { this.children = items; },
    });
    return elements.get(id);
  }
  const status = { setup_completed: false, sync: { enabled: false } };
  const offline = { connected: false, currentwindow: 0, afkstatus: 0, "web.tab.current": 0 };
  await vm.runInNewContext(script, {
    document: { getElementById, createElement: () => ({}) },
    async fetch(url) {
      requests.push(url);
      return { ok: true, json: async () => url === "/_desktop/status" ? status : offline };
    },
  });
  assert.deepEqual(requests, ["/_desktop/status"]);
  assert.equal(getElementById("first-run").hidden, false);
  const check = getElementById("check-aw");
  await check.click();
  assert.deepEqual(requests, ["/_desktop/status", "/_desktop/activitywatch"]);
  assert.equal(getElementById("offline-note").hidden, false);
  assert.equal(check.disabled, false);
  assert.equal(getElementById("first-run").hidden, false);
});
