// Browser side of Web Push: the service worker and this device's subscription.

export const SERVICE_WORKER_URL = '/sw.js';

export type WebPushSupport =
  | 'supported'
  // iOS only offers push to an app opened from the Home Screen.
  | 'needs-home-screen'
  | 'unsupported';

function isIos(): boolean {
  if (typeof navigator === 'undefined') return false;
  return (
    /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
  );
}

function isStandalone(): boolean {
  if (typeof window === 'undefined') return false;
  return (
    window.matchMedia?.('(display-mode: standalone)').matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true
  );
}

export function webPushSupport(): WebPushSupport {
  if (typeof window === 'undefined') return 'unsupported';
  const capable =
    'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  if (isIos() && !isStandalone()) return 'needs-home-screen';
  return capable ? 'supported' : 'unsupported';
}

export function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padded = (base64 + '='.repeat((4 - (base64.length % 4)) % 4))
    .replace(/-/g, '+')
    .replace(/_/g, '/');
  const raw = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

export async function registerServiceWorker(): Promise<ServiceWorkerRegistration> {
  await navigator.serviceWorker.register(SERVICE_WORKER_URL, { scope: '/' });
  return navigator.serviceWorker.ready;
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration('/');
  return registration ? registration.pushManager.getSubscription() : null;
}

export class PermissionDeniedError extends Error {}

function sameKey(existing: ArrayBuffer, key: Uint8Array): boolean {
  if (existing.byteLength !== key.length) return false;
  const bytes = new Uint8Array(existing);
  return bytes.every((byte, i) => byte === key[i]);
}

async function subscribeWithKey(publicKey: string): Promise<PushSubscriptionJSON> {
  const registration = await registerServiceWorker();
  const key = urlBase64ToUint8Array(publicKey);
  let subscription = await registration.pushManager.getSubscription();
  // A subscription made for another server key cannot receive this server's pushes.
  const existingKey = subscription?.options.applicationServerKey;
  if (subscription && existingKey && !sameKey(existingKey, key)) {
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  });
  return subscription.toJSON();
}

/** Ask for permission (must run from a tap) and return this device's subscription. */
export async function subscribe(publicKey: string): Promise<PushSubscriptionJSON> {
  const permission = await Notification.requestPermission();
  if (permission !== 'granted') throw new PermissionDeniedError(permission);
  return subscribeWithKey(publicKey);
}

/** Subscribe again without prompting; only valid once permission is already granted. */
export async function resubscribe(publicKey: string): Promise<PushSubscriptionJSON> {
  if (Notification.permission !== 'granted') {
    throw new PermissionDeniedError(Notification.permission);
  }
  return subscribeWithKey(publicKey);
}

// The endpoint this browser last registered with the server. The server keeps one
// web_push endpoint per user, so it tells a subscription the browser rotated on its
// own (the server still has this browser's old endpoint) from another device having
// taken notifications over (the server has an endpoint this browser never sent).
const REGISTERED_ENDPOINT_KEY = 'wardrowbe.webPushEndpoint';

export function registeredEndpoint(): string | null {
  try {
    return window.localStorage.getItem(REGISTERED_ENDPOINT_KEY);
  } catch {
    return null;
  }
}

export function rememberRegisteredEndpoint(endpoint: string | null | undefined): void {
  try {
    if (endpoint) window.localStorage.setItem(REGISTERED_ENDPOINT_KEY, endpoint);
    else window.localStorage.removeItem(REGISTERED_ENDPOINT_KEY);
  } catch {
    // Storage unavailable (private mode): automatic re-registration just won't happen.
  }
}

/**
 * Whether this browser should silently send its current subscription to the server:
 * the server still points at the endpoint this browser registered last, but the
 * browser's subscription has since changed or gone.
 */
export function needsResync(
  serverEndpoint: string | null | undefined,
  localEndpoint: string | null,
  lastRegistered: string | null
): boolean {
  return !!serverEndpoint && serverEndpoint === lastRegistered && localEndpoint !== serverEndpoint;
}

export async function unsubscribe(): Promise<void> {
  const subscription = await currentSubscription();
  await subscription?.unsubscribe();
}
