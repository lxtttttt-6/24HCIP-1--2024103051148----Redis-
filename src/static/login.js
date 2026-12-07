(function () {
  const form = document.getElementById("login-form");
  const input = document.getElementById("nickname");
  const button = document.getElementById("login-btn");
  const error = document.getElementById("login-error");

  function showError(text) {
    error.textContent = text || "";
  }

  form.addEventListener("submit", async function (event) {
    event.preventDefault();
    const nickname = input.value.trim();
    if (!nickname) {
      showError("请输入昵称");
      input.focus();
      return;
    }
    button.disabled = true;
    button.textContent = "正在进入…";
    showError("");
    try {
      const response = await fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ nickname: nickname }),
      });
      const data = await response.json().catch(function () { return {}; });
      if (!response.ok) {
        showError(data.message || "登录失败，请重试");
        return;
      }
      window.location.href = "/chat";
    } catch (err) {
      showError("网络异常，请检查服务是否启动");
    } finally {
      button.disabled = false;
      button.textContent = "进入聊天室";
    }
  });
})();
