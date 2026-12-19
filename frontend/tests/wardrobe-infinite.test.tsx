import { QueryClient, QueryClientProvider, type InfiniteData } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WardrobePage from '@/app/dashboard/wardrobe/page'
import { api } from '@/lib/api'
import { flattenItemPages, updateCachedItemLists } from '@/lib/hooks/use-items'
import { queryKeys } from '@/lib/hooks/query-keys'
import { MAX_PAGE_SIZE } from '@/lib/pagination'
import type { Item, ItemListResponse } from '@/lib/types'

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), replace: vi.fn() }))

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: nav.replace, prefetch: vi.fn(), back: vi.fn() }),
  usePathname: () => '/dashboard/wardrobe',
  useSearchParams: () => nav.params,
}))
vi.mock('@/lib/api', () => ({
  api: { get: vi.fn(), post: vi.fn() },
  setAccessToken: vi.fn(),
}))

const item = (n: number) =>
  ({ id: `item-${n}`, name: `Shirt ${n}`, type: 'shirt', status: 'ready', tags: {}, colors: [] }) as unknown as Item

const page = (items: Item[], pageNumber: number, total: number, hasMore: boolean): ItemListResponse => ({
  items,
  total,
  page: pageNumber,
  page_size: MAX_PAGE_SIZE,
  has_more: hasMore,
})

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(['user-profile'], { timezone: 'UTC' })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

afterEach(() => {
  vi.mocked(api.get).mockReset()
  nav.replace.mockReset()
  nav.params = new URLSearchParams()
})

describe('wardrobe grid', () => {
  it('loads every item page by page, without page-size or page controls', async () => {
    // A link from before the grid scrolled; its page params are ignored.
    nav.params = new URLSearchParams('page=3&pageSize=50&search=shirt')
    const requested: Array<Record<string, string>> = []
    vi.mocked(api.get).mockImplementation(async (path, options) => {
      if (path !== '/items') return path === '/items/types' ? [] : {}
      const params = (options as { params: Record<string, string> }).params
      requested.push(params)
      return params.page === '1'
        ? page([item(1), item(2)], 1, 3, true)
        : page([item(2), item(3)], 2, 3, false)
    })

    render(<WardrobePage />, { wrapper })

    expect(await screen.findByText('Shirt 1')).toBeInTheDocument()
    expect(screen.queryByText('Shirt 3')).not.toBeInTheDocument()
    expect(requested[0]).toMatchObject({ page: '1', page_size: String(MAX_PAGE_SIZE), search: 'shirt' })

    // jsdom has no IntersectionObserver, so the fallback button is what loads the rest.
    fireEvent.click(screen.getByRole('button', { name: 'loadMore' }))

    expect(await screen.findByText('Shirt 3')).toBeInTheDocument()
    expect(screen.getAllByText('Shirt 2')).toHaveLength(1)
    expect(requested[1]).toMatchObject({ page: '2', page_size: String(MAX_PAGE_SIZE) })
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: 'loadMore' })).not.toBeInTheDocument()
    )
    expect(screen.queryByText('pageSize')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'nextPage' })).not.toBeInTheDocument()

    await waitFor(() => expect(nav.replace).toHaveBeenCalled())
    const url = nav.replace.mock.calls.at(-1)![0] as string
    expect(url).toBe('/dashboard/wardrobe?search=shirt')
  })
})

describe('infinite item list cache', () => {
  it('flattens the pages, dropping an item a shifted page repeats', () => {
    const data: InfiniteData<ItemListResponse, number> = {
      pages: [page([item(1), item(2)], 1, 3, true), page([item(2), item(3)], 2, 3, false)],
      pageParams: [1, 2],
    }
    expect(flattenItemPages(data).map((i) => i.id)).toEqual(['item-1', 'item-2', 'item-3'])
    expect(flattenItemPages(undefined)).toEqual([])
  })

  it('applies the optimistic list updates to every page of the infinite list too', () => {
    const client = new QueryClient()
    const infiniteKey = queryKeys.items.infinite({}, MAX_PAGE_SIZE)
    const pagedKey = queryKeys.items.list({}, 1, 20)
    client.setQueryData(infiniteKey, {
      pages: [page([item(1)], 1, 2, true), page([item(2)], 2, 2, false)],
      pageParams: [1, 2],
    })
    client.setQueryData(pagedKey, page([item(1), item(2)], 1, 2, false))

    updateCachedItemLists(client, (old) =>
      old && { ...old, items: old.items.filter((i) => i.id !== 'item-2'), total: old.total - 1 }
    )

    const infinite = client.getQueryData<InfiniteData<ItemListResponse, number>>(infiniteKey)!
    expect(flattenItemPages(infinite).map((i) => i.id)).toEqual(['item-1'])
    expect(infinite.pages[0].total).toBe(1)
    expect(client.getQueryData<ItemListResponse>(pagedKey)!.items.map((i) => i.id)).toEqual(['item-1'])
  })
})
