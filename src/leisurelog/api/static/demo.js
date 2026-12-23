import {node, purposeLabels, contextRequest} from "./activity-context.js?v=3";
import {categoryName} from "./category-labels.js";
import {drawBadge, skinName} from "./portrait-art.js?v=1";

const $ = id => document.getElementById(id);
const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const tones = {
  study:"--c-reading", leisure:"--c-game", create:"--c-video", unknown:"--c-unknown",
  communication:"--c-social", system:"--c-system", work:"--c-work", other:"--c-other"
};
const minutes = seconds => Math.round(seconds / 60);
function duration(seconds) {
  const n = minutes(seconds), hours = Math.floor(n / 60);
  return hours ? hours+" 小时"+(n%60 ? " "+n%60+" 分" : "") : n+" 分钟";
}
const empty = () => ({rule:null, edits:[]});
const snapshots = [];
let model = empty(), report, day = 0, busy = false, editing;

function drawWeek() {
  const top = Math.max(...report.days.map(d => d.active_seconds));
  const totals = {};
  const buttons = report.days.map((d, i) => {
    const button = node("button"), track = node("span", undefined, "trial-track");
    button.setAttribute("aria-label", weekdays[i]+"，"+duration(d.active_seconds));
    for (const [purpose, value] of Object.entries(d.purpose_seconds)) {
      totals[purpose] = (totals[purpose] || 0) + value;
      const segment = node("i");
      segment.style.setProperty("--tone","var("+tones[purpose]+")");
      segment.style.height = (100 * value / top)+"%";
      segment.title = purposeLabels[purpose]+" · "+duration(value);
      track.append(segment);
    }
    button.append(node("span",minutes(d.active_seconds)+" 分"),track,node("span",weekdays[i]));
    button.onclick = () => { day = i; drawDay(); };
    return button;
  });
  $("days").replaceChildren(...buttons);
  $("legend").replaceChildren(...Object.entries(totals).map(([purpose,seconds]) => {
    const label = node("span"), dot = node("i");
    dot.style.setProperty("--tone","var("+tones[purpose]+")");
    label.append(dot,purposeLabels[purpose]+" "+minutes(seconds)+" 分");
    return label;
  }));
}

function drawDay() {
  const selected = report.days[day];
  Array.from($("days").children).forEach((button,i) => button.setAttribute("aria-pressed",i===day));
  $("selected").textContent = weekdays[day]+" · 6 月 "+(day+1)+" 日";
  $("day-total").textContent = "计入 "+duration(selected.active_seconds);
  const rows = report.entries.filter(item => item.day === selected.day);
  $("entries").replaceChildren(...rows.map(item => {
    const row = node("article",undefined,"trial-row"), title = node("div"), length = node("div");
    const actions = node("div",undefined,"trial-actions");
    title.append(node("strong",item.title),node("small",[
      categoryName(item.category), purposeLabels[item.purpose], item.project && report.project
    ].filter(Boolean).join(" · ")));
    length.append(node("strong",duration(item.seconds)));
    if (item.away) length.append(node("small","已扣除离开 "+minutes(item.away)+" 分"));
    if (item.crosses) length.append(node("small","跨午夜 · 分日计入"));
    const change = node("button","修改用途");
    change.setAttribute("aria-label","修改用途 · "+item.title);
    change.onclick = () => openEditor(item);
    actions.append(change);
    if ([0,2].includes(item.index) && (!item.project || item.purpose!=="study")) {
      const quick = node("button","计入课程","primary");
      quick.setAttribute("aria-label","计入课程 · "+item.title);
      quick.onclick = () => save(item,"study",true);
      actions.append(quick);
    }
    row.append(node("span",item.start+"–"+item.end,"time"),title,length,actions);
    return row;
  }));
}

function render(message) {
  const away = report.entries.reduce((sum,e) => sum + e.away,0);
  $("total").textContent = duration(report.seconds);
  $("deduction").textContent = "原始 "+duration(report.seconds+away)+" · 扣除离开 "+minutes(away)+" 分";
  $("amount").textContent = duration(report.project_seconds);
  $("exit").href = report.exit;
  $("hint").textContent = message || "试一试：把周一的数据库视频「计入课程」，观察项目时长，再试试撤销。";
  drawWeek();
  drawDay();
  $("week").hidden = false;
}

// State stays in this tab. Each request recomputes one snapshot in a fresh in-memory database.
async function update(next, action, label) {
  if (busy) return;
  busy = true;
  $("week").inert = true;
  $("load").hidden = !!report;
  $("problem").hidden = true;
  const previous = $("hint").textContent;
  $("hint").textContent = "正在重新计算示例…";
  try {
    const result = await contextRequest("/demo/report", {
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(next)
    });
    if (action==="change") snapshots.push(model);
    if (action==="undo") snapshots.pop();
    if (action==="reset") { snapshots.length = 0; day = 0; }
    if (action==="rule") { snapshots.push(model); day = 0; }
    model = next;
    report = result;
    render(label ? label+"　项目累计 "+duration(result.project_seconds)+"，本周总时长保持不变。" : "");
  } catch {
    $("hint").textContent = previous;
    $("problem").hidden = false;
    $("retry").onclick = () => update(next,action,label);
  } finally {
    $("load").hidden = true;
    $("week").inert = false;
    $("reset").disabled = $("undo").disabled = !snapshots.length;
    busy = false;
  }
}

function save(item,purpose,project) {
  const edits = model.edits.filter(edit => edit.index!==item.index);
  edits.push({index:item.index,purpose,project});
  update({...model,edits},"change","已把「"+item.title+"」标为"+purposeLabels[purpose]+"。");
}
function openEditor(item) {
  editing = item;
  $("edit-title").textContent = item.title;
  $("detail").textContent = "原始 "+duration(item.recorded)+"，计入 "+duration(item.seconds)+"。"+
    (item.crosses ? "这条记录跨过午夜，修改会同时影响两天的归属。" : "修改用途会保留原有活动类型。");
  $("purpose").value = item.purpose;
  $("related").checked = item.project;
  $("editor").showModal();
}
for (const [key,label] of Object.entries(purposeLabels)) $("purpose").add(new Option(label,key));
$("edit-form").onsubmit = event => {
  event.preventDefault();
  $("editor").close();
  save(editing,$("purpose").value,$("related").checked);
};
$("preview").onclick = () => {
  const names = {domain:"整个网站 · watch.test",title_contains:"标题包含「数据库课程」"};
  $("choices").replaceChildren(...Object.entries(report.previews).map(([scope,samples]) => {
    const label = node("label"), radio = node("input"), text = node("div");
    radio.type = "radio"; radio.name = "scope"; radio.value = scope;
    radio.checked = scope===(model.rule || "title_contains");
    text.append(node("strong",names[scope]+" · 匹配 "+samples.length+" 条"));
    for (const item of samples) text.append(node("small",item.title+(item.protected?"（保留手动修改）":"")));
    label.append(radio,text);
    return label;
  }));
  $("rules").showModal();
};
$("apply-rule").onclick = () => {
  const rule = $("choices").querySelector(":checked").value;
  $("rules").close();
  update({rule,edits:model.edits.filter(e => e.index!==0)},"rule",
    rule==="domain" ? "整站规则也匹配了游戏解说。可以改用课程标题。" : "已按课程标题匹配。");
};
document.querySelectorAll("#rules [data-close], #editor [data-close]").forEach(button => {
  button.onclick = () => button.closest("dialog").close();
});
$("undo").onclick = () => update(snapshots.at(-1),"undo","已撤销上一步。");
$("reset").onclick = () => update(empty(),"reset","");
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
function paint() {
  try { drawBadge($("cat"),skinName(),"study"); }
  catch { $("cat").hidden = true; }
}
paint();
new MutationObserver(paint).observe(document.documentElement,{attributes:true,attributeFilter:["data-style"]});
update(model,"start","");
