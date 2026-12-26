const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../../src/leisurelog/api/static/cover.js"), "utf8")
  .replace(/^export /gm, "");

function page(db = {}) {
  const vars = new Map(), controls = new Map(), listeners = {}, revoked = [];
  const root = {
    style: {setProperty: (name, value) => vars.set(name, value), removeProperty: name => vars.delete(name)},
    toggleAttribute(name, enabled) { this[name] = enabled; },
  };
  function get(name) {
    if (!controls.has(name)) controls.set(name, {style: {}});
    return controls.get(name);
  }
  const canvas = {
    getContext: () => ({drawImage() {}}),
    toBlob: (accept, type) => accept(new Blob(["compressed"], {type})),
  };
  const env = {
    Blob, URL: {createObjectURL: () => "blob:local", revokeObjectURL: url => revoked.push(url)},
    createImageBitmap: async file => {
      if (file.damaged) throw Error("decode");
      return {width: 6400, height: 2400, close() { canvas.released = true; }};
    },
    window: {addEventListener(name, callback) { listeners[name] = callback; }},
    document: {
      documentElement: root, createElement: () => canvas,
      querySelector: () => ({offsetWidth: 1200, offsetHeight: 300}),
    },
    localStorage: {setItem(key) { db.lastSignal = key; }},
  };
  vm.runInNewContext(source, env);
  const activate = env.mountCover({querySelector: get}, async record => {
    if (record === undefined) return db.record;
    if (db.full) throw Error("quota");
    db.record = record;
  });
  const upload = async (values = {}) => {
    const file = get("input[type=file]");
    file.files = [{type: "image/jpeg", size: 2048, ...values}];
    await file.onchange();
  };
  return {activate, upload, db, canvas, vars, get, root, revoked, listeners};
}

test("select, crop, reload and reset a local photo without changing the input file", async () => {
  const first = page();
  await first.activate(true);
  assert.equal(first.get("[data-reset]").hidden, true);
  await first.upload();
  assert.equal(first.canvas.width, 3200);
  assert.equal(first.canvas.height, 1200);
  assert.equal(first.canvas.released, true);
  assert.equal(first.db.record.blob.type, "image/webp");
  assert.equal(first.vars.get("--cover-image"), 'url("blob:local")');
  assert.equal(first.get(".cover-preview").style.aspectRatio, 4);
  const slider = first.get("input[type=range]");
  slider.value = "76";
  slider.oninput();
  assert.equal(first.vars.get("--cover-position"), "76%");
  assert.equal(first.db.record.position, 50);
  await slider.onchange();
  const second = page(first.db);
  await second.activate(true);
  assert.equal(second.vars.get("--cover-position"), "76%");
  await second.get("[data-reset]").onclick();
  assert.equal(second.db.record, null);
  assert.equal(second.vars.has("--cover-image"), false);
  assert.deepEqual(second.revoked, ["blob:local"]);
  first.listeners.storage({key: second.db.lastSignal});
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(first.root["data-custom-cover"], false);
});

test("invalid files, cancel and a storage error keep the existing photo", async () => {
  const p = page();
  await p.activate(true);
  await p.upload({type: "image/png"});
  const original = p.db.record;
  for (const input of [{type: "image/svg+xml"}, {size: 0}, {size: 21000000}, {damaged: true}]) {
    await p.upload(input);
    assert.equal(p.db.record, original);
    assert.match(p.get(".cover-status").textContent, /请/);
  }
  const file = p.get("input[type=file]");
  file.files = [];
  await file.onchange();
  p.db.full = true;
  await p.upload({type: "image/webp"});
  assert.equal(p.db.record, original);
  assert.equal(p.get("[data-pick]").disabled, false);
  assert.match(p.get(".cover-status").textContent, /原封面已保留/);
  assert.deepEqual(p.revoked, []);
});
