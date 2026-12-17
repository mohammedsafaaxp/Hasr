import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const { capNumbers, lineStatus, openDecisions, overBy, reviewActions, sortedLines, waitingLabel, waitingMinutes, waitingParts, waitingShipments } =
  await import('../src/review')
const { lang } = await import('../src/i18n')

beforeEach(() => {
  lang.value = 'en'
})

const line = (over = {}) => ({
  po_item: 'p1',
  idx: 1,
  item_code: 'MILK',
  item_name: 'Milk',
  stock_uom: 'Nos',
  pending_qty: 10,
  allowed_qty: 10,
  already_received_qty: 0,
  received_qty: 10,
  free_qty: 0,
  rejected_qty: 0,
  over_allowance_state: 'OK',
  needs_expiry: false,
  whole_unit_issue: false,
  mismatch_open: false,
  ...over,
})

const review = (over = {}) => ({
  status: 'Pending Approval',
  lines: [line()],
  unknown_barcodes: [],
  mismatches: [],
  approval_block_reason: null,
  approve_block_reason: null,
  remaining_expected: 'Still coming',
  ...over,
})

describe('the list of shipments waiting', () => {
  const now = new Date('2026-12-15T12:00:00')
  it('keeps only shipments waiting for approval, longest waiting first, with their problem count', () => {
    const rows = waitingShipments(
      [
        { name: 'A', status: 'Pending Approval', finished_at: '2026-12-15 11:30:00.123456', problems: [] },
        { name: 'B', status: 'Approved', finished_at: '2026-12-15 08:00:00', problems: [] },
        { name: 'C', status: 'Pending Approval', finished_at: '2026-12-14 12:00:00', problems: ['x', 'y'] },
        { name: 'D', status: 'Open', finished_at: null, problems: [] },
      ],
      now,
    )
    expect(rows.map((r) => [r.name, r.waiting, r.problemCount])).toEqual([
      ['C', 1440, 2],
      ['A', 30, 0],
    ])
  })

  it('says how long in minutes, hours or days', () => {
    expect(waitingMinutes(null, now)).toBe(null)
    expect(waitingMinutes('2026-12-15 12:05:00', now)).toBe(0) // phone clock behind the server
    // the site's times are in its own time zone: the server's count wins over the phone's clock
    expect(waitingMinutes('2026-12-15 02:00:00', now, 7)).toBe(7)
    expect(waitingShipments([{ name: 'X', status: 'Pending Approval', finished_at: '2026-12-15 02:00:00', waiting_minutes: 7 }], now)[0].waiting).toBe(7)
    expect(waitingParts(59)).toEqual({ unit: 'min', value: 59 })
    expect(waitingParts(125)).toEqual({ unit: 'h', value: 2 })
    expect(waitingParts(3000)).toEqual({ unit: 'd', value: 2 })
    expect(waitingLabel(30)).toBe('Waiting 30 min')
    expect(waitingLabel(1440)).toBe('Waiting 1 day')
    expect(waitingLabel(null)).toBe('')
  })
})

describe('which actions the review shows', () => {
  it('lets an approver decide and approve a clean shipment', () => {
    const a = reviewActions(review(), { online: true, canSubmitReceipt: true })
    expect(a).toMatchObject({ pending: true, decide: true, approve: true, blockReason: null, decisionsLeft: 0, submitOption: true, closeRestOption: false })
  })

  it('shows the reason instead of every action when the server says they may not act', () => {
    const a = reviewActions(review({ approval_block_reason: 'You received this shipment.', approve_block_reason: 'You received this shipment.' }))
    expect(a).toMatchObject({ decide: false, approve: false, blockReason: 'You received this shipment.' })
  })

  it('lets someone who added items to the order still decide and send back, but not approve', () => {
    const a = reviewActions(review({ approve_block_reason: 'You added items to the purchase order.' }))
    expect(a).toMatchObject({ decide: true, approve: false, blockReason: 'You added items to the purchase order.' })
  })

  it('offers nothing once the shipment is no longer waiting', () => {
    const a = reviewActions(review({ status: 'Approved', approval_block_reason: 'x' }))
    expect(a).toMatchObject({ pending: false, decide: false, approve: false, blockReason: null })
  })

  it('offers closing the rest only when the worker said the supplier will not send it', () => {
    expect(reviewActions(review({ remaining_expected: 'Supplier will not send' })).closeRestOption).toBe(true)
    expect(reviewActions(review(), { canSubmitReceipt: false }).submitOption).toBe(false)
  })

  it('marks the actions as needing a connection when offline', () => {
    expect(reviewActions(review(), { online: false }).offline).toBe(true)
  })

  it('counts what is still undecided: over-receipt, open barcodes and open mismatch reports', () => {
    const r = review({
      lines: [line({ over_allowance_state: 'Over' }), line({ po_item: 'p2', over_allowance_state: 'Accepted' })],
      unknown_barcodes: [{ status: 'Open' }, { status: 'Dismissed' }],
      mismatches: [{ status: 'Open' }, { status: 'Correct item' }],
    })
    expect(openDecisions(r).total).toBe(3)
    expect(reviewActions(r).decisionsLeft).toBe(3)
  })
})

describe('over-receipt numbers', () => {
  it('caps at the ordered quantity plus the free offer', () => {
    expect(capNumbers(line({ received_qty: 14 }))).toEqual({ keep: 10, excess: 4 })
    expect(capNumbers(line({ received_qty: 16, free_qty: 2 }))).toEqual({ keep: 12, excess: 4 })
  })

  it('counts the excess over the allowance without the free quantity', () => {
    expect(overBy(line({ received_qty: 14, allowed_qty: 11, free_qty: 1, already_received_qty: 0 }))).toBe(2)
  })
})

describe('line status', () => {
  it('follows the Desk review order', () => {
    expect(lineStatus(line({ over_allowance_state: 'Over', needs_expiry: true })).key).toBe('over')
    expect(lineStatus(line({ needs_expiry: true })).key).toBe('expiry')
    expect(lineStatus(line({ mismatch_open: true })).key).toBe('mismatch')
    expect(lineStatus(line({ received_qty: 0 })).key).toBe('none')
    expect(lineStatus(line({ received_qty: 7 }))).toEqual({ theme: 'gray', key: 'short', short: 3 })
    expect(lineStatus(line({ received_qty: 12, free_qty: 2 })).key).toBe('complete')
  })

  it('puts the lines to check first', () => {
    const lines = [line({ idx: 1 }), line({ idx: 2, received_qty: 0 }), line({ idx: 3, needs_expiry: true })]
    expect(sortedLines(lines).map((l) => l.idx)).toEqual([3, 2, 1])
  })
})
