// Run against the real page handlers in a fresh Chrome profile. All responses are local fixtures.
const requests = [];
window.fetch = async function (url, options) {
  if (url === "/usage") return Response.json({ data: { remaining: 2, limit: 2 } });
  if (url !== "/v1/chat/completions") throw new Error("Unexpected URL");
  const request = { messages: JSON.parse(options.body).messages };
  requests.push(request);
  const body = new ReadableStream({
    start(stream) {
      const delta = { choices: [{ delta: { content: "partial reply" } }] };
      stream.enqueue(new TextEncoder().encode("data: " + JSON.stringify(delta) + "\n\n"));
      // Queue abort completion so a new chat can start before the old reader settles.
      options.signal.addEventListener("abort", () => {
        setTimeout(() => stream.error(new DOMException("Stopped", "AbortError")), 0);
      });
    }
  });
  return new Response(body);
};

window.addEventListener("DOMContentLoaded", async () => {
  const input = document.getElementById("input");
  const send = document.getElementById("send");
  const stop = document.getElementById("stop");
  const history = () => JSON.parse(localStorage.getItem("fanzha.chat.v2")).messages;
  const settle = () => new Promise(resolve => setTimeout(resolve, 10));
  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  try {
    input.value = "first";
    send.click();
    await settle();
    document.getElementById("newChat").click();
    check(history().length === 0, "new chat retained history");
    input.value = "second";
    send.click();
    await settle();
    check(requests.length === 2, "new chat could not send immediately");
    check(requests[1].messages.length === 1 && requests[1].messages[0].content === "second",
          "old messages reached the new request");
    check(history().length === 1 && history()[0].content === "second", "old stream wrote into new chat");
    check(send.disabled && !stop.disabled, "old stream changed active controls");
    stop.click();
    await settle();
    check(history().length === 2 && history()[1].role === "assistant" &&
          history()[1].content === "partial reply", "Stop discarded the current partial reply");
    document.documentElement.dataset.historyTest = "passed";
  } catch (error) {
    document.documentElement.dataset.historyTest = "failed";
    document.body.append(error.message);
  }
});
