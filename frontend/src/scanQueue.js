import { ref } from 'vue'
import { call } from 'frappe-ui'
import { lang } from './i18n'
import { checkSignedIn, classifyError, deviceId, errorMessage, signInExpired } from './api'
import { evictCache } from './offline'
import { session as signedIn } from './session'

/**
 * Every scan is kept on the phone until the server has answered it, then sent in order.
 * Nothing is dropped: a scan made while another is in flight waits its turn, and a scan that
 * cannot reach the server is retried. Retrying is safe because each scan carries its own
 * client_uuid and the server counts a uuid once.
 *
 * Only a real refusal from the server (a ValidationError, a permission hasr itself refuses) drops a scan, and
 * that is reported to the page. No answer, a timeout or a server error keeps it and retries with a growing
 * pause; an expired sign-in keeps the whole queue and pauses it (signInExpired) until the person signs in again.
 *
 * Each entry may carry `_local`, what only the phone needs: when it was queued, the last error trying to send it,
 * and `optimistic` (the quantity a page already shows for it). `_local` is never sent to the server.
 *
 * The queue belongs to the person who is signed in: what one worker scanned without a connection is never
 * sent under the name of the next person to use the phone. It waits until its owner signs in again.
 */

const FIRST_DELAY = 2000
const MAX_DELAY = 30000
const PREFIX = 'hasr_queue_'

/** Set when the phone could not save the queue: the scans then live only as long as the app stays open. */
export const storageFull = ref(false)

/** Scans and changes of this person still waiting on the phone, over all their shipments and counts. */
export function pendingCount(user = signedIn.user) {
  try {
    return Object.keys(localStorage)
      .filter((k) => k.startsWith(`${PREFIX}${user}_`))
      .reduce((n, k) => {
        try {
          return n + (JSON.parse(localStorage.getItem(k) || '[]').length || 0)
        } catch (e) {
          return n
        }
      }, 0)
  } catch (e) {
    return 0
  }
}

/**
 * What the waiting scans add to each receiving line, po_item → stock qty, as the page shows it before the server
 * answers. A quantity typed for the line (set_line) replaces everything scanned for it before.
 */
export function queuedReceipts(pending) {
  const out = {}
  for (const q of pending || []) {
    if (q.method === 'receiving.set_line') {
      if (q.args && q.args.po_item in out) out[q.args.po_item] = 0
      continue
    }
    const o = q._local && q._local.optimistic
    if (o) out[o.po_item] = (out[o.po_item] || 0) + o.qty
  }
  return out
}

export function createScanQueue(session, onResult) {
  const key = `${PREFIX}${signedIn.user}_${session}`
  const pending = ref(load())
  const offline = ref(false)
  // paused until the person signs in again; the queue is kept as it is
  const paused = ref(false)
  let flushing = false
  let stopped = false
  let retryTimer = null
  let delay = FIRST_DELAY

  function load() {
    try {
      // queues saved before 1.0 had no owner: they go to whoever opens the session first, as they did then
      const old = localStorage.getItem(`${PREFIX}${session}`)
      if (old && !localStorage.getItem(key)) localStorage.setItem(key, old)
      localStorage.removeItem(`${PREFIX}${session}`)
      return JSON.parse(localStorage.getItem(key) || '[]')
    } catch (e) {
      return []
    }
  }

  function write() {
    if (pending.value.length) localStorage.setItem(key, JSON.stringify(pending.value))
    else localStorage.removeItem(key)
  }

  // The queue is never dropped silently: when storage is full, the saved page copies make room first
  // (they come back from the server); if even that is not enough, the page warns (storageFull).
  function save() {
    try {
      write()
      storageFull.value = false
      return
    } catch (e) {
      /* full or blocked: make room below */
    }
    for (const level of ['pages', 'all']) {
      evictCache(level)
      try {
        write()
        storageFull.value = false
        return
      } catch (e) {
        /* still full */
      }
    }
    storageFull.value = true
  }

  function add(scan, local = {}) {
    pending.value = [...pending.value, { ...scan, _local: { queued_at: Date.now(), ...local } }]
    save()
    flush()
  }

  // what went wrong the last time the first entry was tried, kept with it for the waiting list
  function noteError(e) {
    const [first, ...rest] = pending.value
    pending.value = [{ ...first, _local: { ...(first._local || {}), last_error: errorMessage(e), tried_at: Date.now() } }, ...rest]
    save()
  }

  /** "Send now": try at once, without waiting out the pause. */
  function retryNow() {
    delay = FIRST_DELAY
    flush()
  }

  function retryLater() {
    if (stopped) return
    clearTimeout(retryTimer)
    retryTimer = setTimeout(flush, delay)
    delay = Math.min(delay * 2, MAX_DELAY)
  }

  function send(entry) {
    const { _local, ...scan } = entry
    // other changes made while offline (a typed line, a count) wait here too, in order with the scans
    return scan.method
      ? call(`hasr.api.${scan.method}`, { ...scan.args, _lang: lang.value, _device: deviceId() }).then((answer) => ({ answer }))
      : call('hasr.api.sync.push_scans', { scans: [scan], _lang: lang.value, _device: deviceId() })
  }

  async function flush() {
    if (flushing || stopped) return
    flushing = true
    clearTimeout(retryTimer)
    try {
      while (pending.value.length) {
        const scan = pending.value[0]
        let out
        try {
          out = await send(scan)
        } catch (e) {
          let kind = classifyError(e)
          if (kind === 'permission') {
            // a 403 from an expired session looks like hasr's own refusals: ask who is signed in
            const who = await checkSignedIn(signedIn.user)
            kind = who === 'yes' ? 'refused' : who === 'no' ? 'auth' : 'transient'
          }
          if (kind !== 'refused') noteError(e)
          if (kind === 'transient') {
            offline.value = true
            retryLater()
            return
          }
          if (kind === 'auth') {
            paused.value = true
            signInExpired.value = true
            delay = MAX_DELAY // look again now and then, in case the person signed in on another tab
            retryLater()
            return
          }
          pending.value = pending.value.slice(1)
          save()
          onResult({ error: e }, scan)
          continue
        }
        offline.value = false
        paused.value = false
        signInExpired.value = false
        delay = FIRST_DELAY
        pending.value = pending.value.slice(1)
        save()
        onResult(scan.method ? { answer: out.answer } : { result: out.results[0], lines: out.lines }, scan)
      }
    } finally {
      flushing = false
    }
  }

  function stop() {
    stopped = true
    clearTimeout(retryTimer)
  }

  return { pending, offline, paused, add, flush, retryNow, stop }
}
