import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const { findItem, groupCandidates, lineKey, openCandidates, qtyProblem, shownLines } = await import('../src/returns')
const { lang } = await import('../src/i18n')

beforeEach(() => {
  lang.value = 'en'
})

const cream = {
  item_code: 'CREAM',
  stock_uom: 'Nos',
  barcodes: [{ barcode: '6281007070444', uom: 'Nos' }],
  batches: [
    { batch_no: 'CR-1', expiry_date: '2027-03-15' },
    { batch_no: 'CR-2', expiry_date: '2027-06-30' },
  ],
}

describe('suggestions', () => {
  it('groups by kind in the order of the kinds', () => {
    const groups = groupCandidates([
      { return_type: 'Near expiry', item_code: 'A' },
      { return_type: 'Expired', item_code: 'B' },
      { return_type: 'Near expiry', item_code: 'C' },
    ])
    expect(groups.map((g) => [g.type, g.entries.map((e) => e.item_code)])).toEqual([
      ['Expired', ['B']],
      ['Near expiry', ['A', 'C']],
    ])
  })

  it('leaves out what the lines already take', () => {
    const cands = [
      { return_type: 'Expired', item_code: 'CREAM', batch_no: 'CR-1', qty: 5 },
      { return_type: 'Expired', item_code: 'MILK', batch_no: 'M-1', qty: 2 },
    ]
    const lines = [{ return_type: 'Expired', item_code: 'CREAM', batch_no: 'CR-1', qty: 3 }, { return_type: 'Expired', item_code: 'MILK', batch_no: 'M-1', qty: 2 }]
    expect(openCandidates(cands, lines)).toEqual([{ return_type: 'Expired', item_code: 'CREAM', batch_no: 'CR-1', qty: 2 }])
  })
})

describe('lines with what waits on the phone', () => {
  const server = [{ key: lineKey('CREAM', 'CR-1', 'Expired'), item_code: 'CREAM', item_name: 'Cream', batch_no: 'CR-1', return_type: 'Expired', qty: 5 }]
  const waiting = (args, local) => ({ method: 'returns.set_line', args, _local: local })

  it('a waiting change replaces the line, never adds to it', () => {
    const shown = shownLines(server, [waiting({ item_code: 'CREAM', batch_no: 'CR-1', return_type: 'Expired', qty: 2 })])
    expect(shown.map((l) => [l.item_name, l.qty, !!l.waiting])).toEqual([['Cream', 2, true]])
  })

  it('0 takes it off; a new item shows with its name from the phone', () => {
    const shown = shownLines(server, [
      waiting({ item_code: 'CREAM', batch_no: 'CR-1', return_type: 'Expired', qty: 0 }),
      waiting({ item_code: 'SOAP', batch_no: null, return_type: 'Damaged', qty: 1, reason: 'Other' }, { item_name: 'Soap' }),
    ])
    expect(shown.map((l) => [l.item_name, l.return_type, l.qty])).toEqual([['Soap', 'Damaged', 1]])
  })

  it('other waiting calls are not lines', () => {
    expect(shownLines(server, [{ method: 'counting.set_count', args: { item_code: 'CREAM', qty: 9 } }])).toEqual(server)
  })
})

describe('scans', () => {
  it('finds the item by its barcode', () => {
    expect(findItem([cream], '6281007070444')).toEqual({ item: cream, uom: 'Nos', batch_no: null })
  })

  it('a GS1 code names the batch, or the batch with its expiry date', () => {
    expect(findItem([cream], '(01)06281007070444(10)CR-2').batch_no).toBe('CR-2')
    expect(findItem([cream], '(01)06281007070444(17)270315').batch_no).toBe('CR-1')
  })

  it('an unknown code is looked up by the server', () => {
    expect(findItem([cream], '123')).toBeNull()
  })
})

describe('quantities', () => {
  it('refuses more than may go back, and fractions of whole units', () => {
    expect(qtyProblem(3, 2, true, 'Nos')).toBe('At most 2 can go back.')
    expect(qtyProblem(1.5, 5, true, 'Nos')).toBe('Type a whole number of Nos.')
    expect(qtyProblem(1.5, 5, false, 'Kg')).toBe('')
    expect(qtyProblem(0, 5, true, 'Nos')).toBe('')
  })
})
