/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: 'rgb(var(--c-ink) / <alpha-value>)',
        'ink-soft': 'rgb(var(--c-ink-soft) / <alpha-value>)',
        body: 'rgb(var(--c-body) / <alpha-value>)',
        muted: 'rgb(var(--c-muted) / <alpha-value>)',
        canvas: 'rgb(var(--c-canvas) / <alpha-value>)',
        fog: 'rgb(var(--c-fog) / <alpha-value>)',
        line: 'rgb(var(--c-line) / <alpha-value>)',
        'line-strong': 'rgb(var(--c-line-strong) / <alpha-value>)',
        // Signature alphaXiv-inspired academic crimson accent.
        moss: 'rgb(var(--c-brand) / <alpha-value>)',
        'moss-deep': 'rgb(var(--c-brand-deep) / <alpha-value>)',
        'moss-soft': 'rgb(var(--c-brand-soft) / <alpha-value>)',
        // Warm amber for attention & paradigm tags.
        copper: 'rgb(var(--c-amber) / <alpha-value>)',
        'copper-soft': 'rgb(var(--c-amber-soft) / <alpha-value>)',
        rail: 'rgb(var(--c-rail) / <alpha-value>)',
        'rail-line': 'rgb(var(--c-rail-line) / <alpha-value>)',
        'rail-mute': 'rgb(var(--c-muted) / <alpha-value>)',
        error: 'rgb(var(--c-error) / <alpha-value>)',
        'error-soft': 'rgb(var(--c-error-soft) / <alpha-value>)',
        'error-line': 'rgb(var(--c-error-line) / <alpha-value>)',
        'code-ink': 'rgb(var(--c-code-ink) / <alpha-value>)'
      },
      fontFamily: {
        sans: [
          '"IBM Plex Sans"',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          'ui-sans-serif',
          'system-ui',
          'sans-serif'
        ],
        serif: [
          '"IBM Plex Serif"',
          '"Noto Serif SC"',
          'Georgia',
          'serif'
        ]
      },
      boxShadow: {
        soft: 'var(--shadow-soft)',
        lift: 'var(--shadow-lift)'
      },
      keyframes: {
        'fade-up': {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' }
        },
        'fade-in': {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' }
        }
      },
      animation: {
        'fade-up': 'fade-up 320ms cubic-bezier(0.22, 1, 0.36, 1) both',
        'fade-in': 'fade-in 200ms ease-out both'
      }
    }
  },
  plugins: []
}
