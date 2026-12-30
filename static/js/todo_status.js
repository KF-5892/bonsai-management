// やることのステータスを、画面を読み込み直さずに変える（やること一覧とホーム）。
// 送信先も結果の画面も通常のフォームと同じで、返ってきた画面から data-live の部分だけを差し替える。
// このスクリプトが動かないときは、今までどおり画面全体が切り替わる。
(() => {
  const FORM = "form[data-todo-status]";
  let queue = Promise.resolve(); // 続けて変更しても、押した順に保存する
  let waiting = 0;
  let latest = null; // 保存できた最後の変更と、その結果の画面

  const same = (a, b) => a.action === b.action && a.dataset.month === b.dataset.month && a.dataset.bonsai === b.dataset.bonsai;

  function notify(text, { undo, error = false } = {}) {
    const template = document.getElementById("todo-snackbar");
    const bar = template.content.firstElementChild.cloneNode(true);
    bar.querySelector("[data-text]").textContent = text;
    const button = bar.querySelector("[data-undo]");
    if (undo) {
      button.addEventListener("click", () => {
        bar.remove();
        undo();
      });
    } else {
      button.remove();
    }
    if (error) bar.setAttribute("role", "alert");
    bar.querySelector("[data-close]").addEventListener("click", () => bar.remove());
    let host = document.querySelector(".snackbar-host");
    if (!host) {
      host = document.createElement("div");
      host.className = "snackbar-host";
      document.querySelector("main").prepend(host);
    }
    host.querySelector("[data-todo-snackbar]")?.remove(); // 出すのは最新の 1 件だけ
    host.append(bar);
    if (!error) setTimeout(() => bar.remove(), 8000);
  }

  // 先読み済みの画面は変更前の内容なので捨てる（規則を入れ直すと、先読みもやり直しになる）
  function dropPrefetched() {
    for (const old of document.querySelectorAll("script[type=speculationrules]")) {
      const fresh = document.createElement("script");
      fresh.type = "speculationrules";
      fresh.textContent = old.textContent;
      old.remove();
      setTimeout(() => document.head.append(fresh));
    }
  }

  function swap(html) {
    const page = new DOMParser().parseFromString(html, "text/html");
    const parts = [...document.querySelectorAll("[data-live]")].map((now) => [
      now,
      page.querySelector(`[data-live="${now.dataset.live}"]`),
    ]);
    if (!parts.length || parts.some(([, next]) => !next)) return false;
    const focused = document.activeElement?.closest(FORM);
    for (const [now, next] of parts) now.replaceWith(document.adoptNode(next));
    if (focused) {
      // キーボードや読み上げの位置を失わないよう、同じ行か一覧の先頭へ戻す
      const again = [...document.querySelectorAll(FORM)].find((form) => same(form, focused));
      (again?.elements.status ?? document.querySelector('[data-live="results"]')).focus({ preventScroll: true });
    }
    return true;
  }

  async function save(change) {
    let failed = false;
    try {
      const response = await fetch(change.url, { method: "POST", body: change.body });
      if (response.status === 403) {
        location.reload(); // 画面が古い（別の画面でログインし直したなど）
        return;
      }
      if (!response.ok) throw new Error(String(response.status));
      latest = { change, html: await response.text() };
      dropPrefetched();
    } catch {
      failed = true;
      change.failed();
    }
    waiting -= 1;
    if (!waiting && latest) {
      // 続けて変更したときは、最後の結果だけを表示する
      const { change: saved, html } = latest;
      latest = null;
      if (!swap(html)) {
        location.reload(); // ログインが切れていた。読み直すとログイン画面へ移り、済めばこの画面に戻る
        return;
      }
      if (!failed) notify(`${saved.name}を「${saved.label}」にしました`, { undo: saved.undo });
    }
    if (failed) {
      notify("変更を保存できませんでした。通信状態を確かめて、もう一度お試しください。", { error: true });
    }
  }

  function send(change) {
    waiting += 1;
    queue = queue.then(() => save(change));
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!form.matches(FORM)) return;
    event.preventDefault();
    const select = form.elements.status;
    const before = form.dataset.todoStatus;
    const after = select.value;
    if (before === after) return;
    const row = form.closest("li");
    const labels = Object.fromEntries([...select.options].map((option) => [option.value, option.text]));
    const base = { url: form.action, name: form.dataset.name };
    const bodyWith = (status) => {
      const body = new FormData(form);
      body.set("status", status);
      return body;
    };
    const undoBody = bodyWith(before);

    form.dataset.todoStatus = after;
    row.setAttribute("aria-busy", "true");
    send({
      ...base,
      body: bodyWith(after),
      label: labels[after],
      undo: () => send({ ...base, body: undoBody, label: labels[before], failed: () => {} }),
      failed: () => {
        form.dataset.todoStatus = before;
        select.value = before;
        row.removeAttribute("aria-busy");
      },
    });
  });
})();
