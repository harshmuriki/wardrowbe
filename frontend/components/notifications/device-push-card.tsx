'use client';

import { useEffect, useState } from 'react';
import { BellRing, Loader2 } from 'lucide-react';
import { useTranslations } from 'next-intl';
import { toast } from 'sonner';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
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
  registerServiceWorker,
  subscribe,
  unsubscribe,
  webPushSupport,
} from '@/lib/web-push';

export function DevicePushCard({ settings }: { settings: NotificationSettings[] }) {
  const t = useTranslations('notifications');
  const describe = useDescribeError();
  const { data: key } = useWebPushKey();
  const register = useRegisterWebPush();
  const remove = useDeleteNotificationSetting();
  const test = useTestNotificationSetting();
  const [support, setSupport] = useState<WebPushSupport | null>(null);
  const [permission, setPermission] = useState<NotificationPermission | null>(null);
  const [endpoint, setEndpoint] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const found = webPushSupport();
    setSupport(found);
    if (found !== 'supported') return;
    setPermission(Notification.permission);
    currentSubscription()
      .then((subscription) => setEndpoint(subscription?.endpoint ?? null))
      .catch(() => setEndpoint(null));
    // Re-registering picks up a new service worker version after an app update.
    if (Notification.permission === 'granted') registerServiceWorker().catch(() => undefined);
  }, []);

  if (!key?.public_key || support === null) return null;

  const setting = settings.find((s) => s.channel === 'web_push');
  const onHere = !!setting && setting.enabled && !!endpoint && setting.config.endpoint === endpoint;
  const onElsewhere = !!setting && setting.enabled && !onHere;

  const turnOn = async () => {
    setBusy(true);
    try {
      const subscription = await subscribe(key.public_key as string);
      await register.mutateAsync(subscription);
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
  else if (onElsewhere) note = t('device.otherDevice');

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
