import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  SearchInterpretationChips,
  WardrobeSearchBox,
  applySuggestion,
  removeSpan,
  replaceSpan,
} from '@/components/wardrobe-search'
import type { SearchInterpretation, SearchSuggestion } from '@/lib/types'

// Translations that show their arguments, so a chip's label says what it was built from.
vi.mock('next-intl', () => ({
  useLocale: () => 'en',
  useTranslations: (namespace?: string) => {
    const t = (key: string, values?: Record<string, unknown>) => {
      const full = namespace ? `${namespace}.${key}` : key
      return values ? `${full}(${Object.values(values).join(',')})` : full
    }
    t.has = () => true
    return t
  },
}))

const suggest = vi.hoisted(() => ({
  suggestions: [] as SearchSuggestion[],
  calls: [] as Array<{ query: string; enabled: boolean }>,
}))

vi.mock('@/lib/hooks/use-items', () => ({
  useSearchSuggestions: (query: string, enabled: boolean) => {
    suggest.calls.push({ query, enabled })
    return { data: enabled ? { suggestions: suggest.suggestions } : undefined }
  },
}))

const empty: SearchInterpretation = {
  facets: [],
  excluded: [],
  keywords: [],
  text: [],
  phrases: [],
  corrections: [],
  relaxed: false,
}

describe('query editing', () => {
  it('removes a span and tidies the spaces', () => {
    expect(removeSpan('black -red jeans', 6, 10)).toBe('black jeans')
    expect(removeSpan('black', 0, 5)).toBe('')
  })

  it('counts offsets in code points, as the server does', () => {
    // The emoji is two UTF-16 units but one code point.
    expect(removeSpan('👕 black jeans', 2, 7)).toBe('👕 jeans')
    expect(replaceSpan('👕 jens', 2, 6, '"jens"')).toBe('👕 "jens"')
  })

  it('replaces the fragment being typed with the suggestion', () => {
    const suggestion: SearchSuggestion = {
      kind: 'type',
      value: 'jeans',
      text: 'jeans',
      count: 2,
      insert: '-jeans',
      replace_from: 5,
    }
    expect(applySuggestion('navy -je', suggestion)).toBe('navy -jeans ')
  })
})

describe('SearchInterpretationChips', () => {
  const query = 'black or navy -linen "blue oxford" favourite cardigam levis'
  const interpreted: SearchInterpretation = {
    ...empty,
    facets: [
      { facet: 'color', value: 'black', text: 'black', start: 0, end: 5 },
      { facet: 'color', value: 'navy', text: 'navy', start: 9, end: 13 },
      { facet: 'type', value: 'cardigan', text: 'cardigam', start: 45, end: 53, corrected_from: 'cardigam' },
    ],
    excluded: [{ facet: 'material', value: 'linen', text: 'linen', start: 14, end: 20 }],
    keywords: [{ keyword: 'favorite', negated: false, text: 'favourite', start: 35, end: 44 }],
    text: [{ value: 'levis', start: 54, end: 59, exact: false }],
    phrases: [{ value: 'blue oxford', start: 21, end: 34, exact: true }],
    corrections: [{ from: 'cardigam', to: 'cardigan', facet: 'type', start: 45, end: 53 }],
  }

  it('shows each part of the query as a translated chip, in query order', () => {
    render(<SearchInterpretationChips query={query} interpreted={interpreted} onQueryChange={vi.fn()} />)
    const labels = within(screen.getByRole('list'))
      .getAllByRole('listitem')
      .map((chip) => chip.textContent)
    expect(labels).toEqual([
      'wardrobe.searchBox.facetChip(wardrobe.searchBox.facets.color,constants.colors.black)',
      'wardrobe.searchBox.facetChip(wardrobe.searchBox.facets.color,constants.colors.navy)',
      'wardrobe.searchBox.excludedChip(constants.materials.linen)',
      'wardrobe.searchBox.phraseChip(blue oxford)',
      'wardrobe.searchBox.keywords.favorite',
      'wardrobe.searchBox.correction(cardigam,constants.types.cardigan)',
      'wardrobe.searchBox.textChip(levis)',
    ])
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('removing a chip removes its words from the query', () => {
    const onQueryChange = vi.fn()
    render(<SearchInterpretationChips query={query} interpreted={interpreted} onQueryChange={onQueryChange} />)

    const remove = (label: string) =>
      fireEvent.click(screen.getByRole('button', { name: `wardrobe.searchBox.remove(${label})` }))

    remove('wardrobe.searchBox.excludedChip(constants.materials.linen)')
    expect(onQueryChange).toHaveBeenLastCalledWith(
      'black or navy "blue oxford" favourite cardigam levis'
    )
    remove('wardrobe.searchBox.keywords.favorite')
    expect(onQueryChange).toHaveBeenLastCalledWith(
      'black or navy -linen "blue oxford" cardigam levis'
    )
  })

  it('removing a correction searches for the word exactly as typed', () => {
    const onQueryChange = vi.fn()
    render(<SearchInterpretationChips query={query} interpreted={interpreted} onQueryChange={onQueryChange} />)
    fireEvent.click(
      screen.getByRole('button', {
        name: 'wardrobe.searchBox.remove(wardrobe.searchBox.correction(cardigam,constants.types.cardigan))',
      })
    )
    expect(onQueryChange).toHaveBeenLastCalledWith(
      'black or navy -linen "blue oxford" favourite "cardigam" levis'
    )
  })

  it('says when the results are close matches rather than exact ones', () => {
    render(
      <SearchInterpretationChips
        query="red linen"
        interpreted={{
          ...empty,
          facets: [
            { facet: 'color', value: 'red', text: 'red', start: 0, end: 3 },
            { facet: 'material', value: 'linen', text: 'linen', start: 4, end: 9 },
          ],
          relaxed: true,
        }}
        onQueryChange={vi.fn()}
      />
    )
    expect(screen.getByRole('status')).toHaveTextContent('wardrobe.searchBox.relaxed')
  })

  it('renders nothing for a query with nothing to show', () => {
    const { container } = render(
      <SearchInterpretationChips query="the" interpreted={empty} onQueryChange={vi.fn()} />
    )
    expect(container).toBeEmptyDOMElement()
  })
})

describe('WardrobeSearchBox', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    suggest.calls = []
    suggest.suggestions = [
      { kind: 'type', value: 'jeans', text: 'jeans', count: 2, insert: 'jeans', replace_from: 5 },
      { kind: 'brand', value: 'Jens Outfitters', text: 'Jens Outfitters', count: 1, insert: 'Jens Outfitters', replace_from: 5 },
    ]
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  function type(input: HTMLElement, value: string) {
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value } })
    act(() => {
      vi.advanceTimersByTime(200)
    })
  }

  it('commits the search after a pause, not on every keystroke', () => {
    const onChange = vi.fn()
    render(<WardrobeSearchBox value="" onChange={onChange} />)
    const input = screen.getByRole('combobox')
    fireEvent.change(input, { target: { value: 'b' } })
    fireEvent.change(input, { target: { value: 'bl' } })
    expect(onChange).not.toHaveBeenCalled()
    act(() => {
      vi.advanceTimersByTime(300)
    })
    expect(onChange).toHaveBeenCalledTimes(1)
    expect(onChange).toHaveBeenCalledWith('bl')
  })

  it('lists suggestions with their kind and count, and picks one with the keyboard', () => {
    const onChange = vi.fn()
    render(<WardrobeSearchBox value="" onChange={onChange} />)
    const input = screen.getByRole('combobox')
    type(input, 'navy je')

    const listbox = screen.getByRole('listbox')
    expect(input).toHaveAttribute('aria-expanded', 'true')
    const options = within(listbox).getAllByRole('option')
    expect(options.map((o) => o.textContent)).toEqual([
      'constants.types.jeanswardrobe.searchBox.facets.type2',
      'Jens Outfitterswardrobe.searchBox.kinds.brand1',
    ])

    fireEvent.keyDown(input, { key: 'ArrowDown' })
    expect(input).toHaveAttribute('aria-activedescendant', options[0].id)
    expect(options[0]).toHaveAttribute('aria-selected', 'true')
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(onChange).toHaveBeenLastCalledWith('navy jeans ')
    expect(input).toHaveValue('navy jeans ')
    // A trailing space means the word is done: no suggestions for it.
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
  })

  it('picks a suggestion by tapping it', () => {
    const onChange = vi.fn()
    render(<WardrobeSearchBox value="" onChange={onChange} />)
    const input = screen.getByRole('combobox')
    type(input, 'navy je')
    const option = screen.getAllByRole('option')[1]
    fireEvent.mouseDown(option)
    fireEvent.click(option)
    expect(onChange).toHaveBeenLastCalledWith('navy Jens Outfitters ')
  })

  it('closes the list on Escape and commits on Enter', () => {
    const onChange = vi.fn()
    render(<WardrobeSearchBox value="" onChange={onChange} />)
    const input = screen.getByRole('combobox')
    type(input, 'navy je')
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onChange).toHaveBeenLastCalledWith('navy je')
  })

  it('takes a new value from outside, as when a chip is removed', () => {
    const { rerender } = render(<WardrobeSearchBox value="black jeans" onChange={vi.fn()} />)
    expect(screen.getByRole('combobox')).toHaveValue('black jeans')
    rerender(<WardrobeSearchBox value="jeans" onChange={vi.fn()} />)
    expect(screen.getByRole('combobox')).toHaveValue('jeans')
  })

  it('clears with the clear button', () => {
    const onChange = vi.fn()
    render(<WardrobeSearchBox value="black" onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: 'common.clear' }))
    expect(onChange).toHaveBeenLastCalledWith('')
    expect(screen.getByRole('combobox')).toHaveValue('')
  })
})
