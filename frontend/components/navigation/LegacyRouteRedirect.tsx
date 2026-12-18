'use client';

import { useEffect } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';

interface LegacyRouteRedirectProps {
  /** Destination path, without query string. */
  to: string;
  /** Query parameters to set on the destination. */
  params?: Record<string, string>;
  /** Query parameters from the current URL to carry across, when present. */
  forwardParams?: string[];
  /** Name of the page the user is being sent to. */
  label: string;
}

/**
 * Client-side redirect for a retired route. It keeps old bookmarks and deep
 * links working in both the standalone server and the Electron static export,
 * where server redirects are unavailable.
 */
export function LegacyRouteRedirect({ to, params, forwardParams = [], label }: LegacyRouteRedirectProps) {
  const router = useRouter();

  const baseSearch = new URLSearchParams(params).toString();
  const href = baseSearch ? `${to}?${baseSearch}` : to;

  useEffect(() => {
    // Read the current query here, not during render, so the static export
    // and the first client render agree.
    const query = new URLSearchParams(params);
    const current = new URLSearchParams(window.location.search);
    for (const key of forwardParams) {
      const value = current.get(key);
      if (value) query.set(key, value);
    }
    const search = query.toString();
    router.replace(search ? `${to}?${search}` : to);
  }, [router, to, params, forwardParams]);

  return (
    <div className="flex min-h-[40vh] items-center justify-center p-8 text-sm text-slate-600 dark:text-gray-400" role="status">
      <p>
        This page moved to <Link href={href} className="text-blue-700 underline dark:text-blue-400">{label}</Link>. Redirecting…
      </p>
    </div>
  );
}
