// 写真を送る前に端末側で縮小し、アップロードの待ち時間を短くする。
// 保存時の上限（長辺 2048px。config/settings/base.py の BONSAI_IMAGE_MAX_LONG_EDGE）に合わせるので、
// 保存される写真の大きさは変わらない。縮小できないときは、選んだ写真をそのまま送る。
(() => {
  const MAX_LONG_EDGE = 2048;
  const JPEG_QUALITY = 0.9;
  const working = new WeakMap(); // 入力欄 → 縮小中の処理

  async function shrink(file) {
    // 写真の向き（EXIF）は読み込み時に反映される
    const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = MAX_LONG_EDGE / Math.max(bitmap.width, bitmap.height);
    if (scale >= 1) {
      bitmap.close();
      return file;
    }
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff"; // 透明な部分は、サーバー側の処理と同じく白にする
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.imageSmoothingQuality = "high";
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    bitmap.close();
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
    if (!blob || blob.size >= file.size) return file;
    const name = file.name.replace(/\.[^.]*$/, "") + ".jpg";
    return new File([blob], name, { type: "image/jpeg", lastModified: file.lastModified });
  }

  async function replaceWithSmaller(input, file) {
    try {
      const smaller = await shrink(file);
      // 縮小中に選び直されていたら、新しい選択を優先する
      if (smaller === file || input.files[0] !== file) return;
      const transfer = new DataTransfer();
      transfer.items.add(smaller);
      input.files = transfer.files;
    } catch {
      // 読めない形式など。選んだ写真をそのまま送り、判定はサーバーに任せる
    }
  }

  document.addEventListener("change", (event) => {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || input.type !== "file") return;
    const file = input.files[0];
    if (!file || input.files.length > 1 || !file.type.startsWith("image/")) {
      working.delete(input);
      return;
    }
    const task = replaceWithSmaller(input, file).finally(() => {
      if (working.get(input) === task) working.delete(input);
    });
    working.set(input, task);
  });

  // 縮小が終わる前に送信されたら、終わるのを待ってから送る。
  // 送信中表示（submit_feedback.js）より先に動くよう、capture で受け取る
  document.addEventListener(
    "submit",
    async (event) => {
      const form = event.target;
      const tasks = [...form.querySelectorAll("input[type=file]")]
        .map((input) => working.get(input))
        .filter(Boolean);
      if (!tasks.length) return;
      event.preventDefault();
      event.stopPropagation();
      if (form.dataset.waitingPhoto) return;
      form.dataset.waitingPhoto = "true";
      const submitter = event.submitter;
      await Promise.all(tasks);
      delete form.dataset.waitingPhoto;
      form.requestSubmit(submitter);
    },
    true,
  );
})();
