/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{vue,js,ts}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Backed by CSS variables (space-separated RGB channels) so a single
        // root class (.dark / .light) recolors the whole app. Triplet form
        // preserves Tailwind's /opacity modifiers.
        drone: {
          bg: 'rgb(var(--drone-bg) / <alpha-value>)',
          surface: 'rgb(var(--drone-surface) / <alpha-value>)',
          border: 'rgb(var(--drone-border) / <alpha-value>)',
          accent: 'rgb(var(--drone-accent) / <alpha-value>)',
          success: 'rgb(var(--drone-success) / <alpha-value>)',
          warning: 'rgb(var(--drone-warning) / <alpha-value>)',
          danger: 'rgb(var(--drone-danger) / <alpha-value>)',
          text: 'rgb(var(--drone-text) / <alpha-value>)',
          muted: 'rgb(var(--drone-muted) / <alpha-value>)',
        },
      },
    },
  },
  plugins: [],
}
