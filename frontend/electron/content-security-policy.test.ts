import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import { desktopContentSecurityPolicy } from './content-security-policy';
import { desktopContentSecurityPolicyForBackendPort, extractInlineScriptHashes } from './csp-hashes';

function scriptHash(body: string): string {
  return "'sha256-" + createHash('sha256').update(body).digest('base64') + "'";
}

describe('desktop content security policy', () => {
  it.each(['</ScRiPt >', '</script\t\n>', '</script/>', '</script ignored>'])(
    'keeps adjacent inline scripts separate with closing tag %j',
    (endTag) => {
      const first = 'self.__next_f.push([1,"</script-template>"]);';
      const second = 'self.__next_f.push([2,"ready"]);';
      const html = '<script>' + first + endTag + '<script>' + second + '</script>';
      const expected = [scriptHash(first), scriptHash(second)].sort();
      const hashes = extractInlineScriptHashes(html);
      expect(hashes).toEqual(expected);
      const policy = desktopContentSecurityPolicyForBackendPort(5012, hashes);
      expect(policy.split(';').map((part) => part.trim()).find((part) => part.startsWith('script-src ')))
        .toBe("script-src 'self' app: " + expected.join(' '));
    },
  );

  it('keeps external scripts, data and similar element names out of the inline allowlist', () => {
    const html = [
      '<script src="/_next/static/chunk.js">ignored</script >',
      '<script type="application/json">{"id":1}</script>',
      '<script-template>ignored</script-template>',
      '<script>bootstrap()</script>',
      '<script>bootstrap()</script>',
    ].join('');
    expect(extractInlineScriptHashes(html)).toEqual([scriptHash('bootstrap()')]);
  });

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
