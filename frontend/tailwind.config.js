/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#F6F6F3",
        surface: "#FFFFFF",
        ink: "#14181F",
        muted: "#5B6472",
        line: "#E2E5E9",
        forest: {
          50: "#EEF5F0",
          100: "#D5E8DB",
          600: "#1D6B3C",
          700: "#14532D",
          800: "#0F3F22",
        },
      },
      fontFamily: {
        sans: ['"IBM Plex Sans"', "system-ui", "-apple-system", "sans-serif"],
        mono: ['"IBM Plex Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
    },
  },
  plugins: [],
};
