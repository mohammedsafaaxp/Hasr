import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const linesModule = await import('../src/lines')
const { applyQueuedCall, findLocal, localScan, rejectedProblem, rejectedText } = linesModule
const { queuedReceipts } = await import('../src/scanQueue')
const { lang } = await import('../src/i18n')

beforeEach(() => {
  lang.value = 'en'
})

const line = (over = {}) => ({
  po_item: 'p1',
  item_code: 'SOAP',
  item_name: 'Soap',
  stock_uom: 'Nos',
  received_qty: 0,
  free_qty: 0,
  pending_qty: 10,
  barcodes: [{ barcode: '111', uom: 'Nos' }, { barcode: '222', uom: 'Box' }],
  uoms: [{ uom: 'Nos', conversion_factor: 1 }, { uom: 'Box', conversion_factor: 12 }],
  ...over,
})

describe('scans counted on the phone', () => {
  it('counts a known barcode at once, in stock units', () => {
    const hit = findLocal([line()], '222')
    expect(localScan(hit, 2)).toEqual({ optimistic: { po_item: 'p1', qty: 24, item_name: 'Soap' }, conversion_factor: 12 })
  })

  it('refuses a serial item instead of counting it', () => {
    const hit = findLocal([line({ is_serial: true, item_name: 'Phone' })], '111')
    const out = localScan(hit)
    expect(out.optimistic).toBeUndefined()
    expect(out.refused).toBe('Phone has serial numbers. Receive it in ERPNext, not in hasr.')
  })

  it('refuses a serial item typed by its item code too', () => {
    const hit = findLocal([line({ is_serial: true })], 'soap')
    expect(localScan(hit).refused).toContain('serial numbers')
  })

  it('waits for the server when the unit is not known', () => {
    expect(localScan(findLocal([line()], 'SOAP'))).toEqual({})
    expect(localScan(null)).toEqual({})
  })
})

describe('damaged or rejected', () => {
  it('accepts up to what was received without the free part', () => {
    expect(rejectedProblem({ rejected: 8, received: 10, free: 2, reason: 'Damaged' })).toBe('')
    expect(rejectedProblem({ rejected: 9, received: 10, free: 2, reason: 'Damaged' })).toBe(
      'The rejected quantity cannot be more than what was received.',
    )
  })

  it('asks why when something is rejected', () => {
    expect(rejectedProblem({ rejected: 1, received: 10, reason: '' })).toBe('Choose why the goods are rejected.')
    expect(rejectedProblem({ rejected: 0, received: 0, reason: '' })).toBe('')
  })

  it('says how many are rejected on the line', () => {
    expect(rejectedText(line({ rejected_qty: 2 }))).toBe('2 rejected')
    expect(rejectedText(line())).toBe('')
  })

  it('shows a rejected part saved offline on the line', () => {
    const l = line({ received_qty: 10 })
    applyQueuedCall(l, { method: 'receiving.set_rejected', args: { po_item: 'p1', qty: 3, reason: 'Damaged', note: 'wet' } })
    expect(l).toMatchObject({ rejected_qty: 3, rejected_reason: 'Damaged', rejected_note: 'wet' })
    applyQueuedCall(l, { method: 'receiving.set_rejected', args: { po_item: 'p1', qty: 0, reason: null } })
    expect(l).toMatchObject({ rejected_qty: 0, rejected_reason: null, rejected_note: null, rejected_photo: null })
  })

  it('keeps the rejected part within a lower quantity typed offline', () => {
    const l = line({ received_qty: 10, rejected_qty: 6 })
    applyQueuedCall(l, { method: 'receiving.set_line', args: { po_item: 'p1', received_qty: 4 } })
    expect(l.received_qty).toBe(4)
    expect(l.rejected_qty).toBe(4)
  })

  it('a waiting rejected part does not change the received count', () => {
    const pending = [
      { _local: { optimistic: { po_item: 'p1', qty: 12 } } },
      { method: 'receiving.set_rejected', args: { po_item: 'p1', qty: 2, reason: 'Damaged' } },
    ]
    expect(queuedReceipts(pending)).toEqual({ p1: 12 })
  })
})

describe('blind receiving', () => {
  const { finishCounts, isBlind, isDone } = linesModule
  const blind = (over = {}) => line({ ordered_qty: null, pending_qty: null, allowed_qty: null, over_allowance_state: null, ...over })

  it('a blind line is done once counted, whatever the quantity', () => {
    expect(isBlind(blind())).toBe(true)
    expect(isBlind(line())).toBe(false)
    expect(isDone(blind())).toBe(false)
    expect(isDone(blind({ received_qty: 3 }))).toBe(true)
    expect(isDone(line({ received_qty: 3 }))).toBe(false)
  })

  it('the finish sheet counts counted lines, not full or short ones', () => {
    expect(finishCounts([blind({ received_qty: 4 }), blind({ po_item: 'p2' })])).toEqual({ full: 0, partial: 0, none: 1, counted: 1, blind: true })
    expect(finishCounts([line({ received_qty: 10 }), line({ received_qty: 4 }), line()])).toEqual({ full: 1, partial: 1, none: 1, counted: 0, blind: false })
  })

  it('a scan goes to the first line not counted yet', () => {
    const a = blind({ po_item: 'a', received_qty: 2, barcodes: [{ barcode: '111', uom: 'Nos' }] })
    const b = blind({ po_item: 'b', barcodes: [{ barcode: '111', uom: 'Nos' }] })
    expect(findLocal([a, b], '111').line.po_item).toBe('b')
  })
})
