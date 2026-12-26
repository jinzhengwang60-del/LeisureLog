import {contextRequest, node, purposeLabels} from "./activity-context.js?v=4";
import {categoryLabels} from "./category-labels.js?v=1";

export function eventIds(item) {
  const sessions = item.kind === "group" ? item.sessions : [item];
  return [...new Set(sessions.flatMap(session => session.event_ids))];
}

function position(dialog, anchor) {
  const rect = anchor.getBoundingClientRect();
  const width = dialog.offsetWidth, height = dialog.offsetHeight;
  const left = Math.max(10, Math.min(rect.left, window.innerWidth - width - 10));
  const top = rect.bottom + height + 18 <= window.innerHeight
    ? rect.bottom + 8 : Math.max(10, rect.top - height - 8);
  dialog.style.left = left + "px";
  dialog.style.top = top + "px";
}

export function quickEditor(refresh) {
  const notice = document.getElementById("quick-notice");
  let timer, busy = false;

  function notify(message, changeId) {
    clearTimeout(timer);
    notice.replaceChildren(node("span", message));
    notice.hidden = false;
    if (changeId) {
      const undo = node("button", "撤销");
      undo.onclick = async () => {
        if (busy) return;
        clearTimeout(timer);
        busy = undo.disabled = true;
        undo.textContent = "撤销中…";
        try {
          await contextRequest("/api/activity-context/changes/" + changeId + "/undo", {method: "POST"});
          notify("已撤销用途修改");
          await refresh();
        } catch (error) { notify(error.message); }
        finally { busy = false; }
      };
      notice.append(undo);
    }
    timer = setTimeout(() => { notice.hidden = true; }, changeId ? 10000 : 4500);
  }

  return function open(anchor, ids, {category, purpose, title, pendingOnly = false}) {
    if (busy || document.querySelector(".quick-editor[open]")) return;
    if (!ids.length || ids.length > 1000) {
      notify("一次最多修改 1000 条记录，请展开片段或减少勾选数量。");
      return;
    }
    const typeEdit = category !== undefined;
    const dialog = node("dialog", undefined, "quick-editor");
    const heading = node("div", undefined, "quick-heading");
    const label = node("strong", (typeEdit ? "活动类型" : "用途") + " · " + title);
    label.id = "quick-heading";
    dialog.setAttribute("aria-labelledby", label.id);
    const close = node("button", "×");
    close.setAttribute("aria-label", "关闭");
    close.onclick = () => dialog.close();
    heading.append(label, close);
    const options = node("fieldset", undefined, "quick-options");
    const state = node("p", "", "quick-state");
    state.setAttribute("role", "status");
    for (const [key, text] of Object.entries(typeEdit ? categoryLabels : purposeLabels)) {
      if (key === "unknown") continue;
      const choice = node("button", text, (typeEdit ? "cat-" : "purpose-") + key);
      choice.setAttribute("aria-pressed", String(key === (typeEdit ? category : purpose)));
      choice.onclick = async () => {
        if (busy) return;
        busy = options.disabled = close.disabled = true;
        state.textContent = "正在保存…";
        position(dialog, anchor);
        const body = typeEdit
          ? {event_ids: ids, category: key, previous_category: category}
          : {event_ids: ids, purpose: key, pending_only: pendingOnly};
        try {
          const result = await contextRequest(typeEdit ? "/api/events/category" : "/api/events/context", {
            method: "PUT", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
          });
          dialog.close();
          notify((typeEdit ? "活动类型" : "用途") + "已改为「" + text + "」", result.change_id);
          await refresh();
        } catch (error) {
          state.textContent = error.message;
          options.disabled = close.disabled = false;
          position(dialog, anchor);
        } finally { busy = false; }
      };
      options.append(choice);
    }
    dialog.append(heading, options, state);
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    dialog.onclick = event => {
      if (event.target !== dialog || busy) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    };
    const resize = () => position(dialog, anchor);
    dialog.onclose = () => {
      window.removeEventListener("resize", resize);
      dialog.remove();
    };
    document.body.append(dialog);
    dialog.showModal();
    resize();
    window.addEventListener("resize", resize);
  };
}
