(function () {
  var state = {
    streaming: false,
    composing: false,
    pollTimer: null,
    renderKey: ""
  };

  function $(id) { return document.getElementById(id); }

  function status(text) { $("status").textContent = text || ""; }

  function nearBottom() {
    var el = $("msgs");
    return el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  }

  function scrollDown(force) {
    var el = $("msgs");
    if (force || nearBottom()) el.scrollTop = el.scrollHeight;
  }

  function bubble(role, text) {
    var el = document.createElement("div");
    el.className = "msg " + (role === "user" ? "user" : role === "system" ? "system" : "assistant");
    el.textContent = text || "";
    return el;
  }

  function render(messages) {
    var el = $("msgs");
    var stick = nearBottom();
    el.innerHTML = "";
    (messages || []).forEach(function (msg) {
      if (!msg || !msg.content) return;
      el.appendChild(bubble(msg.role === "user" ? "user" : "assistant", msg.content));
    });
    if (stick) scrollDown(true);
  }

  function refresh() {
    if (state.streaming) return;
    return pywebview.api.history().then(function (data) {
      var messages = (data && data.messages) || [];
      var key = messages.length + ":" + (messages.length ? messages[messages.length - 1].content.length : 0);
      if (key !== state.renderKey) {
        state.renderKey = key;
        render(messages);
      }
    }).catch(function (error) { status("读取会话失败：" + error); });
  }

  function beginSend(text) {
    if (state.streaming) return;
    var el = $("msgs");
    el.appendChild(bubble("user", text));
    var reply = bubble("assistant", "");
    reply.classList.add("typing");
    el.appendChild(reply);
    scrollDown(true);
    state.streaming = true;
    $("input").value = "";
    $("send").disabled = true;
    status("Kirara 正在输入…");
    return reply;
  }

  window.kiraraStream = function (event) {
    if (!event || event.event !== "token") return;
    var el = $("msgs");
    var last = el.lastElementChild;
    if (!last) return;
    last.textContent += event.content || "";
    scrollDown(false);
  };

  function send() {
    var input = $("input");
    var text = (input.value || "").trim();
    if (!text || state.streaming) return;
    var reply = beginSend(text);
    Promise.resolve(pywebview.api.send(text)).then(function (result) {
      state.streaming = false;
      $("send").disabled = false;
      if (!result || !result.ok) {
        status((result && result.error) || "发送失败");
      } else {
        status("");
      }
      if (result && result.text && reply) reply.textContent = result.text;
      if (reply) reply.classList.remove("typing");
      state.renderKey = "";
      return refresh();
    }).catch(function (error) {
      state.streaming = false;
      $("send").disabled = false;
      status("发送失败：" + error);
      if (reply) reply.classList.remove("typing");
    });
  }

  function boot() {
    var bootLayer = $("boot");
    if (bootLayer) bootLayer.remove();
    $("close").addEventListener("click", function () { pywebview.api.close(); });
    $("send").addEventListener("click", send);
    var input = $("input");
    input.addEventListener("compositionstart", function () { state.composing = true; });
    input.addEventListener("compositionend", function () { state.composing = false; });
    input.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" || event.shiftKey) return;
      if (state.composing || event.isComposing) return;
      event.preventDefault();
      send();
    });
    input.focus();
    refresh();
    state.pollTimer = setInterval(refresh, 2000);
  }

  if (window.pywebview && window.pywebview.api) {
    boot();
  } else {
    window.addEventListener("pywebviewready", boot);
  }
})();
