const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const read = file => fs.readFileSync(path.join(__dirname, "../../src/leisurelog/api/static", file), "utf8");
const script = read("confirmation.js").replace(/^import .*$/gm, "");
const labels = read("activity-context.js").split("export function node")[0].replace("export ", "");
const tick = () => new Promise(resolve => setImmediate(resolve));

function node(tag, textContent = "", className = "") {
  return {
    tag, textContent, className, children: [], value: "",
    get childElementCount() { return this.children.length; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(key, value) { this[key] = value; },
    showModal() { this.open = true; },
    close() { this.open = false; this.onclose(); },
    focus() {}, remove() {},
  };
}

async function page(count = 8) {
  const elements = new Map(), requests = [], body = node("body");
  const $ = id => {
    if (!elements.has(id)) elements.set(id, node("div"));
    return elements.get(id);
  };
  const groups = Array.from({length: count}, (_, i) => ({
    source: "windows", app: "app" + i, app_name: "app" + i, website: "",
    first_day: "2026-12-01", last_day: "2026-12-02", days: 2, sample_titles: [],
    active_seconds: i === count - 1 ? 45 : 180,
  }));
  let last, fail = false;
  async function contextRequest(url, options = {}) {
    const {pathname, searchParams: params} = new URL(url, "http://localhost");
    const data = options.body && JSON.parse(options.body);
    requests.push({pathname, params, data});
    if (pathname.endsWith("/events")) {
      const id = params.get("app");
      return {items: [{id, start_time: "2026-12-02T02:00:00Z", end_time: "2026-12-02T02:03:00Z"}], total_events: 1};
    }
    if (pathname.endsWith("/days")) return [{day: "2026-12-02", active_seconds: 80}];
    if (options.method === "PUT") {
      if (fail) throw Error("保存失败");
      last = groups.splice(groups.findIndex(item => item.app === data.event_ids[0]), 1)[0];
      return {change_id: "saved"};
    }
    if (pathname.endsWith("/undo")) { groups.unshift(last); return {}; }
    const start = Number(params.get("offset"));
    return {groups: groups.length, items: groups.slice(start, start + Number(params.get("limit")))};
  }
  vm.runInNewContext(labels + script, {
    node, URL, URLSearchParams, contextRequest, appName: String, duration: String, openContextRules() {},
    document: {body, getElementById: $, addEventListener() {}},
    history: {replaceState() {}}, location: {href: "http://localhost/unclassified", search: ""},
  });
  await tick();
  const rows = () => $("pending-groups").children.filter(item => item.tag === "article");
  const dialog = () => body.children.at(-1);
  const choices = () => dialog().children.find(item => item.tag === "fieldset").children;
  return {$, rows, dialog, choices, requests, fail() { fail = true; }};
}

test("five dated groups, single-purpose save, undo and no skipped group after a deletion", async () => {
  const {$, rows, choices, requests} = await page();
  assert.equal(rows().length, 5);
  assert.match(rows()[0].children[0].children[1].textContent, /2026-12-01 至 2026-12-02/);
  assert.equal(requests[0].params.has("start"), false);
  await rows()[0].children[2].onclick();
  assert.deepEqual(choices().map(item => item.textContent), ["工作", "学习", "创作", "沟通", "娱乐", "系统操作", "其他"]);
  await choices()[1].onclick();
  assert.deepEqual(requests.at(-1).data, {event_ids: ["app0"], purpose: "study", pending_only: true});
  assert.equal(rows().length, 4);
  await $("pending-notice").children[1].onclick();
  assert.equal(rows().length, 5);
  await rows()[0].children[2].onclick();
  await choices()[0].onclick();
  await $("pending-next").onclick();
  assert.deepEqual(rows().map(row => row.children[0].children[0].textContent), ["app5", "app6"]);
  assert.equal($("pending-short").hidden, false);
  await $("pending-short").onclick();
  assert.equal(rows()[0].children[0].children[0].textContent, "app7");
});

test("daily confirmation restricts the query and refreshes remaining dates", async () => {
  const {rows, requests, choices} = await page();
  const details = rows()[0].children[3];
  details.open = true;
  await details.ontoggle();
  await details.children[1].children[0].children[1].onclick();
  const query = requests.at(-1).params;
  assert.equal(query.get("start"), "2026-12-02");
  assert.equal(query.get("end"), query.get("start"));
  await choices()[0].onclick();
  await tick();
  assert.equal(rows()[0].children[1].textContent, "80");
  assert.equal(rows()[0].children.length, 3);
});

test("success never refills a finished round and failures leave choices available", async () => {
  const {$, rows, choices, fail, dialog} = await page();
  for (let index = 0; index < 5; ++index) {
    await rows()[0].children[2].onclick();
    await choices()[0].onclick();
  }
  assert.equal(rows().length, 0);
  assert.equal($("pending-next").hidden, false);
  await $("pending-next").onclick();
  fail();
  await rows()[0].children[2].onclick();
  await choices()[1].onclick();
  assert.equal(dialog().open, true);
  assert.equal(dialog().children[1].textContent, "保存失败");
  assert.equal(rows().length, 2);
});
