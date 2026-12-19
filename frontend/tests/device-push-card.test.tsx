import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { NotificationSettings } from '@/lib/hooks/use-notifications'

const register = vi.hoisted(() => ({ mutateAsync: vi.fn(), isPending: false }))
const push = vi.hoisted(() => ({
  webPushSupport: vi.fn(() => 'supported'),
  currentSubscription: vi.fn(),
  registerServiceWorker: vi.fn(async () => ({})),
  resubscribe: vi.fn(),
  subscribe: vi.fn(),
  unsubscribe: vi.fn(),
  registeredEndpoint: vi.fn(() => null as string | null),
  rememberRegisteredEndpoint: vi.fn(),
}))

vi.mock('@/lib/hooks/use-notifications', () => ({
  useWebPushKey: () => ({ data: { public_key: 'KEY' } }),
  useRegisterWebPush: () => register,
  useDeleteNotificationSetting: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useTestNotificationSetting: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))
vi.mock('@/lib/web-push', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/web-push')>()),
  ...push,
}))
vi.mock('@/lib/errors', () => ({ useDescribeError: () => () => 'error' }))

import { DevicePushCard } from '@/components/notifications/device-push-card'

const OLD = 'https://push.example/old'
const NEW = 'https://push.example/new'

function webPushSetting(endpoint: string): NotificationSettings {
  return {
    id: 'wp-1',
    user_id: 'user-1',
    channel: 'web_push',
    enabled: true,
    priority: 0,
    config: { endpoint },
    created_at: '2026-12-01T00:00:00Z',
    updated_at: '2026-12-01T00:00:00Z',
    config_error: null,
    config_error_code: null,
    config_error_params: null,
  } as NotificationSettings
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('Notification', { permission: 'granted', requestPermission: vi.fn() })
  push.registeredEndpoint.mockReturnValue(null)
})

describe('DevicePushCard', () => {
  it('shows neither the note nor a button until this browser has been checked', async () => {
    let resolve: (value: null) => void = () => {}
    push.currentSubscription.mockReturnValue(new Promise((r) => (resolve = r)))
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)

    expect(screen.getByText('device.title')).toBeInTheDocument()
    expect(screen.queryByText('device.notThisBrowser')).not.toBeInTheDocument()
    expect(screen.queryByText('device.turnOn')).not.toBeInTheDocument()

    resolve(null)
    expect(await screen.findByText('device.notThisBrowser')).toBeInTheDocument()
    expect(screen.getByText('device.turnOn')).toBeInTheDocument()
  })

  it('waits for the notification settings as well', async () => {
    push.currentSubscription.mockResolvedValue(null)
    const { rerender } = render(<DevicePushCard settings={[]} loading />)
    await waitFor(() => expect(push.currentSubscription).toHaveBeenCalled())
    expect(screen.queryByText('device.turnOn')).not.toBeInTheDocument()

    rerender(<DevicePushCard settings={[webPushSetting(OLD)]} />)
    expect(await screen.findByText('device.turnOn')).toBeInTheDocument()
  })

  it('shows On when the server has this browser’s subscription', async () => {
    push.currentSubscription.mockResolvedValue({ endpoint: OLD })
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)
    expect(await screen.findByText('device.onHere')).toBeInTheDocument()
    expect(screen.queryByText('device.notThisBrowser')).not.toBeInTheDocument()
  })

  it('quietly re-registers a subscription the browser rotated', async () => {
    push.currentSubscription.mockResolvedValue({ endpoint: NEW })
    push.registeredEndpoint.mockReturnValue(OLD)
    push.resubscribe.mockResolvedValue({ endpoint: NEW, keys: { p256dh: 'p', auth: 'a' } })
    register.mutateAsync.mockResolvedValue({})
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)

    await waitFor(() =>
      expect(register.mutateAsync).toHaveBeenCalledWith({
        endpoint: NEW,
        keys: { p256dh: 'p', auth: 'a' },
      })
    )
    expect(push.resubscribe).toHaveBeenCalledWith('KEY')
    expect(push.rememberRegisteredEndpoint).toHaveBeenCalledWith(NEW)
    expect(push.subscribe).not.toHaveBeenCalled()
  })

  it('does not take notifications over from another device on its own', async () => {
    push.currentSubscription.mockResolvedValue({ endpoint: NEW })
    push.registeredEndpoint.mockReturnValue(NEW)
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)

    expect(await screen.findByText('device.notThisBrowser')).toBeInTheDocument()
    expect(push.resubscribe).not.toHaveBeenCalled()
    expect(register.mutateAsync).not.toHaveBeenCalled()
  })

  it('does not re-register without notification permission', async () => {
    vi.stubGlobal('Notification', { permission: 'default', requestPermission: vi.fn() })
    push.currentSubscription.mockResolvedValue(null)
    push.registeredEndpoint.mockReturnValue(OLD)
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)

    expect(await screen.findByText('device.turnOn')).toBeInTheDocument()
    expect(push.resubscribe).not.toHaveBeenCalled()
  })
})

describe('DevicePushCard remembering', () => {
  it('remembers the endpoint of a subscription made before endpoints were remembered', async () => {
    push.currentSubscription.mockResolvedValue({ endpoint: OLD })
    render(<DevicePushCard settings={[webPushSetting(OLD)]} />)
    await screen.findByText('device.onHere')
    expect(push.rememberRegisteredEndpoint).toHaveBeenCalledWith(OLD)
  })
})
