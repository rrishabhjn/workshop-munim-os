/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", '"Helvetica Neue"', "Helvetica", "Arial", "sans-serif"],
      },
      colors: {
        tfc: {
          oxblood: "#4F171A",
          espresso: "#3E1518",
          terracotta: "#7A2B24",
          linen: "#F6F1EA",
          travertine: "#EFE9E0",
          sand: "#E5DDD2",
          blush: "#F9EFEF",
          "blush-border": "#DEC4C5",
        },
        stone: {
          50: "#FAF7F2",
          100: "#F6F1EA",
          200: "#E8DFD3",
          300: "#D6C8B8",
          400: "#A69688",
          500: "#7A6A5F",
          600: "#5D4D45",
          700: "#473631",
          800: "#3A2221",
          900: "#3E1518",
          950: "#260C0E",
        },
      },
    },
  },
  plugins: [],
};
