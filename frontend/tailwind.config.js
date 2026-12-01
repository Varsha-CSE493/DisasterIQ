/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ivory: '#F7F5F0',
        canvas: '#FBFAF7',
        ink: {
          900: '#0F1B2A',
          700: '#25364A',
          500: '#4A5B6E',
          400: '#6B7C8E',
          300: '#8A99A8',
        },
        line: { DEFAULT: '#E4E0D8', strong: '#D3CDC2' },
        teal: { 600: '#0E7C74', 500: '#12948A', 100: '#DFF1EE' },
        emerald: { 600: '#2F7D5B', 100: '#E2F0E8' },
        amber: { 600: '#B4791C', 500: '#D79A2B', 100: '#FAEEDA' },
        danger: { 600: '#B0473C', 500: '#C9553F', 100: '#F8E5E1' },
      },
      fontFamily: {
        sans: ['"Inter var"', 'Inter', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
        display: ['"Söhne"', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      boxShadow: {
        card: '0 1px 2px rgba(15,27,42,0.04), 0 8px 24px -16px rgba(15,27,42,0.18)',
        lift: '0 2px 6px rgba(15,27,42,0.06), 0 18px 40px -24px rgba(15,27,42,0.28)',
      },
      borderRadius: { xl: '0.875rem', '2xl': '1.125rem' },
    },
  },
  plugins: [],
}
