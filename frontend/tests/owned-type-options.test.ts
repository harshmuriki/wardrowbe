import { describe, expect, it } from 'vitest';
import { ownedTypeOptions } from '@/lib/owned-type-options';

const all = [
  { value: 'shirt', label: 'Shirt' },
  { value: 'jeans', label: 'Jeans' },
  { value: 'dress', label: 'Dress' },
];
const label = (t: string) => `L:${t}`;

describe('ownedTypeOptions', () => {
  it('lists only owned types, in vocabulary order, with counts', () => {
    const owned = [
      { type: 'jeans', count: 4 },
      { type: 'shirt', count: 9 },
    ];
    expect(ownedTypeOptions(all, owned, 'all', label)).toEqual([
      { value: 'shirt', label: 'Shirt', count: 9 },
      { value: 'jeans', label: 'Jeans', count: 4 },
    ]);
  });

  it('falls back to every type until the counts load', () => {
    expect(ownedTypeOptions(all, undefined, 'all', label)).toBe(all);
  });

  it('keeps the selected type even when none are left', () => {
    const options = ownedTypeOptions(all, [{ type: 'shirt', count: 1 }], 'dress', label);
    expect(options.map((o) => o.value)).toEqual(['shirt', 'dress']);
    expect(options[1].count).toBe(0);
  });

  it('includes owned types missing from the vocabulary', () => {
    const options = ownedTypeOptions(all, [{ type: 'kimono', count: 2 }], 'all', label);
    expect(options).toEqual([{ value: 'kimono', label: 'L:kimono', count: 2 }]);
  });

  it('shows nothing extra for an empty wardrobe', () => {
    expect(ownedTypeOptions(all, [], 'all', label)).toEqual([]);
  });
});
