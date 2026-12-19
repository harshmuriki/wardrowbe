import { afterEach, describe, expect, it, vi } from 'vitest'
import { needsResync, subscribe, urlBase64ToUint8Array, webPushSupport } from '@/lib/web-push'

function setUserAgent(ua: string) {
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(ua)
}

describe('urlBase64ToUint8Array', () => {
  it('decodes unpadded base64url', () => {
    // "hi?" is aGk_ in base64url
    expect(Array.from(urlBase64ToUint8Array('aGk_'))).toEqual([104, 105, 63])
    expect(Array.from(urlBase64ToUint8Array('aGk'))).toEqual([104, 105])
  })
})

describe('webPushSupport', () => {
  afterEach(() => vi.restoreAllMocks())

  it('asks iPhone Safari users to add the app to the Home Screen first', () => {
    setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Safari/604.1')
    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: false } as MediaQueryList)
    expect(webPushSupport()).toBe('needs-home-screen')
  })

  it('reports browsers without the Push API as unsupported', () => {
    setUserAgent('Mozilla/5.0 (X11; Linux x86_64) Firefox/140.0')
    expect(webPushSupport()).toBe('unsupported')
  })
})

describe('needsResync', () => {
  const OLD = 'https://push.example/old'
  const NEW = 'https://push.example/new'

  it('re-registers when the browser rotated the subscription the server still holds', () => {
    expect(needsResync(OLD, NEW, OLD)).toBe(true)
    expect(needsResync(OLD, null, OLD)).toBe(true)
  })

  it('leaves alone a server endpoint another device registered', () => {
    expect(needsResync(OLD, NEW, NEW)).toBe(false)
    expect(needsResync(OLD, null, null)).toBe(false)
  })

  it('does nothing when the server already has this subscription or none at all', () => {
    expect(needsResync(NEW, NEW, OLD)).toBe(false)
    expect(needsResync(undefined, NEW, OLD)).toBe(false)
  })
})

describe('subscribe', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
    delete (navigator as { serviceWorker?: unknown }).serviceWorker
  })

  function fakePush(existingKey: number[]) {
    const unsubscribe = vi.fn(async () => true)
    const existing = {
      options: { applicationServerKey: new Uint8Array(existingKey).buffer },
      unsubscribe,
      toJSON: () => ({ endpoint: 'old' }),
    }
    const pushSubscribe = vi.fn(async () => ({ toJSON: () => ({ endpoint: 'new' }) }))
    const registration = {
      pushManager: { getSubscription: vi.fn(async () => existing), subscribe: pushSubscribe },
    }
    vi.stubGlobal('Notification', { requestPermission: vi.fn(async () => 'granted'), permission: 'granted' })
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { register: vi.fn(async () => registration), ready: Promise.resolve(registration) },
    })
    return { unsubscribe, pushSubscribe }
  }

  it('replaces a subscription whose key is a prefix of the server key', async () => {
    // "aGk_" decodes to [104, 105, 63]; the old key matches only its first two bytes.
    const { unsubscribe, pushSubscribe } = fakePush([104, 105])
    expect(await subscribe('aGk_')).toEqual({ endpoint: 'new' })
    expect(unsubscribe).toHaveBeenCalled()
    expect(pushSubscribe).toHaveBeenCalled()
  })

  it('keeps a subscription made for the same key', async () => {
    const { unsubscribe, pushSubscribe } = fakePush([104, 105, 63])
    expect(await subscribe('aGk_')).toEqual({ endpoint: 'old' })
    expect(unsubscribe).not.toHaveBeenCalled()
    expect(pushSubscribe).not.toHaveBeenCalled()
  })
})
