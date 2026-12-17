import { __ } from './i18n'
import { gtinCandidates, parseGs1 } from './gs1'

// Returns to suppliers as the phone shows them: suggestions by kind, the lines with what still waits on the
// phone, and which item a scan is.

export const RETURN_TYPES = ['Rejected at receipt', 'Expired', 'Near expiry', 'Damaged']

/** What the phone calls each kind of return. */
export function typeLabel(type) {
  return {
    'Rejected at receipt': __('Rejected at receipt'),
    Expired: __('Expired'),
    'Near expiry': __('Near expiry'),
    Damaged: __('Damaged'),
  }[type] || type
}

export const lineKey = (itemCode, batchNo, type) => `${itemCode}|${batchNo || ''}|${type}`

/** Suggestions in kind order, each kind with its entries: [{ type, entries }]. */
export function groupCandidates(candidates) {
  const groups = new Map()
  for (const c of candidates || []) {
    if (!groups.has(c.return_type)) groups.set(c.return_type, [])
    groups.get(c.return_type).push(c)
  }
  return RETURN_TYPES.filter((t) => groups.has(t)).map((t) => ({ type: t, entries: groups.get(t) }))
}

/**
 * The lines the worker sees: the server's, with what waits on the phone laid over them (a waiting change
 * replaces the line of its item, batch and kind; 0 takes it off). Waiting lines are marked `waiting`.
 */
export function shownLines(lines, pending) {
  const out = new Map((lines || []).map((l) => [l.key || lineKey(l.item_code, l.batch_no, l.return_type), { ...l }]))
  for (const q of pending || []) {
    if (q.method !== 'returns.set_line') continue
    const a = q.args || {}
    const key = lineKey(a.item_code, a.batch_no, a.return_type)
    if (!(Number(a.qty) > 0)) {
      out.delete(key)
      continue
    }
    const before = out.get(key) || {}
    out.set(key, {
      ...before,
      key,
      item_code: a.item_code,
      item_name: before.item_name || (q._local && q._local.item_name) || a.item_code,
      batch_no: a.batch_no || null,
      return_type: a.return_type,
      qty: Number(a.qty),
      reason: a.reason || before.reason || null,
      waiting: true,
    })
  }
  return [...out.values()]
}

/** What is left to suggest once the lines (waiting ones too) take their part. */
export function openCandidates(candidates, lines) {
  const taken = new Map()
  for (const l of lines || []) {
    const k = lineKey(l.item_code, l.batch_no, l.return_type)
    taken.set(k, (taken.get(k) || 0) + Number(l.qty || 0))
  }
  return (candidates || [])
    .map((c) => ({ ...c, qty: Math.round((c.qty - (taken.get(lineKey(c.item_code, c.batch_no, c.return_type)) || 0)) * 1e6) / 1e6 }))
    .filter((c) => c.qty > 1e-6)
}

/**
 * Which item of the return a code is, from what the phone has (its barcodes, or a GS1 code with the batch or the
 * expiry date): { item, uom, batch_no } or null when the server has to look it up.
 */
export function findItem(items, code) {
  const gs1 = parseGs1(code)
  const codes = gs1 && gs1.gtin ? gtinCandidates(gs1.gtin) : [code]
  const upper = code.toUpperCase()
  for (const item of items || []) {
    const b = (item.barcodes || []).find((x) => codes.includes(x.barcode))
    if (!b && (gs1 || item.item_code.toUpperCase() !== upper)) continue
    let batch = null
    if (gs1 && gs1.batch) batch = (item.batches || []).find((x) => x.batch_no === gs1.batch)
    else if (gs1 && gs1.expiry) {
      const same = (item.batches || []).filter((x) => x.expiry_date === gs1.expiry)
      batch = same.length === 1 ? same[0] : null
    }
    return { item, uom: b ? b.uom || item.stock_uom : null, batch_no: batch ? batch.batch_no : null }
  }
  return null
}

/** Why a quantity cannot be saved, or ''. max: what may go back (undefined when the phone does not know). */
export function qtyProblem(qty, max, wholeUnits, stockUom) {
  if (!(qty > 0)) return ''
  if (wholeUnits && Math.abs(qty - Math.round(qty)) > 1e-6) return __('Type a whole number of {0}.', [__(stockUom)])
  if (max !== undefined && max !== null && qty > max + 1e-6) return __('At most {0} can go back.', [max])
  return ''
}
