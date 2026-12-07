(function () {
  const cfg = window.CHAT_CONFIG || {};
  const listEl = document.getElementById("message-list");
  const emptyEl = document.getElementById("empty-state");
  const contentEl = document.getElementById("content");
  const counterEl = document.getElementById("counter");
  const hintEl = document.getElementById("send-hint");
  const sendBtn = document.getElementById("send-btn");
  const composer = document.getElementById("composer");
  const bannerEl = document.getElementById("banner");
  const onlineCountEl = document.getElementById("online-count");
  const onlineListEl = document.getElementById("online-list");
  const logoutBtn = document.getElementById("logout-btn");

  const state = { messages: [], seen: new Set(), sending: false };

  async function api(url, options) {
    const response = await fetch(url, Object.assign({ credentials: "same-origin" }, options || {}));
    let data = {};
    try { data = await response.json(); } catch (err) { data = {}; }
    if (response.status === 401) {
      window.location.href = "/login";
      throw new Error("unauthorized");
    }
    if (!response.ok) {
      const error = new Error(data.message || "请求失败");
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }

  function formatTime(ts) {
    if (!ts) return "";
    const date = new Date(ts);
    if (Number.isNaN(date.getTime())) return "";
    const pad = function (n) { return String(n).padStart(2, "0"); };
    return pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
  }

  function isNearBottom() {
    return listEl.scrollHeight - listEl.scrollTop - listEl.clientHeight < 90;
  }

  function scrollToBottom() {
    listEl.scrollTop = listEl.scrollHeight;
  }

  function render() {
    const nearBottom = isNearBottom();
    listEl.querySelectorAll(".message").forEach(function (node) { node.remove(); });
    const fragment = document.createDocumentFragment();
    state.messages.forEach(function (message) {
      const own = message.nickname === cfg.nickname;
      const row = document.createElement("div");
      row.className = "message" + (own ? " own" : "");

      const bubble = document.createElement("div");
      bubble.className = "bubble";

      const meta = document.createElement("div");
      meta.className = "msg-meta";

      const nick = document.createElement("span");
      nick.className = "msg-nick";
      nick.textContent = message.nickname == null ? "" : String(message.nickname);

      const time = document.createElement("span");
      time.className = "msg-time";
      time.textContent = formatTime(message.ts);

      const content = document.createElement("div");
      content.className = "msg-content";
      content.textContent = message.content == null ? "" : String(message.content);

      meta.appendChild(nick);
      meta.appendChild(time);
      bubble.appendChild(meta);
      bubble.appendChild(content);
      row.appendChild(bubble);
      fragment.appendChild(row);
    });
    listEl.appendChild(fragment);
    emptyEl.hidden = state.messages.length > 0;
    if (nearBottom) scrollToBottom();
  }

  function mergeMessages(incoming) {
    let changed = false;
    incoming.forEach(function (message) {
      const key = message.key || message.idem_key;
      if (!key || state.seen.has(key)) return;
      state.seen.add(key);
      state.messages.push(message);
      changed = true;
    });
    if (!changed) return;
    state.messages.sort(function (a, b) {
      const ta = a.ts || 0, tb = b.ts || 0;
      if (ta !== tb) return ta - tb;
      return (a.seq || 0) - (b.seq || 0);
    });
    if (state.messages.length > 200) state.messages = state.messages.slice(-200);
    render();
  }

  async function pollMessages() {
    try {
      const data = await api("/api/messages");
      mergeMessages(data.messages || []);
    } catch (err) {
      if (err.message !== "unauthorized") showHint("实时消息暂时拉取失败", "error");
    }
  }

  async function pollOnline() {
    try {
      const data = await api("/api/online");
      const names = data.nicknames || [];
      onlineCountEl.textContent = String(data.count || 0);
      onlineListEl.innerHTML = "";
      if (!names.length) {
        const li = document.createElement("li");
        li.className = "online-empty";
        li.textContent = "暂无在线用户";
        onlineListEl.appendChild(li);
        return;
      }
      names.forEach(function (name) {
        const li = document.createElement("li");
        if (name === cfg.nickname) li.className = "self";
        const dot = document.createElement("span");
        dot.className = "dot";
        const span = document.createElement("span");
        span.textContent = name;
        li.appendChild(dot);
        li.appendChild(span);
        onlineListEl.appendChild(li);
      });
    } catch (err) {
      if (err.message !== "unauthorized") onlineCountEl.textContent = "?";
    }
  }

  async function pollStatus() {
    try {
      const response = await fetch("/api/status", { credentials: "same-origin" });
      const data = await response.json();
      if (data.degraded) {
        bannerEl.hidden = false;
        bannerEl.textContent = data.banner || "MySQL 暂不可用，当前处于降级模式";
      } else {
        bannerEl.hidden = true;
        bannerEl.textContent = "";
      }
    } catch (err) {
      bannerEl.hidden = false;
      bannerEl.textContent = "服务状态检查失败，请确认 Redis / MySQL 是否运行";
    }
  }

  function showHint(text, kind) {
    hintEl.textContent = text || "";
    hintEl.className = "send-hint" + (kind ? " " + kind : "");
    if (text) {
      window.clearTimeout(showHint.timer);
      showHint.timer = window.setTimeout(function () {
        hintEl.textContent = "";
        hintEl.className = "send-hint";
      }, 4500);
    }
  }

  function updateCounter() {
    const length = contentEl.value.length;
    counterEl.textContent = length + "/" + cfg.maxContent;
    counterEl.className = "counter" + (length > cfg.maxContent ? " over" : "");
  }

  async function sendMessage() {
    const content = contentEl.value.trim();
    if (!content) return;
    if (content.length > cfg.maxContent) {
      showHint("消息不能超过 " + cfg.maxContent + " 字", "error");
      return;
    }
    if (state.sending) return;
    state.sending = true;
    sendBtn.disabled = true;
    try {
      const data = await api("/api/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content: content }),
      });
      contentEl.value = "";
      updateCounter();
      showHint("已发送", "ok");
      mergeMessages([data.message]);
      scrollToBottom();
    } catch (err) {
      if (err.message === "unauthorized") return;
      if (err.status === 429) {
        showHint(err.data && err.data.message ? err.data.message : "重复内容，请稍后再试", "error");
      } else {
        showHint(err.message || "发送失败", "error");
      }
    } finally {
      state.sending = false;
      sendBtn.disabled = false;
      contentEl.focus();
    }
  }

  composer.addEventListener("submit", function (event) {
    event.preventDefault();
    sendMessage();
  });

  contentEl.addEventListener("input", updateCounter);
  contentEl.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  });

  logoutBtn.addEventListener("click", async function () {
    logoutBtn.disabled = true;
    try {
      await api("/api/logout", { method: "POST" });
    } catch (err) {
      // 请求失败也回到登录页，服务端令牌会自然过期
    }
    window.location.href = "/login";
  });

  async function heartbeat() {
    try { await api("/api/heartbeat", { method: "POST" }); } catch (err) { /* ignore */ }
  }

  updateCounter();
  pollMessages().then(function () { scrollToBottom(); });
  pollOnline();
  pollStatus();
  heartbeat();

  window.setInterval(pollMessages, 2000);
  window.setInterval(pollOnline, 5000);
  window.setInterval(pollStatus, 10000);
  window.setInterval(heartbeat, 30000);
})();
