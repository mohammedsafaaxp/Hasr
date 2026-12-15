import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('frappe-ui', () => ({ call: vi.fn() }))

const { call } = await import('frappe-ui')
const { createScanQueue, pendingCount, queuedReceipts, storageFull } = await import('../src/scanQueue')
const { session } = await import('../src/session')
const { signInExpired, errorMessage } = await import('../src/api')

// errors shaped like frappe-ui's: an Error with the HTTP status and Frappe's exc_type
function httpError(status, exc_type, message = 'refused') {
  return Object.assign(new Error(message), { status, exc_type, messages: [message] })
}
const networkError = () => new TypeError('Failed to fetch')

// a server that answers push_scans per scan from a script of answers/errors
function server(script) {
  const sent = []
  call.mockImplementation(async (method, args) => {
    if (method === 'frappe.auth.get_logged_user') return script.whoami ? script.whoami() : session.user
    const scan = args.scans ? args.scans[0] : args
    sent.push(scan.client_uuid || scan.args?.client_uuid)
    const next = script.next ? script.next(scan) : null
    if (next instanceof Error) throw next
    if (args.scans) return { results: [{ status: 'applied', client_uuid: scan.client_uuid }], lines: [] }
    return { ok: true }
  })
  return sent
}

const scan = (n) => ({ client_uuid: `u${n}`, barcode: `b${n}`, qty: 1 })
const stored = (key) => JSON.parse(localStorage.getItem(key) || '[]')
const settle = () => vi.advanceTimersByTimeAsync(0)

beforeEach(() => {
  vi.useFakeTimers()
  localStorage.clear()
  call.mockReset()
  session.user = 'ana@example.com'
  signInExpired.value = false
  storageFull.value = false
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

describe('scan queue', () => {
  it('sends scans in the order they were made', async () => {
    const sent = server({})
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    q.add(scan(2))
    q.add(scan(3))
    await settle()
    expect(sent).toEqual(['u1', 'u2', 'u3'])
    expect(onResult.mock.calls.map((c) => c[1].client_uuid)).toEqual(['u1', 'u2', 'u3'])
    expect(q.pending.value).toEqual([])
    expect(localStorage.getItem('hasr_queue_ana@example.com_S1')).toBeNull()
  })

  it('keeps a scan without a connection and retries it with a growing pause', async () => {
    let down = 2
    const sent = server({ next: () => (down-- > 0 ? networkError() : null) })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    await settle()
    expect(q.offline.value).toBe(true)
    expect(q.pending.value).toHaveLength(1)
    expect(stored('hasr_queue_ana@example.com_S1')).toHaveLength(1)
    await vi.advanceTimersByTimeAsync(2000) // first retry, still down
    expect(sent).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(3999) // the pause doubled: not yet
    expect(sent).toHaveLength(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(sent).toHaveLength(3)
    expect(q.offline.value).toBe(false)
    expect(q.pending.value).toEqual([])
    expect(onResult).toHaveBeenCalledTimes(1)
    expect(onResult.mock.calls[0][0].error).toBeUndefined()
  })

  it.each([502, 503, 504, 500, 429, 408])('keeps the scan on HTTP %i and retries', async (status) => {
    let fail = true
    server({ next: () => (fail ? ((fail = false), httpError(status, undefined, 'Bad Gateway')) : null) })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    await settle()
    expect(q.pending.value).toHaveLength(1)
    expect(onResult).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(2000)
    expect(q.pending.value).toEqual([])
    expect(onResult.mock.calls[0][0].result.status).toBe('applied')
  })

  it.each([
    [401, 'AuthenticationError'],
    [400, 'CSRFTokenError'],
    [401, 'SessionExpired'],
  ])('pauses and keeps the whole queue when the sign-in expired (%i %s)', async (status, exc) => {
    let expired = true
    const sent = server({ next: () => (expired ? httpError(status, exc) : null) })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    q.add(scan(2))
    await settle()
    expect(q.paused.value).toBe(true)
    expect(signInExpired.value).toBe(true)
    expect(q.pending.value.map((s) => s.client_uuid)).toEqual(['u1', 'u2'])
    expect(stored('hasr_queue_ana@example.com_S1')).toHaveLength(2)
    expect(onResult).not.toHaveBeenCalled()
    expect(errorMessage(httpError(status, exc))).toBe('Your sign-in has expired. Sign in again.')
    // signed in again: the queue goes on where it stopped
    expired = false
    q.flush()
    await settle()
    expect(q.paused.value).toBe(false)
    expect(signInExpired.value).toBe(false)
    expect(sent.slice(-2)).toEqual(['u1', 'u2'])
    expect(q.pending.value).toEqual([])
  })

  it('treats a 403 as an expired sign-in when the server no longer knows the user', async () => {
    server({
      next: () => httpError(403, 'PermissionError', 'Not permitted'),
      whoami: () => {
        throw httpError(403, 'PermissionError', 'Not permitted')
      },
    })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    await settle()
    expect(q.paused.value).toBe(true)
    expect(q.pending.value).toHaveLength(1)
    expect(onResult).not.toHaveBeenCalled()
  })

  it("drops and reports hasr's own 403 while the user is still signed in", async () => {
    let first = true
    server({ next: () => (first ? ((first = false), httpError(403, 'PermissionError', 'This shipment belongs to Bo')) : null) })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    q.add(scan(2))
    await settle()
    expect(q.paused.value).toBe(false)
    expect(onResult.mock.calls[0][0].error.messages).toEqual(['This shipment belongs to Bo'])
    expect(onResult.mock.calls[0][1].client_uuid).toBe('u1')
    expect(onResult.mock.calls[1][0].result.status).toBe('applied')
    expect(q.pending.value).toEqual([])
  })

  it('drops a scan the server refuses (ValidationError, 417) and goes on with the next', async () => {
    server({ next: (s) => (s.client_uuid === 'u1' ? httpError(417, 'ValidationError', 'Type a quantity.') : null) })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    q.add(scan(2))
    await settle()
    expect(onResult).toHaveBeenCalledTimes(2)
    expect(errorMessage(onResult.mock.calls[0][0].error)).toBe('Type a quantity.')
    expect(onResult.mock.calls[1][1].client_uuid).toBe('u2')
    expect(q.pending.value).toEqual([])
  })

  it('sends queued changes (a typed line) through their own method, in order with scans', async () => {
    const methods = []
    call.mockImplementation(async (method, args) => {
      methods.push(method)
      return method === 'hasr.api.sync.push_scans' ? { results: [{ status: 'applied' }], lines: [] } : { name: 'S1' }
    })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1))
    q.add({ method: 'receiving.set_line', client_uuid: 'm1', args: { po_item: 'x', received_qty: 3 } })
    await settle()
    expect(methods).toEqual(['hasr.api.sync.push_scans', 'hasr.api.receiving.set_line'])
    expect(onResult.mock.calls[1][0]).toEqual({ answer: { name: 'S1' } })
  })

  it('keeps the queues of two people on one phone apart', async () => {
    server({ next: () => networkError() })
    const a = createScanQueue('S1', vi.fn())
    a.add(scan(1))
    await settle()
    a.stop()
    session.user = 'bo@example.com'
    const b = createScanQueue('S1', vi.fn())
    expect(b.pending.value).toEqual([])
    b.add(scan(2))
    await settle()
    b.stop()
    expect(stored('hasr_queue_ana@example.com_S1').map((s) => s.client_uuid)).toEqual(['u1'])
    expect(stored('hasr_queue_bo@example.com_S1').map((s) => s.client_uuid)).toEqual(['u2'])
    expect(pendingCount('ana@example.com')).toBe(1)
    expect(pendingCount('bo@example.com')).toBe(1)
    session.user = 'ana@example.com'
    expect(createScanQueue('S1', vi.fn()).pending.value.map((s) => s.client_uuid)).toEqual(['u1'])
  })

  it('makes room by removing saved pages when storage is full', async () => {
    server({ next: () => networkError() })
    localStorage.setItem('hasr_cache_session_S1', JSON.stringify({ data: 'big' }))
    localStorage.setItem('hasr_cache_tr_ar', JSON.stringify({}))
    const setItem = Storage.prototype.setItem
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (key, value) {
      // full while any saved page is still there
      if (key.startsWith('hasr_queue_') && Object.keys(localStorage).some((k) => k.startsWith('hasr_cache_session_'))) {
        throw new DOMException('quota', 'QuotaExceededError')
      }
      return setItem.call(this, key, value)
    })
    const q = createScanQueue('S1', vi.fn())
    q.add(scan(1))
    await settle()
    q.stop()
    expect(localStorage.getItem('hasr_cache_session_S1')).toBeNull()
    expect(localStorage.getItem('hasr_cache_tr_ar')).not.toBeNull() // translations go last
    expect(stored('hasr_queue_ana@example.com_S1')).toHaveLength(1)
    expect(storageFull.value).toBe(false)
  })

  it('warns, and keeps the scans in memory, when nothing can be saved', async () => {
    server({ next: () => networkError() })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('quota', 'QuotaExceededError')
    })
    const q = createScanQueue('S1', vi.fn())
    q.add(scan(1))
    await settle()
    q.stop()
    expect(storageFull.value).toBe(true)
    expect(q.pending.value).toHaveLength(1)
  })
})

describe('waiting list details', () => {
  it('never sends what only the phone needs', async () => {
    server({})
    const q = createScanQueue('S1', vi.fn())
    q.add(scan(1), { optimistic: { po_item: 'p1', qty: 12 } })
    await settle()
    const sentScan = call.mock.calls[0][1].scans[0]
    expect(sentScan).toEqual(scan(1))
    expect(sentScan._local).toBeUndefined()
  })

  it('keeps when it was queued and the last error, and "Send now" tries at once', async () => {
    let down = true
    const sent = server({ next: () => (down ? networkError() : null) })
    const q = createScanQueue('S1', vi.fn())
    q.add(scan(1))
    await settle()
    const local = q.pending.value[0]._local
    expect(local.queued_at).toBe(Date.now())
    expect(local.last_error).toBe('No connection. Try again.')
    expect(stored('hasr_queue_ana@example.com_S1')[0]._local.last_error).toBe('No connection. Try again.')
    await vi.advanceTimersByTimeAsync(2000)
    await vi.advanceTimersByTimeAsync(1000) // waiting out a 4 s pause now
    expect(sent).toHaveLength(2)
    down = false
    q.retryNow()
    await settle()
    expect(sent).toHaveLength(3)
    expect(q.pending.value).toEqual([])
  })

  it('a refused scan takes its on-screen count back with it', async () => {
    server({ next: () => httpError(417, 'ValidationError', 'Expired goods cannot be received.') })
    const onResult = vi.fn()
    const q = createScanQueue('S1', onResult)
    q.add(scan(1), { optimistic: { po_item: 'p1', qty: 1 } })
    expect(queuedReceipts(q.pending.value)).toEqual({ p1: 1 })
    await settle()
    expect(queuedReceipts(q.pending.value)).toEqual({})
    expect(onResult.mock.calls[0][1]._local.optimistic).toEqual({ po_item: 'p1', qty: 1 })
  })
})

describe('queuedReceipts', () => {
  const opt = (po_item, qty) => ({ client_uuid: 'x', _local: { optimistic: { po_item, qty } } })
  it('adds up what the waiting scans count per line', () => {
    expect(queuedReceipts([opt('a', 1), opt('a', 12), opt('b', 1), { client_uuid: 'y', barcode: 'z' }])).toEqual({ a: 13, b: 1 })
  })
  it('a typed quantity for the line replaces the scans before it', () => {
    const typed = { method: 'receiving.set_line', args: { po_item: 'a', received_qty: 5 } }
    expect(queuedReceipts([opt('a', 3), typed, opt('a', 1)])).toEqual({ a: 1 })
  })
  it('is empty without a queue', () => {
    expect(queuedReceipts(null)).toEqual({})
  })
})
