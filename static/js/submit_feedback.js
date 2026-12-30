// 時間のかかる送信（写真のアップロードなど）で、送信中であることを示し、二重送信を防ぐ。
// 対象は data-sending-label を付けたフォーム。値を送信中のボタンの文言に使う。
document.addEventListener("submit", (event) => {
  const form = event.target;
  const label = form.dataset.sendingLabel;
  if (!label || event.defaultPrevented) return;
  if (form.getAttribute("aria-busy") === "true") {
    event.preventDefault();
    return;
  }
  form.setAttribute("aria-busy", "true");
  for (const button of form.querySelectorAll("button[type=submit]")) {
    button.dataset.label = button.textContent;
    button.textContent = label;
    button.disabled = true;
  }
});

// 「戻る」で送信中の画面がそのまま復元されたときは、もう一度送れる状態に戻す
window.addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  for (const form of document.querySelectorAll("form[data-sending-label][aria-busy=true]")) {
    form.removeAttribute("aria-busy");
    for (const button of form.querySelectorAll("button[type=submit]")) {
      button.textContent = button.dataset.label;
      button.disabled = false;
    }
  }
});
