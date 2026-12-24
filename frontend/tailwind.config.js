const color = (name) => `var(--${name})`

export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        page: color('page'), surface: color('surface'), sunken: color('sunken'), line: color('line'),
        ink: color('ink'), muted: color('muted'), accent: color('accent'), 'accent-soft': color('accent-soft'),
        'accent-ink': color('accent-ink'), good: color('good'), bad: color('bad'), warn: color('warn'),
        'good-soft': color('good-soft'), 'bad-soft': color('bad-soft'), 'warn-soft': color('warn-soft'),
      },
      fontFamily: { sans: ['"Segoe UI Variable Text"', '"Segoe UI"', 'system-ui', 'sans-serif'] },
      boxShadow: { card: '0 1px 2px rgb(0 0 0 / 0.04)', pop: '0 16px 48px rgb(0 0 0 / 0.22)' },
    },
  },
}
