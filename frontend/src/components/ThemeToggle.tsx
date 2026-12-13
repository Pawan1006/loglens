import { useLayoutEffect, useState } from 'react'
import { applyTheme, readTheme, saveTheme } from '../lib/theme'
import type { ThemeChoice } from '../lib/theme'
import './ThemeToggle.css'

const CHOICES: { value: ThemeChoice; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
]

// Three buttons: Auto (follow the system), Light and Dark. The pressed one is marked.
function ThemeToggle() {
  const [choice, setChoice] = useState<ThemeChoice>(readTheme)

  // A layout effect runs before the browser paints, so the saved theme shows without a flash.
  useLayoutEffect(() => {
    applyTheme(choice)
  }, [choice])

  function handleChoose(next: ThemeChoice) {
    setChoice(next)
    saveTheme(next)
  }

  return (
    <div className="theme-toggle" role="group" aria-label="Color theme">
      {CHOICES.map(({ value, label }) => (
        <button
          key={value}
          type="button"
          className="theme-option"
          aria-pressed={choice === value}
          onClick={() => handleChoose(value)}
        >
          {label}
        </button>
      ))}
    </div>
  )
}

export default ThemeToggle