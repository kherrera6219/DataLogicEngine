import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ApiOverlayConfig } from './ApiOverlayConfig';

const toastMock = vi.fn();

// Mock UI components
vi.mock('@/components/ui/use-toast', () => ({
  useToast: () => ({ toast: toastMock })
}));

vi.mock('@/components/ui/card', () => ({
  Card: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CardHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CardTitle: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CardDescription: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CardContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>
}));

vi.mock('@/components/ui/select', () => ({
  Select: ({ children, value, onChange, ...props }: { children: React.ReactNode; value: string; onChange: (e: React.ChangeEvent<HTMLSelectElement>) => void } & React.SelectHTMLAttributes<HTMLSelectElement>) => (
    <select value={value} onChange={onChange} data-testid="select" title="API Provider Selection" {...props}>
      {children}
    </select>
  )
}));

vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  BarChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Bar: () => null,
  XAxis: () => null,
  Tooltip: () => null,
  Cell: () => null
}));

vi.mock('lucide-react', () => ({
  BarChart3: () => <div data-testid="bar-chart-icon" />,
  Terminal: () => <div data-testid="terminal-icon" />,
  Play: () => <div data-testid="play-icon" />,
  Copy: () => <div data-testid="copy-icon" />,
  RefreshCw: () => <div data-testid="refresh-cw-icon" />,
  Eye: () => <div data-testid="eye-icon" />,
  CheckCircle: () => <div data-testid="check-circle-icon" />,
  Shield: () => <div data-testid="shield-icon" />,
  ShieldCheck: () => <div data-testid="shield-check-icon" />,
  ArrowRight: () => <div data-testid="arrow-right-icon" />,
  Server: () => <div data-testid="server-icon" />,
  Activity: () => <div data-testid="activity-icon" />,
  Lock: () => <div data-testid="lock-icon" />,
}));

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    headers: { get: () => 'application/json' },
    json: async () => body,
    text: async () => JSON.stringify(body),
  };
}

beforeEach(() => {
  toastMock.mockReset();
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);

    if (url.includes('/gateway/providers/provider-openai-id/test')) {
      return jsonResponse({ success: true, message: 'Provider connection successful' });
    }
    if (url.includes('/gateway/keys')) {
      return jsonResponse({
        success: true,
        provider: {
          id: 'provider-openai-id',
          provider_type: 'openai',
          name: 'Openai',
        },
      });
    }
    if (url.includes('/gateway/providers')) {
      return jsonResponse({
        providers: [{
          id: 'provider-openai-id',
          name: 'OpenAI',
          type: 'openai',
          model: 'gpt-6.3-astra',
          is_default: true,
        }]
      });
    }
    if (url.includes('/analytics/activity')) {
      return jsonResponse([]);
    }
    if (url.includes('/gateway/health')) {
      return jsonResponse({ active_providers: 1, message: 'Gateway operational' });
    }
    if (url.includes('/analytics/overview')) {
      return jsonResponse({ compliance_score: 99.5 });
    }
    if (url.includes('/gateway/chat')) {
      return jsonResponse({ response: 'Gateway response body', run_id: 'run-1' });
    }

    return jsonResponse({ success: true });
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('ApiOverlayConfig', () => {
  it('should render configuration header', () => {
    render(<ApiOverlayConfig />);
    expect(screen.getByText('Provider Connections')).toBeInTheDocument();
    expect(screen.getByText(/These are not client gateway keys/i)).toBeInTheDocument();
  });

  it('should allow entering API key', () => {
    render(<ApiOverlayConfig />);
    const input = screen.getByLabelText('Provider API key');
    fireEvent.change(input, { target: { value: 'sk-test-123' } });
    expect(input).toHaveValue('sk-test-123');
  });

  it('should save provider key explicitly', async () => {
    render(<ApiOverlayConfig />);
    const input = screen.getByLabelText('Provider API key');
    fireEvent.change(input, { target: { value: 'sk-test-123' } });

    const saveBtn = screen.getByRole('button', { name: 'Save provider key' });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(screen.getByText('Saved')).toBeInTheDocument();
      expect(toastMock).toHaveBeenCalledWith('Provider key saved in protected local storage.', 'success');
    }, { timeout: 2000 });
  });

  it('should test provider connection', async () => {
    render(<ApiOverlayConfig />);
    const input = screen.getByLabelText('Provider API key');
    fireEvent.change(input, { target: { value: 'sk-test-123' } });

    const testBtn = screen.getByRole('button', { name: 'Test provider connection' });
    fireEvent.click(testBtn);

    await waitFor(() => {
      expect(screen.getByText(/passed live validation/i)).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it('surfaces the provider-test HTTP status code inline on failure (C3)', async () => {
    // Re-stub fetch so the provider-test endpoint returns a 401, while the
    // provider list / save endpoints still succeed.
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/gateway/providers/provider-openai-id/test')) {
        return jsonResponse({ error: 'authentication failed' }, 401);
      }
      if (url.includes('/gateway/keys')) {
        return jsonResponse({
          success: true,
          provider: { id: 'provider-openai-id', provider_type: 'openai', name: 'Openai' },
        });
      }
      if (url.includes('/gateway/providers')) {
        return jsonResponse({
          providers: [{ id: 'provider-openai-id', name: 'OpenAI', type: 'openai', model: 'gpt-6.3-astra', is_default: true }],
        });
      }
      if (url.includes('/analytics/activity')) return jsonResponse([]);
      if (url.includes('/gateway/health')) return jsonResponse({ active_providers: 1 });
      if (url.includes('/analytics/overview')) return jsonResponse({ compliance_score: 99.5 });
      return jsonResponse({ success: true });
    }));

    render(<ApiOverlayConfig />);
    const input = screen.getByLabelText('Provider API key');
    fireEvent.change(input, { target: { value: 'sk-bad-key' } });

    fireEvent.click(screen.getByRole('button', { name: 'Test provider connection' }));

    await waitFor(() => {
      expect(screen.getByText(/^Connection Error/)).toBeInTheDocument();
      expect(screen.getByText(/HTTP 401/)).toBeInTheDocument();
      expect(screen.getByText(/Invalid API key/i)).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it('exposes only provider connection controls', async () => {
    render(<ApiOverlayConfig />);

    expect(screen.getByRole('combobox', { name: 'Provider' })).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Model' })).toBeInTheDocument();
    expect(screen.queryByText(/Processing Tier/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Confidence Threshold/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Create inbound application credentials in Client Gateway/i)).toBeInTheDocument();
  });

  it('offers the current Google model choices without the retired model', async () => {
    render(<ApiOverlayConfig />);

    const providerSelect = screen.getByRole('combobox', { name: 'Provider' });
    fireEvent.change(providerSelect, { target: { value: 'google' } });

    const modelSelect = screen.getByRole('combobox', { name: 'Model' }) as HTMLSelectElement;
    await waitFor(() => {
      const options = Array.from(modelSelect.options).map((option) => option.value);
      expect(options).toContain('gemini-4-carbon');
      expect(options).not.toContain('gemini-3.1-pro-preview');
    });
  });

  it('falls back from incomplete provider metadata and supports key visibility', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/gateway/providers')) {
        return jsonResponse({ providers: [{ name: 'Google', type: '', model: 'retired-model' }] });
      }
      return jsonResponse({ success: true });
    }));

    render(<ApiOverlayConfig />);
    const providerSelect = screen.getByRole('combobox', { name: 'Provider' });
    const modelSelect = screen.getByRole('combobox', { name: 'Model' });
    await waitFor(() => expect(providerSelect).toHaveValue('google'));
    expect(modelSelect).toHaveValue('gemini-4-carbon');

    const input = screen.getByLabelText('Provider API key');
    expect(input).toHaveAttribute('type', 'password');
    fireEvent.click(screen.getByRole('button', { name: 'Show provider API key' }));
    expect(input).toHaveAttribute('type', 'text');
    fireEvent.click(screen.getByRole('button', { name: 'Hide provider API key' }));
    expect(input).toHaveAttribute('type', 'password');
  });

  it('handles provider-list and key-save failures', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/gateway/providers')) throw new Error('provider list offline');
      if (url.includes('/gateway/keys')) throw 'vault unavailable';
      return jsonResponse({ success: true });
    }));

    render(<ApiOverlayConfig />);
    await waitFor(() => expect(screen.getByText('0 configured')).toBeInTheDocument());
    const input = screen.getByLabelText('Provider API key');
    fireEvent.change(input, { target: { value: '  key-to-save  ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save provider key' }));
    await waitFor(() => expect(toastMock).toHaveBeenCalledWith(
      'Provider key could not be saved: vault unavailable',
      'error',
    ));
  });

  it('saves a new provider before testing and handles unsuccessful results', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/gateway/providers')) return jsonResponse({ providers: [] });
      if (url.includes('/gateway/keys')) return jsonResponse({ provider: { id: 'new-provider' } });
      if (url.includes('/gateway/providers/new-provider/test')) {
        return jsonResponse({ success: false, error: 'provider rejected request' });
      }
      return jsonResponse({ success: true });
    }));

    render(<ApiOverlayConfig />);
    fireEvent.change(screen.getByLabelText('Provider API key'), { target: { value: 'new-key' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test provider connection' }));
    await waitFor(() => expect(toastMock).toHaveBeenCalledWith('provider rejected request', 'error'));
    expect(screen.getByText('provider rejected request')).toBeInTheDocument();
  });

  it('stops a test when saving returns no provider identifier', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/gateway/providers')) return jsonResponse({});
      if (url.includes('/gateway/keys')) return jsonResponse({ success: true, provider: {} });
      throw new Error(`Unexpected provider test: ${url}`);
    }));

    render(<ApiOverlayConfig />);
    fireEvent.change(screen.getByLabelText('Provider API key'), { target: { value: 'orphan-key' } });
    fireEvent.click(screen.getByRole('button', { name: 'Test provider connection' }));
    await waitFor(() => expect(toastMock).toHaveBeenCalledWith(
      'Provider key saved in protected local storage.',
      'success',
    ));
    expect(screen.queryByText(/^Connection Error/)).not.toBeInTheDocument();
  });

  it.each([
    [422, 'Invalid model'],
    [429, 'Provider rate limit reached'],
    [504, 'Provider network timeout'],
    [500, 'Connection failed'],
  ])('labels provider test HTTP %s failures', async (status, label) => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes('/gateway/providers/provider-openai-id/test')) {
        return jsonResponse({ error: 'upstream response' }, status);
      }
      if (url.includes('/gateway/providers')) {
        return jsonResponse({ providers: [{ id: 'provider-openai-id', name: 'OpenAI', type: 'openai' }] });
      }
      return jsonResponse({ success: true });
    }));

    render(<ApiOverlayConfig />);
    fireEvent.click(await screen.findByRole('button', { name: 'Test provider connection' }));
    await waitFor(() => expect(screen.getByText(new RegExp(label, 'i'))).toBeInTheDocument());
    expect(screen.getByText(new RegExp(`HTTP ${status}`))).toBeInTheDocument();
  });
});
