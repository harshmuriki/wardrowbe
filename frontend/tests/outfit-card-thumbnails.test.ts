import { describe, expect, it } from 'vitest';
import { splitThumbnails } from '@/components/outfits/outfit-card';

describe('splitThumbnails', () => {
  it('shows every item when they fit in the grid', () => {
    expect(splitThumbnails([1, 2, 3, 4])).toEqual({ visible: [1, 2, 3, 4], overflow: 0 });
    expect(splitThumbnails([1, 2])).toEqual({ visible: [1, 2], overflow: 0 });
  });

  it('keeps the "+N" cell inside the four-cell grid', () => {
    const five = splitThumbnails([1, 2, 3, 4, 5]);
    expect(five).toEqual({ visible: [1, 2, 3], overflow: 2 });
    expect(five.visible.length + 1).toBe(4);

    const nine = splitThumbnails([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(nine.visible).toHaveLength(3);
    expect(nine.overflow).toBe(6);
  });
});
