import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TraceRunsPage from './page';

const { traceListMock } = vi.hoisted(() => ({
  traceListMock: vi.fn(),
}));

vi.mock('@/lib/api', () => ({
  api: {
    trace: {
      list: traceListMock,
    },
  },
}));

vi.mock('next/link', () => ({
  default: ({ href, children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) => (
    <a href={href} {...props}>{children}</a>
  ),
}));

describe('TraceRunsPage', () => {
  beforeEach(() => {
    traceListMock.mockReset();
  });

  it('renders nullable trace rows without invalid date output', async () => {
    traceListMock.mockResolvedValueOnce([
      {
        run_id: 'run/one',
        status: 'pass',
        created_at: null,
        ka_id: null,
        model_name: null,
      },
      {
        run_id: '',
        status: null,
        created_at: 'not-a-date',
        ka_id: 'KA-001',
      },
    ]);

    render(<TraceRunsPage />);

    expect(await screen.findByText('run/one')).toBeInTheDocument();
    expect(screen.getAllByText('Unknown time')).toHaveLength(2);
    expect(screen.getByText('pass')).toBeInTheDocument();
    expect(screen.getAllByText('unknown')).toHaveLength(2);
    expect(screen.getAllByText('N/A').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole('link', { name: /View Trace/i })).toHaveAttribute('href', '/runs/view?id=run%2Fone');
    expect(screen.getByRole('button', { name: /Unavailable/i })).toBeDisabled();
    expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument();
  });

  it('surfaces trace list load errors', async () => {
    traceListMock.mockRejectedValueOnce(new Error('offline'));

    render(<TraceRunsPage />);

    expect(await screen.findByText('Trace list is unavailable.')).toBeInTheDocument();
    expect(screen.queryByText('No traces found.')).not.toBeInTheDocument();
  });
});

describe('TraceRunsPage gate verdicts', () => {
  beforeEach(() => {
    traceListMock.mockReset();
  });

  it('shows gate verdicts, confidence and summaries formerly on the Truth Engine page', async () => {
    traceListMock.mockResolvedValueOnce([
      { run_id: 'run-a', status: 'completed', created_at: null, input_message: 'Is it safe?', scores: { confidence: 0.9 }, audit_bundle: { truthgate_decision: 'allow' } },
      { run_id: 'run-b', status: 'failed', created_at: null, scores: { confidence: NaN }, audit_bundle: { truthgate_decision: 'block' } },
      { run_id: 'run-c', status: 'completed', created_at: null, scores: { confidence: 0.5 }, audit_bundle: { truthgate_decision: 'escalate' } },
    ]);

    render(<TraceRunsPage />);

    expect(await screen.findByText('Is it safe?')).toBeInTheDocument();
    expect(traceListMock).toHaveBeenCalledWith(30);
    expect(screen.getByText('Allowed')).toBeInTheDocument();
    expect(screen.getByText('Blocked')).toBeInTheDocument();
    expect(screen.getByText('Review')).toBeInTheDocument();
    expect(screen.getByText('90.0%')).toBeInTheDocument();
    expect(screen.getByText('70.0%')).toBeInTheDocument();
    expect(screen.getByText(/2 measured of 3 recent runs/)).toBeInTheDocument();
    expect(screen.getByText('33.3%')).toBeInTheDocument();
    expect(screen.queryByText('NaN%')).not.toBeInTheDocument();
  });

  it('distinguishes an empty history from unmeasured confidence', async () => {
    traceListMock.mockResolvedValueOnce([]);
    render(<TraceRunsPage />);
    expect(await screen.findByText('No traces found.')).toBeInTheDocument();
    expect(screen.getAllByText('Not measured')).toHaveLength(2);
  });
});
