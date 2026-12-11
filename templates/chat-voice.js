(function () {
  "use strict";

  const record = document.getElementById("voice-record");
  const upload = document.getElementById("voice-upload");
  const fileInput = document.getElementById("voice-file");
  const status = document.getElementById("voice-status");
  const draft = document.getElementById("input");
  const settings = document.getElementById("readSettings");
  const readMode = document.getElementById("readMode");
  const readVoice = document.getElementById("readVoice");
  const settingsKey = "fanzha.readAloud";
  const uploadLimit = Number(status.dataset.maxAudioBytes);
  const speechLimit = Number(status.dataset.maxTtsChars);
  const extensions = [".flac", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".ogg", ".wav", ".webm"];
  const mimeTypes = new Set([
    "audio/flac", "audio/x-flac", "audio/mpeg", "audio/mp3", "audio/mp4", "audio/m4a",
    "audio/x-m4a", "audio/ogg", "application/ogg", "audio/wav", "audio/x-wav",
    "audio/wave", "audio/vnd.wave", "audio/webm", "video/mp4", "video/mpeg", "video/webm"
  ]);
  const recordingTypes = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus"];
  const canRecord = Boolean(window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
  const speechCache = new Map();
  const maxAudioBytes = 48 * 1024 * 1024, maxClips = 32;
  let cachedBytes = 0;
  let capture = null;
  let speech = null;
  let selectingFile = false;

  function forgetClip(key) {
    const entry = speechCache.get(key);
    if (entry) { cachedBytes -= entry.audio.size; speechCache.delete(key); }
  }
  function cachedClip(key) {
    const entry = speechCache.get(key);
    if (!entry) return null;
    speechCache.delete(key);
    speechCache.set(key, entry);
    return entry.audio;
  }
  function rememberClip(key, conversation, audio) {
    if (!key || audio.size > maxAudioBytes) return;
    forgetClip(key);
    while (speechCache.size >= maxClips || cachedBytes + audio.size > maxAudioBytes)
      forgetClip(speechCache.keys().next().value);
    speechCache.set(key, {conversation, audio});
    cachedBytes += audio.size;
  }
  function forgetConversation(id) {
    if (speech?.button.dataset.conversation === id) { releaseSpeech(); report(""); }
    for (const [key, entry] of speechCache) if (entry.conversation === id) forgetClip(key);
  }
  function stopButton(button) {
    if (speech?.button === button) { releaseSpeech(); report(""); }
  }
  function clearAudio() {
    cancel();
    speechCache.clear();
    cachedBytes = 0;
  }

  function applyPreferences(preferences) {
    for (const [select, value, fallback] of [[readMode, preferences?.mode, "manual"], [readVoice, preferences?.voice, "model"]]) {
      select.value = [...select.options].some(option => option.value === value) ? value : fallback;
    }
    document.documentElement.dataset.readMode = readMode.value;
    readVoice.disabled = readMode.value === "off";
  }
  function restorePreferences() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(settingsKey)); } catch {}
    applyPreferences(saved);
  }
  function changePreferences() {
    const preferences = {mode: readMode.value, voice: readVoice.value};
    applyPreferences(preferences);
    if (speech) { releaseSpeech(); report(""); }
    try { localStorage.setItem(settingsKey, JSON.stringify(preferences)); } catch {}
  }
  readMode.addEventListener("change", changePreferences);
  readVoice.addEventListener("change", changePreferences);
  restorePreferences();
  window.addEventListener("storage", event => {
    if (event.key !== settingsKey && event.key !== null) return;
    restorePreferences();
    if (speech) { releaseSpeech(); report(""); }
  });
  document.addEventListener("click", event => {
    if (settings.open && !settings.contains(event.target)) settings.open = false;
  });
  settings.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      settings.open = false;
      settings.querySelector("summary").focus();
    }
  });

  function report(message, kind = "info") {
    status.dataset.kind = kind;
    status.textContent = message;
    status.hidden = !message;
  }

  function buttonState(button, state, label, pressed) {
    button.dataset.state = state;
    button.title = label;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", String(pressed));
    const caption = button.querySelector("[data-voice-label]");
    if (caption) caption.textContent = label;
    else if (!button.childElementCount) button.textContent = label;
  }

  function micState(state) {
    const labels = {
      idle: "语音输入", permission: "取消录音", recording: "结束并转写",
      finishing: "取消转写", transcribing: "取消转写"
    };
    buttonState(record, state, labels[state], state !== "idle");
    // Even browsers without a microphone can cancel a file transcription.
    record.disabled = !canRecord && state === "idle";
    if (record.disabled) record.title = "当前页面无法录音，可上传音频转写";
    upload.disabled = state !== "idle";
  }

  function stopTracks(stream) {
    if (stream) stream.getTracks().forEach(track => track.stop());
  }

  function releaseCapture() {
    const job = capture;
    capture = null;
    if (job) {
      job.controller.abort();
      if (job.recorder) {
        job.recorder.ondataavailable = job.recorder.onerror = job.recorder.onstop = null;
        if (job.recorder.state !== "inactive") job.recorder.stop();
      }
      stopTracks(job.stream);
      job.chunks = [];
    }
    micState("idle");
  }

  function releaseSpeech() {
    const job = speech;
    speech = null;
    if (!job) return;
    job.controller.abort();
    if (job.player) {
      job.player.onended = job.player.onerror = null;
      job.player.pause();
      job.player.removeAttribute("src");
      job.player.load();
    }
    if (job.url) URL.revokeObjectURL(job.url);
    buttonState(job.button, "idle", "朗读", false);
  }

  function cancel() {
    selectingFile = false;
    releaseCapture();
    releaseSpeech();
    report("");
  }

  function beginCapture() {
    cancel();
    capture = {controller: new AbortController(), chunks: [], bytes: 0};
    return capture;
  }

  async function checkResponse(response, action) {
    if (response.ok) return;
    const data = await response.json().catch(() => null);
    const detail = data?.error?.message;
    throw new Error(action + "失败（HTTP " + response.status + "）" + (detail ? "：" + detail : "。"));
  }

  function validateAudio(blob, filename) {
    if (!blob.size) throw new Error("音频为空，请重新录制或选择其他文件。");
    if (blob.size > uploadLimit) throw new Error("音频超过上传上限（" + uploadLimit.toLocaleString() + " 字节）。");
    const suffix = filename.toLowerCase().match(/\.[^.]+$/)?.[0];
    const type = blob.type.split(";")[0].trim().toLowerCase() || "application/octet-stream";
    if ((suffix && !extensions.includes(suffix)) ||
        (!mimeTypes.has(type) && !(type === "application/octet-stream" && extensions.includes(suffix)))) {
      throw new Error("无法转写此音频格式，请选择 WAV、WebM、MP3、M4A、MP4、MPEG、OGG 或 FLAC 文件。");
    }
  }

  async function transcribe(job, blob, filename) {
    try {
      validateAudio(blob, filename);
      micState("transcribing");
      report("正在转写，可点击麦克风按钮取消。");
      const form = new FormData();
      form.append("model", "whisper-1");
      form.append("response_format", "json");
      form.append("file", blob, filename);
      const response = await fetch("/v1/audio/transcriptions", {
        method: "POST", body: form, signal: job.controller.signal
      });
      if (capture !== job) return;
      await checkResponse(response, "转写");
      const data = await response.json();
      if (capture !== job) return;
      if (typeof data?.text !== "string" || !data.text.trim()) throw new Error("未识别到语音，请再试一次。");
      const separator = draft.value && !/\s$/.test(draft.value) ? "\n" : "";
      draft.value += separator + data.text.trim();
      draft.dispatchEvent(new Event("input", {bubbles: true}));
      draft.focus();
      report("转写已加入草稿，可编辑后发送。");
    } catch (error) {
      if (capture === job) report(error.message || "语音转写失败，请重试。", "error");
    } finally {
      if (capture === job) releaseCapture();
    }
  }

  async function startRecording() {
    const job = beginCapture();
    micState("permission");
    report("请允许浏览器使用麦克风，也可点击麦克风按钮取消。");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      if (capture !== job) { stopTracks(stream); return; }
      job.stream = stream;
      const preferred = recordingTypes.find(type => MediaRecorder.isTypeSupported(type));
      const recorder = preferred ? new MediaRecorder(stream, {mimeType: preferred}) : new MediaRecorder(stream);
      job.recorder = recorder;
      recorder.ondataavailable = event => {
        if (capture !== job || !event.data.size) return;
        job.bytes += event.data.size;
        if (job.bytes > uploadLimit) {
          releaseCapture();
          report("录音超过上传上限（" + uploadLimit.toLocaleString() + " 字节），请缩短录音。", "error");
        } else {
          job.chunks.push(event.data);
        }
      };
      recorder.onerror = () => {
        if (capture !== job) return;
        releaseCapture();
        report("录音中断，请检查麦克风或上传音频文件。", "error");
      };
      recorder.onstop = () => {
        if (capture !== job) return;
        stopTracks(stream);
        job.stream = null;
        const type = recorder.mimeType || job.chunks[0]?.type || "";
        const container = type.split(";")[0].toLowerCase().split("/")[1];
        const audio = new Blob(job.chunks, {type});
        job.chunks = [];
        transcribe(job, audio, "recording." + (container || "unknown"));
      };
      recorder.start(1000);
      micState("recording");
      report("录音中，再次点击麦克风即可结束并转写。");
    } catch (error) {
      if (capture !== job) return;
      releaseCapture();
      const hint = {
        NotAllowedError: "麦克风权限被拒绝，请调整浏览器的网站权限或上传音频文件。",
        NotFoundError: "未找到麦克风，可上传音频文件转写。",
        NotReadableError: "无法读取麦克风，请检查设备是否正被占用，或上传音频文件。"
      };
      report(hint[error.name] || "无法开始录音，可上传音频文件转写。", "error");
    }
  }

  async function play(job) {
    buttonState(job.button, "playing", "停止朗读", true);
    report("");
    try {
      await job.player.play();
    } catch (error) {
      if (speech !== job) return;
      if (error.name === "NotAllowedError") {
        buttonState(job.button, "ready", "播放朗读", false);
        report("语音已生成，请点击“播放朗读”。");
      } else {
        forgetClip(job.key);
        releaseSpeech();
        report("无法播放返回的音频，请重新朗读。", "error");
      }
    }
  }

  async function speak(button, text, voice = "mandarin") {
    if (readMode.value === "off") return;
    if (readVoice.value !== "model") voice = readVoice.value;
    if (capture) { report("请先结束语音输入，再朗读回复。"); return; }
    const {conversation, message} = button.dataset;
    const key = conversation && message ? JSON.stringify([conversation, message, text, voice]) : null;
    if (speech && key !== null && speech.key === key && speech.button !== button) {
      // A transcript redraw may replace the button while its request or player is active.
      const old = speech.button;
      buttonState(button, old.dataset.state, old.title, old.getAttribute("aria-pressed") === "true");
      buttonState(old, "idle", "朗读", false);
      speech.button = button;
      if (button.dataset.state === "ready") await play(speech);
      return;
    }
    if (speech?.button === button && speech.key === key) {
      if (button.dataset.state === "ready") await play(speech);
      else { releaseSpeech(); report(""); }
      return;
    }
    releaseSpeech();
    text = text.trim();
    if (!text) return;
    if (Array.from(text).length > speechLimit) {
      report("回复超过朗读上限（" + speechLimit.toLocaleString() + " 字）。", "error");
      return;
    }
    const job = {button, key, controller: new AbortController()};
    speech = job;
    try {
      let audio = cachedClip(key);
      if (!audio) {
        buttonState(button, "loading", "取消朗读", true);
        report("正在生成朗读语音…");
        const response = await fetch("/v1/audio/speech", {
          method: "POST", headers: {"Content-Type": "application/json"}, cache: "no-store",
          body: JSON.stringify({model: "tts-1", input: text, voice, response_format: "wav"}),
          signal: job.controller.signal
        });
        if (speech !== job) return;
        await checkResponse(response, "朗读");
        const type = (response.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
        if (type !== "audio/wav") throw new Error("朗读接口返回了非 WAV 音频。");
        audio = await response.blob();
        if (speech !== job) return;
        if (!audio.size) throw new Error("朗读接口返回了空音频。");
        rememberClip(key, conversation, audio);
      }
      job.url = URL.createObjectURL(audio);
      job.player = new Audio(job.url);
      job.player.onended = () => {
        if (speech === job) { releaseSpeech(); report(""); }
      };
      job.player.onerror = () => {
        if (speech !== job) return;
        forgetClip(key);
        releaseSpeech();
        report("无法播放返回的 WAV 音频，请重新朗读。", "error");
      };
      await play(job);
    } catch (error) {
      if (speech !== job) return;
      forgetClip(key);
      releaseSpeech();
      report(error.message || "朗读失败，请重试。", "error");
    }
  }

  fileInput.accept = extensions.join(",");
  upload.addEventListener("click", () => {
    selectingFile = true;
    fileInput.click();
  });
  fileInput.addEventListener("cancel", () => { selectingFile = false; });
  fileInput.addEventListener("change", () => {
    const file = fileInput.files[0];
    fileInput.value = "";
    if (selectingFile && file) transcribe(beginCapture(), file, file.name);
    selectingFile = false;
  });
  record.addEventListener("click", () => {
    if (record.dataset.state === "recording") {
      micState("finishing");
      if (capture.recorder.state !== "inactive") capture.recorder.stop();
    } else if (capture) {
      releaseCapture();
      report("已取消语音输入。");
    } else if (canRecord) {
      startRecording();
    }
  });
  micState("idle");
  document.addEventListener("chat:conversationchange", cancel);
  window.addEventListener("pagehide", clearAudio);
  function completed(button, text, voice) {
    if (readMode.value === "auto" && !document.hidden && !speech && !capture) {
      void speak(button, text, voice);
    }
  }
  window.chatVoice = {speak, completed, cancel, forgetConversation, clearAudio, stopButton};
})();
