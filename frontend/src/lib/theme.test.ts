// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { applyTheme, parseTheme, readTheme } from './theme'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('parseTheme', () => {
  it('keeps "light" and "dark"', () => {
    expect(parseTheme('light')).toBe('light')
    expect(parseTheme('dark')).toBe('dark')
  })

  it('treats anything else as "auto"', () => {
    expect(parseTheme(null)).toBe('auto')
    expect(parseTheme('')).toBe('auto')
    expect(parseTheme('blue')).toBe('auto')
  })
})

describe('applyTheme', () => {
  it('sets the attribute for light and dark and removes it for auto', () => {
    const element = document.createElement('div')

    applyTheme('dark', element)
    expect(element.getAttribute('data-theme')).toBe('dark')

    applyTheme('light', element)
    expect(element.getAttribute('data-theme')).toBe('light')

    applyTheme('auto', element)
    expect(element.hasAttribute('data-theme')).toBe(false)
  })
})

describe('readTheme', () => {
  it('falls back to "auto" when the browser blocks storage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked')
    })

    expect(readTheme()).toBe('auto')
  })
})