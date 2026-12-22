import {node} from "./activity-context.js?v=3";
import {drawBadge, printCard, skinName} from "./portrait-art.js?v=1";

const names = {
  return:"数字考古学家", player:"长情玩家", create:"世界建造者", study:"书页漫游者",
  night:"深夜漫游者", morning:"晨光捕手", explore:"兴趣探险家", long:"长篇旅人", log:"日常收藏家",
};
const rules = {
  return:"同一游戏或项目在相邻两个月的两次记录相隔至少 21 天。只看单日片段计入至少 5 分钟的记录。",
  player:"同一游戏至少在 3 天出现，累计达到 3 小时，且占当月计入时长至少 25%。缺少游戏名称时按应用归组。",
  create:"至少 3 天有创作记录，创作用途占当月计入时长的 40% 或更多。",
  study:"至少 3 天有学习记录，学习用途占当月计入时长的 40% 或更多。",
  night:"至少 3 天且占记录天数的 40% 或更多，有活动在 23:00 至次日 05:00 前开始，当天计入至少 5 分钟。按开始日期统计。",
  morning:"至少 3 天且占记录天数的 40% 或更多，有活动在 05:00 至 09:00 前开始，当天计入至少 5 分钟。",
  explore:"上月和本月都满足基础记录量。本月有至少 3 个上月未记录的应用，各自累计至少 30 分钟。",
  long:"至少 3 天且占记录天数的 40% 或更多，同一活动片段在当天计入了至少 45 分钟。",
  log:"本月已有至少 3 天、共 3 小时的记录，尚未出现更突出的使用特征。",
};
function duration(seconds) {
  const n = Math.round(seconds / 60), h = Math.floor(n/60);
  return [h && h+" 小时", n%60 && n%60+" 分钟"].filter(Boolean).join(" ");
}
function describe(fact) {
  const count = fact.dates.length, span = count+" 天";
  switch(fact.kind) {
    case "return": return "相隔 "+fact.gap+" 天，同一个"+(fact.subject==="game"?"游戏":"项目")+"又出现在你的记录里。";
    case "player": return "同一款游戏陪你度过了 "+span+"，累计 "+duration(fact.seconds)+"。";
    case "create": return "这个月，你在 "+span+" 里留下了 "+duration(fact.seconds)+"的创作记录。";
    case "study": return "这个月，有 "+span+" 留下了学习记录，加起来是 "+duration(fact.seconds)+"。";
    case "night": return "有 "+span+"，深夜 11 点到清晨 5 点之间还能看到你使用电脑的记录。";
    case "morning": return "有 "+span+"，清晨 5 点到 9 点之间就有了新的电脑活动。";
    case "explore": return "上月没出现的 "+fact.count+" 个应用，这个月你都用了至少半小时。";
    case "long": return "有 "+span+"，单个活动片段的计入时长达到 45 分钟。";
    default: return "把 "+span+" 的零散片段拼起来，是 "+duration(fact.seconds)+"的电脑时光。";
  }
}
function print(data, title, description, message) {
  const error = () => {message.textContent="保存失败，请检查浏览器的下载权限。";};
  try {
    const a=node("a");
    a.href=printCard(skinName(),data,title,description).toDataURL("image/png");
    if (!a.href.startsWith("data:image/png")) {error();return;}
    a.download="LeisureLog-"+data.month+".png";
    document.body.append(a);
    try { a.click(); } finally { a.remove(); }
  } catch {error();}
}
function addEvidence(section, facts) {
  const list=node("details",undefined,"portrait-evidence");
  list.append(node("summary","查看依据"+(facts.length>1?" · "+facts.length+" 项":"")));
  const body=node("div");
  body.append(node("p","只看本机已导入的活动。按北京时间计算，不推断睡眠、专注程度或真实性格。"));
  for(const fact of facts){
    const entry=node("article");
    entry.append(node("strong",names[fact.kind]),node("p",describe(fact)),node("small",rules[fact.kind]));
    if (fact.dates.length) {
      const links=node("div",undefined,"portrait-days");
      for(const iso of fact.dates){
        const day=node("a",Number(iso.slice(5,7))+" 月 "+Number(iso.slice(8))+" 日");
        day.href="/?day="+iso; day.setAttribute("aria-label","回看 "+iso);links.append(day);
      }
      entry.append(links);
    }
    body.append(entry);
  }
  body.append(node("small","多项符合时，按重访、游戏、创作、学习、深夜、清晨、新应用、长片段的顺序展示首项。当前月会随记录更新。"));
  list.append(body);section.append(list);
}

let observeSkin;
export function renderPortrait(root,data) {
  observeSkin?.disconnect();
  root.replaceChildren();
  const info=data.portrait;
  root.hidden=!info || !data.recorded_days;
  if(root.hidden)return;
  root.classList.toggle("gathering", !info.kind);
  if(!info.kind){
    const missing=[];
    if(info.missing_days)missing.push(info.missing_days+" 天的记录");
    if(info.missing_minutes)missing.push(duration(info.missing_minutes*60)+"的活动");
    root.append(node("strong","月度画像 · 记录还不够"),node("span","还差 "+missing.join("和")+"。至少记录 3 天、累计 3 小时才生成画像。"));
    return;
  }
  const title=names[info.kind], line=describe(info.facts[0]);
  const card=node("div",undefined,"portrait-card");
  const drawing=node("canvas",undefined,"portrait-pic");
  drawing.width=900;drawing.height=540;drawing.setAttribute("aria-hidden","true");
  const paint=()=>drawBadge(drawing,skinName(),info.kind);
  paint();observeSkin=new MutationObserver(paint);
  observeSkin.observe(document.documentElement,{attributes:true,attributeFilter:["data-style"]});
  const copy=node("div",undefined,"portrait-text");
  const tag=node("div",undefined,"portrait-tag");
  tag.append(node("span","本月画像"),node("span",data.month.replace("-"," / ")));
  copy.append(tag,node("h2",title),node("p",line));
  if(info.previous_kind){
    const prior=names[info.previous_kind];
    const back=node("a", info.previous_kind===info.kind ? "上月也是「"+prior+"」 ↗" : "上月画像 · "+prior+" ↗","portrait-previous");
    const d=new Date(data.start+"T00:00:00Z");d.setUTCDate(0);
    back.href="/review/month?month="+d.toISOString().slice(0,7);copy.append(back);
  }
  const actions=node("div",undefined,"portrait-actions");
  const save=node("button","保存画像卡片"), msg=node("small","仅含称号与活动统计");
  msg.setAttribute("role","status");save.type="button";
  save.onclick=()=>print(data,title,line,msg);
  actions.append(save,msg);card.append(drawing,copy,actions);
  root.append(card);addEvidence(root,info.facts);
}
