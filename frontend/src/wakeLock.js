import { onBeforeUnmount, watch } from 'vue'

// Keeps the phone's screen on while a shipment or a count zone is open (Screen Wake Lock API).
// The browser drops the lock when the page is hidden; it is taken again when the page is visible. A phone
// without the API, or one that refuses (battery saver), simply lets the screen turn off as before.

export function createWakeLock({ nav = globalThis.navigator, doc = globalThis.document } = {}) {
  let wanted = false
  let sentinel = null
  let pending = null

  const supported = () => !!(nav && nav.wakeLock && typeof nav.wakeLock.request === 'function')

  async function request() {
    if (!wanted || sentinel || pending || !supported()) return
    if (doc && doc.visibilityState && doc.visibilityState !== 'visible') return
    pending = (async () => {
      try {
        const s = await nav.wakeLock.request('screen')
        if (!wanted) {
          // released while the request was on its way
          s.release().catch(() => {})
          return
        }
        sentinel = s
        s.addEventListener?.('release', () => {
          if (sentinel === s) sentinel = null
        })
      } catch (e) {
        /* not allowed now: the screen may turn off */
      } finally {
        pending = null
      }
    })()
    return pending
  }

  const onVisible = () => {
    if (doc.visibilityState === 'visible') request()
  }

  async function acquire() {
    if (wanted) return pending || undefined
    wanted = true
    doc?.addEventListener?.('visibilitychange', onVisible)
    return request()
  }

  async function release() {
    wanted = false
    doc?.removeEventListener?.('visibilitychange', onVisible)
    const s = sentinel
    sentinel = null
    if (s) {
      try {
        await s.release()
      } catch (e) {
        /* already released */
      }
    }
  }

  return { acquire, release, held: () => !!sentinel, supported }
}

/** In a page: the screen stays on while `active()` is true, and is let go when the page closes. */
export function useWakeLock(active) {
  const lock = createWakeLock()
  watch(active, (on) => (on ? lock.acquire() : lock.release()), { immediate: true })
  onBeforeUnmount(() => lock.release())
  return lock
}
