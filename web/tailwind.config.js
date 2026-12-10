/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        cream: "#F8FAFC",
        "cream-soft": "#F1F5F9",
        "cream-dark": "#E2E8F0",
        line: "#E2E8F0",
        ink: "#0F172A",
        "ink-soft": "#64748B",
        primary: "#EA580C",
        "primary-soft": "#FFF7ED",
        "primary-hover": "#C2410C",
      },
      fontFamily: {
        sans: ["'Be Vietnam Pro'", "Inter", "Segoe UI", "system-ui", "sans-serif"],
      },
      boxShadow: {
        xs: "0 1px 2px 0 rgba(15, 23, 42, 0.04)",
        card: "0 1px 3px 0 rgba(15, 23, 42, 0.05), 0 1px 2px -1px rgba(15, 23, 42, 0.04)",
        "card-hover": "0 8px 24px -6px rgba(15, 23, 42, 0.08), 0 2px 6px -2px rgba(15, 23, 42, 0.04)",
      },
      keyframes: {
        "loading-bar": {
          "0%": { transform: "translateX(-100%)" },
          "50%": { transform: "translateX(60%)" },
          "100%": { transform: "translateX(220%)" },
        },
      },
      animation: {
        "loading-bar": "loading-bar 1.1s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};
