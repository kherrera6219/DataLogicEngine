import * as crypto from 'crypto';
import { desktopContentSecurityPolicy } from './content-security-policy';

/**
 * Pure CSP helper functions for hashing inline scripts and specializing the
 * desktop Content-Security-Policy header for a dynamically allocated loopback
 * backend port. Kept free of Electron runtime imports so callers and tests can
 * reuse them without app or BrowserWindow side effects.
 */
export function extractInlineScriptHashes(html: string): string[] {
  const hashes = new Set<string>();
  // HTML ends script data on a matching end tag even with trailing whitespace,
  // a slash or attributes. A longer name such as </script-template> is text.
  const scriptPattern = /<script(?=[\t\n\f\r />])([^>]*)>([\s\S]*?)<\/script(?:[\t\n\f\r /][^>]*)?>/gi;
  let match: RegExpExecArray | null;
  while ((match = scriptPattern.exec(html)) !== null) {
    const attrs = match[1] || '';
    const body = match[2] || '';
    if (/\bsrc\s*=/i.test(attrs) || body.length === 0) {
      continue;
    }
    const typeMatch = /\btype\s*=\s*["']?([^"'\s>]+)/i.exec(attrs);
    const scriptType = typeMatch ? typeMatch[1].toLowerCase() : '';
    if (
      scriptType === 'application/json' ||
      scriptType === 'application/ld+json' ||
      scriptType === 'importmap'
    ) {
      continue;
    }
    const digest = crypto.createHash('sha256').update(body, 'utf8').digest('base64');
    hashes.add(`'sha256-${digest}'`);
  }
  return Array.from(hashes).sort();
}

export function desktopContentSecurityPolicyForBackendPort(
  port: number | null,
  scriptHashes: readonly string[] = [],
  allowUnsafeInlineScripts = false,
): string {
  let policy = desktopContentSecurityPolicy();
  if (!allowUnsafeInlineScripts) {
    const replacement = scriptHashes.length > 0 ? scriptHashes.join(' ') : '';
    policy = policy.replace(
      /script-src\s+([^;]+)/,
      (_full, sources: string) => {
        const cleaned = sources
          .split(/\s+/)
          .filter((token) => token && token !== "'unsafe-inline'");
        if (replacement) {
          cleaned.push(replacement);
        }
        return `script-src ${cleaned.join(' ')}`;
      },
    );
  }
  if (port === null || port === 5000) {
    return policy;
  }
  const extraOrigins = `http://localhost:${port} http://127.0.0.1:${port} ws://localhost:${port} ws://127.0.0.1:${port}`;
  return policy.replace('connect-src ', `connect-src ${extraOrigins} `);
}
