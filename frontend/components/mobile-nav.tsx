'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Home, Shirt, Sparkles, LayoutGrid, Settings } from 'lucide-react';
import { cn } from '@/lib/utils';
import { isAiRoute } from '@/lib/ai-routes';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { useLocale, useTranslations } from 'next-intl';

export function MobileNav() {
  const pathname = usePathname();
  const t = useTranslations('nav');
  const locale = useLocale();
  const aiUiEnabled = useAiUiEnabled();

  const navigation = [
    { name: t('dashboard'), href: '/dashboard', icon: Home },
    { name: t('wardrobe'), href: '/dashboard/wardrobe', icon: Shirt },
    { name: t('suggest'), href: '/dashboard/suggest', icon: Sparkles },
    { name: t('outfits'), href: '/dashboard/outfits', icon: LayoutGrid },
    { name: t('settings'), href: '/dashboard/settings', icon: Settings },
  ].filter((item) => aiUiEnabled || !isAiRoute(item.href));

  return (
    <nav data-toast-avoid="" className="fixed bottom-0 left-0 right-0 z-50 border-t bg-card/95 backdrop-blur pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] lg:hidden">
      <div className="flex h-16 items-stretch">
        {navigation.map((item) => {
          const isActive = item.href === '/dashboard'
            ? pathname === '/dashboard'
            : pathname === item.href || pathname.startsWith(item.href + '/');
          return (
            <Link
              key={item.name}
              href={item.href}
              title={item.name}
              aria-current={isActive ? 'page' : undefined}
              className={cn(
                'relative flex min-w-0 flex-1 flex-col items-center justify-center gap-1 px-0.5 py-1.5 text-[10px] leading-tight tracking-tight min-[400px]:text-[11px] sm:text-xs sm:tracking-normal',
                isActive
                  ? 'font-semibold text-primary'
                  : 'text-muted-foreground hover:text-foreground'
              )}
            >
              {isActive && (
                <span
                  className="absolute inset-x-1/4 top-0 h-[3px] rounded-b-full bg-highlight"
                  aria-hidden="true"
                />
              )}
              <item.icon className="h-5 w-5 shrink-0" aria-hidden="true" />
              {/* keep-all stops CJK labels breaking between characters; hyphens (with lang) split long German compounds at a syllable rather than mid-letter. */}
              <span
                lang={locale}
                className="line-clamp-2 w-full text-center [overflow-wrap:normal] [word-break:keep-all] hyphens-auto"
              >
                {item.name}
              </span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
