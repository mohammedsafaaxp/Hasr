import { describe, expect, it, vi } from 'vitest'
import { createWakeLock } from '../src/wakeLock'

function fakeSentinel() {
  const listeners = {}
  const s = {
    released: false,
    addEventListener: (type, fn) => (listeners[type] = fn),
    release: vi.fn(async () => {
      s.released = true
      listeners.release?.()
    }),
    // the browser drops the lock when the page is hidden
    drop: () => {
      s.released = true
      listeners.release?.()
    },
  }
  return s
}

function fakeEnv({ supported = true, refuse = false } = {}) {
  const sentinels = []
  const nav = supported
    ? {
        wakeLock: {
          request: vi.fn(async (type) => {
            if (refuse) throw new Error('NotAllowedError')
            expect(type).toBe('screen')
            const s = fakeSentinel()
            sentinels.push(s)
            return s
          }),
        },
      }
    : {}
  const doc = new EventTarget()
  doc.visibilityState = 'visible'
  const setVisible = (v) => {
    doc.visibilityState = v ? 'visible' : 'hidden'
    doc.dispatchEvent(new Event('visibilitychange'))
  }
  return { nav, doc, sentinels, setVisible }
}

const flush = () => new Promise((r) => setTimeout(r, 0))

describe('wake lock', () => {
  it('takes the lock and lets it go', async () => {
    const env = fakeEnv()
    const lock = createWakeLock(env)
    await lock.acquire()
    expect(lock.held()).toBe(true)
    expect(env.nav.wakeLock.request).toHaveBeenCalledTimes(1)
    await lock.acquire() // a second call does not ask again
    expect(env.nav.wakeLock.request).toHaveBeenCalledTimes(1)
    await lock.release()
    expect(lock.held()).toBe(false)
    expect(env.sentinels[0].release).toHaveBeenCalled()
  })

  it('takes it again when the page is visible again', async () => {
    const env = fakeEnv()
    const lock = createWakeLock(env)
    await lock.acquire()
    env.sentinels[0].drop()
    env.setVisible(false)
    expect(lock.held()).toBe(false)
    env.setVisible(true)
    await flush()
    expect(env.nav.wakeLock.request).toHaveBeenCalledTimes(2)
    expect(lock.held()).toBe(true)
  })

  it('does not take it again after the page let it go', async () => {
    const env = fakeEnv()
    const lock = createWakeLock(env)
    await lock.acquire()
    await lock.release()
    env.setVisible(false)
    env.setVisible(true)
    await flush()
    expect(env.nav.wakeLock.request).toHaveBeenCalledTimes(1)
  })

  it('released while the request is on its way: the lock is let go at once', async () => {
    const env = fakeEnv()
    const lock = createWakeLock(env)
    const p = lock.acquire()
    lock.release()
    await p
    expect(lock.held()).toBe(false)
    expect(env.sentinels[0].release).toHaveBeenCalled()
  })

  it('does nothing where the phone has no wake lock', async () => {
    const env = fakeEnv({ supported: false })
    const lock = createWakeLock(env)
    await expect(lock.acquire()).resolves.toBeUndefined()
    expect(lock.held()).toBe(false)
    await lock.release()
  })

  it('a refused request is silent', async () => {
    const env = fakeEnv({ refuse: true })
    const lock = createWakeLock(env)
    await lock.acquire()
    expect(lock.held()).toBe(false)
  })

  it('waits for the page to be visible', async () => {
    const env = fakeEnv()
    env.doc.visibilityState = 'hidden'
    const lock = createWakeLock(env)
    await lock.acquire()
    expect(env.nav.wakeLock.request).not.toHaveBeenCalled()
    env.setVisible(true)
    await flush()
    expect(lock.held()).toBe(true)
  })
})
