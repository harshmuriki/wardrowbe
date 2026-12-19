// @vitest-environment node
import { readFileSync } from 'node:fs'
import path from 'node:path'
import vm from 'node:vm'
import { describe, expect, it, vi } from 'vitest'

const SOURCE = readFileSync(path.join(__dirname, '..', 'public', 'sw.js'), 'utf8')
const ORIGIN = 'https://wardrobe.example'

interface FakeClient {
  url: string
  focus: ReturnType<typeof vi.fn>
  navigate?: ReturnType<typeof vi.fn>
}

// Runs public/sw.js against a fake ServiceWorkerGlobalScope and returns its
// listeners, so each event can be dispatched by hand.
function loadWorker(windows: FakeClient[] = []) {
  const listeners: Record<string, (event: unknown) => void> = {}
  const openWindow = vi.fn(async () => null)
  const subscribe = vi.fn(async () => ({}))
  const self = {
    location: { origin: ORIGIN },
    addEventListener: (type: string, fn: (event: unknown) => void) => {
      listeners[type] = fn
    },
    skipWaiting: vi.fn(),
    clients: { claim: vi.fn(), matchAll: vi.fn(async () => windows), openWindow },
    registration: { showNotification: vi.fn(), pushManager: { subscribe } },
  }
  vm.runInNewContext(SOURCE, { self, URL, console })
  return { listeners, openWindow, subscribe }
}

async function tap(listeners: Record<string, (event: unknown) => void>, url: unknown) {
  let done: Promise<unknown> = Promise.resolve()
  listeners.notificationclick({
    notification: { close: vi.fn(), data: { url } },
    waitUntil: (p: Promise<unknown>) => {
      done = p
    },
  })
  await done
}

describe('service worker notification tap', () => {
  it('opens the outfit on this origin even when APP_URL names another host', async () => {
    const { listeners, openWindow } = loadWorker()
    await tap(listeners, 'http://192.168.1.10:3000/dashboard/outfits/abc?from=push#top')
    expect(openWindow).toHaveBeenCalledWith(`${ORIGIN}/dashboard/outfits/abc?from=push#top`)
  })

  it('falls back to the dashboard for a missing or non-web URL', async () => {
    const { listeners, openWindow } = loadWorker()
    await tap(listeners, undefined)
    await tap(listeners, 'javascript:alert(1)')
    expect(openWindow.mock.calls).toEqual([[`${ORIGIN}/dashboard`], [`${ORIGIN}/dashboard`]])
  })

  it('navigates an open app window to the outfit', async () => {
    const client = {
      url: `${ORIGIN}/wardrobe`,
      focus: vi.fn(async () => undefined),
      navigate: vi.fn(async () => ({})),
    }
    const { listeners, openWindow } = loadWorker([client])
    await tap(listeners, '/dashboard/outfits/abc')
    expect(client.focus).toHaveBeenCalled()
    expect(client.navigate).toHaveBeenCalledWith(`${ORIGIN}/dashboard/outfits/abc`)
    expect(openWindow).not.toHaveBeenCalled()
  })

  it('opens a window when navigating an uncontrolled window throws', async () => {
    const client = {
      url: `${ORIGIN}/wardrobe`,
      focus: vi.fn(async () => undefined),
      navigate: vi.fn(async () => {
        throw new TypeError('not controlled')
      }),
    }
    const { listeners, openWindow } = loadWorker([client])
    await tap(listeners, '/dashboard/outfits/abc')
    expect(openWindow).toHaveBeenCalledWith(`${ORIGIN}/dashboard/outfits/abc`)
  })

  it('opens a window when navigate resolves to null', async () => {
    const client = {
      url: `${ORIGIN}/wardrobe`,
      focus: vi.fn(async () => undefined),
      navigate: vi.fn(async () => null),
    }
    const { listeners, openWindow } = loadWorker([client])
    await tap(listeners, '/dashboard/outfits/abc')
    expect(openWindow).toHaveBeenCalledWith(`${ORIGIN}/dashboard/outfits/abc`)
  })
})

describe('service worker subscription change', () => {
  it('subscribes again with the old key', async () => {
    const { listeners, subscribe } = loadWorker()
    const key = new Uint8Array([1, 2, 3]).buffer
    let done: Promise<unknown> = Promise.resolve()
    listeners.pushsubscriptionchange({
      oldSubscription: { options: { applicationServerKey: key } },
      newSubscription: null,
      waitUntil: (p: Promise<unknown>) => {
        done = p
      },
    })
    await done
    expect(subscribe).toHaveBeenCalledWith({ userVisibleOnly: true, applicationServerKey: key })
  })

  it('does nothing when the browser already made the new subscription', () => {
    const { listeners, subscribe } = loadWorker()
    listeners.pushsubscriptionchange({
      oldSubscription: { options: { applicationServerKey: new ArrayBuffer(1) } },
      newSubscription: { endpoint: 'https://push.example/new' },
      waitUntil: vi.fn(),
    })
    expect(subscribe).not.toHaveBeenCalled()
  })
})
