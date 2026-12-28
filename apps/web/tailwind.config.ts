import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: { 950: "#050e15", 900: "#07131b", 800: "#0c1f28", 700: "#12303d" },
        pitch: { 400: "#19c37d", 500: "#12a86a", 600: "#0e8a56" },
        ink: { 100: "#e8f5ef", 300: "#a9c7bc", 500: "#6c9185" },
      },
      fontFamily: { sans: ["Inter", "system-ui", "sans-serif"] },
    },
  },
  plugins: [],
};

export default config;
