import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import PrivacySettingsPage from './page';

vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => ({ user: { username: 'fixture' } }) }));
vi.mock('@/components/ui/use-toast', () => ({ useToast: () => ({ toast: vi.fn() }) }));
vi.mock('@/lib/api', () => ({ buildApiUrl: (path: string) => path }));

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function openExport() {
  render(<main id="main-content"><PrivacySettingsPage /></main>);
  expect(screen.getAllByRole('main')).toHaveLength(1);
  const button = screen.getByRole('button', { name: /export my data/i });
  button.focus();
  fireEvent.click(button);
}

it('moves keyboard focus to the export result and removes the temporary link', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}')));
  const revoke = vi.fn();
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = () => 'blob:test-export';
    static revokeObjectURL = revoke;
  });
  const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  openExport();
  const result = await screen.findByText('Data export started successfully.');
  expect(result.closest('[role="alert"]')).toHaveFocus();
  expect(download).toHaveBeenCalledOnce();
  expect(document.querySelector('a[download]')).toBeNull();
  expect(revoke).toHaveBeenCalledWith('blob:test-export');
});

it('leaves focus where the user moved while waiting for a failed export', async () => {
  let complete!: (response: Response) => void;
  vi.stubGlobal('fetch', () => new Promise<Response>(resolve => { complete = resolve; }));
  openExport();
  const link = screen.getByRole('link', { name: 'Settings' });
  link.focus();
  complete(new Response('', { status: 503 }));
  expect(await screen.findByText('Failed to export data. Please try again later.')).toBeVisible();
  expect(link).toHaveFocus();
});
