'use client';

import type { ReactNode } from 'react';
import { SWRConfig } from 'swr';
import { ApiError } from '@/lib/api/client';

function getHttpStatus(error: unknown): number | undefined {
  if (error instanceof ApiError) {
    return error.status;
  }
  if (error && typeof error === 'object' && 'status' in error) {
    const status = (error as { status?: unknown }).status;
    if (typeof status === 'number') {
      return status;
    }
  }
  return undefined;
}

export function shouldRetryOnSwrError(error: unknown): boolean {
  const status = getHttpStatus(error);
  if (typeof status === 'number' && status >= 400 && status < 500) {
    return false;
  }
  return true;
}

export function SWRProvider({ children }: { children: ReactNode }) {
  return (
    <SWRConfig
      value={{
        revalidateOnFocus: false,
        revalidateOnReconnect: true,
        dedupingInterval: 3000,
        errorRetryCount: 3,
        shouldRetryOnError: shouldRetryOnSwrError,
      }}
    >
      {children}
    </SWRConfig>
  );
}
