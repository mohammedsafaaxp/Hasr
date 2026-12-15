// Loud enough to hear over a warehouse floor; a square wave carries further than a sine at the same level.
const VOLUME = 0.3
let ctx = null

function context() {
  if (!ctx) {
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (!Ctx) return null
    ctx = new Ctx()
  }
  // iOS (and Chrome's autoplay rule) start the context suspended until a tap; resuming outside one is harmless
  if (ctx.state === 'suspended' || ctx.state === 'interrupted') ctx.resume().catch(() => {})
  return ctx
}

/** Create and resume the audio context inside the first tap or key press, so later beeps (after a scan) play. */
export function unlockAudio() {
  const events = ['pointerdown', 'touchend', 'keydown']
  const unlock = () => {
    try {
      const c = context()
      if (!c) return
      // a silent, one-sample buffer is what really unlocks audio on older iOS
      const src = c.createBufferSource()
      src.buffer = c.createBuffer(1, 1, 22050)
      src.connect(c.destination)
      src.start(0)
      if (c.state === 'running') events.forEach((e) => window.removeEventListener(e, unlock, true))
    } catch (e) {
      /* no audio on this device */
    }
  }
  events.forEach((e) => window.addEventListener(e, unlock, true))
}

function tone(freq, duration, delay = 0) {
  try {
    const c = context()
    if (!c) return
    const osc = c.createOscillator()
    const gain = c.createGain()
    osc.frequency.value = freq
    osc.type = 'square'
    gain.gain.value = VOLUME
    osc.connect(gain)
    gain.connect(c.destination)
    const start = c.currentTime + delay
    osc.start(start)
    osc.stop(start + duration)
  } catch (e) {
    /* no audio on this device */
  }
}

function vibrate(pattern) {
  if (navigator.vibrate) navigator.vibrate(pattern)
}

// Three sounds a worker can tell apart without looking:
// success = one short high beep, warning = two mid beeps, error = one long low buzz.
export function feedbackSuccess() {
  tone(1320, 0.07)
  vibrate(40)
}

export function feedbackWarning() {
  tone(660, 0.1)
  tone(660, 0.1, 0.16)
  vibrate([60, 80, 60])
}

export function feedbackError() {
  tone(180, 0.45)
  vibrate([250, 100, 250])
}
