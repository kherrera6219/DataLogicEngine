import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SettingsPage from './page';

const { replace, searchParams } = vi.hoisted(() => ({
  replace: vi.fn(),
  searchParams: { value: new URLSearchParams() },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => searchParams.value,
}));

vi.mock('next/dynamic', () => ({
  default: (loader: () => Promise<unknown>) => {
    const source = loader.toString();
    const name = ['AiModelSettings', 'ClientGatewayConfig', 'DatabaseSettings', 'DatasetExporterSettings']
      .find((candidate) => source.includes(candidate)) ?? 'Unknown';
    const Stub = () => <div>{`${name} panel`}</div>;
    return Stub;
  },
}));

vi.mock('@/contexts/ThemeContext', () => ({
  useTheme: () => ({
    theme: 'dark',
    setTheme: vi.fn(),
    resolvedTheme: 'dark',
    enterpriseTheme: 'default',
    setEnterpriseTheme: vi.fn(),
  }),
}));

describe('SettingsPage', () => {
  beforeEach(() => {
    replace.mockReset();
    searchParams.value = new URLSearchParams();
  });

  it('lists only the settings sections that remain after the cleanup', () => {
    render(<SettingsPage />);

    const tabs = screen.getAllByRole('tab').map((tab) => tab.getAttribute('title'));
    expect(tabs).toEqual(['General', 'Client Gateway', 'Storage', 'Security', 'AI Models', 'Dataset Exporter']);
  });

  it('sends old Provider Connections links to AI Models', () => {
    searchParams.value = new URLSearchParams('tab=providers');
    render(<SettingsPage />);

    expect(screen.getByRole('tab', { name: /AI Models/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('AiModelSettings panel')).toBeInTheDocument();
  });

  it('sends old Settings > Knowledge links to the Knowledge page', () => {
    searchParams.value = new URLSearchParams('tab=knowledge');
    render(<SettingsPage />);

    expect(replace).toHaveBeenCalledWith('/knowledge?tab=sources');
  });

  it('points the Security tab at Profile instead of repeating the account summary', () => {
    searchParams.value = new URLSearchParams('tab=security');
    render(<SettingsPage />);

    expect(screen.getByRole('link', { name: 'View account summary' })).toHaveAttribute('href', '/profile');
    expect(screen.queryByText('Account provisioned')).not.toBeInTheDocument();
  });
});
