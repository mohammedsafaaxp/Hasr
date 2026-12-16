import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const { canOpenIncoming, fieldOf, qtyProblem, requestProgress, shownLines, transferBadge } = await import('../src/transfers')
const { lang } = await import('../src/i18n')

beforeEach(() => {
  lang.value = 'en'
})

const queued = (args, item_name) => ({ method: 'transfers.set_line', args, _local: { item_name } })

describe('lines with what waits on the phone', () => {
  const lines = [
    { key: 'MILK|', item_code: 'MILK', item_name: 'Milk', batch_no: null, expected_qty: 5, dispatched_qty: 2, received_qty: 0, damaged_qty: 0 },
    { key: 'CREAM|CR-1', item_code: 'CREAM', item_name: 'Cream', batch_no: 'CR-1', expected_qty: 0, dispatched_qty: 3, received_qty: 0, damaged_qty: 0 },
  ]

  it('a waiting load replaces the quantity on the truck and is marked', () => {
    const out = shownLines(lines, [queued({ item_code: 'MILK', qty: 4 })], 'dispatch')
    expect(out.find((l) => l.item_code === 'MILK')).toMatchObject({ dispatched_qty: 4, expected_qty: 5, waiting: true })
  })

  it('a new item appears with its name, and 0 takes a line off unless it was requested', () => {
    const out = shownLines(
      lines,
      [queued({ item_code: 'BUTTER', qty: 1 }, 'Butter'), queued({ item_code: 'CREAM', batch_no: 'CR-1', qty: 0 }), queued({ item_code: 'MILK', qty: 0 })],
      'dispatch',
    )
    expect(out.map((l) => [l.item_code, l.dispatched_qty])).toEqual([
      ['MILK', 0],
      ['BUTTER', 1],
    ])
    expect(out[1].item_name).toBe('Butter')
  })

  it('on arrival good and damaged units are kept apart, and other methods are ignored', () => {
    const blind = [{ key: 'MILK|', item_code: 'MILK', item_name: 'Milk', expected_qty: null, dispatched_qty: null, received_qty: 0, damaged_qty: 0 }]
    const out = shownLines(
      blind,
      [
        queued({ item_code: 'MILK', qty: 7, kind: 'good' }),
        queued({ item_code: 'MILK', qty: 1, kind: 'damaged', reason: 'Damaged' }),
        { method: 'returns.set_line', args: { item_code: 'MILK', qty: 9 } },
      ],
      'receipt',
    )
    expect(out).toHaveLength(1)
    expect(out[0]).toMatchObject({ received_qty: 7, damaged_qty: 1, damage_reason: 'Damaged', dispatched_qty: null })
  })

  it('a blind line nobody counted is not shown', () => {
    const blind = [{ key: 'MILK|', item_code: 'MILK', expected_qty: null, dispatched_qty: null, received_qty: 0, damaged_qty: 0 }]
    expect(shownLines(blind, [], 'receipt')).toEqual([])
  })

  it('the field a change sets', () => {
    expect(fieldOf('dispatch', 'damaged')).toBe('dispatched_qty')
    expect(fieldOf('receipt', 'good')).toBe('received_qty')
    expect(fieldOf('receipt', 'damaged')).toBe('damaged_qty')
  })
})

describe('the material request', () => {
  it('sums what is sent over the batches of a requested item', () => {
    const progress = requestProgress([
      { item_code: 'CREAM', batch_no: null, expected_qty: 5, dispatched_qty: 0 },
      { item_code: 'CREAM', batch_no: 'CR-1', expected_qty: 0, dispatched_qty: 2 },
      { item_code: 'CREAM', batch_no: 'CR-2', expected_qty: 0, dispatched_qty: 1 },
      { item_code: 'BUTTER', batch_no: null, expected_qty: 0, dispatched_qty: 4 },
    ])
    expect(progress).toEqual({ CREAM: { expected: 5, sent: 3 } })
  })
})

describe('lists', () => {
  it('badges follow the stage and who receives it', () => {
    expect(transferBadge({ status: 'In Progress' }, 'a').label).toBe('Loading')
    expect(transferBadge({ status: 'In Progress', review_note: 'fix' }, 'a').label).toBe('Sent back')
    expect(transferBadge({ status: 'In Transit' }, 'a').label).toBe('On the way')
    expect(transferBadge({ status: 'Receiving', received_by: 'b' }, 'a').label).toBe('Being received')
    expect(transferBadge({ status: 'Receiving', received_by: 'a' }, 'a').label).toBe('Receiving')
    expect(transferBadge({ status: 'Pending Receipt Approval', received_by: 'a' }, 'a').theme).toBe('orange')
  })

  it('a transfer someone else is receiving does not open', () => {
    expect(canOpenIncoming({ received_by: null }, 'a')).toBe(true)
    expect(canOpenIncoming({ received_by: 'a' }, 'a')).toBe(true)
    expect(canOpenIncoming({ received_by: 'b' }, 'a')).toBe(false)
  })
})

describe('quantities', () => {
  it('limits the load to the shelf and whole units', () => {
    expect(qtyProblem(3, 2, false, 'Nos')).toBe('At most 2 can be sent.')
    expect(qtyProblem(1.5, undefined, true, 'Nos')).toBe('Type a whole number of Nos.')
    expect(qtyProblem(2, 2, true, 'Nos')).toBe('')
    expect(qtyProblem(50, null, false, 'Nos')).toBe('')
  })
})
