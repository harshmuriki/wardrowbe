import { describe, expect, it } from 'vitest'
import { computeToastBottom } from '@/lib/toast-offset'

const box = (top: number, left: number, right: number, height = 60) => ({
  top,
  left,
  right,
  width: right - left,
  height,
})

describe('computeToastBottom', () => {
  it('sits just above the phone nav', () => {
    // 667px screen, 64px nav
    expect(computeToastBottom([box(603, 0, 375, 64)], 375, 667)).toBe(72)
  })

  it('clears the highest of the nav, the bulk bar and the upload card', () => {
    const nav = box(603, 0, 375, 64)
    const bulkBar = box(540, 10, 365, 50)
    const uploadCard = box(450, 16, 359, 140)
    expect(computeToastBottom([nav, bulkBar, uploadCard], 375, 667)).toBe(667 - 450 + 8)
  })

  it('ignores hidden boxes and ones outside the toast column on a wide screen', () => {
    const hiddenNav = { top: 0, left: 0, right: 0, width: 0, height: 0 }
    const cornerCard = box(700, 1500, 1800, 150)
    expect(computeToastBottom([hiddenNav, cornerCard], 1920, 1080)).toBe(16)
  })

  it('ignores boxes in the top half of the screen', () => {
    expect(computeToastBottom([box(10, 0, 375, 64)], 375, 667)).toBe(16)
  })
})
