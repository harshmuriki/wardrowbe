import { describe, expect, it } from 'vitest'
import { withExclusiveSeasons } from '@/lib/tag-edits'

describe('withExclusiveSeasons', () => {
  it('picking all-season clears the specific seasons', () => {
    expect(withExclusiveSeasons(['summer', 'fall', 'all-season'], ['summer', 'fall'])).toEqual([
      'all-season',
    ])
  })

  it('picking a specific season drops all-season', () => {
    expect(withExclusiveSeasons(['all-season', 'winter'], ['all-season'])).toEqual(['winter'])
  })

  it('leaves a deselection alone', () => {
    expect(withExclusiveSeasons(['summer'], ['summer', 'fall'])).toEqual(['summer'])
    expect(withExclusiveSeasons([], ['all-season'])).toEqual([])
  })
})
