import { afterEach, describe, expect, it, vi } from 'vitest'
import { urlBase64ToUint8Array, webPushSupport } from '@/lib/web-push'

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
