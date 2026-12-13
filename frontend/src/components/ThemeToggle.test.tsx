// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { THEME_STORAGE_KEY } from '../lib/theme'
import ThemeToggle from './ThemeToggle'

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  document.documentElement.removeAttribute('data-theme')
})

function pressed(name: string): string | null {
  return screen.getByRole('button', { name }).getAttribute('aria-pressed')
}

describe('ThemeToggle', () => {
  it('starts on Auto when nothing is saved', () => {
    render(<ThemeToggle />)

    expect(pressed('Auto')).toBe('true')
    expect(document.documentElement.hasAttribute('data-theme')).toBe(false)
  })

  it('applies and saves the choice', () => {
    render(<ThemeToggle />)

    fireEvent.click(screen.getByRole('button', { name: 'Dark' }))

    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark')
    expect(pressed('Dark')).toBe('true')
    expect(pressed('Auto')).toBe('false')
  })

  it('starts from the saved choice', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'light')
    render(<ThemeToggle />)

    expect(pressed('Light')).toBe('true')
    expect(document.documentElement.getAttribute('data-theme')).toBe('light')
  })

  it('goes back to the system setting with Auto', () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, 'dark')
    render(<ThemeToggle />)

    fireEvent.click(screen.getByRole('button', { name: 'Auto' }))

    expect(document.documentElement.hasAttribute('data-theme')).toBe(false)
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull()
  })
})