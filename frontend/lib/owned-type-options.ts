export interface TypeOption {
  value: string;
  label: string;
  count?: number;
}

/**
 * The wardrobe type filter lists only types the user owns, in vocabulary order,
 * with their counts. Until the counts load it falls back to the full list.
 * The selected type stays listed (e.g. from a shared URL) even if none are left.
 */
export function ownedTypeOptions(
  all: TypeOption[],
  owned: Array<{ type: string; count: number }> | undefined,
  selected: string,
  labelFor: (type: string) => string
): TypeOption[] {
  if (!owned) return all;
  const counts = new Map(owned.map((o) => [o.type, o.count]));
  const known = new Set(all.map((o) => o.value));
  const options = all
    .filter((o) => counts.has(o.value) || o.value === selected)
    .map((o) => ({ ...o, count: counts.get(o.value) ?? 0 }));
  // Types stored on items but missing from the vocabulary still deserve an entry.
  for (const { type, count } of owned) {
    if (!known.has(type)) options.push({ value: type, label: labelFor(type), count });
  }
  return options;
}
