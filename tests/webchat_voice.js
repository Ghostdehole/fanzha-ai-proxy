// The browser runs the actual composer. Hardware, playback, and all network responses are simulated.
(() => {
  "use strict";
  const requests = [];
  const recordings = [];
  const players = [];
  const conversations = new Map();
  const scope = "fixture";
  const revoked = [];
  const matchMedia = window.matchMedia.bind(window);
  window.matchMedia = query => matchMedia(query === "(prefers-reduced-motion: reduce)" ? "(min-width: 0px)" : query);
  let getMicrophone, respondASR, respondTTS, denyPlayback = false;
  let tracksStopped = 0;
  const stream = () => ({getTracks: () => [{stop: () => { tracksStopped++; }}]});
  const wait = () => new Promise(resolve => setTimeout(resolve, 1));
  const deferred = () => {
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    return {promise, resolve};
  };
  const assert = (value, message) => { if (!value) throw new Error(message); };
  async function until(predicate, message) {
    for (let attempt = 0; attempt < 100; attempt++) {
      if (predicate()) return;
      await wait();
    }
    throw new Error(message);
  }

  Object.defineProperty(navigator, "mediaDevices", {configurable: true, value: {
    getUserMedia: () => getMicrophone()
  }});
  window.MediaRecorder = class {
    static isTypeSupported(type) { return type === "audio/webm;codecs=opus"; }
    constructor(stream, options) {
      this.mimeType = options.mimeType;
      this.state = "inactive";
      recordings.push(this);
    }
    start() { this.state = "recording"; }
    stop() {
      this.state = "inactive";
      setTimeout(() => {
        this.ondataavailable?.({data: new Blob(["synthetic"], {type: this.mimeType})});
        this.onstop?.();
      }, 0);
    }
  };
  const realRevoke = URL.revokeObjectURL.bind(URL);
  URL.revokeObjectURL = url => { revoked.push(url); realRevoke(url); };
  window.Audio = class {
    constructor(src) { this.src = src; players.push(this); }
    async play() {
      if (denyPlayback) throw new DOMException("Requires fresh user action", "NotAllowedError");
      this.played = true;
    }
    pause() { this.paused = true; }
    removeAttribute(name) { delete this[name]; }
    load() {}
  };
  const wav = () => new Response(new Uint8Array([1, 2, 3]), {headers: {"Content-Type": "audio/wav"}});
  window.fetch = async (url, options) => {
    requests.push({url, options});
    if (url === "/v1/audio/transcriptions") return respondASR(options);
    if (url === "/v1/audio/speech") return respondTTS(options);
    if (url === "/chat/history?page=1") {
      return Response.json({scope, items: Array.from(conversations, ([id, record]) => ({id, title:record.title})), next_page:null});
    }
    if (url.startsWith("/chat/history/")) {
      const id = url.slice("/chat/history/".length);
      return Response.json({scope, messages:conversations.get(id).messages});
    }
    if (url === "/usage") return Response.json({data: {remaining: 2, limit: 2}});
    if (url === "/v1/models") return Response.json({data: [{id: "fanzha-ai"}]});
    if (url === "/chat/session/completions") {
      const payload = JSON.parse(options.body);
      const handle = payload.conversation || "session-" + (conversations.size + 1);
      const record = conversations.get(handle) || {title:payload.messages[0].content, messages:[]};
      const turn = record.messages.length;
      record.messages.push(
        {id:turn+"-q", role:"user", content:payload.messages[0].content},
        {id:turn+"-a", role:"assistant", content:"合成回复"}
      );
      conversations.set(handle, record);
      const data = {choices: [{delta: {content: "合成回复"}}]};
      return new Response("data: " + JSON.stringify(data) + "\n\ndata: [DONE]\n\n", {
        headers: {"Content-Type":"text/event-stream", "X-Conversation-Scope":scope, "X-Conversation-Handle":handle}
      });
    }
    throw new Error("Unexpected fixture URL " + url);
  };

  window.addEventListener("DOMContentLoaded", async () => {
    const id = value => document.getElementById(value);
    const mic = id("voice-record"), status = id("voice-status"), fileInput = id("voice-file");
    const draft = id("input");
    const count = url => requests.filter(request => request.url === url).length;
    const asr = "/v1/audio/transcriptions", tts = "/v1/audio/speech", chat = "/chat/session/completions";
    fileInput.click = () => {}; // Keep the native file dialog outside the test.
    const finishPicker = file => {
      Object.defineProperty(fileInput, "files", {configurable: true, value: [file]});
      fileInput.dispatchEvent(new Event("change"));
    };
    const chooseFile = file => { id("voice-upload").click(); finishPicker(file); };
    try {
      const limit = Number(status.dataset.maxAudioBytes);
      assert(limit > 0 && Number(status.dataset.maxTtsChars) > 0, "voice limits were not rendered");
      assert(!mic.disabled, "microphone unavailable in synthetic browser");
      assert(count(asr) === 0 && count(tts) === 0, "voice ran on startup");

      getMicrophone = async () => { throw new DOMException("Denied", "NotAllowedError"); };
      mic.click();
      await until(() => status.textContent.includes("权限被拒绝"), "permission denial missing");
      assert(!id("voice-upload").disabled && mic.dataset.state === "idle", "denial left controls busy");

      const permission = deferred();
      getMicrophone = () => permission.promise;
      mic.click();
      document.dispatchEvent(new Event("chat:conversationchange"));
      permission.resolve(stream());
      await until(() => tracksStopped === 1, "late microphone permission leaked capture");
      assert(recordings.length === 0 && count(asr) === 0, "stale microphone started recording");

      getMicrophone = async () => stream();
      const transcript = deferred();
      let recordingForm;
      respondASR = options => { recordingForm = options.body; return transcript.promise; };
      mic.click();
      await until(() => mic.dataset.state === "recording", "recording never began");
      mic.click();
      await until(() => recordingForm, "recording was not submitted");
      assert(recordingForm.get("file").name === "recording.webm" &&
        recordingForm.get("file").type.startsWith("audio/webm") &&
        recordingForm.get("model") === "whisper-1", "incorrect recorded MIME or multipart fields");
      assert(tracksStopped === 2, "microphone held during transcription");
      draft.value = "原有草稿";
      transcript.resolve(Response.json({text: "测试转写"}));
      await until(() => draft.value === "原有草稿\n测试转写", "transcript overwrote active draft");
      assert(count(chat) === 0, "transcription sent the user's message");
      assert(status.textContent === "转写已加入草稿，可编辑后发送。", "missing transcription confirmation");
      const composer = draft.closest(".composer");
      const radius = parseFloat(getComputedStyle(composer).borderTopLeftRadius);
      const statusStyle = getComputedStyle(status);
      const statusBox = status.getBoundingClientRect(), composerBox = composer.getBoundingClientRect();
      const insetLeft = statusBox.left + parseFloat(statusStyle.paddingLeft) - composerBox.left;
      const insetRight = composerBox.right - statusBox.right + parseFloat(statusStyle.paddingRight);
      assert(radius > 0 && Math.abs(insetLeft - radius) < 1 && Math.abs(insetRight - radius) < 1,
        "transcription status should align with both rounded corners of the composer");

      const fakeFile = new File(["fake"], "sample.wav", {type: "audio/wav"});
      const stale = deferred();
      let fileRequest;
      respondASR = options => { fileRequest = options; return stale.promise; };
      chooseFile(fakeFile);
      assert(fileRequest.body.get("file").name === "sample.wav", "upload fallback lost filename");
      document.dispatchEvent(new Event("chat:conversationchange"));
      assert(fileRequest.signal.aborted, "thread change did not cancel ASR");
      draft.value = "新草稿";
      stale.resolve(Response.json({text: "旧转写"}));
      await wait();
      assert(draft.value === "新草稿" && !status.textContent, "stale file transcript reached new chat");

      id("voice-upload").click();
      document.dispatchEvent(new Event("chat:conversationchange"));
      finishPicker(fakeFile);
      assert(count(asr) === 2, "file chosen in old thread was uploaded in new chat");
      chooseFile(new File(["x"], "x.txt", {type: "text/plain"}));
      assert(status.dataset.kind === "error" && count(asr) === 2, "unsupported file reached ASR");
      const oversized = new File(["x"], "large.wav", {type: "audio/wav"});
      Object.defineProperty(oversized, "size", {value: limit + 1});
      chooseFile(oversized);
      assert(status.textContent.includes("上限") && count(asr) === 2, "oversized file reached ASR");
      respondASR = async () => Response.json({text: ""});
      chooseFile(fakeFile);
      await until(() => status.textContent.includes("未识别"), "empty transcript not handled");
      assert(draft.value === "新草稿" && count(chat) === 0, "empty ASR changed the draft");

      mic.click();
      await until(() => mic.dataset.state === "recording", "microphone could not restart");
      recordings.at(-1).ondataavailable({data: oversized});
      assert(mic.dataset.state === "idle" && tracksStopped === 3 && count(asr) === 3, "unbounded recording");

      draft.value = "合成测试";
      draft.dispatchEvent(new Event("input", {bubbles: true}));
      id("send").click();
      const readButton = () => document.querySelector('.meta:not([hidden]) [data-action="speak"]:not(:disabled)');
      await until(readButton, "completed assistant message lacks read-aloud control");
      let read = readButton();
      assert(count(tts) === 0, "chat reply requested audio automatically");
      let payload;
      respondTTS = async options => { payload = JSON.parse(options.body); return wav(); };
      denyPlayback = true;
      read.click();
      await until(() => read.dataset.state === "ready", "blocked playback lacked a retry action");
      assert(payload.input === "合成回复" && payload.model === "tts-1" && payload.response_format === "wav",
        "TTS posted the wrong answer or output format");
      denyPlayback = false;
      read.click();
      await until(() => players[0].played, "second click did not start playback");
      assert(count(tts) === 1, "second click resynthesized ready audio");
      players[0].onended();
      assert(players[0].paused && revoked.length === 1 && read.dataset.state === "idle", "audio not released");
      assert(read.dataset.conversation && read.dataset.message, "reply is missing its stable speech identity");

      const liveReply = read;
      id("newChat").click();
      const officialRow = () => id("accountList").querySelector('button.history-item[data-id="session-1"]');
      await until(officialRow, "generated reply missing from official history");
      officialRow().click();
      await until(() => readButton() && readButton() !== liveReply, "official transcript did not reopen");
      read = readButton();
      assert(read.dataset.conversation === liveReply.dataset.conversation &&
        read.dataset.message === liveReply.dataset.message, "live and reopened official reply have different speech identities");
      read.click();
      await until(() => players.at(-1).played && players.length === 2, "replay did not start");
      assert(count(tts) === 1, "replay made another synthesis request");
      read.click();
      assert(players.at(-1).paused && revoked.length === 2, "stopped replay leaked its URL");

      const redraw = read.cloneNode(true);
      await window.chatVoice.speak(redraw, payload.input);
      assert(count(tts) === 1 && players.at(-1).played, "a redrawn reply lost its cached audio");
      players.at(-1).onended();
      const priorConversation = redraw.dataset.conversation;
      redraw.dataset.conversation += "-other";
      await window.chatVoice.speak(redraw, payload.input);
      assert(count(tts) === 2, "identical reply IDs and text shared audio between conversations");
      players.at(-1).onended();
      redraw.dataset.conversation = priorConversation;

      const inFlight = deferred();
      respondTTS = () => inFlight.promise;
      const firstPlay = window.chatVoice.speak(read, "修改后的回复");
      await window.chatVoice.speak(redraw, "修改后的回复");
      assert(count(tts) === 3 && redraw.dataset.state === "loading", "redraw duplicated in-flight synthesis");
      inFlight.resolve(wav());
      await firstPlay;
      assert(redraw.dataset.state === "playing" && read.dataset.state === "idle", "redraw lost player ownership");
      players.at(-1).onended();

      await window.chatVoice.speak(read, "长".repeat(Number(status.dataset.maxTtsChars) + 1));
      assert(status.textContent.includes("上限") && count(tts) === 3, "oversized TTS reached backend");
      const beforeInvalid = players.length;
      respondTTS = async () => new Response("wrong output", {headers: {"Content-Type": "text/plain"}});
      await window.chatVoice.speak(read, "另一段文本");
      await until(() => status.textContent.includes("WAV"), "wrong TTS content type was played");
      assert(players.length === beforeInvalid, "unexpected audio was played");
      const lateSpeech = deferred();
      let voiceSignal;
      respondTTS = options => { voiceSignal = options.signal; return lateSpeech.promise; };
      window.chatVoice.speak(read, "另一段文本");
      id("newChat").click();
      assert(voiceSignal.aborted, "new chat kept active TTS");
      lateSpeech.resolve(wav());
      await wait();
      assert(players.length === beforeInvalid && !status.textContent, "stale speech played after thread switch");

      const set = (field, value) => {
        id(field).value = value;
        id(field).dispatchEvent(new Event("change", {bubbles:true}));
      };
      set("readMode", "off");
      const beforeOff = count(tts);
      respondASR = async () => Response.json({text:"这是刚才的录音"});
      chooseFile(fakeFile);
      await until(() => draft.value.includes("这是刚才的录音"), "ASR disabled with read-aloud off");
      const beforeSend = count(chat);
      const editedText = draft.value + "，请帮我判断";
      draft.value = editedText;
      assert(count(chat) === beforeSend, "transcription sent itself");
      id("send").click();
      await until(() => id("stop").disabled && count(chat) > beforeSend, "transcribed draft was not sent");
      const sent = JSON.parse(requests.filter(req => req.url === chat).at(-1).options.body);
      assert(sent.messages.length === 1 && sent.messages[0].content === editedText &&
        !sent.conversation && sent.model === id("model").value, "wrong draft, model or conversation");
      readButton().click();
      assert(count(tts) === beforeOff, "speech was requested while off");

      const voices = Array.from(id("readVoice").options, option => option.value).filter(name => name !== "model");
      assert(voices.join(",") === "mandarin,shanghainese,dongbei,guangxi,chongqing,english", "voice list mismatches backend");
      set("readMode", "manual");
      respondTTS = async options => {payload = JSON.parse(options.body); return wav();};
      for (const voice of voices) {
        set("readVoice", voice);
        const beforeVoice = count(tts);
        readButton().click();
        await until(() => readButton().dataset.state === "playing", "manual voice did not play");
        assert(payload.voice === voice && count(tts) === beforeVoice + 1, "wrong reply or voice reused");
        players.at(-1).onended();
      }
      const beforeReturn = count(tts);
      set("readVoice", "shanghainese");
      readButton().click();
      await until(() => readButton().dataset.state === "playing", "cached voice did not replay");
      assert(count(tts) === beforeReturn, "switching back to an earlier voice regenerated audio");
      players.at(-1).onended();
      set("readMode", "auto");
      const beforeAuto = count(tts);
      draft.value = "自动朗读测试";
      id("send").click();
      await until(() => count(tts) === beforeAuto + 1 && players.at(-1).played, "new reply not read in auto mode");
      assert(payload.voice === "shanghainese", "automatic voice did not honor preference");
      set("readMode", "off");
      assert(players.at(-1).paused && id("readVoice").disabled, "disabling narration failed to stop playback");
      set("readMode", "manual");
      const beforeUnload = count(tts);
      readButton().click();
      await until(() => readButton().dataset.state === "playing", "cached audio not playable before hiding page");
      assert(count(tts) === beforeUnload, "mode toggle lost cached audio");
      window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted:true}));
      assert(players.at(-1).paused && revoked.length === players.length, "pagehide did not release its player");
      readButton().click();
      await until(() => readButton().dataset.state === "playing", "audio not playable after restoring page");
      assert(count(tts) === beforeUnload + 1, "audio cache survived pagehide");
      players.at(-1).onerror();
      readButton().click();
      await until(() => readButton().dataset.state === "playing", "decoder failure could not be retried");
      assert(count(tts) === beforeUnload + 2, "undecodable audio was cached");
      players.at(-1).onended();
      const closingSpeech = deferred();
      respondTTS = () => closingSpeech.promise;
      const pending = window.chatVoice.speak(readButton(), "关页时仍在生成");
      const beforeClose = count(tts);
      window.dispatchEvent(new PageTransitionEvent("pagehide", {persisted:true}));
      closingSpeech.resolve(wav());
      await pending;
      respondTTS = async () => wav();
      await window.chatVoice.speak(readButton(), "关页时仍在生成");
      assert(count(tts) === beforeClose + 1, "late audio repopulated cache after pagehide");
      players.at(-1).onended();

      window.chatVoice.clearAudio();
      async function playClip(conversation, number) {
        const button = document.createElement("button");
        button.dataset.conversation = conversation;
        button.dataset.message = "message-" + number;
        await window.chatVoice.speak(button, "第 " + number + " 条回复");
        assert(button.dataset.state === "playing", "cached clip did not play");
        players.at(-1).onended();
      }
      for (let i = 0; i < 32; i++) await playClip("large-thread", i);
      const fullCache = count(tts);
      await playClip("large-thread", 0); // Move the oldest clip to the most-recently-used position.
      await playClip("other-thread", 32);
      await playClip("large-thread", 0);
      assert(count(tts) === fullCache + 1, "recently replayed audio was evicted first");
      await playClip("large-thread", 1);
      assert(count(tts) === fullCache + 2, "cache retained more than 32 recordings");
      window.chatVoice.forgetConversation("large-thread");
      await playClip("other-thread", 32);
      await playClip("large-thread", 0);
      assert(count(tts) === fullCache + 3, "deleting one thread did not release just that thread's clips");

      // Exercise the byte budget without allocating full-size audio in the test browser.
      window.chatVoice.clearAudio();
      respondTTS = async () => {
        const result = wav(), audio = await result.blob();
        Object.defineProperty(audio, "size", {value: 8 * 1024 * 1024});
        result.blob = async () => audio;
        return result;
      };
      for (let i = 0; i < 7; i++) await playClip("large-bytes", i);
      const fullBytes = count(tts);
      await playClip("large-bytes", 6);
      await playClip("large-bytes", 0);
      assert(count(tts) === fullBytes + 1, "48 MiB budget or most-recent clip retention failed");
      document.documentElement.dataset.voiceTest = "passed";
    } catch (error) {
      document.documentElement.dataset.voiceTest = "failed";
      document.body.append(error.stack || error.message);
    }
  });
})();
