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
  assert.equal(getElementById("aw-options").hidden, false);
  assert.equal(getElementById("running-settings").hidden, true);
  const check = getElementById("check-aw");
  await check.click();
  assert.deepEqual(requests, ["/_desktop/status", "/_desktop/activitywatch"]);
  assert.equal(getElementById("offline-note").hidden, false);
  assert.equal(check.disabled, false);
  assert.equal(getElementById("aw-options").hidden, false);
});

test("native choice requires fresh consent and does not probe ActivityWatch", async () => {
  const requests = [], elements = new Map();
  function getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      addEventListener(name, listener) { this[name] = listener; },
    });
    return elements.get(id);
  }
  const status = {native_available:true, setup_completed:false, sync:{enabled:false}};
  let destination;
  await vm.runInNewContext(script, {
    document: {getElementById}, location: {assign(url){ destination=url; }},
    async fetch(url, options) {
      requests.push([url, options.body && JSON.parse(options.body)]);
      return {ok:true, json:async()=>status};
    },
  });
  const consent = getElementById("consent"), finish = getElementById("finish-setup");
  assert.equal(getElementById("choose-windows").checked, true);
  assert.equal(getElementById("aw-options").hidden, true);
  await finish.click();
  assert.equal(requests.length, 1);
  consent.checked = true;
  consent.change();
  assert.equal(finish.disabled, false);
  getElementById("idle-minutes").value = "7";
  getElementById("idle-minutes").input();
  assert.equal(consent.checked, false);
  assert.equal(finish.disabled, true);
  consent.checked = true;
  consent.change();
  await finish.click();
  assert.deepEqual(requests.map(x=>x[0]), ["/_desktop/status", "/_desktop/setup"]);
  assert.equal(requests[1][1].source, "windows");
  assert.equal(requests[1][1].idle_minutes, 7);
  assert.equal(requests[1][1].idle_policy, "retroactive");
  assert.match(getElementById("idle-example").textContent, /扣除 10 分钟/);
  const policy = getElementById("idle-policy");
  policy.value = "grace";
  policy.change();
  assert.equal(consent.checked, false);
  assert.match(getElementById("idle-example").textContent, /扣除 3 分钟/);
  assert.equal(destination, "/");
});
