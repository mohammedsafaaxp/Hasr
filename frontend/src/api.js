import { ref } from 'vue'
import { call } from 'frappe-ui'
import { __, lang } from './i18n'

const BASE = 'hasr.api.'

// `_lang` makes Frappe answer (errors included) in the app's language, not the user's Desk language;
// `_device` tells the activity log which phone made the change
export function api(method, args = {}) {
  return call(BASE + method, { ...args, _lang: lang.value, _device: deviceId() })
}

/** No answer from the server at all (offline, or the server is down); an error the server sent has a status. */
export const isNetworkError = (e) => !e || (e.status === undefined && !e.exc_type && !(e.messages && e.messages.length))

// Frappe's answers that mean "you are not signed in (any more)", whatever the status code
const AUTH_EXC = ['CSRFTokenError', 'SessionExpired', 'AuthenticationError']

/**
 * What a failed request means for something kept on the phone (a queued scan):
 *
 * - 'transient': no answer, a timeout (408), too many requests (429) or a server/proxy error (5xx, e.g. nginx
 *   502/503/504 while the site restarts). Keep it and try again later.
 * - 'auth': the sign-in has expired or the CSRF token is stale (401, CSRFTokenError, SessionExpired). Keep it and
 *   wait until the person signs in again.
 * - 'permission': a 403 / PermissionError. Frappe answers a request from an expired session (now a Guest) with
 *   the same 403 PermissionError that hasr uses for its own refusals ("this shipment belongs to …"), so the
 *   status alone cannot tell them apart. The caller asks the server who is signed in (checkSignedIn) and
 *   treats it as 'auth' or as a refusal.
 * - 'refused': everything else the server answered (ValidationError and its subclasses, a 417 from frappe.throw,
 *   400, 404, …). Retrying cannot help: the item is dropped and the refusal reported.
 */
export function classifyError(e) {
  if (isNetworkError(e)) return 'transient'
  const status = e.status
  if (AUTH_EXC.includes(e.exc_type) || status === 401) return 'auth'
  if (status === 408 || status === 429 || (status >= 500 && status < 600)) return 'transient'
  if (status === 403 || e.exc_type === 'PermissionError') return 'permission'
  return 'refused'
}

/**
 * Whether the person this app was opened for is still signed in: 'yes', 'no' (signed out, expired, or someone
 * else signed in on this browser), or 'unknown' (no answer). frappe.auth.get_logged_user is not open to Guests,
 * so an expired session answers it with an error, never with "Guest".
 */
export async function checkSignedIn(user) {
  try {
    const who = await call('frappe.auth.get_logged_user')
    return who && who === user ? 'yes' : 'no'
  } catch (e) {
    const kind = classifyError(e)
    return kind === 'transient' ? 'unknown' : 'no'
  }
}

/** Set once the server has told this phone that its sign-in expired; cleared when a request goes through again. */
export const signInExpired = ref(false)

/** A readable message from a frappe-ui request error. */
export function errorMessage(error) {
  if (error && (classifyError(error) === 'auth' || (signInExpired.value && classifyError(error) === 'permission'))) {
    return __('Your sign-in has expired. Sign in again.')
  }
  const messages = (error && error.messages) || []
  const text = messages
    .map((m) => (typeof m === 'string' ? m : m.message || ''))
    .filter(Boolean)
    .join(' ')
  const plain = text.replace(/<[^>]+>/g, '')
  if (plain) return plain
  if (error && /fetch|network/i.test(String(error.message))) return __('No connection. Try again.')
  return __('Something went wrong. Try again.')
}

/** UUIDv4 that also works on plain-http LAN addresses, where crypto.randomUUID is missing. */
export function uuid4() {
  if (window.crypto && crypto.randomUUID) return crypto.randomUUID()
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 0x0f) | 0x40
  b[8] = (b[8] & 0x3f) | 0x80
  const h = [...b].map((x) => x.toString(16).padStart(2, '0'))
  return `${h.slice(0, 4).join('')}-${h.slice(4, 6).join('')}-${h.slice(6, 8).join('')}-${h.slice(8, 10).join('')}-${h.slice(10).join('')}`
}

export function deviceId() {
  try {
    let id = localStorage.getItem('hasr_device')
    if (!id) {
      id = uuid4()
      localStorage.setItem('hasr_device', id)
    }
    return id
  } catch (e) {
    return 'unknown'
  }
}
