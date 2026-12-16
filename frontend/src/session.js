import { reactive } from 'vue'
import { call } from 'frappe-ui'
import { forgetUserData } from './offline'
import { isNetworkError } from './api'

export const session = reactive({
  user: 'Guest',
  fullName: null,
  lang: 'en',
  siteName: '',
  version: '',
  // what the phone shows; the server checks every action again
  isSupervisor: false,
  canApprove: false,
  canSubmitReceipt: false,
  get loggedIn() {
    return this.user && this.user !== 'Guest'
  },
})

// Set when someone signed out without a connection: the server never heard it, and the copy of the app the phone
// opens offline still carries their boot data. Until the server confirms the sign-out the app treats them as
// signed out.
const LOGOUT_PENDING = 'hasr_logout_pending'

function storage(action, value) {
  try {
    if (action === 'get') return localStorage.getItem(LOGOUT_PENDING)
    if (action === 'set') localStorage.setItem(LOGOUT_PENDING, value)
    else localStorage.removeItem(LOGOUT_PENDING)
  } catch (e) {
    /* storage blocked */
  }
  return null
}

export async function loadBoot() {
  // production: injected by hasr/www/hasr.py; dev server: fetched
  const boot = window.hasr_boot && typeof window.hasr_boot === 'object' ? window.hasr_boot : await call('hasr.api.i18n.get_boot')
  session.user = boot.user
  session.fullName = boot.full_name
  session.lang = boot.lang
  session.siteName = boot.site_name
  session.version = boot.version
  session.isSupervisor = !!boot.is_supervisor
  session.canApprove = !!boot.can_approve
  session.canSubmitReceipt = !!boot.can_submit_receipt
  if (storage('get') && session.user !== 'Guest') {
    session.user = 'Guest'
    session.fullName = null
    // finish the sign-out now, if there is a connection; a reload then gets a page without the old session
    call('logout')
      .then(() => storage('remove'))
      .catch(() => {})
  } else if (session.user === 'Guest') {
    storage('remove')
  }
}

export async function login(usr, pwd) {
  await call('login', { usr, pwd })
  storage('remove')
  // reload so the page gets a fresh CSRF token for the new session
  window.location.href = '/hasr'
}

export async function logout() {
  let signedOut = true
  await call('logout').catch((e) => (signedOut = !isNetworkError(e)))
  if (!signedOut) storage('set', '1')
  forgetUserData()
  // the app shell stays cached, so the sign-in page opens offline too
  window.location.href = '/hasr/login'
}

export function initials(name) {
  return (name || '?')
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0].toUpperCase())
    .join('')
}
