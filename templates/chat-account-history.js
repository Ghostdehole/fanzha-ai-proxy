"use strict";
// The official list is paged. Transcripts are fetched only when opened, and stay in this page.
window.createAccountHistory = function ({ current, open, leave, error }) {
  const byId = id => document.getElementById(id);
  const list = byId("accountList"), status = byId("accountStatus"), count = byId("accountCount");
  const query = byId("findThread");
  const dates = new Intl.DateTimeFormat("zh-CN", {month:"numeric", day:"numeric"});
  let items = new Map(), scope = "", listJob, detailJob, loadingId, state = "loading";
  const selection = new Set(), dialog = byId("deleteDialog"), notice = byId("deleteStatus");
  const manage = byId("manageHistory"), all = byId("selectVisible"), remove = byId("deleteSelected");
  let managing = false, menuId = null, confirmation, deleting, verification;

  async function json(url, job) {
    const response = await fetch(url, {headers: {Accept:"application/json"}, cache:"no-store", signal:job.signal});
    if (!response.ok) throw Object.assign(new Error(), {status:response.status});
    return response.json();
  }

  function markSelection() {
    for (const button of list.querySelectorAll(".history-item")) {
      const id = button.dataset.id;
      button.setAttribute("aria-current", String(id === current()?.remoteId));
      button.setAttribute("aria-busy", String(id === loadingId));
      const action = button.closest(".history-entry").querySelector("input,.history-more");
      if (action) action.disabled = Boolean(deleting || verification || state !== "ready" || isGenerating(id));
    }
    updateControls();
  }

  function isGenerating(id) { const active = current(); return active?.busy && active.remoteId === id; }
  function isDeleting(id) { return Boolean(verification?.ids.includes(id)); }

  function updateControls() {
    const checks = list.querySelectorAll("input[type=checkbox]:enabled");
    const checked = Array.from(checks).filter(box => box.checked).length;
    const locked = Boolean(deleting || verification || state !== "ready");
    byId("historySelection").hidden = !managing;
    manage.setAttribute("aria-pressed", String(managing));
    manage.textContent = managing ? "完成" : "管理";
    manage.disabled = Boolean(deleting || verification);
    byId("refreshHistory").disabled = Boolean(deleting);
    all.checked = Boolean(checks.length && checked === checks.length);
    all.indeterminate = checked > 0 && checked < checks.length;
    all.disabled = locked || !checks.length;
    remove.textContent = selection.size ? "删除所选（" + selection.size + "）" : "删除所选";
    remove.disabled = !selection.size || locked || [...selection].some(isGenerating);
    byId("confirmDelete").disabled = locked || Boolean(confirmation?.ids.some(isGenerating));
  }

  function toggleMenu(id, focus = false) {
    menuId = id;
    for (const row of list.children) {
      const menu = row.querySelector('[role="menu"]');
      if (!menu) continue;
      const visible = row.dataset.id === id;
      menu.hidden = !visible;
      row.querySelector(".history-more").setAttribute("aria-expanded", String(visible));
      if (visible && focus) menu.firstElementChild.focus();
    }
  }

  function toggleItem(id, on) {
    if (on) selection.add(id);
    else selection.delete(id);
    updateControls();
  }

  function render() {
    const needle = query.value.trim().toLocaleLowerCase();
    const fragment = document.createDocumentFragment();
    const activeElement = document.activeElement;
    const focusedId = activeElement?.closest(".history-entry")?.dataset.id;
    let refocus;
    for (const item of items.values()) {
      const label = item.title || "未命名对话";
      if (needle && !label.toLocaleLowerCase().includes(needle)) continue;
      const row = document.createElement("div");
      row.className = "history-entry";
      row.dataset.id = item.id;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "history-item";
      button.title = label;
      button.dataset.id = item.id;
      const name = document.createElement("span");
      name.className = "history-title";
      name.textContent = label;
      button.append(name);
      const date = new Date(item.updated_at || "");
      if (Number.isFinite(date.valueOf())) {
        const time = document.createElement("time");
        time.className = "history-date";
        time.dateTime = date.toISOString();
        time.textContent = dates.format(date);
        button.append(time);
      }
      row.append(button);
      if (managing) {
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = selection.has(item.id);
        box.disabled = Boolean(deleting || verification || state !== "ready");
        box.setAttribute("aria-label", "选择「" + label + "」");
        box.addEventListener("change", () => toggleItem(item.id, box.checked));
        row.prepend(box);
        button.addEventListener("click", () => box.click());
      } else {
        button.addEventListener("click", () => openItem(item));
        const more = document.createElement("button"), menu = document.createElement("div");
        more.type = "button";
        more.className = "history-more";
        more.textContent = "⋯";
        more.setAttribute("aria-label", "「" + label + "」的操作");
        more.setAttribute("aria-haspopup", "menu");
        more.setAttribute("aria-expanded", String(menuId === item.id));
        more.disabled = Boolean(deleting || verification || state !== "ready");
        more.addEventListener("click", () => toggleMenu(menuId === item.id ? null : item.id, true));
        menu.className = "history-menu";
        menu.setAttribute("role", "menu");
        menu.setAttribute("aria-label", "对话操作");
        menu.hidden = menuId !== item.id;
        const action = document.createElement("button");
        action.type = "button";
        action.className = "danger-action";
        action.setAttribute("role", "menuitem");
        action.textContent = "删除对话";
        action.addEventListener("click", () => askDelete([item.id]));
        menu.append(action);
        row.append(more, menu);
        row.addEventListener("contextmenu", e => {
          if (more.disabled) return;
          e.preventDefault();
          toggleMenu(item.id, true);
        });
        row.addEventListener("keydown", e => {
          if (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10")) {
            e.preventDefault();
            if (!more.disabled) toggleMenu(item.id, true);
          } else if (e.key === "Escape" && menuId === item.id) {
            e.stopPropagation();
            toggleMenu(null);
            more.focus();
          }
        });
      }
      if (focusedId === item.id) refocus = row.querySelector("." + (activeElement.classList.contains("history-more") ? "history-more" : "history-item"));
      fragment.append(row);
    }
    list.replaceChildren(fragment);
    refocus?.focus({preventScroll:true});
    updateStatus();
  }

  function updateStatus() {
    markSelection();
    count.textContent = state === "ready" || items.size ? String(items.size) : "";
    if (state === "failure") status.textContent = items.size ? "列表未加载完整，请刷新重试。" : "对话列表加载失败，请刷新重试。";
    else if (state === "loading") status.textContent = items.size ? "正在加载更多对话…" : "正在加载…";
    else if (loadingId) status.textContent = "正在打开对话…";
    else if (!items.size) status.textContent = "还没有历史对话。";
    else status.textContent = list.childElementCount ? "" : "没有匹配的对话";
  }

  function askDelete(ids) {
    if (deleting || verification || state !== "ready" || !ids.length || ids.some(id => !items.has(id))) return;
    if (ids.some(isGenerating)) { notice.textContent = "此对话仍在生成回复，请停止或完成后再删除。"; return; }
    confirmation = {scope, ids};
    const names = ids.map(id => {
      const entry = document.createElement("li"), item = items.get(id);
      const when = new Date(item.updated_at || "");
      entry.textContent = (item.title || "未命名对话") + (Number.isFinite(when.valueOf()) ? " · " + when.toLocaleString("zh-CN") : "");
      return entry;
    });
    byId("deleteNames").replaceChildren(...names);
    byId("deleteHeading").textContent = "删除这 " + ids.length + " 条对话？";
    toggleMenu(null);
    dialog.showModal();
    byId("cancelDelete").focus();
  }

  function changeOwner(owner) {
    if (scope) window.chatVoice?.clearAudio?.();
    cancelOpen();
    if (current()?.remoteId && current().scope !== owner) leave();
    if (dialog.open) dialog.close();
    confirmation = null;
    selection.clear();
    managing = false;
    menuId = null;
    if (verification) notice.textContent = "账户已切换，无法核对原账户的删除结果。";
    else notice.textContent = "";
    verification = null;
    scope = owner;
  }

  function verifyRemoval() {
    if (!verification || verification.scope !== scope) return;
    const remaining = verification.ids.filter(id => items.has(id));
    const gone = verification.ids.length - remaining.length;
    for (const id of verification.ids) {
      if (items.has(id)) continue;
      window.chatVoice?.forgetConversation?.("account:" + scope + ":" + id);
      if (loadingId === id) cancelOpen();
      if (current()?.remoteId === id) leave();
    }
    selection.clear();
    remaining.forEach(id => selection.add(id));
    managing = Boolean(remaining.length);
    notice.textContent = "已确认移除 " + gone + " 条对话。" + (remaining.length ? "仍有 " + remaining.length + " 条在账户中，可重试删除所选。" : "");
    verification = null;
  }

  async function deleteConfirmed() {
    const batch = confirmation;
    if (!batch || deleting || verification || state !== "ready" || scope !== batch.scope || batch.ids.some(isGenerating)) return;
    if (batch.ids.some(id => !items.has(id))) {
      dialog.close();
      notice.textContent = "账户列表已变化，请重新选择。";
      return;
    }
    dialog.close();
    const job = deleting = new AbortController();
    verification = batch;
    render();
    for (const [i, id] of batch.ids.entries()) {
      if (job.signal.aborted) return;
      if (isGenerating(id)) continue;
      notice.textContent = "正在删除 " + (i + 1) + " / " + batch.ids.length + "…";
      try {
        const response = await fetch("/chat/history/" + encodeURIComponent(id), {
          method:"DELETE", mode:"same-origin", credentials:"same-origin", cache:"no-store", signal:job.signal,
          headers:{Accept:"application/json","X-History-Action":"delete"}
        });
        if (response.status === 401 || response.status === 403) break;
      } catch { if (job.signal.aborted) return; }
    }
    if (deleting !== job) return;
    deleting = null;
    notice.textContent = "正在向官方账户核对删除结果…";
    await refresh();
  }

  function cancelOpen() {
    if (!detailJob) return;
    detailJob.abort();
    detailJob = null;
    loadingId = null;
    updateStatus();
  }

  async function openItem(item) {
    if (menuId) toggleMenu(null);
    if (isDeleting(item.id)) { notice.textContent = "正在核对这条对话的删除结果。"; return; }
    if (isGenerating(item.id)) return;
    cancelOpen();
    const job = detailJob = new AbortController();
    const owner = scope;
    loadingId = item.id;
    updateStatus();
    try {
      const data = await json("/chat/history/" + encodeURIComponent(item.id), job);
      if (job !== detailJob || owner !== scope || (state === "ready" && !items.has(item.id))) return;
      if (data.scope !== owner || !Array.isArray(data.messages)) throw new Error();
      detailJob = null;
      loadingId = null;
      open(item, data.messages, owner);
    } catch (err) {
      if (detailJob !== job) return;
      if ([401,403,404].includes(err.status)) {
        if (current()?.remoteId === item.id) leave();
        refresh();
      }
      error("未能打开账户对话，请刷新列表后重试。");
    } finally {
      if (detailJob === job) { detailJob = null; loadingId = null; }
      updateStatus();
    }
  }

  async function refresh() {
    if (deleting) return;
    listJob?.abort();
    const job = listJob = new AbortController();
    const seen = new Map();
    let page = 1, owner, progressive = !items.size;
    state = "loading";
    render();
    try {
      while (page !== null) {
        const data = await json("/chat/history?page=" + page, job);
        if (listJob !== job) return;
        if (typeof data.scope !== "string" || !data.scope || !Array.isArray(data.items)) throw new Error();
        if (owner !== undefined && owner !== data.scope) {
          changeOwner("");
          items = new Map();
          throw new Error();
        }
        owner = data.scope;
        if (owner !== scope) { changeOwner(owner); progressive = true; }
        const previousCount = seen.size;
        for (const item of data.items) {
          if (typeof item?.id !== "string" || !item.id || typeof item.title !== "string") throw new Error();
          seen.set(item.id, item);
        }
        if (progressive) { items = seen; render(); }
        const next = data.next_page;
        // An official page containing only soft-deleted rows may be empty and still have a successor.
        if (next !== null && (!Number.isSafeInteger(next) || next <= page ||
            (data.items.length > 0 && previousCount === seen.size))) throw new Error();
        page = next;
      }
      if (!progressive) {
        for (const id of items.keys()) {
          if (!seen.has(id) && !verification?.ids.includes(id))
            window.chatVoice?.forgetConversation?.("account:" + scope + ":" + id);
        }
      }
      items = seen;
      state = "ready";
      for (const id of selection) { if (!items.has(id)) selection.delete(id); }
      verifyRemoval();
      const active = current();
      if (active?.remoteId && active.scope === scope && items.has(active.remoteId)) active.fromHistory = true;
      if (active?.fromHistory && !active.busy && active.remoteId && !items.has(active.remoteId)) leave();
    } catch (err) {
      if (listJob !== job) return;
      state = "failure";
      if ([401,403].includes(err.status)) {
        changeOwner("");
        items = new Map();
      }
      if (verification) notice.textContent = "尚未确认删除结果，请刷新对话列表重新核对。";
    } finally {
      if (listJob === job) { listJob = null; render(); }
    }
  }

  manage.addEventListener("click", () => {
    managing = !managing;
    selection.clear();
    menuId = null;
    render();
  });
  all.addEventListener("change", () => {
    const checked = all.checked;
    for (const box of list.querySelectorAll("input[type=checkbox]:enabled")) {
      box.checked = checked;
      const id = box.closest(".history-entry").dataset.id;
      if (checked) selection.add(id);
      else selection.delete(id);
    }
    updateControls();
  });
  remove.addEventListener("click", () => askDelete([...selection]));
  byId("confirmDelete").addEventListener("click", deleteConfirmed);
  byId("cancelDelete").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    if (confirmation && !deleting && !verification) {
      const row = [...list.children].find(entry => entry.dataset.id === confirmation.ids[0]);
      (managing ? remove : row?.querySelector(".history-more"))?.focus();
    }
    confirmation = null;
    byId("deleteNames").replaceChildren();
  });
  dialog.addEventListener("keydown", event => { if (event.key === "Escape") event.stopPropagation(); });
  document.addEventListener("pointerdown", event => {
    if (menuId && event.target.closest(".history-entry")?.dataset.id !== menuId) toggleMenu(null);
  });
  list.addEventListener("focusout", event => {
    if (menuId && event.relatedTarget && event.relatedTarget.closest(".history-entry")?.dataset.id !== menuId) toggleMenu(null);
  });
  byId("refreshHistory").addEventListener("click", refresh);
  query.addEventListener("input", () => { menuId = null; render(); });
  window.addEventListener("pagehide", () => {
    if (dialog.open) dialog.close();
    listJob?.abort(); listJob = null;
    deleting?.abort(); deleting = null;
    cancelOpen();
  });
  return {refresh, cancelOpen, markSelection, isDeleting};
};
