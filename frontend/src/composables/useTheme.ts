import { ref } from 'vue'

export type Theme = 'dark' | 'light'

function stored(): Theme {
  return localStorage.getItem('theme') === 'light' ? 'light' : 'dark'
}

function apply(t: Theme): void {
  const el = document.documentElement
  el.classList.remove('dark', 'light')
  el.classList.add(t)
}

// Module-level singleton so every consumer shares one reactive theme.
const theme = ref<Theme>(stored())
apply(theme.value)

export function useTheme() {
  function setTheme(t: Theme): void {
    theme.value = t
    localStorage.setItem('theme', t)
    apply(t)
  }
  function toggle(): void {
    setTheme(theme.value === 'dark' ? 'light' : 'dark')
  }
  return { theme, toggle, setTheme }
}
