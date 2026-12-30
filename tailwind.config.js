/** @type {import('tailwindcss').Config} */
// Material Design 3 のデザイントークン（色・文字・角丸・影）の単一の定義元。
// ボタンやチップなどの部品は static/css/src/input.css にある。変更後は `npm run build` で再生成する。
module.exports = {
  content: [
    "./templates/**/*.html",
    "./apps/**/templates/**/*.html",
    // フォーム部品のクラスは Python 側（apps/common/forms.py など）に書かれている
    "./apps/**/*.py",
  ],
  theme: {
    extend: {
      // 色の役割。名前は M3 のまま、配色は次のルールで決める（docs/デザインガイド.md「配色」）
      //   1. 地・面・選択中は無彩色。色みを足さない
      //   2. 緑（千歳緑）は primary の 1 色だけ。押せるものと現在地に使い、面や装飾には使わない
      //   3. ほかの色は、状態（要注意・エラー）と季節（花・実・紅葉）を伝えるときだけ使う
      colors: {
        "background": "#ffffff",
        "on-background": "#1b1b1b",
        "surface": "#ffffff",
        "surface-container": "#f3f3f3",
        "surface-container-high": "#eeeeee",
        "surface-container-highest": "#e8e8e8",
        "on-surface": "#1b1b1b",
        "on-surface-variant": "#4c4c4c",
        "inverse-surface": "#303030",
        "inverse-on-surface": "#f1f1f1",
        "outline": "#777777",
        "outline-variant": "#d0d0d0",
        "primary": "#36563c",
        "on-primary": "#ffffff",
        "inverse-primary": "#b5cdb8",
        "secondary": "#5e5e5e",
        "secondary-container": "#dedede",
        "on-secondary-container": "#1b1b1b",
        "warning": "#8a5300",
        "error": "#ba1a1a",
        "on-error": "#ffffff",
        "error-container": "#ffdad6",
        "on-error-container": "#93000a",
        "season-flower": "#b14b6f",
        "season-fruit": "#c4501b",
        "season-foliage": "#a87b00"
      },
      fontFamily: {
        "body": ["Roboto", "Noto Sans JP", "sans-serif"]
      },
      // 文字の役割（M3 type scale）。和文が中心なので字間は既定のまま
      fontSize: {
        "headline-small": ["1.5rem", { lineHeight: "2rem", fontWeight: "400" }],
        "title-large": ["1.375rem", { lineHeight: "1.75rem", fontWeight: "400" }],
        "title-medium": ["1rem", { lineHeight: "1.5rem", fontWeight: "500" }],
        "title-small": ["0.875rem", { lineHeight: "1.25rem", fontWeight: "500" }],
        "body-large": ["1rem", { lineHeight: "1.5rem", fontWeight: "400" }],
        "body-medium": ["0.875rem", { lineHeight: "1.25rem", fontWeight: "400" }],
        "body-small": ["0.75rem", { lineHeight: "1rem", fontWeight: "400" }],
        "label-large": ["0.875rem", { lineHeight: "1.25rem", fontWeight: "500" }],
        "label-medium": ["0.75rem", { lineHeight: "1rem", fontWeight: "500" }],
        "label-small": ["0.6875rem", { lineHeight: "1rem", fontWeight: "500" }]
      },
      // 影は浮いている要素（FAB・スナックバーなど）だけに使う（M3 elevation）
      boxShadow: {
        "elevation-2": "0 1px 2px rgb(0 0 0 / .3), 0 2px 6px 2px rgb(0 0 0 / .15)",
        "elevation-3": "0 1px 3px rgb(0 0 0 / .3), 0 4px 8px 3px rgb(0 0 0 / .15)"
      }
    },
    // 角丸は M3 shape scale に限定する（入力欄 xs / チップ sm / カード md / FAB lg / ダイアログ xl）
    borderRadius: { "none": "0", "xs": "4px", "sm": "8px", "md": "12px", "lg": "16px", "xl": "28px", "full": "9999px" }
  },
  plugins: [
    require("@tailwindcss/forms"),
    require("@tailwindcss/typography"),
    require("@tailwindcss/container-queries"),
  ],
};
