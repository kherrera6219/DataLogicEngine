import { render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { FeatureFlagProvider } from './FeatureFlagContext';
import { request } from '@/lib/api/client';

vi.mock('@/lib/api/client', () => ({
  request: vi.fn(),
}));

describe('FeatureFlagProvider remote flag loading', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('requests flags relative to the API base, without repeating /api/v1', async () => {
    vi.mocked(request).mockResolvedValueOnce({ flags: {} });

    render(<FeatureFlagProvider><div /></FeatureFlagProvider>);

    await vi.waitFor(() => expect(request).toHaveBeenCalledWith('/feature-flags'));
  });

  it('warns when the backend flags cannot be loaded while mounted', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.mocked(request).mockRejectedValueOnce(new Error('backend unavailable'));

    render(<FeatureFlagProvider><div /></FeatureFlagProvider>);

    await vi.waitFor(() => expect(warn).toHaveBeenCalledTimes(1));
  });

  it('stays silent when the load fails after the provider unmounted', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    let reject: (error: Error) => void = () => {};
    vi.mocked(request).mockReturnValueOnce(
      new Promise((_, rejectPromise) => {
        reject = rejectPromise;
      }),
    );

    const { unmount } = render(<FeatureFlagProvider><div /></FeatureFlagProvider>);
    unmount();
    reject(new Error('backend unavailable'));
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(warn).not.toHaveBeenCalled();
  });
});
