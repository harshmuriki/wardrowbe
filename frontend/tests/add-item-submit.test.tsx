import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { queryKeys } from '@/lib/hooks/query-keys'

const compress = vi.hoisted(() => ({ compressImage: vi.fn() }))
const createItem = vi.hoisted(() => ({ mutateAsync: vi.fn(), isPending: false }))

vi.mock('@/lib/image-compress', () => compress)
vi.mock('@/lib/hooks/use-items', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/hooks/use-items')>()),
  useCreateItem: () => createItem,
}))

import { AddItemDialog } from '@/components/add-item-dialog'

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } })
  client.setQueryData(queryKeys.features, {
    background_removal: false,
    max_upload_size_mb: 20,
    ai_ui_enabled: true,
  })
  render(
    <QueryClientProvider client={client}>
      <AddItemDialog open onOpenChange={() => {}} />
    </QueryClientProvider>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:x'), revokeObjectURL: vi.fn() })
})

describe('AddItemDialog single save', () => {
  it('stays disabled while the photo compresses, so a second tap cannot create twice', async () => {
    let finish: (file: File) => void = () => {}
    compress.compressImage.mockReturnValue(new Promise<File>((r) => (finish = r)))
    createItem.mutateAsync.mockResolvedValue({})
    renderDialog()

    const photo = new File(['x'], 'shirt.jpg', { type: 'image/jpeg' })
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    fireEvent.change(input, { target: { files: [photo] } })
    const save = await screen.findByRole('button', { name: 'submit' })
    await waitFor(() => expect(save).toBeEnabled())

    fireEvent.click(save)
    await waitFor(() => expect(screen.getByRole('button', { name: 'uploading' })).toBeDisabled())
    fireEvent.submit(save.closest('form')!)

    await act(async () => finish(photo))
    await waitFor(() => expect(createItem.mutateAsync).toHaveBeenCalled())
    expect(compress.compressImage).toHaveBeenCalledTimes(1)
    expect(createItem.mutateAsync).toHaveBeenCalledTimes(1)
  })
})
