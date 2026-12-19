import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LegacyRouteRedirect } from './LegacyRouteRedirect';

const { replace } = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ replace }) }));

describe('LegacyRouteRedirect', () => {
  beforeEach(() => {
    replace.mockReset();
    window.history.replaceState({}, '', '/graph?search=finance&ignored=1');
  });

  it('replaces the route and carries only the named query parameters', () => {
    render(<LegacyRouteRedirect to="/knowledge" params={{ tab: 'graph' }} forwardParams={['search']} label="Knowledge › Graph" />);

    expect(replace).toHaveBeenCalledWith('/knowledge?tab=graph&search=finance');
    expect(screen.getByRole('link', { name: 'Knowledge › Graph' })).toHaveAttribute('href', '/knowledge?tab=graph');
  });

  it('redirects without a query when none applies', () => {
    render(<LegacyRouteRedirect to="/runs" label="Trace Explorer" />);

    expect(replace).toHaveBeenCalledWith('/runs');
  });
});
