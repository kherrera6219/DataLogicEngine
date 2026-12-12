import { describe, expect, it } from 'vitest';
import { desktopContentSecurityPolicy } from './content-security-policy';

describe('desktop content security policy', () => {
  it('permits local and embedded images without permitting remote image origins', () => {
    const imageDirective = desktopContentSecurityPolicy()
      .split(';')
      .map((directive) => directive.trim().split(/\s+/))
      .find(([name]) => name === 'img-src');

    expect(imageDirective).toEqual(['img-src', "'self'", 'data:', 'app:']);
  });

  it('lets the renderer reach only the loopback backend, over HTTP and WebSocket', () => {
    const connectDirective = desktopContentSecurityPolicy()
      .split(';')
      .map((directive) => directive.trim().split(/\s+/))
      .find(([name]) => name === 'connect-src');

    expect(connectDirective).toEqual([
      'connect-src',
      "'self'",
      'http://localhost:5000',
      'http://127.0.0.1:5000',
      'ws://localhost:5000',
      'ws://127.0.0.1:5000',
      'app:',
    ]);
  });
});
