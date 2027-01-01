import React from 'react';
import { render, waitFor } from '@testing-library/react';
import useSWR, { SWRConfig } from 'swr';
import { describe, expect, it, vi } from 'vitest';
import { ApiError } from '@/lib/api/client';
import { SWRProvider, shouldRetryOnSwrError } from './SWRProvider';

describe('SWRProvider', () => {
  it.each([400, 401, 403, 404, 409, 422, 429])(
    'does not retry HTTP %i errors',
    (status) => {
      expect(shouldRetryOnSwrError(new ApiError(`HTTP ${status}`, status))).toBe(false);
      expect(shouldRetryOnSwrError(Object.assign(new Error(`HTTP ${status}`), { status }))).toBe(false);
    },
  );

  it.each([500, 502, 503])('retries HTTP %i errors', (status) => {
    expect(shouldRetryOnSwrError(new ApiError(`HTTP ${status}`, status))).toBe(true);
  });

  it('retries network errors without an HTTP status', () => {
    expect(shouldRetryOnSwrError(new Error('Failed to fetch'))).toBe(true);
  });

  it('does not retry a failing 404 request inside SWRProvider', async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError('Not found', 404));

    function Consumer() {
      const { error } = useSWR('test-404-key', fetcher, {
        provider: () => new Map(),
        errorRetryInterval: 5,
      });
      return <div>{error ? error.message : 'loading'}</div>;
    }

    const { getByText } = render(
      <SWRConfig value={{ provider: () => new Map() }}>
        <SWRProvider>
          <Consumer />
        </SWRProvider>
      </SWRConfig>,
    );

    await waitFor(() => expect(getByText('Not found')).toBeInTheDocument());
    await new Promise((resolve) => setTimeout(resolve, 40));
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('retries a failing 500 request inside SWRProvider', async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError('Server error', 500));

    function Consumer() {
      const { error } = useSWR('test-500-key', fetcher, {
        errorRetryInterval: 5,
      });
      return <div>{error ? error.message : 'loading'}</div>;
    }

    const { getByText } = render(
      <SWRConfig value={{ provider: () => new Map() }}>
        <SWRProvider>
          <Consumer />
        </SWRProvider>
      </SWRConfig>,
    );

    await waitFor(() => expect(getByText('Server error')).toBeInTheDocument());
    await waitFor(() => expect(fetcher.mock.calls.length).toBeGreaterThan(1), { timeout: 1000 });
  });
});
