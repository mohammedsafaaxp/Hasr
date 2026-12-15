import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { AI_SPEC, gtinCandidates, parseDate, parseGs1 } from '../src/gs1'

// the same cases the server parser is checked against (hasr/tests/test_gs1.py)
const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf-8')
const data = JSON.parse(read('../../hasr/tests/gs1_cases.json'))

// the phone's answer in the server's shape: no `expiry` shorthand, no empty fields
function serverShape(out) {
  if (!out) return out
  const { expiry, ...rest } = out
  return Object.fromEntries(Object.entries(rest).filter(([, v]) => v !== null))
}

describe('GS1 shared cases', () => {
  it('has enough cases', () => expect(data.cases.length).toBeGreaterThanOrEqual(25))

  for (const c of data.cases) {
    it(c.note, () => {
      const out = parseGs1(c.code, c.today || data.today)
      expect(serverShape(out)).toEqual(c.expected)
      if (out) expect(out.expiry).toBe(c.expected.expiry_date || c.expected.best_before || null)
    })
  }
})

describe('GS1 parser', () => {
  it('knows the same AIs as the server', () => {
    const py = read('../../hasr/gs1.py')
    const block = py.match(/AI_SPEC = \(\n([\s\S]*?)\n\)/)[1]
    const serverSpec = [...block.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join('')
    expect(AI_SPEC).toBe(serverSpec)
  })

  it('keeps gtin, batch and expiry on every result', () => {
    expect(parseGs1('(10)LOT-7')).toEqual({ gtin: null, batch: 'LOT-7', expiry: null })
  })

  it('reads the century from today', () => {
    expect(parseDate('760101', '2026-01-01')).toBe('2076-01-01')
    expect(parseDate('770101', '2026-01-01')).toBe('1977-01-01')
    const year = new Date().getFullYear()
    expect(parseDate(`${String((year + 10) % 100).padStart(2, '0')}0101`)).toBe(`${year + 10}-01-01`)
    expect(parseDate('2401')).toBeNull()
  })

  it('lists the forms of a GTIN', () => {
    expect(gtinCandidates('00000096385074')).toEqual(['00000096385074', '0000096385074', '000096385074', '96385074'])
  })
})
