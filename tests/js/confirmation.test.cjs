const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const read = file => fs.readFileSync(path.join(__dirname, "../../src/leisurelog/api/static", file), "utf8");
const script = ["activity-context.js", "category-labels.js", "quick-edit.js"]
  .map(file => read(file).replace(/^import .*$/gm, "").replace(/^export /gm, "")).join("\n");

function element(tag) {
  return {
    tag, children: [], style: {}, offsetWidth: 350, offsetHeight: 200,
    dataset: {}, classList: {add() {}}, value: "",
    get options() { return this.children; },
    get firstChild() { return this.children[0]; },
    addEventListener() {},
    querySelectorAll() { return []; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(key, value) { this[key] = value; },
    getBoundingClientRect() { return {left: 840, top: 600, bottom: 640}; },
    showModal() { this.open = true; },
    close() { this.open = false; this.onclose(); },
    remove() {},
  };
}

function page(status = 200) {
  const requests = [], notice = element("div"), body = element("body");
  const env = {
    document: {body, createElement: element, getElementById: () => notice, querySelector: () => null},
    window: {innerWidth: 950, innerHeight: 680, addEventListener() {}, removeEventListener() {}},
    async fetch(url, options) {
      requests.push({url, method: options.method, body: options.body && JSON.parse(options.body)});
      return {ok: status === 200, status, json: async () => ({change_id: "save1"})};
    },
    setTimeout() {}, clearTimeout() {},
  };
  vm.runInNewContext(script, env);
  const dialog = () => body.children.at(-1);
  const choices = () => dialog().children[1].children;
  let refreshes = 0;
  return {env, dialog, notice, requests, choices, refreshes: () => refreshes,
    edit: env.quickEditor(async () => { refreshes++; })};
}

test("a merged row targets only its unique event IDs, a child targets only itself", () => {
  const {env} = page();
  const sessions = [{event_ids: ["a", "b"]}, {event_ids: ["c", "b"]}];
  assert.deepEqual([...env.eventIds({kind: "group", sessions})], ["a", "b", "c"]);
  assert.deepEqual([...env.eventIds(sessions[1])], ["c", "b"]);
});

test("clicking an unknown purpose offers seven choices, saves only purpose and allows undo", async () => {
  const {env, edit, choices, requests, notice, refreshes, dialog} = page();
  const button = env.contextBadges({}, [], anchor =>
    edit(anchor, ["a", "b"], {title: "Editor", purpose: "unknown", pendingOnly: true})
  ).children[0];
  assert.equal(button.tag, "button");
  button.onclick();
  assert.equal(dialog().style.left, "590px");
  assert.equal(dialog().style.top, "392px");
  assert.deepEqual(choices().map(item => item.textContent), ["工作", "学习", "创作", "沟通", "娱乐", "系统操作", "其他"]);
  await Promise.all([choices()[1].onclick(), choices()[0].onclick()]);
  assert.deepEqual(requests, [{url: "/api/events/context", method: "PUT",
    body: {event_ids: ["a", "b"], purpose: "study", pending_only: true}}]);
  assert.equal(dialog().open, false);
  await notice.children[1].onclick();
  assert.equal(requests.at(-1).url, "/api/activity-context/changes/save1/undo");
  assert.equal(refreshes(), 2);
});

test("existing labels can be edited, read-only contexts stay passive", async () => {
  const {env, edit, requests, choices} = page();
  assert.equal(env.contextBadges({purpose: "work"}).children[0].tag, "span");
  edit(element("button"), ["a"], {title: "Editor", purpose: "work"});
  assert.equal(choices()[0]["aria-pressed"], "true");
  await choices()[2].onclick();
  assert.equal(requests[0].body.pending_only, false);
  assert.equal(requests[0].body.purpose, "create");
});

test("type edit checks the old category without sending tags or content", async () => {
  const {edit, choices, requests} = page();
  edit(element("button"), ["x"], {title: "Editor", category: "unknown"});
  await choices().find(option => option.textContent === "编程").onclick();
  assert.deepEqual(requests[0], {url: "/api/events/category", method: "PUT",
    body: {event_ids: ["x"], category: "coding", previous_category: "unknown"}});
});

test("stale choices remain recoverable and oversized selections never write", async () => {
  const {edit, dialog, choices, requests, refreshes} = page(409);
  edit(element("button"), Array(1001).fill("x"), {title: "Editor"});
  assert.equal(dialog(), undefined);
  edit(element("button"), ["x"], {title: "Editor", pendingOnly: true});
  await choices()[0].onclick();
  assert.equal(requests.length, 1);
  assert.equal(refreshes(), 0);
  assert.equal(dialog().open, true);
  assert.equal(dialog().children[1].disabled, false);
  assert.match(dialog().children[2].textContent, /刷新/);
});

test("dashboard wires pending filter and batch action to just the checked row", async () => {
  const {env, choices} = page();
  const nodes = new Map(), requests = [];
  const get = id => {
    if (!nodes.has(id)) nodes.set(id, element("div"));
    return nodes.get(id);
  };
  const row = {
    app: "Editor", classification: {category: "unknown"}, context: {purpose: "unknown"},
    start_time: "2026-12-26T01:00:00Z", end_time: "2026-12-26T01:05:00Z",
    recorded_seconds: 300, active_seconds: 300, afk_seconds: 0, unverified_seconds: 0,
  };
  const group = {...row, kind: "group", session_count: 2,
    sessions: [{event_ids: ["a"]}, {event_ids: ["b"]}]};
  Object.assign(env.document, {getElementById: get, querySelectorAll: () => [], addEventListener() {}});
  Object.assign(env, {
    URLSearchParams, location: {search: ""}, setInterval() {}, titleDay() {}, renderRibbon() {},
    openGames() {}, openBrowserSetup() {},
    async fetch(url, options) {
      requests.push({url, data: options.body && JSON.parse(options.body)});
      const data = url.startsWith("/api/dashboard?") ? {
        total: 2, view: "grouped", items: [group, {...row, event_ids: ["other"]}],
        options: {apps: [], categories: [], projects: []},
        summary: {active_seconds_by_category: {}, recorded_seconds_by_category: {}},
      } : {};
      return {ok: true, json: async () => data};
    },
  });
  const tick = () => new Promise(resolve => setImmediate(resolve));
  vm.runInNewContext("(() => {\n" + read("app.js").replace(/^import .*$/gm, "") + "\n})()", env);
  await tick();
  assert.equal(get("error").hidden, true, get("error").textContent);
  get("only-pending").checked = true;
  get("only-pending").onchange();
  await tick();
  assert.match(requests.at(-1).url, /purpose=unknown/);
  const first = get("rows").children[0];
  const check = first.children[0].children[0];
  check.checked = true;
  check.onchange();
  assert.equal(get("batch-context").disabled, false);
  get("batch-context").onclick();
  await choices()[1].onclick();
  assert.deepEqual(requests.find(item => item.data).data,
    {event_ids: ["a", "b"], purpose: "study", pending_only: true});
  get("purpose").value = "study";
  get("purpose").onchange();
  await tick();
  assert.equal(get("only-pending").checked, false);
  assert.match(requests.at(-1).url, /purpose=study/);
});
