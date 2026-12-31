import { expect, it } from 'vitest';
import { helperEnvironment } from './helper-environment';

it('passes only OS settings to Podman and ACL helpers regardless of key casing', () => {
  const os = { Path: 'bin', SystemRoot: 'win', UserProfile: 'profile', TEMP: 'tmp' };
  const env = { ...os, session_secret: 'session', ENCRYPTION_KEK_SECRET: 'kek',
    DESKTOP_INSTALL_SECRET: 'secret', PROVIDER_TOKEN: 'token', DATABASE_URL: 'dsn' };
  expect(helperEnvironment(env)).toEqual({ ...os, NODE_ENV: 'production' });
  expect(env.session_secret).toBe('session');
});
