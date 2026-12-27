/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        linen: {
          50: '#fcfcfd',
          100: '#f7f8fa',
          200: '#f1f3f6',
          300: '#e5e8ee',
          400: '#d7dce4',
          500: '#bec5d0',
          600: '#8892a0',
          700: '#5d6776',
          800: '#39414d',
          900: '#1c2430',
        },
        charcoal: {
          50: '#f6f6f6',
          100: '#e7e7e8',
          200: '#d0d1d2',
          700: '#383a3d',
          800: '#222527',
          900: '#191b1a',
          950: '#111312',
        },
        terracotta: {
          50: '#fdf4f2',
          100: '#fce6e3',
          200: '#f9cfca',
          500: '#e05a47',
          600: '#c84b31',
          700: '#a63b25',
        },
        sage: {
          50: '#f3f7f4',
          100: '#e4eee6',
          200: '#cbded0',
          600: '#3d6b52',
          700: '#2d5a3f',
          800: '#21432f',
        },
        brand: {
          50: '#f0f5fa',
          100: '#e0ecf5',
          500: '#1e6091',
          600: '#164e78',
          700: '#113d5e',
        }
      },
      fontFamily: {
        serif: [
          '"Fraunces"',
          '"Newsreader"',
          'Georgia',
          'serif'
        ],
        sans: [
          'Inter',
          '-apple-system',
          'BlinkMacSystemFont',
          '"Segoe UI"',
          'sans-serif'
        ],
        mono: [
          '"JetBrains Mono"',
          'ui-monospace',
          'monospace'
        ]
      }
    },
  },
  plugins: [],
}
