import { __ } from './i18n'

// Transfers between warehouses as the phone shows them: the lines with what still waits on the phone, the badge
// of each transfer in the lists, and the checks of a quantity before it is queued.

export const lineKey = (itemCode, batchNo) => `${itemCode}|${batchNo || ''}`

const FIELD = { dispatch: 'dispatched_qty', good: 'received_qty', damaged: 'damaged_qty' }

/** Which quantity of a line a change sets: what goes on the truck, or what arrived good or damaged. */
export function fieldOf(stage, kind) {
  return stage === 'dispatch' ? FIELD.dispatch : FIELD[kind === 'damaged' ? 'damaged' : 'good']
}

/**
 * The lines the worker sees: the server's, with what waits on the phone laid over them (a waiting change sets
 * the quantity of its item, batch and kind; 0 clears it). A line with nothing left (no quantity, nothing
 * requested) is taken off. Lines changed on the phone are marked `waiting`.
 */
export function shownLines(lines, pending, stage) {
  const out = new Map((lines || []).map((l) => [l.key || lineKey(l.item_code, l.batch_no), { ...l }]))
  for (const q of pending || []) {
    if (q.method !== 'transfers.set_line') continue
    const a = q.args || {}
    const key = lineKey(a.item_code, a.batch_no)
    const before = out.get(key) || {
      key,
      item_code: a.item_code,
      item_name: (q._local && q._local.item_name) || a.item_code,
      batch_no: a.batch_no || null,
      expected_qty: 0,
      dispatched_qty: stage === 'dispatch' ? 0 : null,
      received_qty: 0,
      damaged_qty: 0,
    }
    const field = fieldOf(stage, a.kind)
    const line = { ...before, [field]: Number(a.qty) || 0, waiting: true }
    if (field === 'damaged_qty') line.damage_reason = Number(a.qty) > 0 ? a.reason || before.damage_reason : null
    out.set(key, line)
  }
  return [...out.values()].filter(
    (l) => Number(l.expected_qty) > 0 || Number(l.dispatched_qty) > 0 || Number(l.received_qty) > 0 || Number(l.damaged_qty) > 0,
  )
}

/** Requested items (from the material request) summed over their batches: { item_code: { expected, sent } }. */
export function requestProgress(lines) {
  const out = {}
  for (const l of lines || []) {
    const e = (out[l.item_code] = out[l.item_code] || { expected: 0, sent: 0 })
    e.expected += Number(l.expected_qty) || 0
    e.sent += Number(l.dispatched_qty) || 0
  }
  for (const k of Object.keys(out)) if (!out[k].expected) delete out[k]
  return out
}

/** The badge of a transfer in the phone's lists. */
export function transferBadge(t, user) {
  if (t.status === 'Pending Approval') return { theme: 'orange', label: __('Waiting for approval') }
  if (t.status === 'In Transit') return { theme: 'blue', label: __('On the way') }
  if (t.status === 'Receiving') {
    if (t.received_by && t.received_by !== user) return { theme: 'gray', label: __('Being received') }
    return t.review_note ? { theme: 'red', label: __('Sent back') } : { theme: 'blue', label: __('Receiving') }
  }
  if (t.status === 'Pending Receipt Approval') return { theme: 'orange', label: __('Waiting for approval') }
  if (t.review_note && t.status === 'In Progress') return { theme: 'red', label: __('Sent back') }
  if (t.status === 'In Progress') return { theme: 'blue', label: __('Loading') }
  return { theme: 'gray', label: __('Draft') }
}

/** Whether the worker opens a transfer from the "on the way" list (someone else receiving it: no). */
export const canOpenIncoming = (t, user) => !t.received_by || t.received_by === user

/** Why a quantity cannot be saved, or ''. max: what may go on the truck (undefined when unknown or receiving). */
export function qtyProblem(qty, max, wholeUnits, stockUom) {
  if (!(qty > 0)) return ''
  if (wholeUnits && Math.abs(qty - Math.round(qty)) > 1e-6) return __('Type a whole number of {0}.', [__(stockUom)])
  if (max !== undefined && max !== null && qty > max + 1e-6) return __('At most {0} can be sent.', [max])
  return ''
}
