'use client';

import { useSession } from 'next-auth/react';
import { useSyncProfileTimezone } from '@/lib/hooks/use-user';

function SyncTimezone() {
  useSyncProfileTimezone();
  return null;
}

// Gated like ProfileLocaleSync: only a session with a backend token has a profile to update.
export function ProfileTimezoneSync() {
  const { data: session } = useSession();
  return session?.accessToken ? <SyncTimezone /> : null;
}
