// 時間のかかる送信（写真のアップロードなど）で、送信中であることを示し、二重送信を防ぐ。
// - data-sending-label: 値を送信中のボタンの文言に使う
// - data-submit-once: 文言は変えず、ボタンを押せなくするだけ（アイコン入りのボタンなど）
(() => {
  const FORM = "form[data-sending-label], form[data-submit-once]";

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches(FORM) || event.defaultPrevented) return;
    if (form.getAttribute("aria-busy") === "true") {
      event.preventDefault();
      return;
    }
    form.setAttribute("aria-busy", "true");
    const label = form.dataset.sendingLabel;
    const buttons = form.querySelectorAll("button[type=submit]");
    if (label) {
      for (const button of buttons) {
        button.dataset.label = button.textContent;
        button.textContent = label;
      }
    }
    // この場で無効にすると、押したボタンの name / value が送られない。送る内容が決まってから無効にする
    setTimeout(() => {
      for (const button of buttons) button.disabled = true;
    });
  });

  // 「戻る」で送信中の画面がそのまま復元されたときは、もう一度送れる状態に戻す
  window.addEventListener("pageshow", (event) => {
    if (!event.persisted) return;
    for (const form of document.querySelectorAll(FORM)) {
      if (form.getAttribute("aria-busy") !== "true") continue;
      form.removeAttribute("aria-busy");
      for (const button of form.querySelectorAll("button[type=submit]")) {
        if (button.dataset.label !== undefined) button.textContent = button.dataset.label;
        button.disabled = false;
      }
    }
  });
})();
