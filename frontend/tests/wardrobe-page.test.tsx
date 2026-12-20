import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}))

const listed = vi.hoisted(() => ({ items: [] as Array<Record<string, unknown>> }))

vi.mock('@/lib/hooks/use-items', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/hooks/use-items')>()
  const query = { data: undefined, isLoading: false, error: null }
  const mutation = { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }
  return {
    ...actual,
    useInfiniteItems: () => ({
      ...query,
      data: {
        pages: [{ items: listed.items, total: listed.items.length, page: 1, page_size: 100, has_more: false }],
        pageParams: [1],
      },
      hasNextPage: false,
      fetchNextPage: vi.fn(),
      isFetchingNextPage: false,
    }),
    useItem: () => query,
    useItemTypes: () => query,
    useSearchSuggestions: () => query,
    useTaggingProgress: () => query,
    usePhotoJobRefresh: () => undefined,
    useReanalyzeItem: () => mutation,
    useCancelAnalysis: () => mutation,
    useBulkDeleteItems: () => mutation,
    useBulkReanalyzeItems: () => mutation,
    useBulkCancelAnalysis: () => mutation,
    useBulkRotateItems: () => mutation,
    useBulkRemoveBackgroundItems: () => mutation,
    useRemoveBackground: () => mutation,
  }
})

vi.mock('@/lib/hooks/use-user', () => ({ useUserTimezone: () => 'UTC' }))
vi.mock('@/lib/hooks/use-features', () => ({ useAiUiEnabled: () => true }))
vi.mock('@/lib/hooks/use-preferences', () => ({ usePreferences: () => ({ data: undefined }) }))

vi.mock('@/lib/hooks/use-translated-constants', () => ({
  useClothingTypes: () => [],
  useClothingColors: () => [],
  useSubtypeLabel: () => (value: string) => value,
  useTypeLabel: () => (value: string) => value,
}))

vi.mock('@/components/add-item-dialog', () => ({ AddItemDialog: () => null }))
vi.mock('@/components/analysis-queue-panel', () => ({ AnalysisQueuePanel: () => null }))
vi.mock('@/components/item-detail-dialog', () => ({ ItemDetailDialog: () => null }))
vi.mock('@/components/export-dialog', () => ({ ExportDialog: () => null }))

describe('WardrobePage add buttons', () => {
  it('names both the phone and desktop add buttons', () => {
    render(<WardrobePage />)

    expect(screen.getAllByRole('button', { name: 'actions.addItem' })).toHaveLength(2)
  })
})

describe('WardrobePage item card', () => {
  afterEach(() => {
    listed.items = []
  })

  it('shows the whole photo instead of cropping a tall garment', () => {
    listed.items = [
      {
        id: 'i1',
        type: 'dress',
        name: 'Maxi dress',
        status: 'ready',
        processing_kind: null,
        favorite: false,
        needs_wash: false,
        primary_color: 'red',
        colors: ['red'],
        tags: {},
        wear_count: 0,
        last_worn_at: null,
        thumbnail_url: '/dress-thumb.jpg',
        image_url: '/dress.jpg',
        updated_at: '2026-12-01T00:00:00Z',
      },
    ]
    render(<WardrobePage />)

    const photo = screen.getByAltText('Maxi dress')
    expect(photo).toHaveClass('object-contain')
    expect(photo).not.toHaveClass('object-cover')
  })
})

describe('WardrobePage select all', () => {
  afterEach(() => {
    listed.items = []
  })

  it('offers no select-all control in an empty wardrobe', () => {
    render(<WardrobePage />)

    expect(screen.queryByText('selectAll')).not.toBeInTheDocument()
    expect(screen.getByText('empty.addFirstItem')).toBeInTheDocument()
  })

  it('puts select all beside the count, and shows the floating bar only once something is selected', () => {
    listed.items = [
      { id: 'i1', type: 'shirt', name: 'Blue shirt', status: 'ready', tags: {}, colors: [], updated_at: '2026-12-01T00:00:00Z' },
    ]
    render(<WardrobePage />)

    expect(document.querySelector('[data-bulk-toolbar]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'selectAll' }))
    expect(document.querySelector('[data-bulk-toolbar]')).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'selectAll' })).not.toBeInTheDocument()
  })
})
