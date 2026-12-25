const $ = (id) => document.getElementById(id);
let state;
async function request(path, options = {}) {
  const response = await fetch(path, {cache:"no-store", ...options});
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail || "操作未完成，请稍后重试");
  return result;
}
function showError(error) { $("setup-error").textContent = error.message; $("setup-error").hidden = false; }
function selection() { return $("choose-windows").checked ? "windows" : "activitywatch"; }
function rangeValid() {
  const mins = Number($("idle-minutes").value);
  return selection() !== "windows" || (Number.isInteger(mins) && mins >= 1 && mins <= 60);
}
function currentPolicy() {
  return state.setup_completed ? (state.idle_policy || "grace") : "retroactive";
}
function updateChoice() {
  if (!state) return;
  const native = selection() === "windows";
  const changed = state.setup_completed && state.source !== selection();
  const policy = $("idle-policy").value;
  const minutes = Number($("idle-minutes").value);
  $("idle-example").textContent = native && rangeValid()
    ? "例如连续 " + (minutes + 3) + " 分钟没有操作，将扣除 " +
      (policy === "retroactive" ? minutes + 3 : 3) + " 分钟。修改只对之后的记录生效。"
    : "";
  const same = state.setup_completed && !changed &&
    (!native || (minutes === state.idle_minutes && policy === currentPolicy()));
  $("native-options").hidden = !native;
  $("aw-options").hidden = native;
  $("initial-range").hidden = state.setup_completed;
  $("unchanged").hidden = !same;
  $("consent-area").hidden = same;
  $("consent").checked = false;
  $("finish-setup").disabled = true;
  $("consent-label").textContent = native
    ? "我同意从现在开始在这台电脑上记录应用名、使用时间和离开状态。"
    : "我同意将上述 ActivityWatch 活动信息导入本机。";
  $("finish-setup").textContent = changed ? "切换来源并开始" :
    native ? (state.setup_completed ? "保存并开始采集" : "开始本机采集") : "开启自动导入";
  $("switch-note").textContent = changed
    ? "确认后停止原来源，从切换时刻开始使用新来源。已保存的记录会保留。"
    : !state.native_available ? "此环境暂不支持 Windows 内置采集器。" :
    state.setup_completed ? "切换来源前需要重新确认。" : "首次使用默认不采集，确认后才会开始。";
}
function statusMessage(data) {
  const s = data.sync, native = data.source === "windows";
  if (!s.enabled) return native ? "已停止采样，继续后不会补记暂停期间。" :
    "已停止导入。ActivityWatch 可能仍在记录，重新开启后会从上次成功同步的位置继续导入。";
  if (s.last_error) return native ? "保存记录失败，正在重试。请检查本地存储。" :
    "最近一次同步没有完成，请检查 ActivityWatch 是否正在运行。";
  if (!native) return "每分钟自动整理一次。";
  if (s.sampling === "unavailable") return "暂时无法读取前台应用，此段时间不计入记录。";
  if (s.sampling === "clock") return "系统时间出现回退，暂不记录重叠时段。";
  if (s.sampling === "backlog") return "待写入记录过多，已暂停采样。";
  return "每 2 秒采样，约每 30 秒保存。未记录窗口标题。";
}
async function load() {
  state = await request("/_desktop/status");
  $("version").textContent = `本机安装版 · ${state.version}`;
  $("data-dir").textContent = state.data_dir;
  $("heading").textContent = state.setup_completed ? "本机设置与连接" : "欢迎使用 LeisureLog";
  $("running-settings").hidden = !state.setup_completed;
  const native = state.source === "windows", enabled = state.sync.enabled;
  $("sync-label").textContent = (native ? "内置采集器" : "ActivityWatch") +
    (enabled ? (native ? " · 正在采集" : " · 正在同步") : " · 已暂停");
  $("toggle-sync").textContent = native ? (enabled ? "暂停采集" : "继续采集") :
    (enabled ? "停止自动同步" : "开启自动同步");
  $("sync-error").textContent = statusMessage(state);
  $("choose-windows").disabled = !state.native_available;
  $("choose-aw").disabled = false;
  $("choose-windows").checked = state.setup_completed ? native : !!state.native_available;
  $("choose-aw").checked = !$("choose-windows").checked;
  $("initial-hours").value = String(state.initial_hours || 1);
  $("idle-policy").value = currentPolicy();
  $("idle-minutes").value = String(state.idle_minutes || 5);
  updateChoice();
}
async function check() {
  $("check-aw").disabled = true;
  $("aw-status").textContent = "正在检查本机连接…";
  try {
    const result = await request("/_desktop/activitywatch");
    $("aw-status").textContent = result.connected ? "已连接本机 ActivityWatch" : "还没有连接到 ActivityWatch";
    $("offline-note").hidden = result.connected && result.currentwindow > 0;
    const entries = [
      [result.currentwindow, "前台应用记录", "没有发现窗口 watcher，请检查 ActivityWatch 托盘"],
      [result.afkstatus, "离开状态记录", "没有发现 AFK watcher，离开状态可能无法判断"],
      [result["web.tab.current"], "网页详情记录", "尚未接入浏览器扩展（可选）"],
    ];
    $("aw-details").replaceChildren(...entries.map(([count, label, missing]) => {
      const item = document.createElement("li");
      item.textContent = count ? `✓ ${label}已就绪` : `○ ${missing}`;
      return item;
    }));
  } finally { $("check-aw").disabled = false; $("check-aw").textContent = "重新检查"; }
}
for (const id of ["choose-aw", "choose-windows"]) $(id).addEventListener("change", updateChoice);
$("idle-policy").addEventListener("change", updateChoice);
$("idle-minutes").addEventListener("input", updateChoice);
$("initial-hours").addEventListener("change", updateChoice);
$("consent").addEventListener("change", () => {
  $("finish-setup").disabled = !$("consent").checked || !rangeValid();
});
$("check-aw").addEventListener("click", () => check().catch(showError));
async function save(path, payload, redirect) {
  $("finish-setup").disabled = $("toggle-sync").disabled = true;
  $("setup-error").hidden = true;
  try {
    await request(path, {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify(payload)});
    if (redirect) location.assign("/");
    else await load();
  } catch (error) {
    showError(error);
    try { await load(); } catch { updateChoice(); }
  }
  finally { $("toggle-sync").disabled = false; }
}
$("finish-setup").addEventListener("click", () => {
  if (!$("consent").checked || !rangeValid()) return;
  return save("/_desktop/setup", {
    consent:true, source:selection(), initial_hours:Number($("initial-hours").value),
    idle_policy:selection() === "windows" ? $("idle-policy").value : undefined,
    idle_minutes:selection() === "windows" ? Number($("idle-minutes").value) : 5,
  }, !state.setup_completed);
});
$("toggle-sync").addEventListener("click", () => save("/_desktop/sync", {
  enabled:!state.sync.enabled, expected_source:state.source,
}, false));
load().catch(showError);
