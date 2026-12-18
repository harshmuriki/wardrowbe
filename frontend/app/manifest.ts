import type { MetadataRoute } from 'next';

// Served at /manifest.webmanifest and linked from every page's head. Without it, iOS saves the
// site as a Safari bookmark instead of a home-screen app that opens standalone.
export default function manifest(): MetadataRoute.Manifest {
  return {
    name: 'Wardrowbe',
    short_name: 'Wardrowbe',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    background_color: '#ffffff',
    theme_color: '#ffffff',
    icons: [
      { src: '/icon-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icon-512.png', sizes: '512x512', type: 'image/png' },
      { src: '/apple-touch-icon.png', sizes: '180x180', type: 'image/png' },
    ],
  };
}
