import React from 'react'
import { act, renderHook } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const order = vi.hoisted(() => [] as string[])
const mocks = vi.hoisted(() => ({
  compressImage: vi.fn(),
  enqueueFiles: vi.fn(),
  startDrain: vi.fn(),
}))

vi.mock('@/lib/image-compress', () => ({ compressImage: mocks.compressImage }))
vi.mock('@/lib/upload-queue', () => ({ enqueueFiles: mocks.enqueueFiles }))
vi.mock('@/lib/upload-manager', () => ({ startDrain: mocks.startDrain }))

import { useBulkCreateItems } from '@/lib/hooks/use-items'

beforeEach(() => {
  order.length = 0
  vi.clearAllMocks()
  mocks.compressImage.mockImplementation(async (file: File) => {
    order.push(`compress ${file.name}`)
    return file
  })
  mocks.enqueueFiles.mockImplementation(async (files: File[]) => {
    order.push(`stage ${files.map((f) => f.name).join(',')}`)
    return { staged: files.map((f) => `id-${f.name}`), unprotected: [] }
  })
  mocks.startDrain.mockImplementation(async () => {
    order.push('drain')
  })
})

describe('useBulkCreateItems staging', () => {
  it('stages each photo as soon as it is compressed and starts uploading right away', async () => {
    const client = new QueryClient()
    const wrapper = ({ children }: { children: React.ReactNode }) =>
      React.createElement(QueryClientProvider, { client }, children)
    const { result } = renderHook(() => useBulkCreateItems(), { wrapper })
    const files = ['a.jpg', 'b.jpg', 'c.jpg'].map((name) => new File(['x'], name))

    let outcome: Awaited<ReturnType<typeof result.current.mutateAsync>> | undefined
    await act(async () => {
      outcome = await result.current.mutateAsync({ files })
    })

    expect(order).toEqual([
      'compress a.jpg',
      'stage a.jpg',
      'drain',
      'compress b.jpg',
      'stage b.jpg',
      'drain',
      'compress c.jpg',
      'stage c.jpg',
      'drain',
    ])
    expect(outcome).toEqual({ staged: 3, unprotected: null })
  })
})
