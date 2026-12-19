import { afterEach, describe, it, expect, vi } from 'vitest'
import { compressImage } from '@/lib/image-compress'

// jsdom can't decode images (no HTMLImageElement.decode, no URL.createObjectURL),
// which is also what a browser that can't decode a format (HEIC outside Safari)
// looks like to compressImage: it must hand back the original so the upload still
// goes through.
describe('compressImage without a decoder', () => {
  it('returns the original file when the browser cannot decode it', async () => {
    const file = new File(['x'], 'shirt.heic', { type: 'image/heic' })
    expect(await compressImage(file)).toBe(file)
  })
})

interface FakeDecode {
  width: number
  height: number
  // Alpha of every pixel the transparency probe reads.
  alpha?: number
  encodedBytes?: number
}

function fakeBrowser({ width, height, alpha = 255, encodedBytes = 10 }: FakeDecode) {
  const decode = vi.fn(async () => undefined)
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:fake'), revokeObjectURL: vi.fn() })
  Object.defineProperty(HTMLImageElement.prototype, 'decode', { value: decode, configurable: true })
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(width)
  vi.spyOn(HTMLImageElement.prototype, 'naturalHeight', 'get').mockReturnValue(height)
  const drawImage = vi.fn()
  const ctx = {
    drawImage,
    fillRect: vi.fn(),
    getImageData: vi.fn((_x: number, _y: number, w: number, h: number) => {
      const data = new Uint8ClampedArray(w * h * 4).fill(200)
      for (let i = 3; i < data.length; i += 4) data[i] = alpha
      return { data }
    }),
  }
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    ctx as unknown as CanvasRenderingContext2D
  )
  const toBlob = vi
    .spyOn(HTMLCanvasElement.prototype, 'toBlob')
    .mockImplementation(function (this: HTMLCanvasElement, cb: BlobCallback) {
      cb(new Blob([new Uint8Array(encodedBytes)], { type: 'image/jpeg' }))
    })
  return { decode, drawImage, toBlob }
}

describe('compressImage', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    delete (HTMLImageElement.prototype as { decode?: unknown }).decode
    delete (URL as { createObjectURL?: unknown }).createObjectURL
    delete (URL as { revokeObjectURL?: unknown }).revokeObjectURL
  })

  it('never re-encodes a GIF, which would drop its animation', async () => {
    const { decode } = fakeBrowser({ width: 4000, height: 3000 })
    const file = new File([new Uint8Array(5000)], 'loop.gif', { type: 'image/gif' })
    expect(await compressImage(file)).toBe(file)
    expect(decode).not.toHaveBeenCalled()
  })

  it('keeps a transparent PNG cut-out instead of flattening it onto white', async () => {
    const { toBlob } = fakeBrowser({ width: 4000, height: 3000, alpha: 0 })
    const file = new File([new Uint8Array(5000)], 'cutout.png', { type: 'image/png' })
    expect(await compressImage(file)).toBe(file)
    expect(toBlob).not.toHaveBeenCalled()
  })

  it('keeps a transparent WebP too', async () => {
    fakeBrowser({ width: 800, height: 600, alpha: 10 })
    const file = new File([new Uint8Array(5000)], 'cutout.webp', { type: 'image/webp' })
    expect(await compressImage(file)).toBe(file)
  })

  it('re-encodes a large opaque PNG photo as a smaller JPEG', async () => {
    fakeBrowser({ width: 4800, height: 3600 })
    const file = new File([new Uint8Array(5000)], 'photo.png', { type: 'image/png' })
    const out = await compressImage(file)
    expect(out).not.toBe(file)
    expect(out.name).toBe('photo.jpg')
    expect(out.type).toBe('image/jpeg')
  })

  it('draws the decoded <img>, which carries the EXIF rotation, at its oriented size', async () => {
    // A portrait phone photo stored landscape with an EXIF rotation: the <img>
    // already reports the rotated (portrait) size.
    const { drawImage } = fakeBrowser({ width: 3024, height: 4032 })
    const file = new File([new Uint8Array(5000)], 'portrait.jpg', { type: 'image/jpeg' })
    const out = await compressImage(file)
    expect(out).not.toBe(file)
    const [source, , , w, h] = drawImage.mock.calls.at(-1)!
    expect(source).toBeInstanceOf(HTMLImageElement)
    expect(w).toBe(1800)
    expect(h).toBe(2400)
  })

  it('keeps a JPEG that already fits', async () => {
    const { toBlob } = fakeBrowser({ width: 1200, height: 1600 })
    const file = new File([new Uint8Array(5000)], 'small.jpg', { type: 'image/jpeg' })
    expect(await compressImage(file)).toBe(file)
    expect(toBlob).not.toHaveBeenCalled()
  })

  it('keeps the original when the re-encode is not smaller', async () => {
    fakeBrowser({ width: 4000, height: 3000, encodedBytes: 6000 })
    const file = new File([new Uint8Array(5000)], 'big.jpg', { type: 'image/jpeg' })
    expect(await compressImage(file)).toBe(file)
  })

  it('returns the original when decoding fails', async () => {
    const { decode } = fakeBrowser({ width: 4000, height: 3000 })
    decode.mockRejectedValueOnce(new Error('EncodingError'))
    const file = new File([new Uint8Array(5000)], 'shirt.heic', { type: 'image/heic' })
    expect(await compressImage(file)).toBe(file)
  })
})
