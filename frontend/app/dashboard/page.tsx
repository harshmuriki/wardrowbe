'use client';

import { useMemo } from 'react';
import { useSession } from 'next-auth/react';
import { useLocale, useTranslations } from 'next-intl';
import { useDescribeError } from '@/lib/errors';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { Sparkline } from '@/components/shared/sparkline';
import {
  Shirt,
  Sparkles,
  Plus,
  TrendingUp,
  Cloud,
  Droplets,
  ThumbsUp,
  ThumbsDown,
  Clock,
  Bell,
  BellOff,
  Calendar,
  CheckCircle2,
  XCircle,
  Lightbulb,
  ChevronRight,
  HeartHandshake,
  Users,
} from 'lucide-react';
import Link from 'next/link';
import Image from 'next/image';
import { useAnalytics } from '@/lib/hooks/use-analytics';
import { useAnalyticsInsightLines } from '@/lib/hooks/use-insight-text';
import { useWeather } from '@/lib/hooks/use-weather';
import { usePreferences } from '@/lib/hooks/use-preferences';
import { useOccasionLabel, useWeatherConditionLabel, useTypeLabel } from '@/lib/hooks/use-translated-constants';
import { displayValue, tempSymbol, TempUnit } from '@/lib/temperature';
import { usePendingOutfits, useAcceptOutfit, useRejectOutfit } from '@/lib/hooks/use-outfits';
import { useSchedules, useNotificationSettings } from '@/lib/hooks/use-notifications';
import { useFamily } from '@/lib/hooks/use-family';
import { toast } from 'sonner';
import { formatShortDate } from '@/lib/utils';
import { findNextSchedule } from '@/lib/schedules';
import { useUserTimezone } from '@/lib/hooks/use-user';
import { useAiUiEnabled, useScheduledOutfitsEnabled } from '@/lib/hooks/use-features';

function WeatherCard() {
  const { data: weather, isLoading, isError } = useWeather();
  const { data: prefs } = usePreferences();
  const t = useTranslations('dashboard');
  const conditionLabel = useWeatherConditionLabel();
  const aiUiEnabled = useAiUiEnabled();
  const unit: TempUnit = prefs?.temperature_unit === 'fahrenheit' ? 'fahrenheit' : 'celsius';

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Cloud className="h-4 w-4" />
            {t('weather.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-12 w-24 mb-2" />
          <Skeleton className="h-4 w-32" />
        </CardContent>
      </Card>
    );
  }

  if (isError || !weather) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Cloud className="h-4 w-4" />
            {t('weather.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground mb-3">
            {t('weather.locationNotSet')}
          </p>
          <Button size="sm" variant="outline" asChild>
            <Link href="/dashboard/settings">{t('weather.setLocation')}</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          <Cloud className="h-4 w-4" />
          {t('weather.title')}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <div className="flex items-baseline gap-2 mb-1">
          <span className="font-display text-4xl font-semibold">{displayValue(weather.temperature, unit)}{tempSymbol(unit)}</span>
          <span className="text-muted-foreground text-sm">
            {t('weather.feelsLike', { temp: `${displayValue(weather.feels_like, unit)}°` })}
          </span>
        </div>
        <p className="text-sm text-muted-foreground mb-1">
          {conditionLabel(weather.condition)}
        </p>
        {weather.precipitation_chance > 0 && (
          <p className="text-xs text-muted-foreground flex items-center gap-1">
            <Droplets className="h-3 w-3" />
            {t('weather.rainChance', { percent: weather.precipitation_chance })}
          </p>
        )}
        {aiUiEnabled && (
          <Button size="sm" variant="highlight" className="w-full mt-4" asChild>
            <Link href="/dashboard/suggest">
              <Sparkles className="h-4 w-4 mr-1" />
              {t('weather.getOutfitSuggestion')}
            </Link>
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function PendingOutfitsCard() {
  const typeLabel = useTypeLabel();
  const { data, isLoading } = usePendingOutfits(2);
  const acceptOutfit = useAcceptOutfit();
  const rejectOutfit = useRejectOutfit();
  const describeError = useDescribeError();
  const t = useTranslations('dashboard');
  const tc = useTranslations('common');
  const occasionLabel = useOccasionLabel();
  const locale = useLocale();

  const handleAccept = async (id: string) => {
    try {
      await acceptOutfit.mutateAsync(id);
      toast.success(t('pendingOutfits.accepted'));
    } catch (error) {
      toast.error(describeError(error, t('pendingOutfits.acceptFailed')));
    }
  };

  const handleReject = async (id: string) => {
    try {
      await rejectOutfit.mutateAsync(id);
      toast.success(t('pendingOutfits.dismissed'));
    } catch (error) {
      toast.error(describeError(error, t('pendingOutfits.dismissFailed')));
    }
  };

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Clock className="h-4 w-4" />
            {t('pendingOutfits.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-16 w-full mb-2" />
          <Skeleton className="h-16 w-full" />
        </CardContent>
      </Card>
    );
  }

  const pendingOutfits = data?.outfits || [];

  if (pendingOutfits.length === 0) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-success" />
            {t('pendingOutfits.allCaughtUp')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">
            {t('pendingOutfits.noPending')}
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Clock className="h-4 w-4 text-highlight" />
            {t('pendingOutfits.title')}
            <Badge variant="secondary" className="ml-1">{data?.total || pendingOutfits.length}</Badge>
          </CardTitle>
          {(data?.total ?? 0) > 2 && (
            <Link href="/dashboard/history" className="text-xs text-muted-foreground hover:text-foreground">
              {tc('viewAll')}
            </Link>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {pendingOutfits.map((outfit) => (
          <div key={outfit.id} className="flex items-center gap-3">
            <div className="flex -space-x-2">
              {outfit.items.slice(0, 3).map((item) => (
                <div
                  key={item.id}
                  className="w-10 h-10 rounded-full bg-muted overflow-hidden relative border-2 border-background"
                >
                  {item.thumbnail_url ? (
                    <Image
                      src={item.thumbnail_url}
                      alt={item.name || typeLabel(item.type)}
                      fill
                      className="object-cover"
                      sizes="40px"
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <Shirt className="h-4 w-4 text-muted-foreground" />
                    </div>
                  )}
                </div>
              ))}
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium capitalize truncate">{occasionLabel(outfit.occasion)}</p>
              <p className="text-xs text-muted-foreground">
                {outfit.scheduled_for
                  ? formatShortDate(outfit.scheduled_for, locale)
                  : t('pendingOutfits.lookbook')}
              </p>
            </div>
            <div className="flex gap-1">
              <Button
                size="icon"
                variant="ghost"
                className="h-8 w-8 text-destructive hover:text-destructive hover:bg-destructive/10"
                onClick={() => handleReject(outfit.id)}
                disabled={rejectOutfit.isPending}
                aria-label={t('pendingOutfits.dismissLabel')}
              >
                <ThumbsDown className="h-4 w-4" />
              </Button>
              <Button
                size="icon"
                variant="ghost"
                className="h-8 w-8 text-success hover:text-success hover:bg-success/10"
                onClick={() => handleAccept(outfit.id)}
                disabled={acceptOutfit.isPending}
                aria-label={t('pendingOutfits.acceptLabel')}
              >
                <ThumbsUp className="h-4 w-4" />
              </Button>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function NextScheduledCard() {
  const { data: schedules, isLoading } = useSchedules();
  const timezone = useUserTimezone();
  const t = useTranslations('dashboard');
  const tDays = useTranslations('notifications');
  const occasionLabel = useOccasionLabel();

  const nextSchedule = useMemo(
    () => (schedules ? findNextSchedule(schedules, timezone) : null),
    [schedules, timezone]
  );

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Calendar className="h-4 w-4" />
            {t('nextScheduled.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-6 w-32 mb-1" />
          <Skeleton className="h-4 w-24" />
        </CardContent>
      </Card>
    );
  }

  if (!nextSchedule) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Calendar className="h-4 w-4" />
            {t('nextScheduled.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground mb-2">{t('nextScheduled.noSchedules')}</p>
          <Button size="sm" variant="outline" asChild>
            <Link href="/dashboard/notifications">{t('nextScheduled.setUpSchedule')}</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  const { schedule, notifyDay, daysUntil } = nextSchedule;
  const timeStr = schedule.notification_time.slice(0, 5);
  const dayNames = [
    tDays('days.monday'), tDays('days.tuesday'), tDays('days.wednesday'),
    tDays('days.thursday'), tDays('days.friday'), tDays('days.saturday'),
    tDays('days.sunday'),
  ];
  const dayStr = daysUntil === 0 ? t('nextScheduled.today') : daysUntil === 1 ? t('nextScheduled.tomorrow') : dayNames[notifyDay];

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          <Calendar className="h-4 w-4" />
          {t('nextScheduled.title')}
        </CardTitle>
      </CardHeader>
      <CardContent>
        <p className="font-semibold">
          {t('nextScheduled.dayAtTime', { day: dayStr, time: timeStr })}
        </p>
        <p className="text-sm text-muted-foreground capitalize">
          {t('nextScheduled.occasionOutfit', { occasion: occasionLabel(schedule.occasion) })}
        </p>
        {daysUntil === 0 && (
          <Badge variant="secondary" className="mt-2">{t('nextScheduled.comingUp')}</Badge>
        )}
      </CardContent>
    </Card>
  );
}

function NotificationStatusCard() {
  const { data: settings, isLoading } = useNotificationSettings();
  const t = useTranslations('dashboard');
  const tChannels = useTranslations('notifications.channels.types');

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Bell className="h-4 w-4" />
            {t('notifications.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-4 w-full mb-2" />
          <Skeleton className="h-4 w-24" />
        </CardContent>
      </Card>
    );
  }

  const channels = settings || [];
  const enabledChannels = channels.filter((c) => c.enabled);

  if (channels.length === 0) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <BellOff className="h-4 w-4 text-muted-foreground" />
            {t('notifications.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground mb-2">{t('notifications.noChannels')}</p>
          <Button size="sm" variant="outline" asChild>
            <Link href="/dashboard/notifications">{t('notifications.addChannel')}</Link>
          </Button>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Bell className="h-4 w-4" />
            {t('notifications.title')}
          </CardTitle>
          <Link href="/dashboard/notifications" className="text-xs text-muted-foreground hover:text-foreground">
            {t('notifications.configure')}
          </Link>
        </div>
      </CardHeader>
      <CardContent>
        <div className="flex flex-wrap gap-2">
          {channels.map((channel) => (
            <Badge
              key={channel.id}
              variant={channel.enabled ? 'default' : 'outline'}
              className={channel.enabled ? '' : 'text-muted-foreground'}
            >
              {channel.enabled ? (
                <CheckCircle2 className="h-3 w-3 mr-1" />
              ) : (
                <XCircle className="h-3 w-3 mr-1" />
              )}
              {tChannels.has(channel.channel) ? tChannels(channel.channel) : channel.channel}
            </Badge>
          ))}
        </div>
        <p className="text-xs text-muted-foreground mt-2">
          {t('notifications.activeCount', { active: enabledChannels.length, total: channels.length })}
        </p>
      </CardContent>
    </Card>
  );
}

/** The dashboard's headline: this week's outfit count, large, with its weekly trend and status tags. */
function WeeklySummaryCard() {
  const { data: analytics, isLoading } = useAnalytics();
  const t = useTranslations('dashboard');

  if (isLoading) {
    return (
      <Card>
        <CardContent className="p-6">
          <Skeleton className="h-4 w-24 mb-4" />
          <Skeleton className="h-16 w-24 mb-4" />
          <Skeleton className="h-6 w-48" />
        </CardContent>
      </Card>
    );
  }

  if (!analytics) {
    return null;
  }

  const { wardrobe, acceptance_trend: trend } = analytics;
  const weekly = trend.map((week) => week.total);
  const delta = weekly.length >= 2 ? weekly[weekly.length - 1] - weekly[weekly.length - 2] : null;
  const rate = wardrobe.acceptance_rate;

  return (
    <Card>
      <CardContent className="flex flex-col gap-6 p-6 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0 space-y-4">
          <p className="flex items-center gap-2 text-sm font-medium">
            <TrendingUp className="h-4 w-4" aria-hidden="true" />
            {t('weeklySummary.title')}
          </p>
          <div className="flex items-baseline gap-2">
            <span className="font-display text-7xl font-semibold leading-none text-primary">
              {wardrobe.outfits_this_week}
            </span>
            <span className="text-base text-muted-foreground">{t('weeklySummary.outfits')}</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {delta !== null && (
              <Badge variant={delta > 0 ? 'success' : delta < 0 ? 'warning' : 'secondary'}>
                {delta > 0
                  ? t('weeklySummary.trendUp', { count: delta })
                  : delta < 0
                    ? t('weeklySummary.trendDown', { count: -delta })
                    : t('weeklySummary.trendFlat')}
              </Badge>
            )}
            {rate != null && (
              <Badge variant={rate >= 70 ? 'success' : rate >= 40 ? 'warning' : 'highlight'}>
                {t('weeklySummary.acceptedRate', { rate })}
              </Badge>
            )}
            {wardrobe.average_rating != null && (
              <Badge variant="secondary">
                {t('weeklySummary.avgRatingValue', { rating: wardrobe.average_rating })}
              </Badge>
            )}
          </div>
        </div>
        <Sparkline
          values={weekly}
          label={t('weeklySummary.trendLabel', { count: weekly.length })}
          className="h-16 w-full sm:w-48"
        />
      </CardContent>
    </Card>
  );
}

function InsightsCard() {
  const { data: analytics, isLoading } = useAnalytics();
  const t = useTranslations('dashboard');
  const tc = useTranslations('common');
  const insights = useAnalyticsInsightLines(analytics);

  if (isLoading) {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Lightbulb className="h-5 w-5" />
            {t('insights.title')}
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="space-y-2">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-3/4" />
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between">
          <CardTitle className="text-sm font-medium flex items-center gap-2">
            <Lightbulb className="h-5 w-5" />
            {t('insights.title')}
          </CardTitle>
          {insights.length > 3 && (
            <Link href="/dashboard/analytics" className="text-sm text-muted-foreground hover:text-foreground flex items-center">
              {tc('viewAll')} <ChevronRight className="h-4 w-4" />
            </Link>
          )}
        </div>
      </CardHeader>
      <CardContent>
        {insights.length > 0 ? (
          <ul className="space-y-2 text-sm">
            {insights.slice(0, 3).map((insight, i) => (
              <li key={i} className="flex items-start gap-2">
                <div className="h-1.5 w-1.5 rounded-full bg-primary mt-2 flex-shrink-0" />
                <span className="text-muted-foreground">{insight}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground text-sm">
            {t('insights.empty')}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function FamilyFeedCard() {
  const { data: family, isLoading } = useFamily();
  const t = useTranslations('dashboard');

  if (isLoading) return null;

  // Don't show if user has no family
  if (!family) return null;

  const memberCount = family.members.length;

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">
          <HeartHandshake className="h-5 w-5" />
          {t('familyFeed.title')}
        </CardTitle>
        <CardDescription>
          {t('familyFeed.description')}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Users className="h-4 w-4" />
          <span>{t('familyFeed.memberCount', { count: memberCount, name: family.name })}</span>
        </div>
        <Button asChild className="w-full">
          <Link href="/dashboard/family/feed">
            {t('familyFeed.browse')}
            <ChevronRight className="ml-2 h-4 w-4" />
          </Link>
        </Button>
      </CardContent>
    </Card>
  );
}

function QuickActionsCard() {
  const t = useTranslations('dashboard');
  const aiUiEnabled = useAiUiEnabled();

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm font-medium flex items-center gap-2">{t('quickActions.title')}</CardTitle>
        <CardDescription>{t('quickActions.description')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-2">
        <Button asChild className="w-full justify-start">
          <Link href="/dashboard/wardrobe">
            <Plus className="mr-2 h-4 w-4" />
            {t('quickActions.addNewItem')}
          </Link>
        </Button>
        {aiUiEnabled && (
          <Button asChild variant="outline" className="w-full justify-start">
            <Link href="/dashboard/suggest">
              <Sparkles className="mr-2 h-4 w-4" />
              {t('quickActions.getOutfitSuggestion')}
            </Link>
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

export default function DashboardPage() {
  const { data: session } = useSession();
  const t = useTranslations('dashboard');
  const scheduledOutfits = useScheduledOutfitsEnabled();
  const { data: analytics } = useAnalytics();
  const firstName = session?.user?.name?.split(' ')[0] || t('userFallback');
  // "Welcome back" only once we know the user has used the app before.
  const returning =
    analytics !== undefined &&
    (analytics.wardrobe.total_items > 0 || analytics.wardrobe.total_outfits > 0);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="rule-accent text-3xl">
          {returning ? t('welcomeBack', { name: firstName }) : t('welcome', { name: firstName })}
        </h1>
        <p className="mt-2 text-muted-foreground">
          {t('subtitle')}
        </p>
      </div>

      {/* Headline: this week's outfits with their trend */}
      <WeeklySummaryCard />

      {/* Today: weather, pending suggestions, next scheduled */}
      <div className={`grid gap-6 md:grid-cols-2 ${scheduledOutfits === false ? '' : 'lg:grid-cols-3'}`}>
        <WeatherCard />
        <PendingOutfitsCard />
        {scheduledOutfits && <NextScheduledCard />}
      </div>

      {/* Quick actions + notification status */}
      <div className="grid gap-6 md:grid-cols-2">
        <QuickActionsCard />
        <NotificationStatusCard />
      </div>

      <InsightsCard />

      {/* Family feed card */}
      <FamilyFeedCard />
    </div>
  );
}
