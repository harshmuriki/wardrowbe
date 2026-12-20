'use client';

import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Info, Search, X } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { Input } from '@/components/ui/input';
import { useSearchSuggestions } from '@/lib/hooks/use-items';
import type { SearchInterpretation, SearchSuggestion } from '@/lib/types';
import { cn } from '@/lib/utils';

// The server reports spans in code points (Python string offsets), so the query is sliced as
// code points too; UTF-16 offsets would shift after an emoji.
function codePoints(text: string): string[] {
  return Array.from(text);
}

function tidy(text: string): string {
  return text.replace(/\s{2,}/g, ' ').trim();
}

export function removeSpan(query: string, start: number, end: number): string {
  const chars = codePoints(query);
  return tidy([...chars.slice(0, start), ' ', ...chars.slice(end)].join(''));
}

export function replaceSpan(query: string, start: number, end: number, text: string): string {
  const chars = codePoints(query);
  return tidy([...chars.slice(0, start), text, ...chars.slice(end)].join(''));
}

// Replaces the fragment being typed with the chosen completion and leaves room for the next word.
export function applySuggestion(query: string, suggestion: SearchSuggestion): string {
  const chars = codePoints(query);
  const start = Math.min(suggestion.replace_from, chars.length);
  return `${chars.slice(0, start).join('')}${suggestion.insert} `;
}

function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(id);
  }, [value, delay]);
  return debounced;
}

const FACET_NAMESPACES: Record<string, string> = {
  type: 'types',
  subtype: 'subtypes',
  color: 'colors',
  material: 'materials',
  pattern: 'patterns',
  style: 'styles',
  season: 'seasons',
  fit: 'fits',
  formality: 'formalities',
  occasion: 'occasions',
};

// The translated label of a vocabulary value, falling back to the value made readable, as
// catalogLabel does for each catalog.
export function useFacetValueLabel() {
  const t = useTranslations('constants');
  return useCallback(
    (facet: string, value: string): string => {
      const namespace = FACET_NAMESPACES[facet];
      const key = `${namespace}.${value.trim().toLowerCase().replace(/\s+/g, '-')}`;
      if (namespace && t.has(key)) return t(key);
      const spaced = value.replace(/[-_\s]+/g, ' ').trim();
      return spaced.charAt(0).toUpperCase() + spaced.slice(1);
    },
    [t]
  );
}

const VOCABULARY_KINDS = new Set([
  'type', 'subtype', 'color', 'material', 'pattern', 'style', 'season', 'fit', 'formality', 'occasion',
]);

interface WardrobeSearchBoxProps {
  // The committed search; changing it from outside (a removed chip) replaces the text.
  value: string;
  onChange: (value: string) => void;
  debounceMs?: number;
}

export function WardrobeSearchBox({ value, onChange, debounceMs = 300 }: WardrobeSearchBoxProps) {
  const t = useTranslations('wardrobe');
  const tc = useTranslations('common');
  const valueLabel = useFacetValueLabel();
  const listId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [text, setText] = useState(value);
  const sent = useRef(value);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);

  useEffect(() => {
    if (value !== sent.current) {
      sent.current = value;
      setText(value);
    }
  }, [value]);

  useEffect(() => {
    if (text === sent.current) return;
    const id = setTimeout(() => {
      sent.current = text;
      onChange(text);
    }, debounceMs);
    return () => clearTimeout(id);
  }, [text, debounceMs, onChange]);

  const commit = (next: string) => {
    setText(next);
    sent.current = next;
    onChange(next);
  };

  const typing = text.trim().length > 0 && !/\s$/.test(text);
  const suggestQuery = useDebounced(text, 150);
  const { data } = useSearchSuggestions(suggestQuery, open && typing);
  const suggestions = open && typing ? (data?.suggestions ?? []) : [];
  const showList = suggestions.length > 0;

  useEffect(() => {
    setActive(-1);
  }, [suggestQuery]);

  const choose = (suggestion: SearchSuggestion) => {
    commit(applySuggestion(text, suggestion));
    setActive(-1);
    inputRef.current?.focus();
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' && suggestions.length) {
      event.preventDefault();
      setOpen(true);
      setActive((i) => (i + 1) % suggestions.length);
    } else if (event.key === 'ArrowUp' && suggestions.length) {
      event.preventDefault();
      setActive((i) => (i <= 0 ? suggestions.length - 1 : i - 1));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (showList && active >= 0) {
        choose(suggestions[active]);
      } else {
        commit(text);
        setOpen(false);
      }
    } else if (event.key === 'Escape') {
      if (showList) {
        event.preventDefault();
        setOpen(false);
      }
    } else if (event.key === 'Tab' && showList && active >= 0) {
      event.preventDefault();
      choose(suggestions[active]);
    }
  };

  const suggestionLabel = (s: SearchSuggestion) =>
    VOCABULARY_KINDS.has(s.kind) ? valueLabel(s.kind, s.value) : s.text;
  const kindLabel = (s: SearchSuggestion) =>
    VOCABULARY_KINDS.has(s.kind) ? t(`searchBox.facets.${s.kind}`) : t(`searchBox.kinds.${s.kind}`);

  return (
    <div className="relative min-w-0 flex-1">
      <Search
        className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <Input
        ref={inputRef}
        role="combobox"
        aria-label={t('searchBox.label')}
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={listId}
        aria-activedescendant={showList && active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="none"
        spellCheck={false}
        enterKeyHint="search"
        placeholder={t('search')}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        className={cn('pl-9', text && 'pr-10')}
      />
      {text && (
        <button
          type="button"
          aria-label={tc('clear')}
          className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded-md text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            commit('');
            inputRef.current?.focus();
          }}
        >
          <X className="h-4 w-4" aria-hidden="true" />
        </button>
      )}
      <ul
        id={listId}
        role="listbox"
        aria-label={t('searchBox.suggestions')}
        hidden={!showList}
        className="absolute left-0 right-0 top-full z-50 mt-1 max-h-72 overflow-y-auto rounded-md border bg-popover p-1 text-popover-foreground shadow-md"
      >
        {suggestions.map((s, i) => (
          <li
            key={`${s.kind}:${s.value}:${s.replace_from}`}
            id={`${listId}-${i}`}
            role="option"
            aria-selected={i === active}
            // Keeps focus in the input, so blur does not close the list before the click lands.
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => choose(s)}
            onMouseEnter={() => setActive(i)}
            className={cn(
              'flex min-h-10 cursor-pointer items-center justify-between gap-3 rounded-sm px-2 py-1.5 text-sm',
              i === active && 'bg-accent text-accent-foreground'
            )}
          >
            <span className="min-w-0 truncate">{suggestionLabel(s)}</span>
            <span className="flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
              <span>{kindLabel(s)}</span>
              <span className="tabular-nums">{s.count}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

interface Chip {
  key: string;
  start: number;
  label: string;
  title?: string;
  next: string;
  tone: 'facet' | 'exclude' | 'text' | 'correction';
}

interface SearchInterpretationChipsProps {
  // The search the interpretation was made for; chip spans index into it.
  query: string;
  interpreted: SearchInterpretation;
  onQueryChange: (query: string) => void;
}

export function SearchInterpretationChips({
  query,
  interpreted,
  onQueryChange,
}: SearchInterpretationChipsProps) {
  const t = useTranslations('wardrobe');
  const valueLabel = useFacetValueLabel();

  const chips: Chip[] = [];
  for (const f of interpreted.facets) {
    if (f.corrected_from) continue;
    chips.push({
      key: `f:${f.start}:${f.value}`,
      start: f.start,
      label: t('searchBox.facetChip', {
        facet: t(`searchBox.facets.${f.facet}`),
        value: valueLabel(f.facet, f.value),
      }),
      next: removeSpan(query, f.start, f.end),
      tone: 'facet',
    });
  }
  for (const c of interpreted.corrections) {
    chips.push({
      key: `c:${c.start}`,
      start: c.start,
      label: t('searchBox.correction', { from: c.from, to: valueLabel(c.facet, c.to) }),
      title: t('searchBox.correctionTitle', { from: c.from, to: valueLabel(c.facet, c.to) }),
      // Quoting the word is how to ask for exactly it, without correction.
      next: replaceSpan(query, c.start, c.end, `"${c.from}"`),
      tone: 'correction',
    });
  }
  for (const e of interpreted.excluded) {
    if (e.corrected_from) continue;
    const value = e.facet === 'text' ? e.value : valueLabel(e.facet, e.value);
    chips.push({
      key: `e:${e.start}:${e.value}`,
      start: e.start,
      label: t('searchBox.excludedChip', { value }),
      next: removeSpan(query, e.start, e.end),
      tone: 'exclude',
    });
  }
  for (const k of interpreted.keywords) {
    const name = t(`searchBox.keywords.${k.keyword}`);
    chips.push({
      key: `k:${k.keyword}`,
      start: k.start,
      label: k.negated ? t('searchBox.excludedChip', { value: name }) : name,
      next: removeSpan(query, k.start, k.end),
      tone: k.negated ? 'exclude' : 'facet',
    });
  }
  for (const w of interpreted.text) {
    chips.push({
      key: `t:${w.start}:${w.value}`,
      start: w.start,
      label: t('searchBox.textChip', { value: w.value }),
      next: removeSpan(query, w.start, w.end),
      tone: 'text',
    });
  }
  for (const p of interpreted.phrases) {
    chips.push({
      key: `p:${p.start}:${p.value}`,
      start: p.start,
      label: t('searchBox.phraseChip', { value: p.value }),
      next: removeSpan(query, p.start, p.end),
      tone: 'text',
    });
  }
  chips.sort((a, b) => a.start - b.start);

  if (!chips.length && !interpreted.relaxed) return null;

  return (
    <div className="space-y-2">
      {chips.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label={t('searchBox.label')}>
          {chips.map((chip) => (
            <li
              key={chip.key}
              title={chip.title}
              className={cn(
                'inline-flex max-w-full items-center gap-0.5 rounded-full border py-0.5 pl-2.5 pr-0.5 text-xs',
                chip.tone === 'facet' && 'bg-secondary text-secondary-foreground',
                chip.tone === 'exclude' && 'border-destructive/40 bg-destructive/10 text-destructive',
                chip.tone === 'text' && 'bg-muted/60',
                chip.tone === 'correction' && 'border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300'
              )}
            >
              <span className="min-w-0 truncate">{chip.label}</span>
              <button
                type="button"
                aria-label={t('searchBox.remove', { label: chip.label })}
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full hover:bg-foreground/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => onQueryChange(chip.next)}
              >
                <X className="h-3 w-3" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {interpreted.relaxed && (
        <p role="status" className="flex items-start gap-1.5 text-sm text-muted-foreground">
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
          {t('searchBox.relaxed')}
        </p>
      )}
    </div>
  );
}
