import { describe, expect, it } from 'vitest'
import { isLlamaModel } from './ai'
import { signalLabel } from './signals'

describe('signalLabel', () => {
  it('gives plain words for a known signal', () => {
    expect(signalLabel('trace_first')).toBe('First to fail in the failing traces')
  })

  it('shows an unknown signal as it is', () => {
    expect(signalLabel('something_new')).toBe('something_new')
  })
})

describe('isLlamaModel', () => {
  it('recognizes Llama models in any letter case', () => {
    expect(isLlamaModel('llama3.2:3b')).toBe(true)
    expect(isLlamaModel('Llama-3')).toBe(true)
  })

  it('does not label other models as Llama', () => {
    expect(isLlamaModel('mistral:7b')).toBe(false)
  })
})