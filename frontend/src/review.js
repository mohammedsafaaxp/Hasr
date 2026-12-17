// The supervisor's review on the phone. Which actions show follows what the server sends
// (approval_block_reason, approve_block_reason); the server checks every action again.
import { __, formatNumber } from './i18n'
import { paid } from './lines'

const OVER_STATES = ['Over', 'Accepted', 'Capped']
const EPS = 0.000001

/** Frappe's "2026-12-15 10:23:11.123456" as a local date. */
export function parseServerTime(value) {
  if (!value) return null
  const d = new Date(String(value).replace(' ', 'T').replace(/\.\d+$/, ''))
  return Number.isNaN(d.getTime()) ? null : d
}

/** Whole minutes since the shipment was sent for review; null when not known. The server's own count
 * (waiting_minutes) comes first: the site's times are in its time zone, which may not be the phone's. */
export function waitingMinutes(finishedAt, now = new Date(), serverMinutes = null) {
  if (typeof serverMinutes === 'number') return serverMinutes
  const d = parseServerTime(finishedAt)
  if (!d) return null
  return Math.max(0, Math.floor((now - d) / 60000))
}

/** Shipments waiting for approval from todays_shipments, the longest waiting first. */
export function waitingShipments(rows, now = new Date()) {
  return (rows || [])
    .filter((r) => r.status === 'Pending Approval')
    .map((r) => ({ ...r, waiting: waitingMinutes(r.finished_at, now, r.waiting_minutes), problemCount: (r.problems || []).length }))
    .sort((a, b) => (b.waiting ?? -1) - (a.waiting ?? -1))
}

/** { unit: 'min' | 'h' | 'd', value } for "waiting for …". */
export function waitingParts(minutes) {
  if (minutes === null || minutes === undefined) return null
  if (minutes < 60) return { unit: 'min', value: minutes }
  if (minutes < 60 * 24) return { unit: 'h', value: Math.floor(minutes / 60) }
  return { unit: 'd', value: Math.floor(minutes / (60 * 24)) }
}

/** "Waiting 25 min" / "Waiting 3 h" / "Waiting 2 days"; empty when not known. */
export function waitingLabel(minutes) {
  const p = waitingParts(minutes)
  if (!p) return ''
  const n = formatNumber(p.value, 0)
  if (p.unit === 'min') return __('Waiting {0} min', [n])
  if (p.unit === 'h') return __('Waiting {0} h', [n])
  return p.value === 1 ? __('Waiting 1 day') : __('Waiting {0} days', [n])
}

export const isOverLine = (l) => OVER_STATES.includes(l.over_allowance_state)

/** What a Cap keeps and sends back (the free quantity is on top of what was ordered). */
export function capNumbers(line) {
  const keep = Math.max(line.pending_qty, 0) + (line.free_qty || 0)
  return { keep, excess: Math.max(line.received_qty - keep, 0) }
}

/** The quantity over the allowance, in stock units. */
export function overBy(line) {
  return Math.max(line.already_received_qty + paid(line) - line.allowed_qty, 0)
}

/** What still needs the supervisor's decision before the shipment can be approved. */
export function openDecisions(review) {
  if (!review) return { over: [], unknown: [], mismatches: [], total: 0 }
  const over = review.lines.filter((l) => l.over_allowance_state === 'Over')
  const unknown = (review.unknown_barcodes || []).filter((u) => u.status === 'Open')
  const mismatches = (review.mismatches || []).filter((m) => m.status === 'Open')
  return { over, unknown, mismatches, total: over.length + unknown.length + mismatches.length }
}

/**
 * Which actions the review page shows.
 * - decide: Accept/Cap, Correct/Wrong, link/dismiss/add to order, send back (approval_block_reason)
 * - approve: also not blocked by approve_block_reason (e.g. they added items to the order)
 * - blockReason: shown in place of the buttons
 * - offline: the actions need a connection; they are never queued
 */
export function reviewActions(review, { online = true, canSubmitReceipt = false } = {}) {
  const pending = !!review && review.status === 'Pending Approval'
  const decideBlock = pending ? review.approval_block_reason || null : null
  const approveBlock = pending ? decideBlock || review.approve_block_reason || null : null
  const decisions = openDecisions(review).total
  return {
    pending,
    decide: pending && !decideBlock,
    approve: pending && !approveBlock,
    blockReason: approveBlock,
    decisionsLeft: decisions,
    offline: !online,
    submitOption: !!canSubmitReceipt,
    closeRestOption: !!review && review.remaining_expected === 'Supplier will not send',
  }
}

/** One status per line, in the order the Desk review uses. */
export function lineStatus(l) {
  const short = l.pending_qty - paid(l)
  if (['Over', 'Accepted'].includes(l.over_allowance_state)) return { theme: 'orange', key: 'over' }
  if (l.needs_expiry) return { theme: 'orange', key: 'expiry' }
  if (l.whole_unit_issue) return { theme: 'orange', key: 'whole' }
  if (l.mismatch_open) return { theme: 'orange', key: 'mismatch' }
  if (!l.received_qty) return { theme: 'gray', key: 'none' }
  if (short > EPS) return { theme: 'gray', key: 'short', short }
  return { theme: 'green', key: 'complete' }
}

/** Lines that need a look first, then the rest in order. */
export function sortedLines(lines) {
  const weight = (l) => ({ orange: 0, gray: 1, green: 2 })[lineStatus(l).theme] + (l.rejected_qty ? -0.5 : 0)
  return [...(lines || [])].sort((a, b) => weight(a) - weight(b) || a.idx - b.idx)
}

export const isPdf = (f) => /\.pdf$/i.test((f && (f.file_name || f.file_url)) || '')
