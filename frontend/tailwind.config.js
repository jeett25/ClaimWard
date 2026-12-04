/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        olive: {
          light: "#A3B18A",  // Primary pale olive green
          dark: "#1B4332",   // Forest green — primary brand colour
          sage: "#DADFCB",   // Secondary sage
        },
        cream: {
          white: "#FAF9F3",  // Cream white
          ivory: "#F3F0E6",  // Warm ivory
        },
        text: {
          primary: "#28352A", // Primary text
          muted: "#667263",   // Muted text
        },
        feedback: {
          error: "#B94A48",   // Error
          success: "#477A52", // Success
        }
      },
    },
  },
  plugins: [],
}
