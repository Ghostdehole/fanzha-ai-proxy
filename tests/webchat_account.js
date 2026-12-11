(() => {
  // The headless DOM dump does not drive real animation frames. History UI tests
  // use the supported reduced-motion path; the streaming fixture tests pacing.
  const media = window.matchMedia.bind(window);
  window.matchMedia = query => query === "(prefers-reduced-motion: reduce)" ? {matches:true} : media(query);
  const items = ["Alpha", "Beta", "Gamma"].map((title, i) => ({id:"id-" + i, title, updated_at:"2026-10-01"}));
  const rows = [
    {id:"1-q",role:"user",content:"account question"},
    {id:"1-a",role:"assistant",content:"account reply",detail:"detailed reply"}
  ];
  const calls = [], deletes = [], pending = {};
  const failDelete = new Set(), retainDelete = new Set();
  let scope = "account-a", listFailure = false, delayNextPage = false, delayDetail = false, malformedList = false, sent;
  const json = value => Response.json(value);
  window.fetch = async (url, options) => {
    calls.push(url);
    if (url === "/usage") return json({data:{limit:20,remaining:3}});
    if (url === "/chat/history?page=1") {
      if (listFailure) return new Response(null,{status:503});
      if (malformedList) return json({scope,items:null,next_page:null});
      return json({scope,items:items.slice(0,2),next_page:items.length > 2 ? 2 : null});
    }
    if (url === "/chat/history?page=2") {
      if (delayNextPage) return new Promise(resolve => { pending.page = resolve; });
      return json({scope,items:items.slice(1),next_page:null});
    }
    if (options?.method === "DELETE") {
      const id = decodeURIComponent(url.split("/").pop());
      deletes.push({id, options});
      if (failDelete.has(id)) return new Response(null, {status:502});
      const index = items.findIndex(item => item.id === id);
      if (index !== -1 && !retainDelete.has(id)) items.splice(index, 1);
      return json({deleted:true, scope});
    }
    if (url === "/chat/history/id-0" && delayDetail) return new Promise(resolve => { pending.detail = resolve; });
    if (url.startsWith("/chat/history/id-")) {
      const messages = rows.map(row => ({...row,language:url.endsWith("0") ? "en" : "zh"}));
      return json({scope,messages:url.endsWith("2") ? [] : messages});
    }
    if (url === "/chat/session/completions") {
      sent = JSON.parse(options.body);
      return new Promise(resolve => { pending.finish = () => resolve(new Response(
        'data: {"choices":[{"delta":{"content":"follow-up answer"}}]}\n\ndata: [DONE]\n\n',
        {headers:{"X-Conversation-Handle":sent.conversation,"X-Conversation-Scope":scope}}
      )); });
    }
    throw new Error("Unexpected test request");
  };
  const tick = () => new Promise(resolve => setTimeout(resolve, 10));
  async function waitFor(fn, label) {
    for (let i = 0; i < 90; i++) { if (fn()) return; await tick(); }
    throw new Error(label);
  }
  function check(result, label) { if (!result) throw new Error(label); }
  document.addEventListener("DOMContentLoaded", async () => {
    const el = id => document.getElementById(id);
    const list = () => Array.from(el("accountList").querySelectorAll(".history-item"));
    const click = id => list().find(button => button.dataset.id === id).click();
    const entry = id => list().find(button => button.dataset.id === id)?.closest(".history-entry");
    const rightClick = id => entry(id).dispatchEvent(new MouseEvent("contextmenu", {bubbles:true,cancelable:true}));
    const menuDelete = id => entry(id).querySelector('[role="menuitem"]').click();
    const search = text => { el("findThread").value = text; el("findThread").dispatchEvent(new Event("input")); };
    try {
      await waitFor(() => list().length === 3, "pagination did not load all three unique conversations");
      check(!el("localTab") && !el("localHistory"), "a second local history is still present");
      check(!calls.some(url => url.startsWith("/chat/history/id-")), "listed conversations eagerly fetched bodies");
      el("findThread").value = "gamma";
      el("findThread").dispatchEvent(new Event("input"));
      check(list().length === 1 && list()[0].textContent.includes("Gamma"), "search missed a later page");
      el("findThread").value = "";
      el("findThread").dispatchEvent(new Event("input"));
      delayDetail = true;
      click("id-0");
      await waitFor(() => pending.detail, "slow detail did not start");
      click("id-1");
      await waitFor(() => el("log").textContent.includes("account reply"), "standard mode did not open the brief version");
      pending.detail(json({scope,messages:[{role:"assistant",content:"wrong conversation"}]}));
      await tick();
      check(el("conversationTitle").textContent === "Beta" && !el("log").textContent.includes("wrong conversation"), "late response crossed conversations");
      const buttons = el("log").querySelectorAll(".read-reply");
      const version = el("log").querySelector('[data-action="version"]');
      check(buttons.length === 1 && (version === buttons[0].nextElementSibling || version === buttons[0].previousElementSibling), "version and read controls were not adjacent");
      const briefKey = buttons[0].dataset.message, threadKey = buttons[0].dataset.conversation;
      check(version.textContent === "查看详细版" && !el("log").textContent.includes("detailed reply"), "wrong default version action");
      version.click();
      let read = el("log").querySelector(".read-reply");
      check(el("log").textContent.includes("detailed reply") && !el("log").textContent.includes("account reply") &&
        read.dataset.message !== briefKey && read.dataset.conversation === threadKey && version.textContent === "查看简版", "detailed text or audio identity incorrect");
      el("log").querySelector('[data-action="version"]').click();
      read = el("log").querySelector(".read-reply");
      check(el("log").textContent.includes("account reply") && read.dataset.message === briefKey && read.dataset.conversation === threadKey,
        "brief text or audio identity did not restore");
      const setModel = name => { el("model").value = name; el("model").dispatchEvent(new Event("change")); };
      const beforeSwitch = calls.length;
      for (const model of ["fanzha-ai-deep","fanzha-ai-en","fanzha-ai-en-deep","fanzha-ai"]) {
        setModel(model);
        check(el("log").textContent.includes(model.includes("-deep") ? "detailed reply" : "account reply"), "model did not switch existing version");
      }
      check(calls.length === beforeSwitch, "switching existing versions made a new request");
      delayDetail = false;
      click("id-0");
      await waitFor(() => el("conversationTitle").textContent === "Alpha", "English history not opened");
      const english = el("log").querySelector('[data-action="version"]');
      check(english.textContent === "Show detailed", "English brief action not translated");
      english.click();
      check(english.textContent === "Show brief", "English detailed action not translated");
      check(!JSON.stringify(localStorage).includes("account question"), "opening history persisted account contents");
      click("id-2");
      await waitFor(() => !el("accountEmpty").hidden, "empty official conversation looked like a blank new chat");
      click("id-1");
      await waitFor(() => el("conversationTitle").textContent === "Beta", "could not reopen original conversation");
      el("input").value = "follow up";
      el("send").click();
      await waitFor(() => sent, "follow-up was not sent");
      check(sent.conversation === "id-1" && sent.messages.map(m=>m.content).join("|") === "follow up", "follow-up did not use original handle and only latest input");
      check(sent.messages.every(m=>Object.keys(m).sort().join(",") === "content,role"), "account data escaped to completion request");
      rightClick("id-1");
      check(entry("id-1").querySelector(".history-more").disabled &&
        entry("id-1").querySelector('[role="menu"]').hidden, "active generation allowed context menu deletion");
      el("manageHistory").click();
      check(entry("id-1").querySelector("input").disabled, "active generation allowed batch deletion");
      el("manageHistory").click();
      pending.finish();
      await waitFor(() => el("stop").disabled, "follow-up never completed");
      delayNextPage = true;
      el("refreshHistory").click();
      await waitFor(() => pending.page, "second page not requested again");
      pending.page(json({scope:"different-account",items:[{id:"x",title:"other account"}],next_page:null}));
      await waitFor(() => !list().length && !el("log").textContent.includes("account question"), "account changed without clearing old list and transcript");
      delayNextPage = false;
      listFailure = true;
      el("refreshHistory").click();
      await waitFor(() => el("accountStatus").textContent.includes("失败"), "upstream failure indistinguishable from empty account");
      listFailure = false;
      el("refreshHistory").click();
      await waitFor(() => list().length === 3, "failed request did not recover");
      click("id-0");
      await waitFor(() => el("log").textContent.includes("account question"), "account transcript not loaded");
      scope = "account-b"; malformedList = true;
      el("refreshHistory").click();
      await waitFor(() => el("accountStatus").textContent.includes("失败"), "malformed account list was accepted");
      check(!list().length && !el("log").textContent.includes("account question"),
        "a malformed first page for another account kept the previous account's data");
      scope = "account-a"; malformedList = false;
      el("refreshHistory").click();
      await waitFor(() => list().length === 3, "original account list was not restored");

      delayNextPage = true; pending.page = null;
      el("refreshHistory").click();
      await waitFor(() => pending.page, "last page was not requested");
      pending.page(json({scope,items:items.slice(0,2),next_page:null}));
      await waitFor(() => el("accountStatus").textContent.includes("未加载完整"), "repeated last page claimed a complete list");
      check(entry("id-2"), "a repeated last page discarded previously known history");
      delayNextPage = false;

      // Identically titled conversations must remain distinct all the way to DELETE.
      items.push({id:"id-3",title:"Beta",updated_at:"2026-11-05"});
      el("refreshHistory").click();
      await waitFor(() => entry("id-3")?.querySelector(".history-more").disabled === false, "duplicate title missing");
      click("id-1");
      await waitFor(() => el("conversationTitle").textContent === "Beta", "verified delete test could not open its active transcript");
      const forgotten = [];
      const originalForget = window.chatVoice.forgetConversation;
      window.chatVoice.forgetConversation = id => { forgotten.push(id); originalForget(id); };
      rightClick("id-3");
      menuDelete("id-3");
      check(el("deleteDialog").open && deletes.length === 0, "right-click deleted before confirmation");
      el("cancelDelete").click();
      await tick();
      check(deletes.length === 0, "cancel sent a delete request");
      entry("id-3").querySelector(".history-item").dispatchEvent(new KeyboardEvent("keydown", {key:"F10",shiftKey:true,bubbles:true}));
      check(!entry("id-3").querySelector('[role="menu"]').hidden, "keyboard menu did not open");
      menuDelete("id-3");
      el("confirmDelete").click();
      await waitFor(() => !entry("id-3") && el("deleteStatus").textContent.includes("已确认移除 1"), "single delete never verified");
      check(entry("id-1") && deletes.length === 1 && deletes[0].id === "id-3", "wrong duplicate was deleted");
      check(deletes[0].options.headers["X-History-Action"] === "delete", "DELETE lacked its required intent header");

      el("manageHistory").click();
      search("beta");
      el("selectVisible").click();
      search("");
      entry("id-0").querySelector("input").click();
      el("deleteSelected").click();
      check(el("deleteNames").children.length === 2 && !el("deleteNames").textContent.includes("Gamma"), "batch confirmation did not match selected IDs");
      failDelete.add("id-1");
      el("confirmDelete").click();
      await waitFor(() => el("deleteStatus").textContent.includes("仍有 1 条"), "partial deletion incorrectly reported success");
      check(entry("id-2") && entry("id-1").querySelector("input").checked && !entry("id-0"), "partial deletion selected unrelated items");
      check(deletes.map(item=>item.id).join(",") === "id-3,id-1,id-0", "batch request set mismatch");
      failDelete.clear(); retainDelete.add("id-1");
      el("deleteSelected").click(); el("confirmDelete").click();
      await waitFor(() => el("deleteStatus").textContent.includes("已确认移除 0") && !el("deleteSelected").disabled, "200 response was trusted even though list retained the row");
      retainDelete.clear();
      listFailure = true;
      el("deleteSelected").click(); el("confirmDelete").click();
      await waitFor(() => el("deleteStatus").textContent.includes("尚未确认"), "failed official re-list counted as confirmed");
      const attempts = deletes.length;
      listFailure = false; el("refreshHistory").click();
      await waitFor(() => !entry("id-1") && el("deleteStatus").textContent.includes("已确认移除 1"), "refresh failed to reconcile pending deletion");
      check(deletes.length === attempts && entry("id-2"), "verification retried deletion or removed an unselected row");
      check(!el("log").textContent.includes("account question") && forgotten.join(",") ===
        "account:account-a:id-3,account:account-a:id-0,account:account-a:id-1", "verified deletes did not clear exactly their audio and current transcript");
      document.documentElement.dataset.accountTest = "passed";
    } catch (err) {
      document.documentElement.dataset.accountTest = "failed";
      document.body.append(err.message);
    }
  });
})();
