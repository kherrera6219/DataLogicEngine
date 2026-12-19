'use client';

import { LegacyRouteRedirect } from '@/components/navigation/LegacyRouteRedirect';

/** Retired route: the knowledge graph now lives in the Graph tab of Knowledge. */
export default function GraphRedirectPage() {
  return <LegacyRouteRedirect to="/knowledge" params={{ tab: 'graph' }} forwardParams={['search']} label="Knowledge › Graph" />;
}
