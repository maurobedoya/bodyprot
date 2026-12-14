import { useSyncExternalStore } from 'react'

export type Theme = 'light' | 'dark'

function subscribe(cb: () => void) {
  const mo = new MutationObserver(cb)
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  return () => mo.disconnect()
}
const read = (): Theme => (document.documentElement.dataset.theme === 'light' ? 'light' : 'dark')

/** The current light / dark theme, re-rendering when it changes. */
export function useTheme(): Theme {
  return useSyncExternalStore(subscribe, read, read)
}

/** Line colours for the body hologram on a white background. */
export const BODY_INKS: Record<string, string> = {
  graphite: '#1d2733',
  cobalt: '#2353c9',
  teal: '#0b6f80',
}
/** Chosen light-mode body colour (`?ink=` overrides, for comparing). */
export function bodyInk(): string {
  const q = new URLSearchParams(location.search).get('ink')
  const k = q && BODY_INKS[q] ? q : localStorage.getItem('bodyprot-ink') || 'graphite'
  return BODY_INKS[k] ?? BODY_INKS.graphite
}
