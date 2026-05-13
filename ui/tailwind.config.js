/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./stats.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        'evse-bg': '#0A0E17',
        'evse-elevated': '#111827',
        'evse-card': '#161E2E',
        'evse-hover': '#1E293B',
        'evse-primary': '#00E5A0',
        'evse-primary-dim': '#00C98C',
        'evse-accent': '#00B4D8',
        'evse-evse': '#FFB627',
        'evse-bss': '#7B61FF',
        'evse-danger': '#FF4D6D',
        'evse-text': '#F1F5F9',
        'evse-text-secondary': '#94A3B8',
        'evse-text-muted': '#64748B',
        'evse-border': 'rgba(148, 163, 184, 0.12)',
      },
      fontFamily: {
        display: ["'Space Grotesk'", 'system-ui', 'sans-serif'],
        mono: ["'JetBrains Mono'", 'monospace'],
      },
    },
  },
  plugins: [],
};
