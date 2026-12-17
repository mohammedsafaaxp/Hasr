import { __, formatNumber } from './i18n'
import { gtinCandidates, parseGs1 } from './gs1'

// Receiving lines as the phone shows them: what counts as done, which line a scan is for, damaged goods.

// free goods of a supplier offer are not on the order
export const paid = (l) => l.received_qty - (l.free_qty || 0)

// blind receiving: the server leaves out what was ordered, so a line is only "counted" or "not counted yet"
export const isBlind = (l) => l.pending_qty === null || l.pending_qty === undefined
export const isDone = (l) => (isBlind(l) ? l.received_qty > 0 : paid(l) >= l.pending_qty)

/** For the finish sheet: lines that arrived in full, in part, or not at all; blind: counted or not. */
export function finishCounts(lines) {
  const c = { full: 0, partial: 0, none: 0, counted: 0, blind: false }
  for (const l of lines) {
    if (isBlind(l)) {
      c.blind = true
      if (l.received_qty > 0) c.counted++
      else c.none++
      continue
    }
    const got = paid(l)
    if (got >= l.pending_qty) c.full++
    else if (got > 0) c.partial++
    else c.none++
  }
  return c
}

function round(n) {
  return Math.round(n * 1000) / 1000
}

/** The line a code belongs to, from what the phone already has: a barcode (with its unit) or the item code. */
export function findLocal(lines, code) {
  const upper = code.toUpperCase()
  // a GS1 code carries the GTIN (in one of the forms a barcode is stored in) and the expiry date
  const gs1 = parseGs1(code)
  const codes = gs1 && gs1.gtin ? gtinCandidates(gs1.gtin) : [code]
  const matches = []
  for (const l of lines) {
    const b = (l.barcodes || []).find((x) => codes.includes(x.barcode))
    if (b) matches.push({ line: l, uom: b.uom || l.stock_uom, expiry: gs1 ? gs1.expiry : null })
    else if (!gs1 && l.item_code.toUpperCase() === upper) matches.push({ line: l, uom: null })
  }
  // the same item on two lines: the first one still open
  return matches.find((m) => !isDone(m.line)) || matches[0] || null
}

/** hasr does not take serial numbers: what the phone says instead of counting one. */
export function serialMessage(line) {
  return __('{0} has serial numbers. Receive it in ERPNext, not in hasr.', [line.item_name || line.item_code])
}

/**
 * What a scan the phone recognises adds on screen before the server answers: { optimistic } in stock units, or
 * { refused } with the reason for an item the server will refuse anyway (serial numbers), or {} when the phone
 * cannot tell (an unknown unit) and waits for the server.
 */
export function localScan(hit, qty = 1) {
  if (!hit || !hit.line) return {}
  if (hit.line.is_serial) return { refused: serialMessage(hit.line) }
  if (!hit.uom) return {}
  const cf = hit.uom === hit.line.stock_uom ? 1 : (hit.line.uoms || []).find((u) => u.uom === hit.uom)?.conversion_factor
  if (!cf) return {}
  return { optimistic: { po_item: hit.line.po_item, qty: qty * cf, item_name: hit.line.item_name }, conversion_factor: cf }
}

/** Why the damaged or rejected part cannot be saved as typed (stock units), or '' when it can. */
export function rejectedProblem({ rejected, received, free = 0, reason }) {
  if (rejected < 0) return __('The rejected quantity cannot be more than what was received.')
  if (rejected > round(received - free) + 1e-6) return __('The rejected quantity cannot be more than what was received.')
  if (rejected > 0 && !reason) return __('Choose why the goods are rejected.')
  return ''
}

/** "2 rejected", for the line in the list. */
export function rejectedText(l) {
  return l.rejected_qty ? __('{0} rejected', [formatNumber(l.rejected_qty)]) : ''
}

/** The server calls a line sheet makes, in order, as they wait in the queue when there is no connection. */
export function applyQueuedCall(line, call) {
  const a = call.args
  if (call.method === 'receiving.set_line') {
    line.received_qty = a.received_qty
    if (a.free_qty !== undefined) line.free_qty = a.free_qty
    if (a.batches) line.batches = a.batches
    line.needs_expiry = !!(line.has_batch_no && line.received_qty && Math.abs((line.batches || []).reduce((t, b) => t + b.qty, 0) - line.received_qty) > 1e-6)
    // the server keeps the rejected part within what is left
    if (line.rejected_qty) line.rejected_qty = Math.max(0, Math.min(line.rejected_qty, paid(line)))
  } else if (call.method === 'receiving.set_rejected') {
    line.rejected_qty = a.qty
    line.rejected_reason = a.qty ? a.reason : null
    line.rejected_note = a.qty ? a.note || null : null
    if (!a.qty) line.rejected_photo = null
  }
  return line
}
