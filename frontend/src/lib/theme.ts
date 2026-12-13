// The color theme choice: follow the system, or force light or dark.
// The choice is kept in the browser (localStorage) and applied as <html data-theme="...">.
// With "auto" there is no attribute, so the CSS follows the system setting.

export type ThemeChoice = 'auto' | 'light' | 'dark'

export const THEME_STORAGE_KEY = 'loglens-theme'

/** Anything that is not "light" or "dark" means "auto". */
export function parseTheme(value: string | null): ThemeChoice {
  return value === 'light' || value === 'dark' ? value : 'auto'
}

/** The saved choice. Storage can be blocked (private mode), so it never throws. */
export function readTheme(): ThemeChoice {
  try {
    return parseTheme(window.localStorage.getItem(THEME_STORAGE_KEY))
  } catch {
    return 'auto'
  }
}

/** Remember the choice. If storage is blocked the choice lasts until the page is closed. */
export function saveTheme(choice: ThemeChoice): void {
  try {
    if (choice === 'auto') window.localStorage.removeItem(THEME_STORAGE_KEY)
    else window.localStorage.setItem(THEME_STORAGE_KEY, choice)
  } catch {
    // Nothing to do: the choice still applies on this page.
  }
}

/** Put the choice on the page. "auto" removes the attribute so the system setting decides. */
export function applyTheme(choice: ThemeChoice, root: HTMLElement = document.documentElement): void {
  if (choice === 'auto') root.removeAttribute('data-theme')
  else root.setAttribute('data-theme', choice)
}