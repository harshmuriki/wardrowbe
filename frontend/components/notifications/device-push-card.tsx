'use client';

import { useEffect, useRef, useState } from 'react';
import { BellRing, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useDescribeError } from '@/lib/errors';
import {
  type NotificationSettings,
  useDeleteNotificationSetting,
  useRegisterWebPush,
  useTestNotificationSetting,
  useWebPushKey,
} from '@/lib/hooks/use-notifications';
import {
  PermissionDeniedError,
  type WebPushSupport,
  currentSubscription,
  needsResync,
  registerServiceWorker,
  registeredEndpoint,
  rememberRegisteredEndpoint,
  resubscribe,
  subscribe,
  unsubscribe,
  webPushSupport,
} from '@/lib/web-push';

export function DevicePushCard({
  settings,
  loading = false,
}: {
  settings: NotificationSettings[];
  // True while the notification settings are still loading.
  loading?: boolean;
}) {
  const t = useTranslations('notifications');
  const describe = useDescribeError();
  const { data: key } = useWebPushKey();
  const register = useRegisterWebPush();
  const remove = useDeleteNotificationSetting();
  const test = useTestNotificationSetting();
  const [support, setSupport] = useState<WebPushSupport | null>(null);
  const [permission, setPermission] = useState<NotificationPermission | null>(null);
  const [endpoint, setEndpoint] = useState<string | null>(null);
  // Whether this browser's own subscription has been looked up yet.
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [resyncing, setResyncing] = useState(false);
  const resyncTried = useRef(false);

  useEffect(() => {
    const found = webPushSupport();
    setSupport(found);
    if (found !== 'supported') {
      setChecked(true);
      return;
    }
    setPermission(Notification.permission);
    currentSubscription()
      .then((subscription) => setEndpoint(subscription?.endpoint ?? null))
      .catch(() => setEndpoint(null))
      .finally(() => setChecked(true));
    // Re-registering picks up a new service worker version after an app update.
    if (Notification.permission === 'granted') registerServiceWorker().catch(() => undefined);
  }, []);

  const setting = settings.find((s) => s.channel === 'web_push');
  const serverEndpoint = setting?.enabled ? setting.config.endpoint : undefined;
  const publicKey = key?.public_key;
  const ready = checked && !loading;

  // The browser replaced this device's subscription (or the service worker did on a
  // pushsubscriptionchange) while the server still holds the old endpoint. The worker
  // can't call the API itself, so the app re-registers quietly here, without a prompt.
  useEffect(() => {
    if (!ready || resyncTried.current || !publicKey) return;
    // Subscriptions made before the endpoint was remembered get remembered here,
    // so a later rotation is recognised as this browser's own.
    if (endpoint && endpoint === serverEndpoint) {
      if (registeredEndpoint() !== endpoint) rememberRegisteredEndpoint(endpoint);
      return;
    }
    if (support !== 'supported' || permission !== 'granted') return;
    if (!needsResync(serverEndpoint, endpoint, registeredEndpoint())) return;
    resyncTried.current = true;
    setResyncing(true);
    (async () => {
      try {
        const subscription = await resubscribe(publicKey);
        await register.mutateAsync(subscription);
        rememberRegisteredEndpoint(subscription.endpoint);
        setEndpoint(subscription.endpoint ?? null);
      } catch {
        // Leaves the "turn them on" prompt in place.
      } finally {
        setResyncing(false);
      }
    })();
  }, [ready, publicKey, support, permission, serverEndpoint, endpoint, register]);

  if (!publicKey || support === null) return null;

  if (!ready || resyncing) {
    return (
      <Card aria-busy="true">
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <BellRing className="h-5 w-5" />
            {t('device.title')}
          </CardTitle>
          <CardDescription>{t('device.description')}</CardDescription>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-9 w-40" />
        </CardContent>
      </Card>
    );
  }
  const onHere = !!setting && setting.enabled && !!endpoint && setting.config.endpoint === endpoint;
  // Either another device holds the notifications or this browser's subscription
  // was lost (site data cleared, Home Screen app re-added); either way not this one.
  const notHere = !!setting && setting.enabled && !onHere;

  const turnOn = async () => {
    setBusy(true);
    try {
      const subscription = await subscribe(publicKey);
      await register.mutateAsync(subscription);
      rememberRegisteredEndpoint(subscription.endpoint);
      setEndpoint(subscription.endpoint ?? null);
      setPermission('granted');
      toast.success(t('device.enabled'));
    } catch (error) {
      if (error instanceof PermissionDeniedError) {
        setPermission(Notification.permission);
        toast.error(t('device.blocked'));
      } else {
        toast.error(describe(error, t('device.enableFailed')));
      }
    } finally {
      setBusy(false);
    }
  };

  const turnOff = async () => {
    setBusy(true);
    try {
      await unsubscribe();
      if (setting) await remove.mutateAsync(setting.id);
      rememberRegisteredEndpoint(null);
      setEndpoint(null);
      toast.success(t('device.disabled'));
    } catch (error) {
      toast.error(describe(error, t('device.disableFailed')));
    } finally {
      setBusy(false);
    }
  };

  const sendTest = async () => {
    if (!setting) return;
    try {
      await test.mutateAsync(setting.id);
      toast.success(t('channels.testSent'));
    } catch (error) {
      toast.error(describe(error, t('channels.testFailed')));
    }
  };

  let note: string | null = null;
  if (support === 'needs-home-screen') note = t('device.needsHomeScreen');
  else if (support === 'unsupported') note = t('device.unsupported');
  else if (permission === 'denied') note = t('device.blocked');
  else if (notHere) note = t('device.notThisBrowser');

  const canToggle = support === 'supported' && permission !== 'denied';

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <BellRing className="h-5 w-5" />
          {t('device.title')}
          {onHere && <Badge variant="secondary">{t('device.onHere')}</Badge>}
        </CardTitle>
        <CardDescription>{t('device.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {note && <p className="text-sm text-muted-foreground">{note}</p>}
        {canToggle && (
          <div className="flex flex-wrap gap-2">
            {onHere ? (
              <>
                <Button variant="outline" onClick={sendTest} disabled={test.isPending || busy}>
                  {test.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  {t('channels.test')}
                </Button>
                <Button variant="ghost" onClick={turnOff} disabled={busy}>
                  {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  {t('device.turnOff')}
                </Button>
              </>
            ) : (
              <Button onClick={turnOn} disabled={busy}>
                {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                {t('device.turnOn')}
              </Button>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
