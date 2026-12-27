'use client';

import { useEffect, useRef } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { X, Home, Shirt, Sparkles, Layers, LayoutGrid, History, BarChart3, Brain, Settings, Users, Bell, HeartHandshake } from 'lucide-react';
import { cn } from '@/lib/utils';
import { isAiRoute } from '@/lib/ai-routes';
import { useAiUiEnabled } from '@/lib/hooks/use-features';
import { useTranslations } from 'next-intl';

interface MobileSidebarProps {
  open: boolean;
  onClose: () => void;
}

export function MobileSidebar({ open, onClose }: MobileSidebarProps) {
  const pathname = usePathname();
  const t = useTranslations('nav');
  const aiUiEnabled = useAiUiEnabled();
  const rootRef = useRef<HTMLDivElement>(null);

  // A closed menu is only slid off-screen, so take its links out of the tab order and
  // the accessibility tree. React 18 has no `inert` prop, hence the DOM property.
  useEffect(() => {
    if (rootRef.current) rootRef.current.inert = !open;
  }, [open]);

  const navigation = [
    { name: t('dashboard'), href: '/dashboard', icon: Home },
    { name: t('wardrobe'), href: '/dashboard/wardrobe', icon: Shirt },
    { name: t('suggestOutfit'), href: '/dashboard/suggest', icon: Sparkles },
    { name: t('outfits'), href: '/dashboard/outfits', icon: LayoutGrid },
    { name: t('pairings'), href: '/dashboard/pairings', icon: Layers },
    { name: t('history'), href: '/dashboard/history', icon: History },
    { name: t('familyFeed'), href: '/dashboard/family/feed', icon: HeartHandshake },
    { name: t('analytics'), href: '/dashboard/analytics', icon: BarChart3 },
    { name: t('aiLearning'), href: '/dashboard/learning', icon: Brain },
  ].filter((item) => aiUiEnabled || !isAiRoute(item.href));

  const secondaryNavigation = [
    { name: t('family'), href: '/dashboard/family', icon: Users },
    { name: t('notifications'), href: '/dashboard/notifications', icon: Bell },
    { name: t('settings'), href: '/dashboard/settings', icon: Settings },
  ];

  // Close on escape key
  useEffect(() => {
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    if (open) {
      document.addEventListener('keydown', handleEscape);
      document.body.style.overflow = 'hidden';
    }
    return () => {
      document.removeEventListener('keydown', handleEscape);
      document.body.style.overflow = '';
    };
  }, [open, onClose]);

  return (
    <div
      ref={rootRef}
      aria-hidden={open ? undefined : true}
      className={cn('lg:hidden', !open && 'pointer-events-none')}
    >
      {/* Backdrop */}
      <div
        className={cn(
          'fixed inset-0 z-[60] bg-black/50 transition-opacity duration-300',
          open ? 'opacity-100' : 'opacity-0'
        )}
        onClick={onClose}
      />

      {/* Sidebar panel */}
      <div
        className={cn(
          'fixed inset-y-0 left-0 z-[60] flex w-[calc(18rem+env(safe-area-inset-left))] max-w-[85vw] flex-col bg-sidebar text-sidebar-foreground pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] transition-transform duration-300 ease-in-out',
          open ? 'translate-x-0' : '-translate-x-full'
        )}
      >
        {/* Close button */}
        <button
          type="button"
          className="absolute right-4 top-[calc(1rem+env(safe-area-inset-top))] z-10 p-2 text-sidebar-foreground/80 hover:text-sidebar-foreground"
          onClick={onClose}
        >
          <span className="sr-only">{t('closeSidebar')}</span>
          <X className="h-6 w-6" />
        </button>

        <div className="flex min-h-0 flex-1 flex-col gap-y-5 overflow-y-auto overscroll-contain px-6 pb-4">
          <div className="flex h-16 shrink-0 items-center">
            <Link href="/dashboard" className="flex items-center gap-3" onClick={onClose}>
              <img src="/logo.svg" alt={t('brandAlt')} className="h-8 w-8" />
              <span className="font-script text-3xl italic leading-none">{t('brandName')}</span>
            </Link>
          </div>
          <nav className="flex flex-1 flex-col">
            <ul role="list" className="flex flex-1 flex-col gap-y-7">
              <li>
                <ul role="list" className="-mx-2 space-y-1">
                  {navigation.map((item) => {
                    const isActive = item.href === '/dashboard'
                      ? pathname === '/dashboard'
                      : pathname === item.href || pathname.startsWith(item.href + '/');
                    return (
                      <li key={item.name}>
                        <Link
                          href={item.href}
                          onClick={onClose}
                          className={cn(
                            'group flex gap-x-3 rounded-md p-2 text-sm font-semibold leading-6',
                            isActive
                              ? 'bg-sidebar-active text-sidebar-active-foreground shadow-soft'
                              : 'text-sidebar-foreground hover:bg-sidebar-hover'
                          )}
                        >
                          <item.icon className="h-6 w-6 shrink-0" aria-hidden="true" />
                          {item.name}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </li>
              <li>
                <div className="text-xs font-semibold uppercase leading-6 tracking-widest text-sidebar-foreground/90">
                  {t('settingsSection')}
                </div>
                <ul role="list" className="-mx-2 mt-2 space-y-1">
                  {secondaryNavigation.map((item) => {
                    const matchesPath = pathname === item.href || pathname.startsWith(item.href + '/');
                    const claimedByPrimary = navigation.some(
                      (primary) => pathname === primary.href || pathname.startsWith(primary.href + '/')
                    );
                    const isActive = matchesPath && !claimedByPrimary;
                    return (
                      <li key={item.name}>
                        <Link
                          href={item.href}
                          onClick={onClose}
                          className={cn(
                            'group flex gap-x-3 rounded-md p-2 text-sm font-semibold leading-6',
                            isActive
                              ? 'bg-sidebar-active text-sidebar-active-foreground shadow-soft'
                              : 'text-sidebar-foreground hover:bg-sidebar-hover'
                          )}
                        >
                          <item.icon className="h-6 w-6 shrink-0" aria-hidden="true" />
                          {item.name}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </li>
            </ul>
          </nav>
        </div>
      </div>
    </div>
  );
}
