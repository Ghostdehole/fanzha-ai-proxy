// The real app runs against an in-memory official account. No browser profile or upstream credentials are used.
(() => {
  "use strict";
  const scope = "test-account";
  const existing = "official-conversation";
  const items = new Map([[existing, {id:existing, title:"Official conversation", updated_at:"2026-01-01"}]]);
  const officialMessages = [
    {id:"q1", role:"user", content:"earlier official question"},
    {id:"a1", role:"assistant", content:"earlier official answer"}
  ];
  const sessions = [], quotaCalls = [], frames = new Map(), encoder = new TextEncoder();
  let frameId = 0, time = 0;
  let quota = () => Response.json({data:{remaining:2, limit:3}});
  window.requestAnimationFrame = callback => { frames.set(++frameId, callback); return frameId; };
  window.cancelAnimationFrame = id => frames.delete(id);
  function stepFrame() {
    time += 16;
    for (const [id, callback] of [...frames]) {
      frames.delete(id);
      callback(time);
    }
  }
  const matchMedia = window.matchMedia.bind(window);
  window.matchMedia = query => query.includes("prefers-reduced-motion") ? {matches:false} : matchMedia(query);
  window.fetch = async (url, options) => {
    if (url === "/usage") { quotaCalls.push(options); return quota(); }
    if (url === "/chat/history?page=1") return Response.json({scope, items:[...items.values()], next_page:null});
    if (url === "/chat/history/" + existing) return Response.json({scope, messages:officialMessages});
    if (url !== "/chat/session/completions") throw new Error("Unexpected test request " + url);
    const body = JSON.parse(options.body);
    const handle = body.conversation || "created-" + sessions.length;
    const entry = {body, handle, signal:options.signal};
    sessions.push(entry);
    if (!items.has(handle)) items.set(handle, {id:handle, title:body.messages[0].content, updated_at:"2026-01-02"});
    return new Response(new ReadableStream({
      start(controller) { entry.stream = controller; },
      cancel() { entry.cancelled = true; }
    }), {headers:{"Content-Type":"text/event-stream", "X-Conversation-Handle":handle, "X-Conversation-Scope":scope}});
  };

  const obsolete = [
    "fanzha.chat.v2", "fanzha.chat.v3.active", "fanzha.chat.v3.thread.some-id",
    "fanzha.chat.v3.turn.some-id.1", "fanzha.chat.v3.model.some-id"
  ];
  const retained = {
    "fanzha.theme":"light", "fanzha.readAloud":'{"mode":"manual","voice":"model"}',
    "fanzha.usage.language":"en", "fanzha.chat.v20":"unrelated",
    "fanzha.chat.v3.active-child":"another key", "example.preference":"keep"
  };
  for (const key of obsolete) localStorage.setItem(key, "legacy private transcript");
  for (const [key, value] of Object.entries(retained)) localStorage.setItem(key, value);

  const tick = () => new Promise(resolve => setTimeout(resolve, 1));
  function check(ok, reason) { if (!ok) throw new Error(reason); }
  async function until(predicate, reason) {
    for (let i = 0; i < 80; i++) {
      if (predicate()) return;
      await tick();
    }
    throw new Error(reason);
  }
  function write(entry, value) { entry.stream.enqueue(encoder.encode(value)); }
  function delta(text) { return JSON.stringify({choices:[{delta:{content:text}}]}); }
  function checkTurn(entry, text, conversation) {
    check(entry.body.messages.length === 1 && entry.body.messages[0].role === "user" &&
      entry.body.messages[0].content === text, "web request included the wrong question or sent previous turns");
    check((entry.body.conversation ?? null) === conversation, "web request did not target the selected official conversation");
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const el = id => document.getElementById(id);
    const log = el("log"), quotaText = () => el("quotaValue").textContent;
    async function send(text) {
      const count = sessions.length;
      el("input").value = text;
      el("input").dispatchEvent(new Event("input", {bubbles:true}));
      el("send").click();
      await until(() => sessions.length === count + 1, "chat request did not start for " + text);
      await tick();
      return sessions[count];
    }
    try {
      await until(() => quotaText() === "剩余提问 2 次", "initial quota query failed");
      for (const key of obsolete) check(localStorage.getItem(key) === null, "legacy transcript key retained: " + key);
      for (const [key, value] of Object.entries(retained)) check(localStorage.getItem(key) === value, "unrelated key removed: " + key);
      check(!log.textContent.includes("legacy private transcript"), "old browser transcript was displayed");
      check(quotaCalls[0].cache === "no-store" && quotaCalls[0].headers.Accept === "application/json" &&
        el("quota").getAttribute("href") === "/usage" && el("quota").target === "_blank", "quota link or request settings incorrect");
      let lateQuota;
      quota = () => new Promise(resolve => { lateQuota = resolve; });
      window.dispatchEvent(new PageTransitionEvent("pageshow", {persisted:true}));
      await until(() => typeof lateQuota === "function", "returning to the page did not refresh quota");
      quota = () => Response.json({data:{remaining:4, limit:3}});
      Object.defineProperty(document, "hidden", {configurable:true, value:false});
      document.dispatchEvent(new Event("visibilitychange"));
      delete document.hidden;
      await until(() => quotaText() === "额度暂不可用", "invalid quota shown as an actual limit");
      lateQuota(Response.json({data:{remaining:3, limit:3}}));
      await tick();
      check(quotaText() === "额度暂不可用", "stale quota replaced latest result");
      quota = () => Response.json({data:{remaining:1, limit:3}});

      const suggestion = document.querySelector(".chip[data-q]");
      suggestion.click();
      await until(() => sessions.length === 1, "welcome suggestion did not send a question");
      const first = sessions[0];
      checkTurn(first, suggestion.dataset.q, null);
      write(first, "data:" + delta("old stream") + "\r\n\r\n");
      await tick();
      el("newChat").click();
      check(first.signal.aborted && !el("send").disabled && !log.children.length, "new chat did not detach the old stream");
      await until(() => quotaText() === "剩余提问 1 次", "interrupted request did not query quota");
      const second = await send("second question");
      checkTurn(second, "second question", null);
      check(first.handle !== second.handle, "two new conversations reused an account handle");
      if (!first.cancelled) write(first, "data:" + delta("late discarded text") + "\n\n");
      await tick();
      check(!log.textContent.includes("late discarded text") && el("send").disabled && !el("stop").disabled,
        "late text or finalization in the previous thread changed the active chat");

      const answer = "你好🙂\n**建议**\n- 联系客服\n> 保存记录\n" + String.fromCharCode(96) + "code" +
        String.fromCharCode(96) + "\n<b>literal</b>\n" + "继续核实。".repeat(25);
      const wire = "\ufeff: comment\r\n\r\ndata:{\"choices\":\r\ndata:" + JSON.stringify([{delta:{content:answer}}]) + "}\r\n\r\n";
      for (const byte of encoder.encode(wire)) second.stream.enqueue(Uint8Array.of(byte));
      await tick();
      stepFrame();
      const preview = log.querySelector(".bot .md");
      const node = preview.firstChild;
      check(node.nodeType === Node.TEXT_NODE && preview.textContent.length > 0 && preview.textContent.length < answer.length,
        "large UTF-8 delta was not revealed in incremental frames");
      stepFrame();
      check(preview.firstChild === node, "stream replaced its text node on the next frame");
      quota = () => Response.json({data:{remaining:0, limit:3}});
      write(second, "data:[DONE]\r\r");
      await until(() => quotaText() === "剩余提问 0 次", "completed request lost zero remaining quota");
      for (let i = 0; i < 160 && frames.size; i++) stepFrame();
      check(second.cancelled && !el("send").disabled && preview.textContent.includes("你好🙂"), "complete UTF-8 response lost");
      check(preview.querySelector("strong")?.textContent === "建议" && preview.querySelector("blockquote") &&
        preview.querySelector("li") && preview.querySelector("code") && !preview.querySelector("b"), "Markdown completion or escaping failed");
      check(log.querySelector('[data-action="speak"]')?.closest(".meta").hidden === false, "reply actions unavailable");
      const follow = await send("same-session follow-up");
      checkTurn(follow, "same-session follow-up", second.handle);
      write(follow, "data:" + delta("text buffered before stop") + "\n\n");
      await tick();
      el("stop").click();
      check(follow.signal.aborted && !el("send").disabled && log.textContent.includes("text buffered before stop"),
        "explicit Stop lost an unpainted delta or left the send button busy");

      const existingButton = () => el("accountList").querySelector('button.history-item[data-id="' + existing + '"]');
      await until(existingButton, "official history did not appear");
      existingButton().click();
      await until(() => log.textContent.includes("earlier official answer"), "official conversation detail was not loaded");
      const failure = await send("continue existing conversation");
      checkTurn(failure, "continue existing conversation", existing);
      quota = () => new Response(null, {status:503});
      write(failure, "data:" + delta("prefix before error") + "\n\ndata:{\"error\":{\"message\":\"fixture error\"}}\n\n");
      await until(() => quotaText() === "额度暂不可用", "stream error did not update unavailable quota");
      check(log.textContent.includes("prefix before error") && el("err").textContent.includes("fixture error") &&
        !el("err").hidden && !el("send").disabled, "stream error lost partial text or left the UI busy");
      const cut = await send("early end");
      checkTurn(cut, "early end", existing);
      write(cut, "data:" + delta("data before EOF"));
      cut.stream.close();
      await until(() => el("err").textContent.includes("提前结束"), "truncated stream was treated as complete");
      check(log.textContent.includes("data before EOF"), "early EOF lost final partial answer");
      check([...log.querySelectorAll('[data-action="version"]')].every(button => button.hidden),
        "single-version responses showed an empty version switcher");
      check(!JSON.stringify(localStorage).includes("earlier official answer") &&
        !JSON.stringify(localStorage).includes("data before EOF") && obsolete.every(key => localStorage.getItem(key) === null),
        "chat contents were written back to browser storage");

      el("newChat").click();
      const setModel = name => { el("model").value = name; el("model").dispatchEvent(new Event("change")); };
      setModel("fanzha-ai-deep");
      const deep = await send("两种答案");
      checkTurn(deep, "两种答案", null);
      const brief = "请独立核实。", detailed = "请用已知的官方联系方式独立核实。";
      write(deep, "data:" + JSON.stringify({brief_reply:brief}) + "\n\ndata:" + delta(detailed) + "\n\ndata:[DONE]\n\n");
      await until(() => { stepFrame(); return !el("send").disabled; }, "deep response never completed");
      const bot = log.querySelector(".bot"), md = bot.querySelector(".md");
      const version = bot.querySelector('[data-action="version"]'), read = bot.querySelector('[data-action="speak"]');
      const copy = [...bot.querySelectorAll("button")].find(button => button.textContent === "复制");
      check(log.querySelectorAll(".bot").length === 1 && md.textContent === detailed && !version.hidden && copy,
        "deep stream should show a single detailed answer with a version switcher");
      let spoken, copied;
      window.chatVoice.speak = (button, text) => { spoken = {message:button.dataset.message, text}; };
      Object.defineProperty(navigator, "clipboard", {configurable:true, value:{writeText:async text => { copied = text; }}});
      const beforeSwitch = sessions.length;
      read.click();
      const detailedId = spoken.message;
      check(spoken.text === detailed, "narration did not follow the displayed detailed answer");
      version.click();
      read.click();
      copy.click();
      check(md.textContent === brief && copied === brief && spoken.text === brief && spoken.message !== detailedId,
        "brief display, copy or narration reused the detailed variant");
      setModel("fanzha-ai-en-deep");
      check(md.textContent === detailed, "deep model did not select the available detailed answer");
      setModel("fanzha-ai-en");
      check(md.textContent === brief && sessions.length === beforeSwitch, "version or model switch made another chat request");
      document.documentElement.dataset.historyTest = "passed";
    } catch (error) {
      document.documentElement.dataset.historyTest = "failed";
      document.body.append(error.stack || error.message);
    }
  });
})();
