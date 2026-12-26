import React from 'react';
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ChatTracePanel } from './ChatTracePanel';
import * as apiModule from '@/lib/api';
import type { TraceBundle } from '@/lib/api/types';
import { useTraceStream } from '@/hooks/useTraceStream';

// Mock the API module
vi.mock('@/lib/api', () => ({
  api: {
    trace: {
      getBundle: vi.fn(),
      export: vi.fn(),
    },
  },
}));

// Mock the useTraceStream hook
vi.mock('@/hooks/useTraceStream', () => ({
  useTraceStream: vi.fn(() => ({ layers: [] })),
}));

const mockTraceBundle: TraceBundle = {
  run_id: 'test-run-123',
  status: 'completed',
  run: {
    run_id: 'test-run-123',
    status: 'completed',
    created_at: null,
    data_snapshot: {
      refinement_disposition: {
        schema_version: 'dle.refinement-disposition.v1',
        status: 'not_enabled',
        reason: 'standard_mode_provider_budget',
        enabled: false,
        measurement_status: 'not_measured',
        convergence_action: null,
        workflow_status: null,
        step_count: 0,
        rewrite_performed: false,
      },
      confidence_measurement: {
        formula_version: 'dle-confidence.v1',
        value: null,
        status: 'not_measured',
        explanation: 'Required provenance inputs were unavailable.',
      },
    },
  },
  frost_layers: [],
  stages: [],
  evidence_sources: [],
  evidence: [],
  claims: [],
  persona_positions: [],
  personas: [
    {
      persona_id: 'knowledge-1',
      run_id: 'test-run-123',
      persona_type: 'knowledge',
      persona_name: 'Knowledge Analyst',
      status: 'completed',
      finding: 'Check the historical claim against the recorded evidence.',
      measurement_status: 'not_measured',
      profile_coverage: 0.9,
      provider_generated: false,
      evidence_ids: ['evidence-1'],
      synthesis_influence: {
        disposition: 'included_as_prompt_constraint',
        authority_weight: 0.4,
        reason: 'deterministic_review_lens_included',
      },
    } as any,
  ],
  ka_invocations: [],
  kas: [],
  coordinate: null,
  axes: null,
  policy_decisions: [],
  memory_events: [],
  metrics: { total_duration_ms: 1000, confidence: null },
  export_url: '/api/v1/trace/runs/test-run-123/export',
};

function bundleFor(runId: string): TraceBundle {
  return {
    ...mockTraceBundle,
    run_id: runId,
    run: { ...mockTraceBundle.run, run_id: runId },
    personas: mockTraceBundle.personas.map((item) => ({ ...item, run_id: runId })),
    export_url: `/api/v1/trace/runs/${runId}/export`,
  };
}

describe('ChatTracePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should render nothing when no runId and no auditTrail', () => {
    const { container } = render(<ChatTracePanel />);
    expect(container.firstChild).toBeNull();
  });

  it('should render with runId', () => {
    render(<ChatTracePanel runId="test-run-123" />);
    expect(screen.getByText(/Reasoning Trace/i)).toBeInTheDocument();
  });

  it('should load bundle on expand', async () => {
    const mockGetBundle = vi.mocked(apiModule.api.trace.getBundle);
    mockGetBundle.mockResolvedValue(mockTraceBundle);

    render(<ChatTracePanel runId="test-run-123" />);
    const expandButton = screen.getByRole('button', { name: /Reasoning Trace/i });
    
    fireEvent.click(expandButton);

    await waitFor(() => {
      expect(mockGetBundle).toHaveBeenCalledWith('test-run-123');
    });
    expect(screen.getByText('Not measured')).toBeInTheDocument();
    expect(screen.getByText(/Required provenance inputs were unavailable/)).toBeInTheDocument();
    expect(screen.getByText('Refinement decision')).toBeInTheDocument();
    expect(screen.getByText('Not enabled')).toBeInTheDocument();
    expect(screen.getByText(/Standard mode permits one provider attempt/)).toBeInTheDocument();
    expect(screen.getByText('Analyst contributions')).toBeInTheDocument();
    expect(screen.getByText('Check the historical claim against the recorded evidence.')).toBeInTheDocument();
    expect(screen.getByText(/Included in synthesis/)).toBeInTheDocument();
    expect(screen.getByText(/Deterministic review finding; not a separate provider answer/)).toBeInTheDocument();
  });

  it('shows only planned analyst work after an answer provider failure', async () => {
    const bundle = bundleFor('failed-run');
    bundle.status = bundle.run.status = 'provider_failure';
    bundle.personas[0].evidence_ids = undefined;
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce(bundle);

    render(<ChatTracePanel runId="failed-run" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));

    expect(await screen.findByText('Review plan only')).toBeInTheDocument();
    expect(screen.getByText('Planned weight')).toBeInTheDocument();
    expect(screen.getByText('Not recorded')).toBeInTheDocument();
    expect(screen.getByText('Check the historical claim against the recorded evidence.')).toBeInTheDocument();
    expect(screen.queryByText('Included in synthesis')).not.toBeInTheDocument();
    expect(screen.queryByText(/released combined answer/i)).not.toBeInTheDocument();
  });

  it('should handle error loading bundle', async () => {
    const mockGetBundle = vi.mocked(apiModule.api.trace.getBundle);
    mockGetBundle.mockRejectedValue(new Error('Network error'));

    render(<ChatTracePanel runId="test-run-123" />);
    const expandButton = screen.getByRole('button', { name: /Reasoning Trace/i });
    
    fireEvent.click(expandButton);

    await waitFor(() => {
      expect(screen.getByText('Network error')).toBeInTheDocument();
    });
  });

  it('should export trace bundle', async () => {
    const mockGetBundle = vi.mocked(apiModule.api.trace.getBundle);
    mockGetBundle.mockResolvedValue(mockTraceBundle);
    
    const mockExport = vi.mocked(apiModule.api.trace.export);
    mockExport.mockResolvedValue(JSON.stringify(mockTraceBundle));

    const createObjectURLSpyOn = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-url');
    const revokeSpy = vi.spyOn(URL, 'revokeObjectURL');

    render(<ChatTracePanel runId="test-run-123" />);
    const expandButton = screen.getByRole('button', { name: /Reasoning Trace/i });
    
    fireEvent.click(expandButton);

    // Wait for the bundle to load
    await waitFor(() => {
      expect(mockGetBundle).toHaveBeenCalledWith('test-run-123');
    });

    // Now wait for the export button to appear
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /Export/i })).toBeInTheDocument();
    });

    const exportButton = screen.getByRole('button', { name: /Export/i });
    fireEvent.click(exportButton);

    // Verify export was called
    await waitFor(() => {
      expect(mockExport).toHaveBeenCalledWith('test-run-123');
    });
    
    createObjectURLSpyOn.mockRestore();
    revokeSpy.mockRestore();
  });

  it('should derive runId from auditTrail complete_trace_url', () => {
    const auditTrail = {
      complete_trace_url: '/runs/derived-run-id/trace',
    };

    render(<ChatTracePanel auditTrail={auditTrail as any} />);
    expect(screen.getByText(/Reasoning Trace/i)).toBeInTheDocument();
  });

  it('renders running stage and stream detail with score normalization', async () => {
    vi.mocked(useTraceStream).mockReturnValue({
      layers: [
        { stage_id: 'live-1', layer_index: 7, name: 'Live analysis', status: 'running' },
        { stage_id: '', layer_index: 0, name: '', status: '' },
      ],
    } as ReturnType<typeof useTraceStream>);
    vi.mocked(apiModule.api.trace.getBundle).mockReset().mockResolvedValue({
      ...bundleFor('running-run'),
      status: 'running',
      metrics: { confidence: 0.75, stage_count: 4, total_duration_ms: 10 },
      personas: [{ id: 'persona-1' }],
      evidence_sources: [{ id: 'source-1' }, { id: 'source-2' }],
      frost_layers: [
        { stage_id: 'stage-1', layer_index: 2, name: 'Evidence', status: 'completed' },
        { stage_id: 'stage-2', layer_index: 0, name: 'Synthesis', status: 'running' },
      ],
      run: { ...mockTraceBundle.run, run_id: 'running-run', data_snapshot: { confidence_measurement: {} } },
    } as TraceBundle);

    render(<ChatTracePanel runId="running-run" auditTrail={{ decision_path: '/api/v1/trace/runs/running-run' } as any} />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    expect(await screen.findByText('75.0%')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.getByText('L2 Evidence')).toBeInTheDocument();
    expect(screen.getByText('Synthesis')).toBeInTheDocument();
    expect(screen.getByText('L7 Live analysis')).toBeInTheDocument();
    expect(screen.getByText('Trace update')).toBeInTheDocument();
    expect(screen.getByText('live')).toBeInTheDocument();
    expect(screen.getByText(/Versioned evidence-support measurement recorded/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open details' })).toHaveAttribute('href', '/runs/view?trace=running-run');
  });

  it('handles non-Error loads and object or empty exports', async () => {
    vi.mocked(useTraceStream).mockReturnValue({ layers: [] } as ReturnType<typeof useTraceStream>);
    vi.mocked(apiModule.api.trace.getBundle).mockRejectedValueOnce('trace unavailable');
    const view = render(<ChatTracePanel auditTrail={{ complete_trace_url: '/not-a-run-url' } as any} />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    expect(apiModule.api.trace.getBundle).not.toHaveBeenCalled();

    view.unmount();
    vi.mocked(apiModule.api.trace.getBundle).mockReset().mockResolvedValue({
      ...bundleFor('object-run'),
      metrics: { confidence: 82, total_duration_ms: 5 },
    });
    vi.mocked(apiModule.api.trace.export).mockResolvedValueOnce({ run_id: 'object-run' }).mockResolvedValueOnce('');
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:object-export');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<ChatTracePanel runId="object-run" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    expect(await screen.findByText('Not measured')).toBeInTheDocument();
    expect(screen.getByText('Required provenance inputs were unavailable.')).toBeInTheDocument();
    const exportButton = screen.getByRole('button', { name: /Export/i });
    fireEvent.click(exportButton);
    await waitFor(() => expect(URL.createObjectURL).toHaveBeenCalled());
    fireEvent.click(exportButton);
    await waitFor(() => expect(apiModule.api.trace.export).toHaveBeenCalledTimes(2));
  });

  it.each([
    ['outer run', { run_id: 'another' }],
    ['run metadata', { run: { ...mockTraceBundle.run, run_id: 'another' } }],
    ['persona', { personas: [{ ...mockTraceBundle.personas[0], run_id: 'another' }] }],
    ['stage', { frost_layers: [{ run_id: 'another', stage_id: 's', name: 'Wrong stage', status: 'completed' }] }],
    ['citation', { citations: [{ run_id: 'another' }] }],
  ] as const)('withholds a bundle with a conflicting %s', async (_, changes) => {
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce({ ...mockTraceBundle, ...changes } as TraceBundle);
    render(<ChatTracePanel runId="test-run-123" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    await screen.findByText('Trace bundle unavailable for this run.');
    expect(screen.queryByText('Analyst contributions')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Export/i })).not.toBeInTheDocument();
  });

  it.each([
    ['different run', { run_id: 'other' }],
    ['different run in serialized JSON', JSON.stringify({ run_id: 'other' })],
    ['missing identity', { manifest: { version: '1.1' }, bundle: { run: {} } }],
    ['different nested run', { run_id: 'test-run-123', bundle: { run: { run_id: 'other' } } }],
    ['different evidence', { bundle: { run: { run_id: 'test-run-123' }, evidence: [{ run_id: 'other' }] } }],
    ['invalid JSON', '{broken'],
    ['unavailable document', null],
  ])('does not save a trace export with %s', async (_, document) => {
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce(mockTraceBundle);
    vi.mocked(apiModule.api.trace.export).mockResolvedValueOnce(document);
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:bad-export');
    render(<ChatTracePanel runId="test-run-123" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Export/i }));
    await screen.findByText('Trace export unavailable for this run.');
    expect(create).not.toHaveBeenCalled();
  });

  it.each(['object', 'serialized'])('keeps the complete matching export envelope in %s form', async (format) => {
    const envelope = {
      manifest: { version: '1.1', encrypted: false, bundle_hash: 'recorded-digest' },
      bundle: { run: mockTraceBundle.run, stages: [], citations: [{ run_id: 'test-run-123', label: 'S1' }] },
    };
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce(mockTraceBundle);
    vi.mocked(apiModule.api.trace.export).mockResolvedValueOnce(format === 'object' ? envelope : JSON.stringify(envelope));
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:good-export');
    const revoke = vi.spyOn(URL, 'revokeObjectURL');
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render(<ChatTracePanel runId="test-run-123" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Export/i }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(click.mock.contexts[0].download).toBe('trace_test-run-123.json');
    expect(revoke).toHaveBeenCalledWith('blob:good-export');
    const blob = create.mock.calls[0][0] as Blob;
    const reader = new FileReader();
    const contents = new Promise<string>((resolve, reject) => {
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(reader.error);
    });
    reader.readAsText(blob);
    expect(JSON.parse(await contents)).toEqual(envelope);
  });

  it('resets a previously expanded trace and cancels its pending download on navigation', async () => {
    let resolve!: (value: unknown) => void;
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce(mockTraceBundle);
    vi.mocked(apiModule.api.trace.export).mockImplementationOnce(() => new Promise((done) => { resolve = done; }));
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:old');
    const view = render(<ChatTracePanel runId="test-run-123" />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    fireEvent.click(await screen.findByRole('button', { name: /Export/i }));
    view.rerender(<ChatTracePanel runId="next-run" />);
    await act(async () => resolve(mockTraceBundle));
    expect(create).not.toHaveBeenCalled();
    expect(screen.queryByText('Analyst contributions')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reasoning Trace/i })).toHaveAttribute('aria-expanded', 'false');
  });

  it('opens details for the selected run even if the saved audit URL names another run', async () => {
    vi.mocked(apiModule.api.trace.getBundle).mockResolvedValueOnce(mockTraceBundle);
    const auditTrail = {
      decision_path: '/api/v1/trace/runs/other/decision',
      complete_trace_url: '/api/v1/trace/runs/other',
      download_url: '/api/v1/trace/runs/other/download',
    };
    render(<ChatTracePanel runId="test-run-123" auditTrail={auditTrail} />);
    fireEvent.click(screen.getByRole('button', { name: /Reasoning Trace/i }));
    expect(await screen.findByRole('link', { name: 'Open details' })).toHaveAttribute('href', '/runs/view?trace=test-run-123');
  });
});
