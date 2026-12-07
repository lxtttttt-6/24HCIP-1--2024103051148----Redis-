(function () {
  const cfg = window.HISTORY_CONFIG || {};
  const listEl = document.getElementById("history-list");
  const statusEl = document.getElementById("history-status");
  const loadMoreBtn = document.getElementById("load-more");
  const earliestTip = document.getElementById("earliest-tip");

  let beforeId = null;
  let loaded = 0;
  let loading = false;
  let done = false;

  function formatTime(ts, fallback) {
    if (ts) {
      const date = new Date(ts);
      if (!Number.isNaN(date.getTime())) {
        const pad = function (n) { return String(n).padStart(2, "0"); };
        return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
          " " + pad(date.getHours()) + ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds());
      }
    }
    return fallback || "";
  }

  function renderRow(message) {
    const row = document.createElement("div");
    row.className = "history-row";

    const time = document.createElement("span");
    time.className = "history-time";
    time.textContent = formatTime(message.ts, message.sent_at);

    const nick = document.createElement("span");
    nick.className = "history-nick";
    nick.textContent = message.nickname || "";

    const content = document.createElement("span");
    content.className = "history-content";
    content.textContent = message.content || "";

    row.appendChild(time);
    row.appendChild(nick);
    row.appendChild(content);
    return row;
  }

  async function loadPage() {
    if (loading || done) return;
    loading = true;
    loadMoreBtn.disabled = true;
    loadMoreBtn.textContent = "正在加载…";
    try {
      let url = "/api/history?limit=" + encodeURIComponent(cfg.pageSize || 20);
      if (beforeId) url += "&before_id=" + encodeURIComponent(beforeId);
      const response = await fetch(url, { credentials: "same-origin" });
      const data = await response.json().catch(function () { return {}; });
      if (response.status === 401) {
        window.location.href = "/login";
        return;
      }
      if (!response.ok) {
        statusEl.textContent = data.message || "历史消息加载失败";
        earliestTip.hidden = true;
        done = true;
        loadMoreBtn.hidden = true;
        return;
      }
      const messages = data.messages || [];
      messages.forEach(function (message) { listEl.appendChild(renderRow(message)); });
      loaded += messages.length;
      statusEl.textContent = "已加载 " + loaded + " 条历史消息";
      if (data.has_more) {
        beforeId = data.next_before_id;
        loadMoreBtn.disabled = false;
        loadMoreBtn.textContent = "加载更早的消息";
      } else {
        done = true;
        loadMoreBtn.hidden = true;
        earliestTip.hidden = false;
      }
    } catch (err) {
      statusEl.textContent = "网络异常，历史消息加载失败";
      loadMoreBtn.disabled = false;
      loadMoreBtn.textContent = "重试";
    } finally {
      loading = false;
    }
  }

  loadMoreBtn.addEventListener("click", loadPage);
  loadPage();
})();
