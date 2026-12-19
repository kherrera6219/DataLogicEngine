'use client';

import { LegacyRouteRedirect } from '@/components/navigation/LegacyRouteRedirect';

/** Retired route: gate verdicts and confidence now show in Trace Explorer. */
export default function TruthEngineRedirectPage() {
  return <LegacyRouteRedirect to="/runs" label="Trace Explorer" />;
}
