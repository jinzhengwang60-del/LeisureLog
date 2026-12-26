// The cover stays in this browser. Keep image bytes out of synchronous theme
// preferences, and use a single record so a failed replacement keeps the old photo.
const STORE = "covers";
const TYPES = ["image/jpeg", "image/png", "image/webp"];

export async function prepareCover(file) {
  if (!TYPES.includes(file.type)) throw new Error("请选择 JPG、PNG 或 WebP 图片。");
  if (!file.size || file.size > 20 * 1024 * 1024) throw new Error("请选择非空且不超过 20 MB 的图片。");
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) throw new Error("无法读取这张图片，请换一张试试。");
  try {
    const scale = Math.min(1, 3200 / bitmap.width, 2000 / bitmap.height);
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d");
    context.imageSmoothingQuality = "high";
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/webp", 0.9));
    if (!blob) throw new Error("图片处理失败，请换一张试试。");
    return {blob, position: 50};
  } finally { bitmap.close(); }
}

// No argument reads the current record. Null restores the built-in artwork.
function storeCover(value) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("leisurelog-appearance", 1);
    open.onupgradeneeded = () => open.result.createObjectStore(STORE);
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const db = open.result;
      try {
        const tx = db.transaction(STORE, value === undefined ? "readonly" : "readwrite");
        const store = tx.objectStore(STORE);
        const request = value === undefined ? store.get("sunny")
          : value === null ? store.delete("sunny") : store.put(value, "sunny");
        tx.oncomplete = () => resolve(request.result);
        tx.onabort = () => reject(tx.error);
      } catch (error) { reject(error); }
      finally { db.close(); }
    };
  });
}

export function mountCover(panel, storage = storeCover) {
  const root = document.documentElement;
  const pick = panel.querySelector("[data-pick]");
  const reset = panel.querySelector("[data-reset]");
  const file = panel.querySelector("input[type=file]");
  const slider = panel.querySelector("input[type=range]");
  const position = panel.querySelector(".cover-position");
  const status = panel.querySelector(".cover-status");
  let current = null, url = "", loaded = false, busy = false;

  function align(value) {
    root.style.setProperty("--cover-position", value + "%");
  }

  function show(record) {
    if (record && (!(record.blob instanceof Blob) || !TYPES.includes(record.blob.type))) {
      throw new Error("Invalid cover");
    }
    if (record?.blob !== current?.blob) {
      const previous = url;
      url = record ? URL.createObjectURL(record.blob) : "";
      if (url) root.style.setProperty("--cover-image", 'url("' + url + '")');
      else root.style.removeProperty("--cover-image");
      if (previous) URL.revokeObjectURL(previous);
    }
    current = record;
    root.toggleAttribute("data-custom-cover", Boolean(record));
    pick.textContent = record ? "更换图片" : "选择图片";
    position.hidden = reset.hidden = !record;
    slider.value = record?.position ?? 50;
    align(slider.value);
  }

  function lock(value) {
    busy = pick.disabled = reset.disabled = slider.disabled = value;
  }

  async function read() {
    if (busy) return;
    lock(true);
    try {
      show(await storage() ?? null);
      status.textContent = "";
      loaded = true;
    } catch {
      status.textContent = "无法读取本地封面，请检查浏览器的存储权限。";
    } finally { lock(false); }
  }

  async function save(record) {
    try {
      await storage(record);
      show(record);
      loaded = true;
      status.textContent = record ? "封面已保存" : "已恢复默认封面";
      try { localStorage.setItem("leisurelog:cover-changed", String(Date.now())); }
      catch { /* Cross-tab notification is optional. */ }
    } catch {
      show(current);
      status.textContent = "保存失败，原封面已保留。请检查浏览器存储空间。";
    }
  }

  pick.onclick = () => file.click();
  file.onchange = async () => {
    const selected = file.files[0];
    file.value = "";
    if (!selected || busy) return;
    lock(true);
    status.textContent = "正在处理图片…";
    try { await save(await prepareCover(selected)); }
    catch (error) { status.textContent = error.message || "图片处理失败，请换一张试试。"; }
    finally { lock(false); }
  };
  reset.onclick = async () => {
    lock(true);
    try { await save(null); } finally { lock(false); }
  };
  slider.oninput = () => align(slider.value);
  slider.onchange = async () => {
    if (!current || busy) return;
    lock(true);
    try { await save({...current, position: Number(slider.value)}); }
    finally { lock(false); }
  };
  window.addEventListener("storage", event => {
    if (event.key === "leisurelog:cover-changed" || event.key === null) {
      loaded = false;
      if (!panel.hidden) read();
    }
  });
  return active => {
    panel.hidden = !active;
    if (active) {
      // The weekly heading and daily activity banner have different proportions.
      const banner = document.querySelector(".day-head, .heading");
      if (banner?.offsetHeight && banner.offsetWidth) {
        const ratio = banner.offsetWidth / banner.offsetHeight;
        panel.querySelector(".cover-preview").style.aspectRatio = Math.max(2, Math.min(7, ratio));
      }
    }
    if (active && !loaded) return read();
  };
}
