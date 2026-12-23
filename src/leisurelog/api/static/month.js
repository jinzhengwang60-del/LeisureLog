import {node, contextRequest} from "./activity-context.js?v=3";
import {appName, today} from "./report-ui.js?v=motion1";

import {renderPortrait} from "./portrait.js?v=1";

const $ = id => document.getElementById(id);
const chapters = ["上旬", "中旬", "下旬"];
const source = {project:"项目", content:"内容", title:"窗口标题", app:"应用"};
const monthOf = () => today().slice(0, 7);
const pad = value => String(value).padStart(2, "0");
const minimum = "0002-01";
let current, lastRequest = 0;

function move(month, delta) {
  const d = new Date(month + "-01T00:00:00Z");
  d.setUTCMonth(d.getUTCMonth() + delta);
  return d.toISOString().slice(0, 7);
}
function time(seconds) {
  if (seconds > 0 && seconds < 60) return "不到 1 分钟";
  const minutes = Math.round(seconds / 60);
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return (h ? h + " 小时" : "") + (m || !h ? (h ? " " : "") + m + " 分" : "");
}
function caption(item) {
  if ($("privacy").checked) return "名称已隐藏";
  return item.kind === "app" ? appName(item.app) : item.label;
}
function comparison(data) {
  const c = data.comparison;
  if (!data.recorded_days) return "可以切换到有记录的月份。";
  if (!c.previous_days || !c.current_days) return "缺少同期记录，暂不比较。";
  const diff = c.current - c.previous;
  const range = c.through === 1 ? "1 日" : "1–" + c.through + " 日";
  const delta = Math.abs(diff) < 60 ? "基本持平" : (diff > 0 ? "多 " : "少 ") + time(Math.abs(diff));
  return range + (Math.abs(diff) < 60 ? "与上月同期" : "比上月同期") + delta + "。上月同期有 " +
    c.previous_days + " 天有记录。";
}
function highlights(data) {
  const root = $("chapters");
  root.replaceChildren();
  for (const [i, period] of data.periods.entries()) {
    const item = period.highlight;
    const card = node(item ? "a" : "div", undefined, "book-chapter");
    const range = period.first === period.last ? pad(period.first) : pad(period.first) + "–" + pad(period.last);
    card.append(node("span", chapters[i] + "  ·  " + range + " 日", "book-label"));
    if (item) {
      card.href = "/?" + new URLSearchParams({day:item.day, session:item.session});
      card.append(node("strong", caption(item)), node("p", time(item.seconds) + " · " + item.days + " 天"));
      const label = $("privacy").checked ? "查看记录" : source[item.kind] + (item.kind === "app" ? "" : " · " + appName(item.app));
      card.append(node("small", label + "  /  " + Number(item.day.slice(-2)) + " 日 ↗"));
    } else {
      card.classList.add("blank");
      card.append(node("strong", "暂无记录"));
    }
    root.append(card);
  }
}
function calendar(data) {
  const box = $("calendar"), plot = $("sticks");
  box.replaceChildren(); plot.replaceChildren();
  const max = Math.max(1, ...data.days.map(d => d.seconds));
  for (const [i,d] of data.days.entries()) {
    const bar = node("i");
    bar.style.height = d.seconds ? Math.max(4, 100 * d.seconds / max) + "%" : "2px";
    bar.className = d.future ? "later" : d.seconds ? "tone" + Math.min(2, Math.floor(i / 10)) : "";
    plot.append(bar);
    const cell = node(d.seconds ? "a" : "div", undefined, "book-day");
    if (!i) cell.style.gridColumnStart = data.offset + 1;
    cell.append(node("span", i + 1));
    if (d.seconds) {
      const label = caption(d.highlight);
      cell.href = "/?day=" + d.day;
      cell.title = d.day + " · " + time(d.seconds) + " · " + label;
      cell.setAttribute("aria-label", cell.title);
      cell.append(node("strong", time(d.seconds)), node("small", label));
      cell.style.setProperty("--weight", 4 + 19 * d.seconds / max + "%");
    } else cell.classList.add(d.future ? "later" : "blank");
    if (d.day === today()) cell.setAttribute("aria-current", "date");
    box.append(cell);
  }
}
function render(data) {
  const [year, month] = data.month.split("-").map(Number);
  const title = year + " 年 " + month + " 月";
  document.title = title + " · LeisureLog";
  $("dates").textContent = data.is_current ? "截至 " + Number(data.end.slice(-2)) + " 日 · 北京时间" : "月度回顾  /  北京时间";
  $("book-title").textContent = title;
  $("overview").textContent = data.recorded_days ?
    data.recorded_days + " 天有记录，共 " + time(data.seconds) + "。" : "这个月还没有可计入的电脑活动。";
  $("compare").textContent = comparison(data);
  $("last").textContent = data.days.length;
  $("stats").href = "/statistics?" + new URLSearchParams({start:data.start, end:data.end});
  $("picker").value = data.month;
  highlights(data);
  calendar(data);
  // Older clients or browsers without drawing support must still be able to read the month.
  try { renderPortrait($("portrait"), data); }
  catch (error) {
    $("portrait").hidden = true;
    console.warn("Portrait unavailable", error);
  }
  $("book").hidden = false;
}
async function openMonth(month) {
  const token = ++lastRequest;
  const value = /^\d{4}-(0[1-9]|1[0-2])$/.test(month) && month >= minimum && month <= monthOf() ? month : monthOf();
  $("signal").textContent = "正在整理这个月的记录…";
  $("signal").hidden = false;
  $("book").hidden = true;
  for (const id of ["prev", "next", "now"]) $(id).disabled = true;
  try {
    const data = await contextRequest("/api/review/month?day=" + value + "-01");
    if (token !== lastRequest) return;
    current = data;
    render(data);
    $("signal").hidden = true;
    const url = new URL(location.href);
    url.searchParams.set("month", data.month);
    history.replaceState({}, "", url);
  } catch {
    if (token !== lastRequest) return;
    $("signal").textContent = "读取失败，请重新选择月份或刷新页面。";
    if (current) render(current);
  } finally {
    if (token === lastRequest) {
      $("prev").disabled = !current || current.month <= minimum;
      $("next").disabled = !current || current.month >= monthOf();
      $("now").disabled = current?.month === monthOf();
    }
  }
}
$("picker").max = monthOf();
$("picker").onchange = e => openMonth(e.target.value);
$("prev").onclick = () => openMonth(move(current.month, -1));
$("next").onclick = () => openMonth(move(current.month, 1));
$("now").onclick = () => openMonth(monthOf());
$("privacy").onchange = () => { if (current) { highlights(current); calendar(current); } };
openMonth(new URLSearchParams(location.search).get("month"));
