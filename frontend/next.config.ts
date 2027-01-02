import { execFileSync } from "node:child_process";
import type { NextConfig } from "next";
import { readFileSync } from "node:fs";

const versionAuthority = JSON.parse(
  readFileSync(new URL("../config/product-versions.json", import.meta.url), "utf8"),
) as { product: { version: string } };

// Next.js 16 Configuration
// Note: Request proxying/auth guard is handled via root proxy.ts
// Rewrites are used for API proxying to Flask backend

const cdnUrl = process.env.NEXT_PUBLIC_CDN_URL ?? process.env.CDN_URL ?? "";
const normalizedCdnUrl = cdnUrl ? cdnUrl.replace(/\/$/, "") : "";

const cdnConfig: Pick<NextConfig, "assetPrefix" | "images"> = {};

if (normalizedCdnUrl) {
  cdnConfig.assetPrefix = normalizedCdnUrl;

  try {
    const cdn = new URL(normalizedCdnUrl);
    cdnConfig.images = {
      unoptimized: true, // Required for static export
      remotePatterns: [
        {
          protocol: cdn.protocol.replace(":", "") as "http" | "https",
          hostname: cdn.hostname,
          port: cdn.port || '', 
          pathname: "/**",
        },
      ],
    };
  } catch {
    cdnConfig.images = { unoptimized: true };
  }
} else {
  // Even if no CDN, unoptimized is needed for export if usage exists
  cdnConfig.images = { unoptimized: true };
}

function electronBuildId(): string {
  let revision = process.env.GITHUB_SHA;
  if (revision === undefined) {
    try {
      revision = execFileSync("git", ["rev-parse", "--verify", "HEAD"], {
        cwd: new URL(".", import.meta.url),
        encoding: "utf8",
        stdio: ["ignore", "pipe", "pipe"],
      }).trim();
    } catch {
      throw new Error("Electron export requires a Git checkout or a full GITHUB_SHA.");
    }
  }
  if (!/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/i.test(revision)) {
    throw new Error("Electron export requires a full Git commit ID.");
  }
  return "dle-" + revision.toLowerCase();
}

const nextConfig: NextConfig = {
  ...cdnConfig,
  ...(process.env.BUILD_MODE === "electron" ? {
    generateBuildId: electronBuildId,
    experimental: { agentUpgrade: false as const },
  } : {}),
  env: {
    NEXT_PUBLIC_APP_VERSION: versionAuthority.product.version,
  },
  output: process.env.BUILD_MODE === 'electron' ? 'export' : 'standalone',
  // Rewrites and headers are supported in standalone mode, not static export.
  // In BUILD_MODE=electron, Electron's protocol.handle('app', ...) computes
  // per-HTML-response SHA-256 script hashes and strips 'unsafe-inline' from script-src.
  async rewrites() {
     if (process.env.BUILD_MODE === 'electron') return [];
     return [
       {
         source: '/api/:path*',
         destination: 'http://127.0.0.1:5000/api/:path*',
       },
     ];
  },
  async headers() {
    if (process.env.BUILD_MODE === 'electron') return [];
    return [
      {
        source: '/:path*',
        headers: [
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'no-referrer' },
          { key: 'X-Frame-Options', value: 'DENY' },
        ],
      },
    ];
  },
};

import withBundleAnalyzer from '@next/bundle-analyzer';

const bundler = withBundleAnalyzer({
  enabled: process.env.ANALYZE === 'true',
});

export default bundler(nextConfig);
