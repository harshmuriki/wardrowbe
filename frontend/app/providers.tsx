'use client';

import { QueryClientProvider } from '@tanstack/react-query';
import { SessionProvider } from 'next-auth/react';
import { useEffect, useRef, useState } from 'react';
import { useTranslations } from 'next-intl';
import { Toaster } from 'sonner';
import { ThemeProvider } from '@/components/theme-provider';
import { AuthProvider } from '@/components/auth-provider';
import { ProfileLocaleSync } from '@/components/profile-locale-sync';
import { ProfileTimezoneSync } from '@/components/profile-timezone-sync';
import { useDescribeError } from '@/lib/errors';
import { createQueryClient } from '@/lib/query-client';
import { TOAST_BOTTOM_VAR, useToastBottomOffset } from '@/lib/toast-offset';

// Toasts sit at the bottom, above the phone nav and any bottom bar or card, so they never
// cover a dialog's title or close button at the top.
const TOAST_OFFSET = {
  bottom: `var(${TOAST_BOTTOM_VAR}, 16px)`,
  left: 'calc(16px + env(safe-area-inset-left))',
  right: 'calc(16px + env(safe-area-inset-right))',
};

export function Providers({ children }: { children: React.ReactNode }) {
  const describe = useDescribeError();
  const tCommon = useTranslations('common');
  const describeRef = useRef(describe);
  useEffect(() => {
    describeRef.current = describe;
  }, [describe]);
  useToastBottomOffset();
  const [queryClient] = useState(() =>
    createQueryClient((error) => describeRef.current(error))
  );

  return (
    <SessionProvider>
      <AuthProvider>
        <QueryClientProvider client={queryClient}>
          <ProfileLocaleSync />
          <ProfileTimezoneSync />
          <ThemeProvider
            attribute="class"
            defaultTheme="system"
            enableSystem
            disableTransitionOnChange
          >
            {children}
            <Toaster
              richColors
              position="bottom-center"
              offset={TOAST_OFFSET}
              mobileOffset={TOAST_OFFSET}
              containerAriaLabel={tCommon('notificationsRegion')}
            />
          </ThemeProvider>
        </QueryClientProvider>
      </AuthProvider>
    </SessionProvider>
  );
}
