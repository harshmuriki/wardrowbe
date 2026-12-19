import { renderHook, waitFor } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import React from 'react'
import { toast } from 'sonner'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api, ApiError } from '@/lib/api'
import { useFamily } from '@/lib/hooks/use-family'
import { createQueryClient } from '@/lib/query-client'
import { queryKeys } from '@/lib/hooks/query-keys'

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }))

vi.mock('next-auth/react', () => ({
  useSession: () => ({ data: { accessToken: 'jwt' }, status: 'authenticated' }),
}))

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  api: { get: vi.fn() },
  setAccessToken: vi.fn(),
}))

let client = createQueryClient(() => 'translated error')

function wrapper({ children }: { children: React.ReactNode }) {
  return React.createElement(QueryClientProvider, { client }, children)
}

describe('useFamily', () => {
  beforeEach(() => {
    vi.mocked(toast.error).mockClear()
    vi.mocked(api.get).mockReset()
    client = createQueryClient(() => 'translated error')
  })

  it('does not ask for the family when the loaded profile has none', async () => {
    client.setQueryData(queryKeys.userProfile, { id: 'u1', family_id: null })

    const { result } = renderHook(() => useFamily(), { wrapper })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.data).toBeNull()
    expect(api.get).not.toHaveBeenCalled()
  })

  it('asks again once the profile is invalidated, e.g. after joining', async () => {
    client.setQueryData(queryKeys.userProfile, { id: 'u1', family_id: null })
    await client.invalidateQueries({ queryKey: queryKeys.userProfile })
    vi.mocked(api.get).mockResolvedValueOnce({ id: 'f1', members: [] })

    const { result } = renderHook(() => useFamily(), { wrapper })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(api.get).toHaveBeenCalledWith('/families/me')
    expect(result.current.data).toEqual({ id: 'f1', members: [] })
  })

  it('reads a user without a family as no family, without a toast', async () => {
    vi.mocked(api.get).mockRejectedValueOnce(new ApiError('You are not in a family', 404, {}))

    const { result } = renderHook(() => useFamily(), { wrapper })

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.data).toBeNull()
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('still reports a failure that is not a missing family', async () => {
    vi.mocked(api.get).mockRejectedValueOnce(new ApiError('Validation error', 422, {}))

    const { result } = renderHook(() => useFamily(), { wrapper })

    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(toast.error).toHaveBeenCalledWith('translated error')
  })
})
