import Link from 'next/link';
import { getTranslations } from 'next-intl/server';

export default async function Home() {
  const t = await getTranslations('auth');

  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-6 sm:p-24">
      <div className="text-center">
        <div className="flex justify-center mb-6">
          <img src="/logo.svg" alt={t('brandName')} className="h-20 w-20" />
        </div>
        {/* The wordmark is a name, so it keeps its case and takes the script face, not the h1 poster style. */}
        <h1 className="mb-4 font-script text-6xl font-normal normal-case italic tracking-normal text-primary">
          {t('brandName')}
        </h1>
        <p className="text-muted-foreground mb-8">
          {t('tagline')}
        </p>
        <Link
          href="/dashboard"
          className="inline-flex items-center justify-center rounded-md text-sm font-medium ring-offset-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 bg-highlight text-highlight-foreground font-semibold shadow-sm hover:bg-highlight/90 h-11 px-6 py-2"
        >
          {t('getStarted')}
        </Link>
      </div>
    </main>
  );
}
