import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { LiveTracePanel } from './LiveTracePanel';

const { listMock, getMock, getStagesMock, requestMock, traceStreamMock } = vi.hoisted(() => ({
  listMock: vi.fn(),
  getMock: vi.fn(),
  getStagesMock: vi.fn(),
  requestMock: vi.fn(),
  traceStreamMock: vi.fn(() => ({ layers: [], connected: false, error: null as string | null })),
}));

vi.mock('@/lib/api', () => ({
  api: {
    trace: {
      list: listMock,
      get: getMock,
      getStages: getStagesMock,
    },
  },
  // The component also imports `request` for /trace/live-progress and
  // /trace/ka-execution-feed. Without it the named export is undefined and the
  // component's catch block silently drops to the empty state.
  request: requestMock,
}));

vi.mock('@/hooks/useTraceStream', () => ({
  useTraceStream: traceStreamMock,
}));

// Mock UI components
vi.mock('@/components/ui/progress', () => ({
  Progress: ({ value }: { value: number }) => <div data-testid="progress" data-value={value} />
}));

vi.mock('@/components/ui/card', () => ({
  Card: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  CardContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>
}));

describe('LiveTracePanel', () => {
  beforeEach(() => {
    listMock.mockReset();
    getMock.mockReset();
    getStagesMock.mockReset();
    requestMock.mockReset();
    requestMock.mockResolvedValue(null);
    traceStreamMock.mockReset();
    traceStreamMock.mockReturnValue({ layers: [], connected: false, error: null });
    Object.defineProperty(window, 'electronAPI', { configurable: true, value: undefined });

    listMock.mockResolvedValue([
      {
        run_id: 'run-1',
        status: 'running',
        created_at: '2026-02-08T12:00:00Z',
        input_message: 'How do we satisfy HIPAA controls?',
        scores: {
          confidence: 0.93,
          entropy: 0.08,
          bias_risk: 0.02,
        },
      },
    ]);

    getStagesMock.mockResolvedValue({
      stages: [
        { stage_id: 's1', name: 'TruthGate', status: 'pass', timing: { duration_ms: 120 } },
        { stage_id: 's2', name: 'Persona Analysis', status: 'running', timing: { duration_ms: 340 } },
      ],
    });
  });

  it('should render correct header and run status', async () => {
    render(<LiveTracePanel />);
    expect(screen.getByText('Live Trace')).toBeInTheDocument();
    await screen.findByText('RUNNING');
  });

  it('shows an empty scoped draft without querying global runs', async () => {
    render(<LiveTracePanel scopeToRun />);
    expect(await screen.findByText(/No trace runs found yet/i)).toBeInTheDocument();
    expect(listMock).not.toHaveBeenCalled();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it('loads only the selected run and its stages in scoped chat', async () => {
    getMock.mockResolvedValue({ run_id: 'saved-run', status: 'completed', input_message: 'Saved question' });
    render(<LiveTracePanel scopeToRun activeRunId="saved-run" />);
    expect(await screen.findByText('Saved question')).toBeInTheDocument();
    expect(getMock).toHaveBeenCalledWith('saved-run');
    expect(getStagesMock).toHaveBeenCalledWith('saved-run');
    expect(listMock).not.toHaveBeenCalled();
    expect(requestMock).not.toHaveBeenCalled();
  });

  it('does not describe an unavailable saved run as actively running', async () => {
    getMock.mockRejectedValueOnce(new Error('Saved trace unavailable'));
    render(<LiveTracePanel scopeToRun activeRunId="saved-run" isRequestActive={false} />);
    await waitFor(() => expect(screen.getByText('Saved trace unavailable')).toBeInTheDocument());
    expect(screen.queryByText('RUNNING')).not.toBeInTheDocument();
  });

  it('should render run message and confidence metrics', async () => {
    render(<LiveTracePanel />);
    await screen.findByText('Active Run');
    expect(screen.getByText(/How do we satisfy HIPAA controls\?/i)).toBeInTheDocument();
    expect(screen.getByText('Governance score')).toBeInTheDocument();
    expect(screen.getByText('93.0%')).toBeInTheDocument();
  });

  it('should render step progress', async () => {
    render(<LiveTracePanel />);
    const progress = await screen.findByTestId('progress');
    expect(progress).toBeInTheDocument();
    await waitFor(() => expect(progress).toHaveAttribute('data-value', '50'));
  });

  it.each(['provider_failure', 'timeout', 'cancelled'])('does not turn a saved %s into a completed answer', async (status) => {
    getMock.mockResolvedValue({
      run_id: 'failed-run',
      status,
      scores: { confidence: 0, entropy: 0, bias_risk: 0 },
    });
    getStagesMock.mockResolvedValue({
      stages: [
        { stage_id: 's1', name: 'Planning', status: 'completed' },
        { stage_id: 's2', name: 'Provider execution', status: 'failed' },
        { stage_id: 's3', name: 'Persistence', status: 'completed' },
      ],
    });
    render(<LiveTracePanel activeRunId="failed-run" scopeToRun isRequestActive={false} />);
    expect(await screen.findByText('Run stopped at Provider execution. No answer was released.')).toBeInTheDocument();
    expect(screen.getByText('Persistence')).toBeInTheDocument();
    expect(screen.queryByTestId('progress')).not.toBeInTheDocument();
    expect(screen.queryByText('0.0%')).not.toBeInTheDocument();
    expect(screen.queryByText('Active Run')).not.toBeInTheDocument();
  });

  it('waits for a terminal success before showing 100 percent even if every visible stage finished', async () => {
    getStagesMock.mockResolvedValue({ stages: [{ stage_id: 's1', name: 'Planning', status: 'completed' }] });
    listMock.mockResolvedValueOnce([{ run_id: 'run-1', status: 'running' }])
      .mockResolvedValueOnce([{ run_id: 'run-1', status: 'completed', scores: { entropy: 0 } }]);
    render(<LiveTracePanel />);
    await screen.findByText('Active Run');
    expect(screen.queryByTestId('progress')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh local trace diagnostics' }));
    expect(await screen.findByTestId('progress')).toHaveAttribute('data-value', '100');
    expect(screen.getByText('0.0%')).toBeInTheDocument();
  });

  it('renders KA execution feed when no trace run exists', async () => {
    listMock.mockResolvedValueOnce([]);
    requestMock.mockImplementation((path: string) => {
      if (path.startsWith('/trace/ka-execution-feed')) {
        return Promise.resolve({
          items: [
            {
              id: 7,
              uid: 'exec-7',
              ka_id: 'KA-042',
              status: 'completed',
              execution_time_ms: 87,
              started_at: '2026-07-04T08:15:00Z',
              completed_at: '2026-07-04T08:15:01Z',
            },
          ],
          limit: 20,
          updated_at: '2026-07-04T08:16:00Z',
        });
      }
      return Promise.resolve(null);
    });

    render(<LiveTracePanel />);

    expect(await screen.findByText(/No trace runs found yet/i)).toBeInTheDocument();
    expect(await screen.findByText('KA Execution Feed')).toBeInTheDocument();
    expect(screen.getByText('KA-042')).toBeInTheDocument();
    expect(screen.getByText('completed (87ms)')).toBeInTheDocument();
    expect(getStagesMock).not.toHaveBeenCalled();
  });

  it('renders reasoning, persona, score, stage-status, and fallback formatting branches', async () => {
    listMock.mockResolvedValueOnce([
      {
        run_id: 'completed-run',
        status: 'completed',
        scores: { confidence: 87, entropy: Number.NaN },
      },
    ]);
    getStagesMock.mockResolvedValueOnce({
      stages: [
        { stage_id: 'pass', name: 'Passed', status: 'completed', timing: { duration_ms: 1 } },
        { stage_id: 'warn', name: 'Warning', status: 'warn' },
        { stage_id: 'fail', name: 'Failure', status: 'semantic_failure', timing: {} },
        { stage_id: 'unknown', name: 'Unknown' },
      ],
    });
    requestMock.mockImplementation((path: string) => {
      if (path === '/trace/live-progress') {
        return Promise.resolve({
          active_run_id: 'completed-run',
          status: 'completed',
          current_layer: null,
          layer_name: null,
          kas_running: [
            { ka_id: 'KA-001', ka_name: 'Named KA', status: 'running' },
            { ka_id: 'KA-002', status: 'blocked' },
          ],
          confidence_so_far: null,
          persona_confidences: [
            { persona: 'knowledge', confidence: -1 },
            { persona: 'sector', confidence: 150 },
            { persona: 'regulatory', confidence: 0.75 },
          ],
          frost_snapshot_count: 0,
        });
      }
      if (path.startsWith('/trace/ka-execution-feed')) {
        return Promise.resolve({
          items: [
            { id: 1, uid: '', ka_id: '', status: '', execution_time_ms: -4, started_at: '' },
            { id: 2, ka_id: 'KA-002', status: 'unavailable', execution_time_ms: Number.POSITIVE_INFINITY },
          ],
        });
      }
      return Promise.resolve(null);
    });
    render(<LiveTracePanel />);
    expect(await screen.findByText('COMPLETED')).toBeInTheDocument();
    expect(screen.getByText('No captured input text for this run.')).toBeInTheDocument();
    expect(screen.getByText('Created: Unknown')).toBeInTheDocument();
    expect(screen.getByText('No active reasoning layer')).toBeInTheDocument();
    expect(screen.getByText('Named KA')).toBeInTheDocument();
    expect(screen.getByText('0.0%')).toBeInTheDocument();
    expect(screen.getByText('100.0%')).toBeInTheDocument();
    expect(screen.getAllByText('--').length).toBeGreaterThan(0);
    expect(screen.getByText('unknown KA')).toBeInTheDocument();
    expect(screen.getByText('unknown (0ms)')).toBeInTheDocument();
    expect(screen.getByText('unavailable')).toBeInTheDocument();
  });

  it('uses desktop telemetry bridges and supports manual refresh', async () => {
    const progress = vi.fn().mockResolvedValue({
      active_run_id: 'run-1', status: 'running', current_layer: 7, layer_name: 'AGI',
      kas_running: [], confidence_so_far: 0.5, persona_confidences: [], frost_snapshot_count: 2,
    });
    const feed = vi.fn().mockResolvedValue({ items: [] });
    Object.defineProperty(window, 'electronAPI', {
      configurable: true,
      value: { getReasoningLayerProgress: progress, getKAExecutionFeed: feed },
    });
    render(<LiveTracePanel />);
    expect(await screen.findByText('AGI')).toBeInTheDocument();
    expect(progress).toHaveBeenCalled();
    expect(feed).toHaveBeenCalled();
    expect(requestMock).not.toHaveBeenCalledWith('/trace/live-progress');
    fireEvent.click(screen.getByRole('button'));
    await waitFor(() => expect(listMock).toHaveBeenCalledTimes(2));
  });

  it('shows an explicit error when stage telemetry is unavailable', async () => {
    getStagesMock.mockRejectedValueOnce(new Error('stage unavailable'));
    requestMock.mockRejectedValue(new Error('telemetry unavailable'));
    render(<LiveTracePanel />);
    expect(await screen.findByText('stage unavailable')).toBeInTheDocument();
    expect(screen.queryByText('10%')).not.toBeInTheDocument();
  });

  it('does not disguise a trace listing failure as an empty idle result', async () => {
    listMock.mockRejectedValueOnce(new Error('startup race'));
    render(<LiveTracePanel />);
    expect(await screen.findByText('IDLE')).toBeInTheDocument();
    expect(screen.getByText('startup race')).toBeInTheDocument();
    expect(screen.queryByText(/No trace runs found yet/i)).not.toBeInTheDocument();
  });

  it('renders every persisted stage in an accessible scroll region', async () => {
    getStagesMock.mockResolvedValueOnce({
      stages: Array.from({ length: 26 }, (_, index) => ({
        stage_id: `stage-${index + 1}`,
        name: `Persisted stage ${index + 1}`,
        status: 'completed',
        narrative: `Recorded work ${index + 1}`,
      })),
    });

    render(<LiveTracePanel />);

    expect((await screen.findAllByText('Persisted stage 26'))[0]).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Complete trace stage log' })).toHaveClass('overflow-y-auto');
    expect(screen.getByRole('button', { name: 'Refresh local trace diagnostics' })).toBeInTheDocument();
  });

  it('surfaces auxiliary live-progress and KA feed errors without blanking the run', async () => {
    requestMock.mockImplementation((path: string) => {
      if (path === '/trace/live-progress') {
        return Promise.reject(new Error('progress timeout'));
      }
      if (path.startsWith('/trace/ka-execution-feed')) {
        return Promise.reject(new Error('feed offline'));
      }
      return Promise.resolve(null);
    });

    render(<LiveTracePanel />);

    expect(await screen.findByText('Active Run')).toBeInTheDocument();
    expect(screen.getByText('Reasoning progress unavailable: progress timeout')).toBeInTheDocument();
    expect(screen.getByText('KA execution feed unavailable: feed offline')).toBeInTheDocument();
  });

  it('surfaces live trace stream errors cleanly', async () => {
    traceStreamMock.mockReturnValue({
      layers: [],
      connected: false,
      error: 'Trace stream disconnected. Waiting to reconnect.',
    });

    render(<LiveTracePanel />);

    expect(await screen.findByText('Trace stream disconnected. Waiting to reconnect.')).toBeInTheDocument();
  });

  it('gates the 15s polling interval on an active running run', async () => {
    vi.useFakeTimers();
    try {
      listMock.mockResolvedValue([
        { run_id: 'completed-run', status: 'completed', input_message: 'Done' },
      ]);
      getStagesMock.mockResolvedValue({ stages: [] });

      let unmount!: () => void;
      await act(async () => {
        ({ unmount } = render(<LiveTracePanel />));
      });
      expect(listMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(45000);
      });
      expect(listMock).toHaveBeenCalledTimes(1);
      unmount();

      listMock.mockClear();
      listMock.mockResolvedValue([
        { run_id: 'live-run', status: 'running', input_message: 'Working' },
      ]);
      await act(async () => {
        render(<LiveTracePanel />);
      });
      expect(listMock).toHaveBeenCalledTimes(1);

      await act(async () => {
        await vi.advanceTimersByTimeAsync(15000);
      });
      expect(listMock).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it('expands long prompt previews and renders differentiated layer and status badges', async () => {
    const longPrompt = 'Analyze every regulatory obligation for air-gapped healthcare deployments across HIPAA, NIST 800-53, and state breach rules with citations.';
    listMock.mockResolvedValueOnce([
      { run_id: 'run-badges', status: 'running', input_message: longPrompt },
    ]);
    getStagesMock.mockResolvedValueOnce({
      stages: [
        { stage_id: 's1', name: 'TruthGate', status: 'completed', layer_index: 1, timing: { duration_ms: 42 } },
        { stage_id: 's2', name: 'Synthesis', status: 'running', layer_index: 3, timing: { duration_ms: 110 } },
      ],
    });

    render(<LiveTracePanel />);

    expect(await screen.findByText('Layer 3')).toBeInTheDocument();
    expect(screen.getByText('L1')).toBeInTheDocument();
    expect(screen.getByText('L3')).toBeInTheDocument();
    expect(screen.getByText('completed')).toBeInTheDocument();

    const expandButton = screen.getByRole('button', { name: 'Show full prompt' });
    expect(expandButton).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(expandButton);
    expect(screen.getByRole('button', { name: 'Show less' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('displays local-only zero-telemetry badge, elapsed timer, and reports active stage name', async () => {
    vi.useFakeTimers();
    try {
      const onActiveStageChange = vi.fn();
      const createdAt = new Date(Date.now() - 5000).toISOString();
      listMock.mockResolvedValue([
        { run_id: 'live-timer-run', status: 'running', created_at: createdAt, input_message: 'Running now' },
      ]);
      getStagesMock.mockResolvedValue({
        stages: [
          {
            stage_id: 's-timer',
            name: 'Evidence Validation',
            status: 'running',
            stage_type: 'validation',
            sequence: 4,
            layer_index: 2,
            step_index: 1,
            error_code: 'NONE',
            timing: { start_time: createdAt, duration_ms: 210 },
          },
        ],
      });

      await act(async () => {
        render(
          <LiveTracePanel
            activeRunId="live-timer-run"
            isRequestActive
            onActiveStageChange={onActiveStageChange}
          />,
        );
      });

      expect(screen.getByTestId('local-diagnostics-badge')).toHaveTextContent(
        'Local-only diagnostics · Zero telemetry',
      );
      expect(onActiveStageChange).toHaveBeenCalledWith('Evidence Validation');

      const timer = screen.getByTestId('trace-elapsed-timer');
      expect(timer).toHaveAttribute('aria-live', 'off');
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
      });
      expect(timer.textContent).toMatch(/00:0[678]/);

      const inspector = screen.getByRole('group', { name: 'Local TraceSpan details for Evidence Validation' });
      expect(inspector).toHaveTextContent('s-timer');
      expect(inspector).toHaveTextContent('validation');
      expect(inspector).toHaveTextContent('210ms');
      expect(inspector).toHaveTextContent('Zero external telemetry exported.');
    } finally {
      vi.useRealTimers();
    }
  });
});
