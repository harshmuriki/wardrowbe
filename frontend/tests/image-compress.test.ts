import { describe, it, expect } from 'vitest'
import { compressImage, compressImages } from '@/lib/image-compress'

// jsdom has no createImageBitmap, which is also what a browser that can't decode a
// format (HEIC outside Safari) looks like to compressImage: it must hand back the
// original so the upload still goes through.
describe('compressImage', () => {
  it('returns the original file when the browser cannot decode it', async () => {
    const file = new File(['x'], 'shirt.heic', { type: 'image/heic' })
    expect(await compressImage(file)).toBe(file)
  })

  it('keeps every file, in order', async () => {
    const files = [
      new File(['a'], 'a.png', { type: 'image/png' }),
      new File(['b'], 'b.jpg', { type: 'image/jpeg' }),
    ]
    expect(await compressImages(files)).toEqual(files)
  })
})
