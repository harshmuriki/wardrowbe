import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { BulkActionToolbar, type BulkSelection } from '@/components/bulk-action-toolbar'

function renderToolbar(selection: BulkSelection, totalItems: number, pageItems: number) {
  render(
    <BulkActionToolbar
      selection={selection}
      totalItems={totalItems}
      pageItems={pageItems}
      onSelectAll={vi.fn()}
      onSelectAllMatching={vi.fn()}
      onClear={vi.fn()}
      onDelete={vi.fn()}
      variant="outfits"
    />,
  )
}

const ids = (n: number) => new Set(Array.from({ length: n }, (_, i) => `o${i}`))
const none = new Set<string>()

describe('BulkActionToolbar select-all label', () => {
  it.each([
    ['every loaded row of a longer list', { mode: 'some', selectedIds: ids(20), excludedIds: none }, 50, 20, 'selectAll', true],
    ['every row when everything is loaded', { mode: 'some', selectedIds: ids(20), excludedIds: none }, 20, 20, 'bulkActions.all', false],
    ['all matching', { mode: 'all', selectedIds: none, excludedIds: none }, 50, 20, 'bulkActions.all', false],
    ['all matching but one', { mode: 'all', selectedIds: none, excludedIds: ids(1) }, 50, 20, 'selectAll', false],
  ] as const)('with %s selected', (_, selection, total, page, label, offersMatching) => {
    renderToolbar(selection as BulkSelection, total, page)

    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.queryByText('bulkActions.selectAllMatching') !== null).toBe(offersMatching)
  })
})

describe('BulkActionToolbar select-all control', () => {
  it('is a labelled checkbox button reporting the page selection state', () => {
    renderToolbar({ mode: 'some', selectedIds: ids(3), excludedIds: none }, 50, 20)

    const control = screen.getByRole('checkbox', { name: 'selectAll' })
    expect(control.tagName).toBe('BUTTON')
    expect(control).toHaveAttribute('aria-checked', 'mixed')
  })

  it('keeps its label visible on a phone when nothing is selected', () => {
    renderToolbar({ mode: 'none', selectedIds: none, excludedIds: none }, 50, 20)

    const control = screen.getByRole('checkbox', { name: 'selectAll' })
    expect(control).toHaveAttribute('aria-checked', 'false')
    expect(screen.getByText('selectAll').className).not.toContain('hidden')
  })
})

describe('BulkActionToolbar visibility', () => {
  it('is not shown when there is nothing to select', () => {
    renderToolbar({ mode: 'none', selectedIds: none, excludedIds: none }, 0, 0)

    expect(screen.queryByRole('checkbox', { name: 'selectAll' })).not.toBeInTheDocument()
  })

  it('waits for a selection when the page has its own select-all control', () => {
    const props = {
      totalItems: 50,
      pageItems: 20,
      onSelectAll: vi.fn(),
      onSelectAllMatching: vi.fn(),
      onClear: vi.fn(),
      onDelete: vi.fn(),
      onlyWithSelection: true,
    }
    const { rerender } = render(
      <BulkActionToolbar selection={{ mode: 'none', selectedIds: none, excludedIds: none }} {...props} />,
    )
    expect(screen.queryByRole('checkbox', { name: 'selectAll' })).not.toBeInTheDocument()

    rerender(<BulkActionToolbar selection={{ mode: 'some', selectedIds: ids(2), excludedIds: none }} {...props} />)
    expect(screen.getByRole('checkbox', { name: 'selectAll' })).toBeInTheDocument()
  })
})

describe('BulkActionToolbar when a search shows close matches', () => {
  it('does not offer select all matching, which would act on exact matches only', () => {
    render(
      <BulkActionToolbar
        selection={{ mode: 'some', selectedIds: ids(20), excludedIds: none }}
        totalItems={50}
        pageItems={20}
        onSelectAll={vi.fn()}
        onSelectAllMatching={vi.fn()}
        allowSelectAllMatching={false}
        onClear={vi.fn()}
        onDelete={vi.fn()}
      />,
    )
    expect(screen.queryByText('bulkActions.selectAllMatching')).not.toBeInTheDocument()
  })
})
