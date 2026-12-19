'use client';

import { useQuery } from '@tanstack/react-query';
import { useSession } from 'next-auth/react';
import { api } from '@/lib/api';
import { useSetTokenIfAvailable } from '@/lib/hooks/use-session-token';
import { useUserProfile } from '@/lib/hooks/use-user';
import type { CurrentWeather } from '@/lib/types';
import { queryKeys } from '@/lib/hooks/query-keys';
import { WEATHER_STALE_TIME } from '@/lib/hooks/query-timing';

// The backend answers 400 LOCATION_NOT_SET for a user with neither coordinates nor a place name
// (e.g. straight after onboarding), so the query is skipped for them: callers render their
// "set your location" state from the missing data instead of a failed request and an error toast.
export function useWeather() {
  const { status } = useSession();
  useSetTokenIfAvailable();
  const { data: profile, isLoading: profileLoading } = useUserProfile();
  const hasLocation =
    !!profile &&
    ((profile.location_lat != null && profile.location_lon != null) ||
      !!profile.location_name?.trim());

  const query = useQuery({
    queryKey: queryKeys.weather,
    queryFn: () => api.get<CurrentWeather>('/weather/current'),
    enabled: status !== 'loading' && hasLocation,
    staleTime: WEATHER_STALE_TIME,
    retry: false,
  });

  return { ...query, isLoading: query.isLoading || profileLoading };
}
