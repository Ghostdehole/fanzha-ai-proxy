(() => {
  "use strict";

  const byId = id => document.getElementById(id);
  const log = byId("log"), empty = byId("empty"), main = byId("main");
  const input = byId("input"), sendButton = byId("send"), stopButton = byId("stop");
  const model = byId("model"), errorBox = byId("err"), quotaValue = byId("quotaValue");
  // Associate a rendered answer with its turn without adding a field to API messages.
  const answerTurn = Symbol("answerTurn");
  const defaultModel = model.value;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let active, request = null, errorTimer;
  let quotaRequest = null, leavingPage = false;
  const welcomes = [
    ["有什么想核实的？", "贴一条可疑消息，或说说你遇到的情况。"],
    ["那通电话，哪里不对劲？", "从对方自称是谁、让你做什么说起。"],
    ["先替这条链接把把关", "说说链接从哪里来。核实之前，可以先不点开。"],
    ["这个“客服”说了什么？", "是要帮你退款，还是让你先付一笔钱？"],
    ["有人催你马上转账？", "把对方催促你的那句话贴过来，我们一起看看。"],
    ["这份兼职靠谱吗？", "聊聊工作内容、结算方式，还有对方要你先做的事。"],
    ["这笔退款要怎么拿？", "说说卖家让你在哪里操作，有没有要求离开购物平台。"],
    ["熟人借钱，也能多问一句", "对方是用平常的号码联系你的吗？"],
    ["中奖消息从哪儿来？", "说说奖品是什么，以及领奖之前对方提出了什么条件。"],
    ["包裹没到，理赔先到了？", "对方提到了哪个订单，又让你如何领取赔款？"],
    ["这段聊天值得再看一眼", "挑出最让你犹豫的一句，从那里聊起。"],
    ["“保证收益”，怎么算的？", "说说对方承诺的回报，以及钱要转到哪里。"],
    ["刚刚是谁在催你？", "是陌生来电、群里的管理员，还是突然私聊的熟人？"],
    ["对方为什么要共享屏幕？", "讲讲对方给的理由和当时让你打开的应用。"],
    ["从一条短信开始", "隐去姓名和号码，留下你想核实的那段话。"],
    ["这份录取通知可信吗？", "对方让你怎样报到，有没有另外收取费用？"],
    ["付款前，还有哪里没弄清？", "把交易经过说一遍，尤其是临时改变的步骤。"],
    ["“换个地方聊”是为什么？", "说说你们原本在哪个平台，对方又让你去哪里。"],
    ["遇到了像真的假消息？", "把让你觉得可信和让你起疑的地方各说一个。"],
    ["票还没买到，就要交押金？", "是抢票、转票还是退票？我们从交易方式看起。"],
    ["这条通知真的来自学校？", "说说通知发布在哪里、由谁发出，以及收款方式。"],
    ["贷款怎么还要先交钱？", "对方把这笔钱叫作什么，又承诺什么时候退还？"],
    ["有人说你的账号出问题了？", "说说你先收到的是平台内提醒，还是站外消息。"],
    ["给家人讲清一个骗局", "把他们收到的说法告诉我，我们一起想想怎么解释。"],
    ["这笔游戏交易怎么走？", "是买装备、卖账号，还是有人让你交解冻费？"],
    ["交押金之前，聊聊这套房", "你见过房子和出租人了吗？对方希望怎么收款？"],
    ["先听听事情的经过", "从第一次联系说起，中间让你改变主意的那一步也很重要。"],
    ["这个二维码用来做什么？", "说说它贴在哪里，或是谁把它发给你的。"],
    ["有人让你替他保密？", "对方不希望你告诉谁，又是怎么解释的？"],
    ["想练练识别诈骗的眼力？", "挑一个你常遇到的场景，我们可以从一个例子开始。"],
    ["那句“只差最后一步”", "说说前面已经做了什么，以及对方接下来还要什么。"]
  ];
  let welcomeOrder;

  function nextWelcome() {
    // Only numeric positions are stored. They keep the cycle intact across visits.
    const key = "fanzha.welcome.v1";
    try {
      const saved = localStorage.getItem(key);
      if (saved && saved.length <= 256) welcomeOrder = JSON.parse(saved) || welcomeOrder;
    } catch {}
    const valid = n => Number.isInteger(n) && n >= 0 && n < welcomes.length;
    let bag = welcomeOrder?.bag;
    if (!Array.isArray(bag) || !bag.length || bag.length > welcomes.length ||
        !bag.every(valid) || new Set(bag).size !== bag.length) {
      bag = welcomes.map((_, index) => index);
      for (let i = bag.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [bag[i], bag[j]] = [bag[j], bag[i]];
      }
      const end = bag.length - 1;
      if (bag[end] === welcomeOrder?.last) [bag[0], bag[end]] = [bag[end], bag[0]];
    }
    const last = bag.pop();
    welcomeOrder = {last, bag};
    try { localStorage.setItem(key, JSON.stringify(welcomeOrder)); } catch {}
    const [heading, subtitle] = welcomes[last];
    empty.querySelector("h1").textContent = heading;
    empty.querySelector("p").textContent = subtitle;
  }
  // Remove only transcript keys written by earlier releases, without reading their contents.
  try {
    for (const key of Object.keys(localStorage)) {
      if (key === "fanzha.chat.v2" || key === "fanzha.chat.v3.active" ||
          /^fanzha\.chat\.v3\.(thread|turn|model)\./.test(key)) localStorage.removeItem(key);
    }
  } catch { /* The account history also works with browser storage disabled. */ }
  const account = window.createAccountHistory({
    current: () => active,
    open: (item, messages, scope) => {
      const thread = newThread(model.value);
      thread.id = "account:" + scope + ":" + item.id;
      thread.remoteId = item.id;
      thread.scope = scope;
      thread.fromHistory = true;
      thread.label = item.title || "未命名对话";
      let turn = 0;
      for (const m of messages) {
        if (m.role === "user") turn++;
        const key = "turn-" + turn;
        const expanded = m.role === "assistant" && m.detail && m.detail !== m.content;
        if (m.content || expanded) thread.messages.push({role:m.role, content:expanded ? m.detail : m.content,
          brief:expanded ? m.content : "", language:m.language, showBrief:!model.value.includes("-deep"), [answerTurn]:key});
      }
      activate(thread);
    },
    leave: () => activate(newThread()),
    error: showError
  });

  async function refreshQuota() {
    quotaRequest?.abort();
    const current = quotaRequest = new AbortController();
    try {
      const response = await fetch("/usage", {
        headers: { Accept: "application/json" }, cache: "no-store", signal: current.signal
      });
      if (!response.ok) throw new Error();
      const data = (await response.json())?.data;
      if (!Number.isSafeInteger(data?.remaining) || !Number.isSafeInteger(data.limit) ||
          data.remaining < 0 || data.remaining > data.limit) throw new Error();
      if (current !== quotaRequest) return;
      quotaValue.textContent = "剩余提问 " + data.remaining + " 次";
      byId("quota").title = "本周期总额度 " + data.limit + " 次，点击查看用量";
    } catch {
      if (current !== quotaRequest) return;
      quotaValue.textContent = "额度暂不可用";
      byId("quota").title = "查看用量与账户状态";
    } finally {
      if (current === quotaRequest) quotaRequest = null;
    }
  }

  function showError(message) {
    clearTimeout(errorTimer);
    errorBox.textContent = message;
    errorBox.hidden = false;
    errorTimer = setTimeout(() => { errorBox.hidden = true; }, 12000);
  }

  function escapeHtml(text) {
    return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // Escape source text before adding the small set of supported Markdown elements.
  function inline(text) {
    return escapeHtml(text).replace(/`([^`\n]+)`|\*\*([^*]+)\*\*|\*([^*\n]+)\*|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      (match, code, strong, em, label, url) => {
        if (code) return "<code>" + code + "</code>";
        if (strong) return "<strong>" + strong + "</strong>";
        if (em) return "<em>" + em + "</em>";
        return '<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + label + "</a>";
      });
  }

  function render(text) {
    const html = [];
    let list = "", code = null;
    function closeList() {
      if (list) html.push("</" + list + ">");
      list = "";
    }
    function closeCode() {
      html.push("<pre><code>" + escapeHtml(code.join("\n")) + "</code></pre>");
      code = null;
    }
    for (const line of text.split(/\r\n?|\n/)) {
      if (line.startsWith("```")) {
        if (code) closeCode();
        else { closeList(); code = []; }
        continue;
      }
      if (code) { code.push(line); continue; }
      const item = line.match(/^\s*([-*+]|\d+[.)])\s+(.*)$/);
      if (item) {
        const type = /^\d/.test(item[1]) ? "ol" : "ul";
        if (type !== list) { closeList(); list = type; html.push("<" + type + ">"); }
        html.push("<li>" + inline(item[2]) + "</li>");
        continue;
      }
      closeList();
      if (!line.trim()) continue;
      const heading = line.match(/^(#{1,3})\s+(.*)$/);
      if (heading) {
        const tag = "h" + heading[1].length;
        html.push("<" + tag + ">" + inline(heading[2]) + "</" + tag + ">");
      } else if (/^\s*>/.test(line)) {
        html.push("<blockquote>" + inline(line.replace(/^\s*>\s?/, "")) + "</blockquote>");
      } else {
        html.push("<p>" + inline(line) + "</p>");
      }
    }
    if (code) closeCode();
    closeList();
    return html.join("");
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function spokenText(body, fallback) {
    return body.innerText?.trim() || fallback;
  }

  function visibleText(message) {
    return message.showBrief && message.brief ? message.brief : message.content;
  }

  function englishReply(message) {
    if (message.language) return message.language === "en";
    const sample = message.content.slice(0, 1200);
    return (sample.match(/[a-z]/gi) || []).length > 4 * (sample.match(/[\u3400-\u9fff]/g) || []).length;
  }

  function showReply(row, message) {
    const both = Boolean(message.brief && message.brief !== message.content);
    if (!both) message.showBrief = false;
    row.querySelector(".md").innerHTML = render(visibleText(message));
    const toggle = row.querySelector('[data-action="version"]');
    toggle.hidden = !both;
    const en = englishReply(message);
    toggle.textContent = message.showBrief ? (en ? "Show detailed" : "查看详细版") : (en ? "Show brief" : "查看简版");
    row.querySelector(".read-reply").dataset.message = row.dataset.turn + (both && !message.showBrief ? ":detail" : "");
  }

  function messageRow(message, waiting = false) {
    const assistant = message.role === "assistant";
    const row = element("div", assistant ? "msg bot" : "msg you");
    if (message[answerTurn]) row.dataset.turn = message[answerTurn];
    const bubble = element("div", "bubble");
    const body = element("div", "md");
    row.append(element("div", "avatar", assistant ? "AI" : "我"), bubble);
    bubble.append(body);
    if (waiting) {
      body.classList.add("cursor");
      body.append(element("span", "think", "思考中…"));
    } else if (!assistant) {
      body.innerHTML = render(message.content);
    }
    if (assistant) {
      const actions = element("div", "meta");
      const copy = element("button", "", "复制");
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(visibleText(message));
          copy.textContent = "已复制";
          setTimeout(() => { copy.textContent = "复制"; }, 1200);
        } catch { showError("浏览器未允许复制，请选中回答文字后复制。"); }
      });
      const speak = element("button", "read-reply", "朗读");
      speak.dataset.action = "speak";
      speak.dataset.conversation = active.id;
      speak.dataset.message = message[answerTurn];
      speak.setAttribute("aria-pressed", "false");
      speak.addEventListener("click", () => {
        window.chatVoice?.speak(speak, spokenText(body, visibleText(message)), englishReply(message) ? "english" : "mandarin");
      });
      const toggle = element("button", "reply-version");
      toggle.dataset.action = "version";
      toggle.hidden = true;
      toggle.addEventListener("click", () => {
        window.chatVoice?.stopButton(speak);
        message.showBrief = !message.showBrief;
        showReply(row, message);
      });
      actions.hidden = waiting;
      actions.append(copy, speak, toggle);
      bubble.append(actions);
      if (!waiting) showReply(row, message);
    }
    return row;
  }

  function title(thread) {
    if (thread.label) return thread.label;
    const first = thread.messages.find(message => message.role === "user") || thread.messages[0];
    const chars = Array.from((first?.content || "新对话").trim().replace(/\s+/g, " "));
    return chars.length > 28 ? chars.slice(0, 28).join("") + "…" : chars.join("");
  }

  function uniqueId() {
    return globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + "-" + Math.random().toString(36).slice(2);
  }

  function newThread(preferredModel = defaultModel) {
    return { id: uniqueId(), model: preferredModel, messages: [] };
  }

  function updateHeading() {
    account.markSelection();
    byId("conversationTitle").textContent = title(active);
  }

  function growInput() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 180) + "px";
  }
  function setBusy(on) {
    active.busy = on;
    account.markSelection();
    sendButton.disabled = on;
    stopButton.classList.toggle("on", on);
    stopButton.disabled = !on;
    model.disabled = on;
  }
  function followBottom() {
    return main.scrollHeight - main.clientHeight - main.scrollTop <= 64;
  }
  function scrollDown() { main.scrollTop = main.scrollHeight; }

  function showTranscript() {
    const rows = document.createDocumentFragment();
    active.messages.forEach(message => rows.append(messageRow(message)));
    log.replaceChildren(rows);
    empty.hidden = Boolean(active.remoteId || active.messages.length);
    byId("accountEmpty").hidden = !active.remoteId || Boolean(active.messages.length);
  }

  function activate(thread, announce = true) {
    account.cancelOpen();
    if (active === thread) {
      if (announce) document.dispatchEvent(new Event("chat:conversationchange"));
      return;
    }
    if (request) stopRequest(false);
    if (announce) {
      errorBox.hidden = true;
      document.dispatchEvent(new Event("chat:conversationchange"));
    }
    active = thread;
    if (!thread.remoteId && !thread.messages.length) nextWelcome();
    model.value = active.model;
    if (!model.value) active.model = model.value = defaultModel;
    input.value = "";
    growInput();
    showTranscript();
    updateHeading();
    scrollDown();
  }

  // A single request owns its row, reply and thread. Detach it synchronously on Stop or switch.
  function finish(r, updateView = true) {
    if (request !== r) return;
    request = null;
    cancelAnimationFrame(r.frame);
    if (!r.done && !leavingPage) { refreshQuota(); account.refresh(); }
    setBusy(false);
    if (!updateView) return;
    const follow = followBottom();
    if (r.reply.content) {
      r.body.classList.remove("cursor", "streaming");
      showReply(r.row, r.reply);
      r.row.querySelector(".meta").hidden = false;
    } else {
      r.row.remove();
    }
    if (follow) scrollDown();
    if (r.done && r.reply.content && !r.controller.signal.aborted && !document.hidden && active === r.thread) {
      window.chatVoice?.completed?.(r.row.querySelector(".read-reply"),
        spokenText(r.body, visibleText(r.reply)), englishReply(r.reply) ? "english" : "mandarin");
    }
  }

  function stopRequest(updateView = true) {
    if (!request) return;
    const r = request;
    r.controller.abort();
    finish(r, updateView);
  }

  function schedulePaint(r) {
    if (r.frame || request !== r) return;
    r.frame = requestAnimationFrame(now => {
      r.frame = 0;
      if (request !== r) return;
      const text = r.reply.content;
      const remaining = text.length - r.shown;
      if (remaining) {
        const follow = followBottom();
        if (!r.node) {
          r.node = document.createTextNode("");
          r.body.replaceChildren(r.node);
          r.body.classList.add("streaming");
        }
        // Pace bursts, but catch up to a long answer quickly. Keep UTF-16 pairs together.
        const elapsed = r.lastFrame ? Math.min(64, Math.max(1, now - r.lastFrame)) : 16;
        const amount = Math.ceil(Math.max(0.16, remaining / 100) * elapsed);
        let end = reducedMotion.matches ? text.length : Math.min(text.length, r.shown + amount);
        if (end < text.length && /[\uDC00-\uDFFF]/.test(text[end])) end++;
        r.node.appendData(text.slice(r.shown, end));
        r.shown = end;
        if (follow) scrollDown();
      }
      r.lastFrame = now;
      if (r.shown < text.length) schedulePaint(r);
      else if (r.done) finish(r);
    });
  }

  // Parse SSE lines as they arrive, including CRLF split between reads and multi-line data.
  async function consume(response, r) {
    if (!response.body) throw new Error("浏览器未收到可读取的响应。");
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let line = "", fields = [], skipLF = false, done = false, finishReason = "";
    function event() {
      if (!fields.length) return;
      const payload = fields.join("\n").trim();
      fields = [];
      if (!payload) return;
      if (payload === "[DONE]") { done = true; return; }
      let value;
      try { value = JSON.parse(payload); } catch { throw new Error("响应中的流式数据格式异常。"); }
      if (value?.error) throw new Error("上游返回错误：" + (value.error.message || "未知错误"));
      if (typeof value?.brief_reply === "string") r.reply.brief = value.brief_reply;
      const choice = value?.choices?.[0];
      const piece = choice?.delta?.content;
      if (typeof piece === "string" && piece) {
        if (!r.reply.content) r.thread.messages.push(r.reply);
        r.reply.content += piece;
        schedulePaint(r);
      }
      if (choice?.finish_reason) finishReason = choice.finish_reason;
    }
    function acceptLine() {
      if (line === "") event();
      else if (line === "data" || line.startsWith("data:")) fields.push(line.slice(5).replace(/^ /, ""));
      line = "";
    }
    function acceptText(text) {
      if (!text) return;
      if (skipLF && text.startsWith("\n")) text = text.slice(1);
      skipLF = text.endsWith("\r");
      const pieces = text.split(/\r\n|[\r\n]/);
      for (let i = 0; i < pieces.length; i++) {
        line += pieces[i];
        if (i < pieces.length - 1) acceptLine();
        if (done) return;
      }
    }
    try {
      while (!done && request === r) {
        const part = await reader.read();
        if (request !== r) return;
        if (part.done) {
          acceptText(decoder.decode());
          acceptLine();
          event();
          if (!done && !finishReason) throw new Error("连接提前结束，已收到的回答已保留。");
          break;
        }
        acceptText(decoder.decode(part.value, { stream: true }));
      }
    } finally {
      reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  function errorHint(status) {
    if (status === 401) return "请检查客户端的代理访问密钥及服务的上游凭证。";
    if (status === 403) return "本次请求被拒绝，请检查访问权限。";
    if (status === 429) return "请求受到限流，请稍后重试。";
    if (status === 502 || status === 504) return "上游服务暂时不可用，请稍后重试。";
    return "";
  }

  async function send(suggestion) {
    const content = (suggestion || input.value).trim();
    if (!content || request) return;
    if (active.remoteId && account.isDeleting(active.remoteId)) {
      showError("正在核对这条对话的删除结果，请稍后再发送。"); return;
    }
    account.cancelOpen();
    window.chatVoice?.cancel();
    errorBox.hidden = true;
    input.value = "";
    growInput();
    empty.hidden = true;
    byId("accountEmpty").hidden = true;
    const message = { role: "user", content };
    active.messages.push(message);
    log.append(messageRow(message));
    const turn = active.messages.filter(m => m.role === "user").length;
    const reply = { role:"assistant", content:"", language:model.value.includes("-en") ? "en" : "zh", [answerTurn]:"turn-" + turn };
    const row = messageRow(reply, true);
    log.append(row);
    scrollDown();
    const r = { thread: active,
      reply, row, body: row.querySelector(".md"), controller: new AbortController(),
      shown: 0, frame: 0, lastFrame: 0, node: null, done: false };
    request = r;
    updateHeading();
    setBusy(true);
    try {
      const response = await fetch("/chat/session/completions", {
        method: "POST",
        cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ conversation:active.remoteId || null, model:active.model, messages:[message], stream:true }),
        signal: r.controller.signal
      });
      if (request !== r) return;
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error([error?.error?.message || "请求失败", "(" + response.status + ")", errorHint(response.status)].join(" ").trim());
      }
      const handle = response.headers.get("X-Conversation-Handle");
      const scope = response.headers.get("X-Conversation-Scope");
      if (!handle || !scope || (active.remoteId && (handle !== active.remoteId || scope !== active.scope))) {
        r.controller.abort();
        throw new Error("未能核实本次回复所属的对话，请刷新历史列表。");
      }
      active.remoteId = handle;
      active.scope = scope;
      active.id = "account:" + scope + ":" + handle;
      row.querySelector(".read-reply").dataset.conversation = active.id;
      account.markSelection();
      await consume(response, r);
      if (request !== r) return;
      r.done = true;
      refreshQuota();
      account.refresh();
      if (!r.reply.content) showError("服务未返回回答，请重试。");
      if (document.hidden || reducedMotion.matches || r.shown === r.reply.content.length) finish(r);
      else schedulePaint(r);
    } catch (error) {
      if (request !== r) return;
      finish(r);
      if (error?.name !== "AbortError") showError(error?.message || "网络连接失败，请重试。");
    }
  }

  input.addEventListener("input", growInput);
  input.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
      event.preventDefault();
      send();
    }
  });
  sendButton.addEventListener("click", () => send());
  stopButton.addEventListener("click", () => stopRequest());
  byId("newChat").addEventListener("click", () => { activate(newThread(active.model)); input.focus(); });
  model.addEventListener("change", () => {
    active.model = model.value;
    active.messages.forEach((message, index) => {
      if (!message.brief || message.brief === message.content) return;
      const row = log.children[index];
      window.chatVoice?.stopButton(row.querySelector(".read-reply"));
      message.showBrief = !active.model.includes("-deep");
      showReply(row, message);
    });
  });
  window.addEventListener("pagehide", () => {
    leavingPage = true;
    quotaRequest?.abort();
    quotaRequest = null;
    clearTimeout(errorTimer);
    stopRequest();
  });
  window.addEventListener("pageshow", event => {
    leavingPage = false;
    if (event.persisted) { refreshQuota(); account.refresh(); }
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) { refreshQuota(); account.refresh(); return; }
    if (!request) return;
    if (request.done) finish(request);
  });
  activate(newThread(), false);
  setBusy(false);
  quotaValue.textContent = "正在查询额度";
  refreshQuota();
  account.refresh();
})();
