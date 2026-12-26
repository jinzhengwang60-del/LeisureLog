import {node, contextRequest, purposeLabels, openContextRules} from "./activity-context.js?v=3";
import {duration, appName} from "./report-ui.js?v=3";

const $ = id => document.getElementById(id);
const initial = new URLSearchParams(location.search);
const endpoint = "/api/activity-context/pending";
const size = 5;
const key = group => new URLSearchParams({source: group.source, app: group.app, website: group.website}).toString();
const nameOf = group => group.website || appName(group.app_name);
const dates = group => group.days === 1 ? group.first_day : group.first_day + " 至 " + group.last_day + " · 共 " + group.days + " 天";
let ticket = 0, round, busy = false;

function setBusy(value) {
  busy = value;
  $("pending-groups").inert = value;
  $("pending-next").disabled = $("pending-short").disabled = value;
  $("pending-filter").inert = $("pending-notice").inert = value;
  $("manage-confirmation-rules").disabled = value;
}

function selectTab(name) {
  for (const kind of ["purpose", "category"]) {
    const active = name === kind;
    $(`${kind}-tab`).setAttribute("aria-selected", String(active)); $(`${kind}-tab`).tabIndex = active ? 0 : -1;
    $(`${kind}-panel`).hidden = !active;
  }
  const url = new URL(location.href); url.searchParams.delete("start"); url.searchParams.delete("end"); url.searchParams.set("tab", name); history.replaceState({}, "", url);
}

// Re-read from the top and skip previously shown identities. Deleting a group
// shifts SQL offsets, so a page number alone would silently skip activities.
async function load(more = false, includeShort = false) {
  if (busy) return;
  const current = ++ticket;
  const search = more ? round.search : $("pending-search").value.trim();
  const seen = more ? new Set([...round.seen, ...round.items.map(key)]) : new Set();
  const showShort = Boolean(search) || includeShort;
  const items = [];
  let offset = 0, short = false;
  $("pending-error").hidden = true;
  $("pending-coverage").textContent = "正在读取待确认活动…";
  setBusy(true);
  try {
    do {
      const params = new URLSearchParams({search, offset, limit: Math.min(100, seen.size + size + 1)});
      const data = await contextRequest(endpoint + "?" + params);
      if (current !== ticket) return;
      for (const item of data.items) {
        if (!showShort && item.active_seconds < 60) { short = true; break; }
        if (!seen.has(key(item))) items.push(item);
      }
      offset += data.items.length;
      if (short || !data.items.length || offset >= data.groups) break;
    } while (items.length <= size);
    round = {items: items.slice(0, size), seen, search, showShort, short, more: items.length > size, count: Math.min(items.length, size)};
    render();
  } catch (error) {
    if (current === ticket) {
      $("pending-coverage").textContent = "读取失败，请重试。";
      showError(error);
    }
  } finally {
    if (current === ticket) setBusy(false);
  }
}

function showError(error) {
  $("pending-error").textContent = error.message;
  $("pending-error").hidden = false;
}

function render() {
  const root = $("pending-groups");
  root.replaceChildren();
  const done = round.count - round.items.length;
  $("pending-coverage").textContent = round.count ? "本轮已完成 " + done + " / " + round.count + " 组" : "";
  if (!round.items.length) {
    const message = done ? "这一轮已完成" : round.search ? "没有匹配的活动"
      : round.short ? "只剩不足 1 分钟的活动" : "暂无待确认的用途";
    root.append(node("h2", message, "pending-empty"));
  }
  for (const group of round.items) {
    const row = node("article", undefined, "pending-group");
    const info = node("div", undefined, "pending-info");
    const source = ({windows: "内置采集", activitywatch: "ActivityWatch"})[group.source] || group.source;
    const meta = [dates(group), group.website && appName(group.app_name), source].filter(Boolean);
    info.append(node("h2", nameOf(group)), node("p", meta.join(" · "), "pending-meta"));
    if (group.sample_titles[0] && group.sample_titles[0] !== nameOf(group)) {
      info.append(node("p", group.sample_titles[0], "pending-sample"));
    }
    const button = node("button", "确认用途", "primary");
    button.onclick = () => confirm(group);
    row.append(info, node("strong", duration(group.active_seconds)), button);
    if (group.days > 1) row.append(breakdown(group));
    root.append(row);
  }
  $("pending-next").hidden = !round.more && !round.seen.size;
  $("pending-next").textContent = round.more ? "查看更多" : "回到第一轮";
  $("pending-short").hidden = Boolean(round.search) || (!round.short && !round.showShort);
  $("pending-short").setAttribute("aria-pressed", String(round.showShort));
  $("pending-short").textContent = (round.showShort ? "收起" : "显示") + "不足 1 分钟的活动";
}

function breakdown(group) {
  const details = node("details", undefined, "pending-breakdown");
  const days = node("div", undefined, "pending-days");
  details.append(node("summary", "按天确认"), days);
  details.ontoggle = async () => {
    if (!details.open || days.childElementCount) return;
    days.textContent = "正在读取…";
    try {
      const values = await contextRequest(endpoint + "/days?" + key(group));
      days.textContent = values.length ? "" : "这些记录已处理。";
      for (const value of values) {
        const row = node("div", undefined, "pending-day"), button = node("button", "确认当天");
        button.onclick = () => confirm(group, value.day);
        row.append(node("span", value.day + " · " + duration(value.active_seconds)), button);
        days.append(row);
      }
    } catch (error) { days.textContent = error.message; }
  };
  return details;
}

async function confirm(group, day) {
  if (busy) return;
  const dialog = node("dialog", undefined, "confirmation-dialog");
  const head = node("div", undefined, "dialog-head"), close = node("button", "关闭");
  const title = node("h2", "确认用途 · " + nameOf(group));
  title.id = "purpose-title";
  dialog.setAttribute("aria-labelledby", title.id);
  head.append(title, close);
  const state = node("p", "正在读取…", "pending-state");
  state.setAttribute("role", "status");
  dialog.append(head, state);
  document.body.append(dialog);
  close.onclick = () => dialog.close();
  dialog.oncancel = event => { if (close.disabled) event.preventDefault(); };
  dialog.onclose = () => dialog.remove();
  dialog.showModal();
  try {
    const query = new URLSearchParams(key(group));
    if (day) { query.set("start", day); query.set("end", day); }
    const data = await contextRequest(endpoint + "/events?" + query);
    if (!dialog.open) return;
    if (!data.items.length) { state.textContent = "这组记录已变化，请刷新页面。"; return; }
    const partial = data.total_events > data.items.length;
    const count = partial ? "仅处理最近 " + data.items.length + " 条，共 " + data.total_events + " 条" : data.items.length + " 条";
    dialog.append(node("p", (day || dates(group)) + " · " + count, "pending-when"));
    if (day && data.items.some(item => {
      const localDate = value => new Date(Date.parse(value) + 8 * 3600000).toISOString().slice(0, 10);
      return localDate(item.start_time) !== day || localDate(item.end_time) !== day;
    })) dialog.append(node("p", "跨午夜的记录会整条确认。", "pending-meta"));
    const choices = node("fieldset", undefined, "purpose-choices");
    choices.setAttribute("aria-label", "选择用途并保存");
    for (const [purpose, label] of Object.entries(purposeLabels)) {
      if (purpose === "unknown") continue;
      const button = node("button", label, "purpose-" + purpose);
      button.onclick = async () => {
        if (choices.disabled) return;
        choices.disabled = close.disabled = true;
        state.textContent = "正在保存…";
        let result;
        try {
          result = await contextRequest("/api/events/context", {method: "PUT",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({event_ids: data.items.map(item => item.id), purpose, pending_only: true})});
        } catch (error) {
          state.textContent = error.message;
          choices.disabled = close.disabled = false;
          return;
        }
        dialog.close();
        saved(group, day, partial, label, result.change_id);
      };
      choices.append(button);
    }
    dialog.append(choices);
    const titles = [...new Set(data.items.map(item => item.title).filter(Boolean))].slice(0, 6);
    if (titles.length) {
      const details = node("details");
      details.append(node("summary", "查看示例"), ...titles.map(value => node("p", value)));
      dialog.append(details);
    }
    state.textContent = "点击分类即可保存";
  } catch (error) { state.textContent = error.message; }
}

async function saved(group, day, partial, label, changeId) {
  const previous = round, current = ++ticket;
  const notice = $("pending-notice");
  notice.hidden = $("pending-error").hidden = true;
  const undo = node("button", "撤销");
  notice.replaceChildren(node("span", nameOf(group) + (day ? " · " + day : "") + " 已归为「" + label + "」"));
  notice.hidden = false;
  if (changeId) notice.append(undo);
  undo.onclick = async () => {
    if (busy) return;
    setBusy(true);
    ++ticket;
    try {
      await contextRequest("/api/activity-context/changes/" + changeId + "/undo", {method: "POST"});
      notice.textContent = "已撤销本次确认";
      $("pending-error").hidden = true;
      round = previous;
      $("pending-search").value = round.search;
      render();
    } catch (error) { showError(error); }
    finally { setBusy(false); }
  };
  let updated;
  if (day || partial) {
    setBusy(true);
    try {
      const days = await contextRequest(endpoint + "/days?" + key(group));
      if (days.length) updated = {...group, days: days.length, first_day: days.at(-1).day,
        last_day: days[0].day, active_seconds: days.reduce((sum, item) => sum + item.active_seconds, 0),
        sample_titles: []};
    } catch {
      if (current === ticket) showError(new Error("已保存，剩余日期读取失败，请刷新页面。"));
      return;
    } finally { setBusy(false); }
  }
  if (current !== ticket) return;
  round = {...previous, items: previous.items.map(item => item === group ? updated : item).filter(Boolean)};
  render();
  if (changeId) undo.focus({preventScroll: true});
}

$("pending-filter").onsubmit = event => { event.preventDefault(); load(); };
$("pending-search").oninput = () => { if (!$("pending-search").value) load(); };
$("pending-next").onclick = () => load(round.more, round.showShort);
$("pending-short").onclick = () => load(!round.showShort, !round.showShort);
for (const name of ["purpose", "category"]) {
  $(`${name}-tab`).onclick = () => selectTab(name);
  $(`${name}-tab`).onkeydown = event => {
    if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      event.preventDefault(); const next = event.key === "Home" ? "purpose" : event.key === "End" ? "category" : name === "purpose" ? "category" : "purpose";
      selectTab(next); $(`${next}-tab`).focus();
    }
  };
}
$("manage-confirmation-rules").onclick = openContextRules;
document.addEventListener("leisurelog:changed", () => { $("pending-notice").hidden = true; load(); });
selectTab(initial.get("tab") === "category" ? "category" : "purpose");
load();
