/** @type {import('tailwindcss').Config} */
// デザイントークン（Material Design 3 由来）。色・フォント・角丸は CSS 変数を参照し、
// 実際の値はテーマごとに static/css/src/input.css で定義する（<html data-theme> で切替）。
// 変更後は `npm run build` で再生成する。
const colorTokens = [
  "background",
  "on-background",
  "surface",
  "surface-bright",
  "surface-dim",
  "surface-tint",
  "surface-variant",
  "surface-container-lowest",
  "surface-container-low",
  "surface-container",
  "surface-container-high",
  "surface-container-highest",
  "on-surface",
  "on-surface-variant",
  "inverse-surface",
  "inverse-on-surface",
  "primary",
  "on-primary",
  "primary-container",
  "on-primary-container",
  "primary-fixed",
  "primary-fixed-dim",
  "on-primary-fixed",
  "on-primary-fixed-variant",
  "inverse-primary",
  "secondary",
  "on-secondary",
  "secondary-container",
  "on-secondary-container",
  "secondary-fixed",
  "secondary-fixed-dim",
  "on-secondary-fixed",
  "on-secondary-fixed-variant",
  "tertiary",
  "on-tertiary",
  "tertiary-container",
  "on-tertiary-container",
  "tertiary-fixed",
  "tertiary-fixed-dim",
  "on-tertiary-fixed",
  "on-tertiary-fixed-variant",
  "error",
  "on-error",
  "error-container",
  "on-error-container",
  "outline",
  "outline-variant",
  "success",
  "success-container",
  "on-success-container",
  "warning-container",
  "on-warning-container",
];

const colors = Object.fromEntries(
  colorTokens.map((token) => [token, `rgb(var(--c-${token}) / <alpha-value>)`]),
);

module.exports = {
  // `dark:` はナイトガーデンと、「端末に合わせる」で端末がダーク表示のときに効く
  darkMode: [
    "variant",
    [
      '&:is([data-theme="night"] *)',
      '@media (prefers-color-scheme: dark) { &:is([data-theme="auto"] *) }',
    ],
  ],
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
        headline: ["var(--font-display)"],
        body: ["var(--font-body)"],
        label: ["var(--font-body)"],
      },
      borderRadius: {
        md: "var(--radius-sm)",
        DEFAULT: "var(--radius)",
        lg: "var(--radius-lg)",
        xl: "var(--radius-xl)",
        "2xl": "var(--radius-2xl)",
        "3xl": "var(--radius-3xl)",
        full: "9999px",
      },
    },
  },
  plugins: [
    require("@tailwindcss/forms"),
    require("@tailwindcss/typography"),
    require("@tailwindcss/container-queries"),
  ],
};
