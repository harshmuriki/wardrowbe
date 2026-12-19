// Service worker for Web Push: shows the server's notifications and opens the
// page they point at when tapped. It caches nothing.

const FALLBACK_PATH = '/dashboard';

// The server builds notification links from its APP_URL, which need not match
// the origin this app was installed from (a LAN IP against a domain, another
// port, http against https). Only the path is taken from the payload and it is
// always opened on this app's own origin, so a tap can never leave the app.
function resolveTarget(raw, origin) {
  let path = FALLBACK_PATH;
  if (typeof raw === 'string' && raw) {
    try {
      const parsed = new URL(raw, origin);
      if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
        path = parsed.pathname + parsed.search + parsed.hash;
      }
    } catch {
      // Unparseable: fall back to the dashboard.
    }
  }
  return new URL(path, origin).href;
}

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

self.addEventListener('push', (event) => {
  let payload = {};
  try {
    payload = event.data ? event.data.json() : {};
  } catch {
    payload = { body: event.data ? event.data.text() : '' };
  }
  const title = payload.title || 'Wardrowbe';
  event.waitUntil(
    self.registration.showNotification(title, {
      body: payload.body || '',
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      tag: payload.tag || 'wardrowbe',
      data: { url: payload.url || FALLBACK_PATH },
    })
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = resolveTarget(event.notification.data && event.notification.data.url, self.location.origin);
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
      for (const client of windows) {
        if (new URL(client.url).origin !== self.location.origin) continue;
        try {
          await client.focus();
        } catch {
          // Focus can be refused; navigating still helps.
        }
        if ('navigate' in client) {
          try {
            // navigate() rejects for a window this worker doesn't control and
            // resolves to null when the page can't be reported back.
            const navigated = await client.navigate(url);
            if (navigated) return;
          } catch {
            // Fall through to opening a window on the right page.
          }
        }
        break;
      }
      await self.clients.openWindow(url);
    })()
  );
});

// The browser can replace a subscription (expiry, key rotation). The worker has
// no API token to tell the server, so it only subscribes again with the same
// key; the app notices the new endpoint on its next open and registers it then
// (see components/notifications/device-push-card.tsx).
self.addEventListener('pushsubscriptionchange', (event) => {
  const key =
    (event.oldSubscription && event.oldSubscription.options.applicationServerKey) || null;
  if (event.newSubscription || !key) return;
  event.waitUntil(
    self.registration.pushManager
      .subscribe({ userVisibleOnly: true, applicationServerKey: key })
      .catch(() => undefined)
  );
});
