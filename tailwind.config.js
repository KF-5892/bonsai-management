/** @type {import('tailwindcss').Config} */
// Material Design 3 のデザイントークン（色・文字・角丸・影）の役割名を決める場所。
// 色・フォント・角丸の値はテーマごとに static/css/src/input.css の CSS 変数で持つ（<html data-theme> で切替）。
// ボタンやチップなどの部品も input.css にある。変更後は `npm run build` で再生成する。
// 色の使い分けは docs/デザインガイド.md「配色」。ここに役割を足したら、全テーマに値を足す。
const colorTokens = [
  "background",
  "on-background",
  "surface",
  "surface-container",
  "surface-container-high",
  "surface-container-highest",
  "on-surface",
  "on-surface-variant",
  "inverse-surface",
  "inverse-on-surface",
  "outline",
  "outline-variant",
  "primary",
  "on-primary",
  "inverse-primary",
  "secondary",
  "secondary-container",
  "on-secondary-container",
  "warning",
  "error",
  "on-error",
  "error-container",
  "on-error-container",
  "season-flower",
  "season-fruit",
  "season-foliage",
];

const colors = Object.fromEntries(
  colorTokens.map((token) => [token, `rgb(var(--c-${token}) / <alpha-value>)`]),
);

module.exports = {
  content: [
    "./templates/**/*.html",
    "./apps/**/templates/**/*.html",
    // フォーム部品のクラスは Python 側（apps/common/forms.py など）に書かれている
    "./apps/**/*.py",
  ],
  theme: {
    extend: {
      colors,
      fontFamily: {
        "body": ["var(--font-body)"]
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
    borderRadius: { "none": "0", "xs": "var(--radius-xs)", "sm": "var(--radius-sm)", "md": "var(--radius-md)", "lg": "var(--radius-lg)", "xl": "var(--radius-xl)", "full": "9999px" }
  },
  plugins: [
    require("@tailwindcss/forms"),
    require("@tailwindcss/typography"),
    require("@tailwindcss/container-queries"),
  ],
};
