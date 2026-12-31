import React from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import TraceDetailPage from './page';

const { getBundleMock, exportMock, searchParamGetMock } = vi.hoisted(() => ({
  getBundleMock: vi.fn(),
  exportMock: vi.fn(),
  searchParamGetMock: vi.fn(),
}));

vi.mock('@/lib/api', () => ({
  api: {
    trace: {
      getBundle: getBundleMock,
      export: exportMock,
    },
  },
}));

vi.mock('next/navigation', () => ({
  useSearchParams: () => ({
    get: searchParamGetMock,
  }),
}));

describe('TraceDetailPage', () => {
  beforeEach(() => {
    getBundleMock.mockReset();
    exportMock.mockReset();
    searchParamGetMock.mockReset();
  });

  it('renders partial trace bundles without invalid date output or crashes', async () => {
    searchParamGetMock.mockImplementation((key: string) => (key === 'trace' ? 'trace/1' : null));
    getBundleMock.mockResolvedValueOnce({
      run_id: 'trace/1',
      status: 'pass',
      run: {
        run_id: 'trace/1',
        status: 'pass',
        created_at: null,
        ka_id: null,
        scores: {
          confidence: null,
          bias_risk: null,
        },
      },
      stages: [
        {
          stage_id: 'stage-1',
          run_id: 'trace/1',
          name: 'Bootstrap',
          stage_type: 'layer',
          layer_index: 0,
          status: 'pass',
          start_time: null,
          outputs: { summary: 'ok' },
        },
      ],
      personas: [
        {
          persona_id: 'persona-1',
          run_id: 'trace/1',
          persona_type: 'analyst',
          persona_name: null,
          status: 'pass',
          confidence: null,
          draft: {},
        },
      ],
      axes: {
        vector_id: 'axis-1',
        run_id: 'trace/1',
        axes: null,
      },
      evidence_sources: [],
      evidence: [],
      ka_invocations: [],
      kas: [],
      policy_decisions: [],
      memory_events: [],
      metrics: {
        total_duration_ms: null,
        total_tokens_in: 0,
        total_tokens_out: 0,
        total_retrievals: null,
        stage_count: null,
        confidence: null,
        entropy: null,
      },
    });

    render(<TraceDetailPage />);

    expect(await screen.findByText('trace/1')).toBeInTheDocument();
    expect(getBundleMock).toHaveBeenCalledWith('trace/1');
    expect(screen.getByText('L0')).toBeInTheDocument();
    expect(screen.getByText(/Started: Unknown time/)).toBeInTheDocument();
    expect(screen.getAllByText('Unknown time').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('{"summary":"ok"}')).toBeInTheDocument();
    expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Expert Analysis/i }));
    expect(screen.getByText('analyst')).toBeInTheDocument();
    expect(screen.getByText('analyst analyst')).toBeInTheDocument();
    expect(screen.getByText('No governed finding was recorded.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Coordinates/i }));
    expect(screen.getByText('No coordinate vector data found for this run.')).toBeInTheDocument();
  });

  it('surfaces bundle load failures instead of a generic missing trace state', async () => {
    searchParamGetMock.mockImplementation((key: string) => (key === 'id' ? 'trace-404' : null));
    getBundleMock.mockRejectedValueOnce(new Error('missing bundle'));

    render(<TraceDetailPage />);

    expect(await screen.findByText('missing bundle')).toBeInTheDocument();
    expect(screen.queryByText('Trace not found')).not.toBeInTheDocument();
  });

  it('renders named nested canonical refinement receipt details from the trace stage', async () => {
    searchParamGetMock.mockImplementation((key: string) => (key === 'id' ? 'trace-refinement' : null));
    getBundleMock.mockResolvedValueOnce({
      run_id: 'trace-refinement',
      status: 'completed',
      run: { run_id: 'trace-refinement', status: 'completed', created_at: '2026-08-18T10:00:00Z' },
      stages: [
        {
          stage_id: 'refinement-stage',
          run_id: 'trace-refinement',
          name: 'refinement_1',
          stage_type: 'step',
          step_index: 1,
          status: 'completed',
          outputs: {
            refinement: {
              schema_version: 'dle.canonical-refinement-result.v1',
              registry_version: '2026.08.08-rw12.1',
              status: 'completed',
              step_count: 12,
              step_status_counts: { executed: 1, skipped: 11 },
              rewrite_authorized: true,
              provider_subcalls_used: 0,
              max_provider_rewrites: 1,
              blocked_by_step: null,
              rewrite_constraints: ['retain citations'],
              steps: [
                {
                  step: 1,
                  step_id: 'claim_inventory',
                  name: 'Claim inventory',
                  status: 'executed',
                  reason: 'Claims were inventoried.',
                  selected_ka_ids: ['KA-018'],
                  executed_ka_ids: ['KA-018'],
                  reused_ka_ids: [],
                  findings: [{ kind: 'claim' }],
                  constraints: ['retain citations'],
                  effects: [],
                },
              ],
            },
          },
        },
      ],
      personas: [],
      axes: null,
      evidence_sources: [],
      evidence: [],
      ka_invocations: [],
      kas: [],
      policy_decisions: [],
      memory_events: [],
      metrics: { stage_count: 1 },
    });

    render(<TraceDetailPage />);

    expect(await screen.findByText('12-Step Refinement Receipt')).toBeInTheDocument();
    expect(screen.getByText(/2026\.08\.08-rw12\.1; 12 recorded steps/)).toBeInTheDocument();
    expect(screen.getByText('Claim inventory')).toBeInTheDocument();
    expect(screen.getByText('claim_inventory')).toBeInTheDocument();
    expect(screen.getByText('Claims were inventoried.')).toBeInTheDocument();
    expect(screen.getByText(/Selected KAs: KA-018/)).toBeInTheDocument();
    expect(screen.getByText(/Executed KAs: KA-018/)).toBeInTheDocument();
    expect(screen.getByText('Authorized')).toBeInTheDocument();
  });

  it('renders a not-needed refinement decision even when no refinement stage exists', async () => {
    searchParamGetMock.mockImplementation((key: string) => (key === 'id' ? 'trace-no-refinement' : null));
    getBundleMock.mockResolvedValue({
      run_id: 'trace-no-refinement',
      status: 'completed',
      run: {
        run_id: 'trace-no-refinement',
        status: 'completed',
        created_at: '2026-08-18T10:00:00Z',
        data_snapshot: {
          refinement_disposition: {
            schema_version: 'dle.refinement-disposition.v1',
            status: 'not_needed',
            reason: 'measured_candidate_met_release_gate',
            enabled: true,
            measurement_status: 'measured',
            convergence_action: 'finalize',
            workflow_status: null,
            step_count: 0,
            rewrite_performed: false,
          },
        },
      },
      stages: [],
      frost_layers: [],
      personas: [],
      persona_positions: [],
      evidence_sources: [],
      evidence: [],
      ka_invocations: [],
      kas: [],
      axes: null,
      coordinate: null,
      policy_decisions: [],
      memory_events: [],
      metrics: {},
      export_url: '/trace/export',
    });

    render(<TraceDetailPage />);

    expect(await screen.findByText('Refinement decision')).toBeInTheDocument();
    expect(screen.getByText('Not needed')).toBeInTheDocument();
    expect(screen.getByText(/measured candidate met the release gate/i)).toBeInTheDocument();
  });

  it('separates governed analyst findings from the released combined answer', async () => {
    searchParamGetMock.mockImplementation((key: string) => (key === 'id' ? 'trace-personas' : null));
    getBundleMock.mockResolvedValue({
      run_id: 'trace-personas',
      status: 'completed',
      run: { run_id: 'trace-personas', status: 'completed', created_at: '2026-08-18T10:00:00Z' },
      stages: [],
      frost_layers: [],
      personas: [
        {
          persona_id: 'sector-1',
          run_id: 'trace-personas',
          persona_type: 'sector',
          persona_name: 'Sector Analyst',
          status: 'completed',
          finding: 'Review sector-specific operational consequences.',
          measurement_status: 'not_measured',
          profile_coverage: 0.85,
          provider_generated: false,
          evidence_ids: ['evidence-1'],
          synthesis_influence: {
            disposition: 'reconciled_with_other_contributions',
            authority_weight: 0.3,
            reason: 'conflict_resolution_applied',
          },
        },
      ],
      persona_positions: [],
      evidence_sources: [],
      evidence: [],
      ka_invocations: [],
      kas: [],
      axes: null,
      coordinate: null,
      policy_decisions: [],
      memory_events: [],
      metrics: {},
      export_url: '/trace/export',
    });

    render(<TraceDetailPage />);
    await screen.findByText('trace-personas');
    fireEvent.click(screen.getByRole('tab', { name: /Expert Analysis/i }));

    expect(screen.getByText('Governed analyst contributions')).toBeInTheDocument();
    expect(screen.getByText('Review sector-specific operational consequences.')).toBeInTheDocument();
    expect(screen.getByText(/Reconciled with other contributions/)).toBeInTheDocument();
    expect(screen.getByText(/not separate provider-generated answers/i)).toBeInTheDocument();
  });

  const run = { run_id: 'review', status: 'abstained' };
  const statement = '🔒 Encrypt  files [S1].';
  const linkedClaim = {
    ...run, claim_id: 'claim-1', text: statement,
    answer_span: { start: 7, end: 7 + Array.from(statement).length },
    support: { status: 'contradicted', citation_ids: ['c1'], evidence_ids: ['e1', 'e2'] },
  };
  const citation = {
    ...run, citation_id: 'c1', claim_id: 'claim-1', evidence_id: 'e1', source_id: 'policy', label: 'S1',
    answer_span_start: 7 + Array.from('🔒 Encrypt  files ').length,
    answer_span_end: 7 + Array.from('🔒 Encrypt  files [S1]').length,
  };
  const policy = {
    ...run, evidence_id: 'e1', source_id: 'policy', title: 'Storage rules', source_type: 'document',
    snippet: '  Encrypt  all files.\nKeep keys separate. ', locator: { revision: '2026.1' },
    source: { embedding_revision: 'model-22' },
  };
  const conflict = {
    ...run, run: { ...run, data_snapshot: { convergence: { action: 'abstain', reason: 'Conflicting instructions.' } } },
    claims: [linkedClaim], citations: [citation], evidence_sources: [
      policy, { ...policy, evidence_id: 'e2', snippet: 'Do not encrypt.', locator: { revision: '2026.2' } },
    ],
    validators: [{
      ...run, validator_type: 'claim_support', claim_id: 'claim-1', outputs: { relationships: [
        { evidence_id: 'e1', source_id: 'policy', relationship: 'supports' },
        { evidence_id: 'e2', source_id: 'policy', relationship: 'contradicts' },
      ] },
    }],
  };

  function showTrace(bundle: unknown) {
    searchParamGetMock.mockImplementation((key: string) => key === 'id' ? run.run_id : null);
    getBundleMock.mockResolvedValueOnce(bundle);
    return render(<TraceDetailPage />);
  }

  it('explains a saved daily budget block without displaying the draft', async () => {
    const status = 'policy_block';
    const failure = { kind: status, code: 'GOVERNANCE_BLOCK', stage: 'admission', message: 'Daily token budget exceeded' };
    showTrace({ ...run, status, run: { ...run, status, final_answer: 'Unreleased draft', data_snapshot: { failure } } });
    expect(await screen.findByText('Request blocked')).toBeInTheDocument();
    expect(screen.getByText(/daily token budget.*00:00 UTC/i)).toBeInTheDocument();
    expect(screen.queryByText('Unreleased draft')).not.toBeInTheDocument();
  });

  it('shows the saved answer with chat formatting above the trace tabs', async () => {
    const completed = { ...run, status: 'completed' };
    showTrace({ ...completed, run: { ...completed, final_answer: '**Result**\n\n$$\nx = 4\n$$' } });
    const answer = within(await screen.findByRole('region', { name: 'Final answer' }));
    expect(answer.getByText('Result').tagName).toBe('STRONG');
    expect(answer.getByLabelText('Equation in LaTeX')).toHaveTextContent('x = 4');
  });

  it.each(['length_limited', 'provider_incomplete'])('labels a verified %s response as partial', async (status) => {
    showTrace({ ...run, status, run: {
      ...run, status, final_answer: 'Part one', completed_at: '2026-12-26T00:12:00Z',
      data_snapshot: { completion: { disposition: status } },
    } });
    expect(await screen.findByRole('region', { name: 'Partial answer' })).toHaveTextContent('Part one');
    expect(screen.queryByRole('heading', { name: 'Final answer' })).not.toBeInTheDocument();
  });

  it('labels a saved abstention separately from its recorded reason', async () => {
    showTrace({ ...conflict, run: { ...conflict.run, final_answer: 'I cannot resolve the conflicting sources.' } });
    expect(await screen.findByRole('region', { name: 'Abstention message' }))
      .toHaveTextContent('I cannot resolve the conflicting sources.');
    expect(screen.getByText('Conflicting instructions.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Final answer' })).not.toBeInTheDocument();
  });

  it('keeps the original notice visible when a historical trace lacks evidence metadata', async () => {
    const recorded = 'DataLogicEngine could not produce an evidence-supported answer from the available sources. Review the cited evidence or provide additional sources.';
    showTrace({ ...run, run: { ...run, final_answer: recorded, data_snapshot: { convergence: {
      action: 'abstain', reason: 'evidence_insufficient_or_contradicted',
      unsupported_claim_ids: ['claim-1'], contradicted_claim_ids: [],
    } } } });
    expect(await screen.findByText(recorded)).toBeVisible();
    expect(screen.queryByText(/no supporting sources/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Original abstention message')).not.toBeInTheDocument();
  });

  it('explains a lack of sources without claiming the search ran or displaying a draft', async () => {
    const recorded = 'DataLogicEngine could not produce an evidence-supported answer from the available sources. Review the cited evidence or provide additional sources.';
    showTrace({ ...run, run: { ...run, final_answer: recorded, data_snapshot: { governed_mode: 'enhanced', convergence: {
      action: 'abstain', reason: 'evidence_insufficient_or_contradicted',
      unsupported_claim_ids: ['claim-1'], contradicted_claim_ids: [],
    } } }, stages: [
      { ...run, name: 'Provider execution', status: 'completed',
        narrative: 'Completed Provider execution. Web search was requested, but the provider returned no usable search references.' },
    ], evidence: [], evidence_sources: [], citations: [] });
    const reason = within(await screen.findByRole('region', { name: 'Abstention' }));
    expect(reason.getByText(/Enhanced mode requires supporting evidence.*no supporting sources/i)).toBeVisible();
    expect(reason.getByText(/provider returned no usable search references/i)).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'Final answer' })).not.toBeInTheDocument();
    expect(screen.getByText(recorded)).not.toBeVisible();
    fireEvent.click(screen.getByText('Original abstention message'));
    expect(screen.getByText(recorded)).toBeVisible();
  });

  it.each(['provider_failure', 'internal_failure', 'policy_block', 'cancelled', 'running', 'length_limited', 'unknown'])(
    'does not publish candidate text for a %s trace', async (status) => {
      showTrace({ ...run, status, run: { ...run, status, final_answer: 'Unreleased draft' } });
      expect(await screen.findByText('No written answer is available for this run.')).toBeInTheDocument();
      expect(screen.queryByText('Unreleased draft')).not.toBeInTheDocument();
    },
  );

  it('does not show an answer if the bundle and nested run disagree about release', async () => {
    showTrace({ ...run, status: 'provider_failure', run: { ...run, status: 'completed', final_answer: 'Unreleased draft' } });
    expect(await screen.findByText('No written answer is available for this run.')).toBeInTheDocument();
    expect(screen.queryByText('Unreleased draft')).not.toBeInTheDocument();
  });

  it('reports a blank saved answer instead of showing an empty result', async () => {
    const completed = { ...run, status: 'completed' };
    showTrace({ ...completed, run: { ...completed, final_answer: '  \n ' } });
    expect(await screen.findByText('No written answer is available for this run.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Final answer' })).not.toBeInTheDocument();
  });

  it('rejects a saved answer belonging to a different run', async () => {
    const completed = { ...run, status: 'completed' };
    showTrace({ ...completed, run: { ...completed, run_id: 'other', final_answer: 'Different response' } });
    expect(await screen.findByRole('alert')).toHaveTextContent(/requested run/i);
    expect(screen.queryByText('Different response')).not.toBeInTheDocument();
  });

  it('pairs exact claims with cited passages and revisions, separating uncited conflicts and the abstention reason', async () => {
    showTrace(conflict);
    expect(await screen.findByText('Conflicting instructions.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Evidence' }));
    const claim = within(screen.getByRole('article', { name: 'Claim 1' }));
    expect(claim.getByText(/Encrypt files/).textContent).toBe(statement);
    expect(claim.getByText('Contradicted')).toBeInTheDocument();
    const passages = claim.getAllByRole('blockquote');
    expect(passages.map((item) => item.textContent)).toEqual([policy.snippet, 'Do not encrypt.']);
    expect(passages[0].closest('figure')).toHaveTextContent('Cited [S1]');
    expect(passages[0].closest('figure')).toHaveTextContent('Revision 2026.1');
    expect(passages[1].closest('figure')).toHaveTextContent('Uncited');
    expect(passages[1].closest('figure')).toHaveTextContent('Contradicts');
    expect(passages[1].closest('figure')).toHaveTextContent('Revision 2026.2');
    expect(claim.queryByText(/Revision model-22/)).not.toBeInTheDocument();
  });

  it('shows the provider passage alone as unverified and never invents a source revision', async () => {
    const url = 'https://example.invalid/policy';
    showTrace({
      ...run, run, claims: [{ ...linkedClaim, support: { status: 'insufficient', citation_ids: ['c1'] } }],
      citations: [citation], quality_decisions: [
        { ...run, decision_type: 'convergence', status: 'abstain', terminal: true, rationale: 'No verification.' },
      ],
      evidence_sources: [{
        ...policy, source_type: 'web_search', locator: { url },
        snippet: policy.title + '\n' + url + '\nExample only.\n  More.',
      }],
    });
    expect(await screen.findByText('No verification.')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('tab', { name: 'Evidence' }));
    const claim = within(screen.getByRole('article', { name: 'Claim 1' }));
    expect(claim.getByRole('blockquote').textContent).toBe('Example only.\n  More.');
    expect(claim.getByText(/not independently verified/i)).toBeInTheDocument();
    expect(claim.getByText('Revision unavailable')).toBeInTheDocument();
  });

  it.each([
    ['different claim', { ...citation, claim_id: 'other' }, [policy]],
    ['different source', { ...citation, source_id: 'other' }, [policy]],
    ['bad offset', { ...citation, answer_span_start: citation.answer_span_start + 1 }, [policy]],
    ['duplicate evidence', citation, [policy, { ...policy, snippet: 'Wrong.' }]],
  ])('does not attach a citation with %s', async (_, candidate, sources) => {
    showTrace({
      ...run, run, claims: [{ ...linkedClaim, support: { status: 'insufficient', citation_ids: ['c1'] } }],
      citations: [candidate], evidence_sources: sources,
    });
    fireEvent.click(await screen.findByRole('tab', { name: 'Evidence' }));
    const claim = within(screen.getByRole('article', { name: 'Claim 1' }));
    expect(claim.getByText(/citation unavailable/i)).toBeInTheDocument();
    expect(claim.queryByRole('blockquote')).not.toBeInTheDocument();
  });

  it('exposes the full public workflow with skipped and failed reasons and no invented counters', async () => {
    const steps = Array.from({ length: 12 }, (_, i) => ({
      step: i + 1, step_id: 'task-' + i, name: 'Check ' + (i + 1),
      status: i < 4 ? 'executed' : i === 4 ? 'failed' : 'skipped',
      reason: i < 4 ? 'Recorded.' : i === 4 ? 'Evidence disagreed.' : 'Previous check failed.',
    }));
    showTrace({ ...run, run, stages: [{ ...run, stage_id: 'stage', name: 'Refinement', outputs: {
      refinement: {
        schema_version: 'dle.canonical-refinement-result.v1', registry_version: 'v1', status: 'failed',
        rewrite_authorized: false, step_count: 12, blocked_by_step: 'task-4', steps,
      },
    } }] });
    const list = await screen.findByRole('list', { name: 'Canonical refinement steps' });
    const items = within(list).getAllByRole('listitem');
    expect(items).toHaveLength(12);
    expect(items[4]).toHaveTextContent('failed');
    expect(items[4]).toHaveTextContent('Evidence disagreed.');
    expect(items[11]).toHaveTextContent('skipped');
    expect(items[11]).toHaveTextContent('Previous check failed.');
    expect(list).not.toHaveTextContent('Findings: 0');
    expect(list).not.toHaveTextContent('Executed KAs: None');
    expect(screen.getByText('Provider subcalls').parentElement).toHaveTextContent('Not recorded');
    expect(screen.queryByText(/"schema_version"/)).not.toBeInTheDocument();
  });

  it('recovers from a failure and navigates labeled tab panels with arrow keys, Home and End', async () => {
    getBundleMock.mockRejectedValueOnce(new Error('Temporarily unavailable.'));
    showTrace(conflict);
    expect(await screen.findByRole('alert')).toHaveTextContent('Temporarily unavailable.');
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    let current = await screen.findByRole('tab', { name: 'Stages' });
    current.focus();
    for (const [key, name] of [['ArrowRight', 'Evidence'], ['End', 'Coordinates'], ['ArrowRight', 'Stages'],
      ['ArrowLeft', 'Coordinates'], ['Home', 'Stages']]) {
      fireEvent.keyDown(current, { key });
      current = screen.getByRole('tab', { name, selected: true });
      expect(current).toHaveFocus();
      expect(screen.getByRole('tabpanel', { name })).toHaveAttribute('tabindex', '0');
    }
    expect(getBundleMock).toHaveBeenCalledTimes(2);
  });

  it('rejects wrong-run details and exports, then retries successfully', async () => {
    showTrace({ ...conflict, citations: [{ ...citation, run_id: 'other' }] });
    expect(await screen.findByRole('alert')).toHaveTextContent(/requested run/i);
    expect(screen.queryByText('Conflicting instructions.')).not.toBeInTheDocument();
    getBundleMock.mockResolvedValueOnce(conflict);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    const download = await screen.findByRole('button', { name: 'Download Trace' });
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test-trace');
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
      exportMock.mockResolvedValueOnce({ bundle: { run: { run_id: 'other' } } });
      fireEvent.click(download);
      expect(await screen.findByRole('alert')).toHaveTextContent(/export unavailable/i);
      expect(click).not.toHaveBeenCalled();
      exportMock.mockResolvedValueOnce(JSON.stringify({ bundle: { run }, manifest: {} }));
      await act(async () => fireEvent.click(download));
      expect(click).toHaveBeenCalledOnce();
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    } finally {
      create.mockRestore();
      click.mockRestore();
    }
  });

  it('clears previous details and ignores late downloads when navigating to another run', async () => {
    const view = showTrace(conflict);
    let finish!: (value: unknown) => void;
    exportMock.mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }));
    const create = vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:test-trace');
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
      fireEvent.click(await screen.findByRole('button', { name: 'Download Trace' }));
      searchParamGetMock.mockReturnValue('next-run');
      getBundleMock.mockResolvedValueOnce({ run_id: 'next-run', status: 'completed' });
      view.rerender(<TraceDetailPage />);
      expect(screen.queryByText('Conflicting instructions.')).not.toBeInTheDocument();
      await act(async () => finish({ bundle: { run } }));
      expect(await screen.findByText('next-run')).toBeInTheDocument();
      expect(click).not.toHaveBeenCalled();
    } finally {
      create.mockRestore();
      click.mockRestore();
    }
  });

  it('does not report zero claims or infer an uncited relationship from an incomplete legacy bundle', async () => {
    showTrace({
      ...run, run, evidence: [policy],
      claims: [{ ...linkedClaim, support: { status: 'contradicted', evidence_ids: ['e1'] } }],
      validators: [{ ...run, validator_type: 'claim_support', claim_id: 'claim-1', outputs: {
        relationships: [{ evidence_id: 'other', source_id: 'policy', relationship: 'supports' }],
      } }],
    });
    fireEvent.click(await screen.findByRole('tab', { name: 'Evidence' }));
    const claim = within(screen.getByRole('article', { name: 'Claim 1' }));
    expect(claim.getByRole('blockquote').textContent).toBe(policy.snippet);
    expect(claim.getByText('Linked passage')).toBeInTheDocument();
    expect(claim.queryByText('Supports')).not.toBeInTheDocument();
    expect(claim.queryByText('Uncited')).not.toBeInTheDocument();
    expect(screen.queryByText(/claims: 0/i)).not.toBeInTheDocument();
  });
});
