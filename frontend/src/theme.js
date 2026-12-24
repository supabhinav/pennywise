const dark = matchMedia('(prefers-color-scheme: dark)')

export const currentTheme = () => localStorage.getItem('theme') || 'system'
export function applyTheme(choice) {
  if (choice) localStorage.setItem('theme', choice)
  const theme = currentTheme()
  document.documentElement.classList.toggle('dark', theme === 'dark' || (theme === 'system' && dark.matches))
}
dark.addEventListener('change', () => applyTheme())
