import { PROVIDER_MANIFEST } from './provider-manifest.generated';

export const providerNames = new Intl.ListFormat('en', { type: 'disjunction' })
  .format(PROVIDER_MANIFEST.providers.map(({ label }) => label));
