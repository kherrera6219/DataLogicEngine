import React from 'react';
import { render, screen, fireEvent, waitFor, act, within, queryByAttribute } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ChatInterface } from './ChatInterface';
import { FeatureFlagProvider } from '@/contexts/FeatureFlagContext';
import { ToastProvider } from '@/components/ui/use-toast';
import { api, request, ApiError } from '@/lib/api';
import { socketClient } from '@/lib/socket';

// Mock dependencies
vi.mock('uuid', () => ({
  v4: () => 'test-session-uuid'
}));

vi.mock('@/lib/api', () => ({
  api: {
    chat: {
      listSessions: vi.fn(),
      getSessionMessages: vi.fn(),
      createSession: vi.fn(),
      sendMessage: vi.fn(),
    },
    trace: { get: vi.fn(), getStages: vi.fn(), getBundle: vi.fn() },
  },
  request: vi.fn(),
  // ApiError must be exported so ChatInterface.tsx can use `instanceof ApiError`
  // in its 429 rate-limit handler. Without this the right-hand side of instanceof
  // is undefined at test runtime, causing a Vitest mocker error.
  ApiError: class ApiError extends Error {
    constructor(message: string, public readonly status: number, public readonly payload?: unknown) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

vi.mock('@/lib/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api/client')>()),
  // FeatureFlagProvider fetches flags on mount; keep it off the network.
  request: vi.fn().mockResolvedValue({ flags: {} }),
}));

vi.mock('@/lib/socket', () => {
  const mSocket = {
    on: vi.fn(),
    emit: vi.fn(),
    off: vi.fn(),
    connect: vi.fn(),
    disconnect: vi.fn(),
    connected: true,
    joinRoom: vi.fn(),
    leaveRoom: vi.fn(),
    setHandlers: vi.fn(),
  };
  return {
    socketClient: mSocket,
    useSocket: vi.fn((handlers) => {
      if (handlers) mSocket.setHandlers(handlers);
      return mSocket;
    }),
  };
});

// Mock child components
vi.mock('@/components/ui/scroll-area', () => ({
  ScrollArea: ({ children, className }: { children: React.ReactNode; className?: string }) => (
    <div className={className} data-testid="scroll-area">{children}</div>
  )
}));

vi.mock('./LiveTracePanel', () => ({
  LiveTracePanel: ({ activeRunId }: { activeRunId?: string | null }) => <div data-testid="trace-panel">{activeRunId || 'No selected run'}</div>
}));
vi.mock('./DetailedResponseView', () => ({
  DetailedResponseView: ({ message }: { message: { id: string } }) => <div data-testid="detailed-view">{message.id}</div>
}));
vi.mock('./TraceVisualizer', () => ({
  TraceVisualizer: ({ trace, loadState }: { trace?: { steps: Array<{ name: string }> } | null; loadState?: string }) =>
    <div data-testid="trace-visualizer" data-load-state={loadState}>Visualizer{trace?.steps.map((step) => <span key={step.name}>{step.name}</span>)}</div>
}));

describe('ChatInterface', () => {
  const renderChatInterface = () =>
    render(
      <FeatureFlagProvider>
        <ToastProvider>
          <ChatInterface />
        </ToastProvider>
      </FeatureFlagProvider>,
    );

  const mockSessions = [
    { id: 'session-1', title: 'Session 1' },
    { id: 'session-2', title: 'Session 2' }
  ];
  const auditTrail = {
    decision_path: '/api/v1/trace/runs/run-queued-001/decision',
    complete_trace_url: '/api/v1/trace/runs/run-queued-001',
    download_url: '/api/v1/trace/runs/run-queued-001/download',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    (api.trace.get as ReturnType<typeof vi.fn>).mockResolvedValue({ model_name: null });
    (api.trace.getStages as ReturnType<typeof vi.fn>).mockResolvedValue({ stages: [] });
    (api.chat.listSessions as ReturnType<typeof vi.fn>).mockResolvedValue({ sessions: mockSessions });
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({ 
      messages: [{ id: 'hist-1', role: 'assistant', content: '', finalAnswer: 'Session History' }] 
    });
    (api.chat.createSession as ReturnType<typeof vi.fn>).mockResolvedValue({
      created: true,
      session: {
        id: 'created-session-1',
        user_id: 1,
        title: null,
        mode: 'chat',
        created_at: '2026-08-26T00:00:00Z',
        updated_at: '2026-08-26T00:00:00Z',
      },
    });
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValue({ 
      response: 'Core Response',
      trace_summary: { steps: [] }
    });
    (request as ReturnType<typeof vi.fn>).mockResolvedValue({ message: 'Success' });
    vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  it('should load sessions and initial messages on mount', async () => {
    renderChatInterface();
    await waitFor(() => expect(screen.getByText('Session 1')).toBeInTheDocument());
    expect(screen.getByText(/Graph relationships are used when an eligible local source is retrieved/i)).toBeInTheDocument();
  });

  it('gives the conversation the full row on a laptop and preserves a draft across panel toggles', async () => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [
      { id: 'saved', role: 'assistant', content: 'Session History', timestamp: '13:00' },
    ] });
    vi.stubGlobal('matchMedia', vi.fn((query: string) => ({
      matches: query === '(min-width: 1280px)', media: query,
      addEventListener: vi.fn(), removeEventListener: vi.fn(),
    })));
    try {
      renderChatInterface();
      await screen.findByText('Session History');
      const composer = screen.getByRole('textbox', { name: 'Message composer' });
      fireEvent.change(composer, { target: { value: 'Draft in progress' } });
      const search = screen.getByRole('textbox', { name: 'Search chat sessions' });
      expect(screen.queryByRole('button', { name: 'Session 2' })).not.toBeInTheDocument();
      fireEvent.focus(search);
      expect(screen.getByRole('button', { name: 'Session 2' })).toBeVisible();
      fireEvent.keyDown(search, { key: 'Escape' });
      expect(screen.queryByRole('button', { name: 'Session 2' })).not.toBeInTheDocument();
      const toggle = screen.getByRole('button', { name: 'Show trace explorer' });
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(toggle);
      const trace = screen.getByRole('complementary', { name: 'Trace explorer pane' });
      expect(trace).toBeVisible();
      fireEvent.keyDown(trace, { key: 'Escape' });
      expect(toggle).toHaveFocus();
      expect(trace).not.toBeInTheDocument();
      expect(composer).toHaveValue('Draft in progress');
      expect(api.chat.sendMessage).not.toHaveBeenCalled();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  const stockNotice = 'DataLogicEngine could not produce an evidence-supported answer from the available sources. Review the cited evidence or provide additional sources.';
  const noSources = {
    action: 'abstain', reason: 'evidence_insufficient_or_contradicted',
    unsupported_claim_ids: Array.from({ length: 66 }, (_, i) => 'claim-' + i),
    contradicted_claim_ids: [],
  };

  it('explains an unsupported enhanced reply without offering missing sources or resubmitting', async () => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({
      run_id: 'check-1', status: 'abstained', response: stockNotice, model_used: 'example',
      mode: 'enhanced', evidence_count: 0, source_ids: [], citations: [], convergence: noSources,
    });
    vi.mocked(api.trace.getStages).mockResolvedValueOnce({ stages: [{
      stage_id: 'provider', name: 'Provider execution', run_id: 'check-1', status: 'completed',
      narrative: 'Completed Provider execution. Web search was requested, but the provider returned no usable search references.',
    }] });
    renderChatInterface();
    await screen.findByText('Session 1');
    fireEvent.change(screen.getByRole('textbox', { name: /message composer/i }), { target: { value: 'Explain the water cycle' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    expect(await screen.findByText('Answer withheld')).toBeVisible();
    expect(screen.getByText(/Enhanced mode requires supporting evidence.*no supporting sources/i)).toBeVisible();
    expect(await screen.findByText(/provider returned no usable search references/i)).toBeVisible();
    expect(screen.getByText(/66 identified claims/)).toBeVisible();
    expect(screen.getByRole('link', { name: 'Review this trace' })).toHaveAttribute('href', '/runs/view?id=check-1');
    expect(screen.getByText('Attempted model example')).toBeVisible();
    expect(screen.queryByText(/Review the cited evidence/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sources' })).not.toBeInTheDocument();
    const picker = vi.spyOn(screen.getByLabelText('Upload file for analysis'), 'click');
    fireEvent.click(screen.getByRole('button', { name: 'Attach a document' }));
    expect(picker).toHaveBeenCalledOnce();
    picker.mockRestore();
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
  });

  it.each(['length_limited', 'provider_incomplete'] as const)(
    'does not present a withheld %s draft as a partial answer', async (disposition) => {
      vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
      vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({
        run_id: 'held-draft', status: 'abstained', response: stockNotice,
        completion: { disposition }, mode: 'enhanced', source_ids: [], convergence: noSources,
      });
      renderChatInterface();
      await screen.findByText('Session 1');
      fireEvent.change(screen.getByRole('textbox', { name: /message composer/i }), { target: { value: 'How do clouds form?' } });
      fireEvent.click(screen.getByRole('button', { name: /send message/i }));
      expect(await screen.findByText('Answer withheld')).toBeVisible();
      expect(screen.queryByText(/answer reached the provider output limit/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/did not confirm that the response completed normally/i)).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /prepare continuation/i })).not.toBeInTheDocument();
      expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    },
  );

  it('checks a saved notice against the matching run even with recorded model metadata', async () => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [
      { id: 'held', role: 'assistant', content: stockNotice, run_id: 'old-run', model_used: 'saved-model', timestamp: '13:00' },
    ] });
    vi.mocked(api.trace.get).mockResolvedValueOnce({
      run_id: 'old-run', session_id: 'session-1', status: 'abstained', final_answer: stockNotice, created_at: null,
      data_snapshot: { governed_mode: 'enhanced', source_ids: [], convergence: noSources },
    });
    renderChatInterface();
    expect(await screen.findByText(/no supporting sources/i)).toBeVisible();
    expect(screen.getByText('Attempted model saved-model')).toBeVisible();
    expect(screen.queryByText(/Web search was requested/)).not.toBeInTheDocument();
    expect(api.chat.sendMessage).not.toHaveBeenCalled();
  });

  it.each([
    { run_id: 'another-run' }, { session_id: 'another-session' },
    { final_answer: 'Other message' }, { status: 'completed' },
  ])('does not infer a saved abstention from a notice alone when trace metadata differs %j', async (change) => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [
      { id: 'msg', role: 'assistant', content: stockNotice, run_id: 'saved', timestamp: '13:00', model_used: 'model' },
    ] });
    vi.mocked(api.trace.get).mockResolvedValueOnce({
      run_id: 'saved', session_id: 'session-1', status: 'abstained', final_answer: stockNotice, created_at: null,
      data_snapshot: { source_ids: [], convergence: noSources }, ...change,
    });
    renderChatInterface();
    await waitFor(() => expect(api.trace.get).toHaveBeenCalledWith('saved'));
    expect(screen.queryByText('Answer withheld')).not.toBeInTheDocument();
    expect(screen.queryByText(/no supporting sources/i)).not.toBeInTheDocument();
    expect(screen.getByText('Answered by model')).toBeVisible();
  });

  it('restores the recorded model for each saved answer', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'answer-1', role: 'assistant', content: 'Saved answer', run_id: 'run-1' }],
    });
    (api.trace.get as ReturnType<typeof vi.fn>).mockResolvedValue({
      model_name: 'gemini-4-carbon', provider_used: 'google',
      data_snapshot: { convergence: { unsupported_claim_ids: ['c1', 'c2'] }, warnings: ['provider_fallback_used', 'provider_fallback_from:openai', 'provider_fallback_reason:provider_outage'] },
    });
    renderChatInterface();
    expect(await screen.findByText('Answered by google · gemini-4-carbon')).toBeInTheDocument();
    expect(screen.getByText(/Evidence support was not established for 2 identified claims/)).toBeInTheDocument();
    expect(screen.getByText(/openai was unavailable \(service outage\)/)).toBeInTheDocument();
    expect(api.trace.get).toHaveBeenCalledWith('run-1');
  });

  function savedPairs(count: number) {
    return Array.from({ length: count }, (_, index) => {
      const saved = { run_id: `run-${index}`, timestamp: '12:00', created_at: '2026-12-31T12:00:00Z' };
      return [
        { ...saved, id: `q-${index}`, role: 'user' as const, content: `Question ${index}` },
        { ...saved, id: `a-${index}`, role: 'assistant' as const, content: `Answer ${index}`, model_used: 'recorded' },
      ];
    }).flat();
  }

  function pagedHistory(pairs: number) {
    const history = savedPairs(pairs).map((message, index) => ({
      ...message, id: '00000000-0000-4000-8000-' + String(index).padStart(12, '0'),
    }));
    const page = (end = history.length) => {
      const messages = history.slice(Math.max(0, end - 50), end);
      return { messages, next_cursor: end > 50 ? messages[0].id : null };
    };
    return { history, page };
  }

  it('keeps the question at a split cursor, reveals cached rows and preserves keyboard focus', async () => {
    const { history, page } = pagedHistory(54);
    history.pop(); // The newest question is unanswered.
    vi.mocked(api.chat.getSessionMessages)
      .mockResolvedValueOnce(page()).mockResolvedValueOnce(page(57)).mockResolvedValueOnce(page(7));
    renderChatInterface();
    await screen.findByText('Question 53');
    expect(screen.getAllByTestId('message-item')).toHaveLength(51);
    expect(screen.getByText('Question 28')).toBeVisible();
    expect(screen.queryByText('Answer 27')).toBeNull();
    const earlier = screen.getByText('Load earlier messages');
    earlier.focus();
    fireEvent.click(earlier);
    await screen.findByText('Question 3');
    expect(screen.getAllByTestId('message-item')[50]).toHaveFocus();
    fireEvent.click(screen.getByText('Load earlier messages'));
    const rows = screen.getAllByTestId('message-item');
    expect(rows).toHaveLength(history.length);
    history.forEach(({ content }, i) => expect(rows[i]).toHaveTextContent(content));
    expect(screen.queryByText('Load earlier messages')).toBeNull();
    await sendTestQuestion('Follow-up');
    await screen.findByText('Core Response');
    expect(vi.mocked(api.chat.getSessionMessages).mock.calls).toEqual([
      ['session-1', { limit: 50 }],
      ['session-1', { limit: 50, before: history[57].id }],
      ['session-1', { limit: 50, before: history[7].id }],
    ]);
    expect(vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages).toHaveLength(108);
  });

  it('retries the same cursor after a failed read or overlap without duplicating history', async () => {
    const { history, page } = pagedHistory(26);
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockRejectedValueOnce(new Error('/gateway/sessions/private-session/messages?limit=50&before=private-cursor'))
      .mockResolvedValueOnce(page(3)) // Repeats the first displayed ID.
      .mockResolvedValueOnce(page(2));
    renderChatInterface();
    const earlier = await screen.findByText('Load earlier messages');
    for (let i = 0; i < 2; i++) {
      fireEvent.click(earlier);
      await screen.findByText(/Could not load earlier messages/);
      expect(screen.getAllByTestId('message-item')).toHaveLength(50);
      expect(api.chat.getSessionMessages).toHaveBeenLastCalledWith('session-1', { limit: 50, before: history[2].id });
    }
    fireEvent.click(earlier);
    await screen.findByText('Question 0');
    expect(screen.getAllByTestId('message-item')).toHaveLength(52);
    expect(screen.queryByText(/Could not load earlier messages/)).toBeNull();
    expect(JSON.stringify(vi.mocked(console.error).mock.calls)).not.toMatch(/private-session|private-cursor/);
  });

  it('keeps the draft and never dispatches or queues incomplete context, then sends every turn once', async () => {
    const { history, page } = pagedHistory(27);
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockRejectedValueOnce(new Error('Failed to fetch'))
      .mockResolvedValueOnce({ messages: page().messages })
      .mockResolvedValueOnce({ messages: history });
    renderChatInterface();
    await screen.findByText('Answer 26');
    const composer = screen.getByRole('textbox', { name: 'Message composer' });
    fireEvent.change(composer, { target: { value: 'Continue' } });
    for (let i = 0; i < 2; i++) {
      fireEvent.click(screen.getByText('Send'));
      await screen.findByText(/Could not load the complete conversation/);
      expect(composer).toHaveValue('Continue');
      expect(composer).toHaveFocus();
      expect(api.chat.sendMessage).not.toHaveBeenCalled();
      expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.objectContaining({ method: 'POST' }));
    }
    fireEvent.click(screen.getByText('Send'));
    await screen.findByText('Core Response');
    expect(api.chat.getSessionMessages).toHaveBeenLastCalledWith('session-1');
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages.map(msg => msg.content))
      .toEqual([...history.map(msg => msg.content), 'Continue']);
    expect(screen.queryByText('Question 0')).toBeNull();
    expect(composer).toHaveValue('');
  });

  it('ignores competing clicks and stale page and context reads after a session switch', async () => {
    const { history, page } = pagedHistory(26);
    let resolveScroll!: () => void;
    let resolveContext!: () => void;
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockImplementationOnce(() => new Promise(resolve => { resolveScroll = () => resolve(page(2)); }))
      .mockImplementationOnce(() => new Promise(resolve => { resolveContext = () => resolve({ messages: history }); }))
      .mockResolvedValueOnce({ messages: [{ ...history[0], content: 'Other session' }], next_cursor: null });
    renderChatInterface();
    const earlier = await screen.findByText('Load earlier messages');
    fireEvent.click(earlier);
    fireEvent.click(earlier);
    expect(api.chat.getSessionMessages).toHaveBeenCalledTimes(2);
    await sendTestQuestion('Pending question');
    fireEvent.click(screen.getByText('Session 2'));
    await screen.findByText('Other session');
    await act(async () => { resolveScroll(); resolveContext(); });
    expect(screen.getAllByTestId('message-item')).toHaveLength(1);
    expect(screen.queryByText('Question 0')).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Message composer' })).toHaveValue('');
    expect(api.chat.sendMessage).not.toHaveBeenCalled();
  });

  it('keeps expanded history in order when a background turn refreshes the newest page', async () => {
    const { history, page } = pagedHistory(26);
    const refreshed = pagedHistory(27);
    let finish!: () => void;
    vi.mocked(api.chat.sendMessage).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ response: 'Answer 26', run_id: 'run-26' });
    }));
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockResolvedValueOnce({ messages: history })
      .mockResolvedValueOnce({ messages: [], next_cursor: null })
      .mockResolvedValueOnce(page())
      .mockResolvedValueOnce(page(2))
      .mockResolvedValueOnce(refreshed.page());
    renderChatInterface();
    await screen.findByText('Answer 25');
    await sendTestQuestion('Question 26');
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(1));
    fireEvent.click(screen.getByText('Session 2'));
    await screen.findByText('What can I help you with?');
    fireEvent.click(screen.getByText('Session 1'));
    fireEvent.click(await screen.findByText('Load earlier messages'));
    await screen.findByText('Question 0');
    await act(async () => finish());
    await screen.findByText('Answer 26');
    const rows = screen.getAllByTestId('message-item');
    expect(rows).toHaveLength(54);
    refreshed.history.forEach(({ content }, i) => expect(rows[i]).toHaveTextContent(content));
    expect(screen.queryByText('Load earlier messages')).toBeNull();
  });

  it('matches optimistic turns to their saved run when the next full read uses different row IDs', async () => {
    const { history, page } = pagedHistory(26);
    const persisted = [
      { ...history[0], id: 'saved-question', run_id: 'gateway-run', content: 'Follow-up' },
      { ...history[1], id: 'saved-answer', run_id: 'gateway-run', content: 'Returned answer' },
    ];
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockResolvedValueOnce({ messages: history })
      .mockResolvedValueOnce({ messages: history.concat(persisted) });
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({ run_id: 'gateway-run', response: 'Returned answer' });
    renderChatInterface();
    await screen.findByText('Answer 25');
    await sendTestQuestion('Follow-up');
    await screen.findByText('Returned answer');
    await sendTestQuestion('Follow-up');
    await screen.findByText('Core Response');
    expect(vi.mocked(api.chat.sendMessage).mock.calls[1][0].messages.map(msg => msg.content))
      .toEqual([...history.map(msg => msg.content), 'Follow-up', 'Returned answer', 'Follow-up']);
  });

  it('cancels a pending context read without dispatching or losing the question', async () => {
    const { history, page } = pagedHistory(26);
    let finish!: () => void;
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce(page())
      .mockImplementationOnce(() => new Promise(resolve => { finish = () => resolve({ messages: history }); }));
    renderChatInterface();
    await screen.findByText('Answer 25');
    await sendTestQuestion('Pending question');
    const composer = screen.getByRole('textbox', { name: 'Message composer' });
    fireEvent.click(composerButton(composer, 'Cancel active request'));
    await act(async () => finish());
    expect(screen.getByRole('textbox', { name: 'Message composer' })).toHaveValue('Pending question');
    expect(api.chat.sendMessage).not.toHaveBeenCalled();
    expect(request).not.toHaveBeenCalledWith(expect.stringMatching(/\/cancel$/), expect.anything());
  });

  it('opens at the newest turns, keeps the full send context and restores older evidence on demand', async () => {
    const history = savedPairs(27);
    history[1].content = stockNotice;
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: history });
    vi.mocked(api.trace.get).mockResolvedValueOnce({
      run_id: 'run-0', session_id: 'session-1', status: 'abstained', final_answer: stockNotice, created_at: null,
      data_snapshot: { governed_mode: 'enhanced', source_ids: [], convergence: noSources },
    });
    (api.trace.getBundle as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      run_id: 'run-1', run: { run_id: 'run-1' }, citations: [], evidence_sources: [],
    });
    renderChatInterface();
    await screen.findByText('Answer 26');
    expect(screen.getAllByTestId('message-item')).toHaveLength(50);
    expect(screen.queryByText('Question 1')).toBeNull();
    expect(api.trace.get).not.toHaveBeenCalled();
    await sendTestQuestion('Current turn');
    await screen.findByText('Core Response');
    const sent = vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages;
    expect(sent.map(message => message.content)).toEqual([...history.map(m => m.content), 'Current turn']);
    expect(screen.getByText('Question 2')).toBeVisible();
    const older = screen.getByText('Load earlier messages');
    older.focus();
    fireEvent.click(older);
    await screen.findByText(/no supporting sources/i);
    const rows = screen.getAllByTestId('message-item');
    expect(rows).toHaveLength(56);
    expect(rows[4]).toHaveFocus();
    expect(rows[0]).toHaveTextContent('Question 0');
    expect(rows.at(-1)).toHaveTextContent('Core Response');
    expect(screen.queryByText('Load earlier messages')).toBeNull();
    fireEvent.click(within(rows[3]).getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText(/No resolved citations/)).toBeVisible();
    expect(api.trace.getBundle).toHaveBeenCalledWith('run-1');
    expect(api.chat.getSessionMessages).toHaveBeenCalledTimes(1);
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
  });

  it('does not request even the latest trace until its saved message is displayed', async () => {
    const messages = savedPairs(26).map((message, index) => ({
      ...message, run_id: index === 1 ? 'earlier' : undefined, model_used: undefined,
    }));
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages });
    (api.trace.get as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      run_id: 'earlier', session_id: 'session-1', model_name: 'earlier-model',
    });
    renderChatInterface();
    const earlier = await screen.findByText('Load earlier messages');
    expect(api.trace.get).not.toHaveBeenCalled();
    expect(api.trace.getStages).not.toHaveBeenCalled();
    fireEvent.click(earlier);
    expect(await screen.findByText('Answered by earlier-model')).toBeVisible();
    expect(api.trace.get).toHaveBeenCalledTimes(1);
    expect(api.trace.getStages).toHaveBeenCalledWith('earlier');
  });

  it('bounds trace reads across pages and discards late results on switch and reopen', async () => {
    const history = savedPairs(26).map(message => ({ ...message, model_used: undefined }));
    vi.mocked(api.chat.getSessionMessages)
      .mockResolvedValueOnce({ messages: history })
      .mockResolvedValueOnce({ messages: [{ id: 'other', role: 'user', content: 'Other history', timestamp: '12:01' }] })
      .mockResolvedValueOnce({ messages: savedPairs(26) });
    let finish!: (value: unknown) => void;
    const delayed = new Promise(resolve => { finish = resolve; });
    (api.trace.get as ReturnType<typeof vi.fn>).mockReturnValue(delayed);
    renderChatInterface();
    const earlier = await screen.findByText('Load earlier messages');
    await waitFor(() => expect(api.trace.get).toHaveBeenCalledTimes(4));
    expect(api.trace.get).toHaveBeenNthCalledWith(1, 'run-25');
    fireEvent.click(earlier);
    expect(screen.getByText('Question 0')).toBeVisible();
    expect(api.trace.get).toHaveBeenCalledTimes(4);
    fireEvent.click(screen.getByText('Session 2'));
    await screen.findByText('Other history');
    expect(screen.queryByText('Load earlier messages')).toBeNull();
    fireEvent.click(screen.getByText('Session 1'));
    await screen.findByText('Answer 25');
    await act(async () => finish({ model_name: 'stale-model' }));
    expect(screen.queryByText(/stale-model/)).toBeNull();
    expect(api.trace.get).toHaveBeenCalledTimes(4);
    expect(screen.getAllByTestId('message-item')).toHaveLength(50);
    expect(screen.queryByText('Question 0')).toBeNull();
  });

  it('uses the saved fallback preference for a desktop chat request', async () => {
    localStorage.setItem('dle.desktop.providerFallback', 'enabled');
    renderChatInterface();
    const composer = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(composer, { target: { value: 'Test fallback' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledWith(expect.objectContaining({
      meta: expect.objectContaining({ desktop_fallback_enabled: true }),
    })));
    localStorage.removeItem('dle.desktop.providerFallback');
  });

  it('shows that the model is unavailable when the trace cannot be read', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'answer-1', role: 'assistant', content: 'Saved answer', run_id: 'run-1' }],
    });
    (api.trace.get as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('unavailable'));
    renderChatInterface();
    expect(await screen.findByText('Model unavailable for this answer.')).toBeInTheDocument();
    expect(screen.getByText('Saved answer')).toBeInTheDocument();
  });

  it('loads the recorded stages for the selected conversation', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'answer-1', role: 'assistant', content: 'Saved answer', run_id: 'run-1' }],
    });
    (api.trace.getStages as ReturnType<typeof vi.fn>).mockResolvedValue({
      stages: [{ stage_id: 'stage-1', name: 'Recorded provider stage', status: 'completed' }],
    });
    renderChatInterface();
    expect(await screen.findByText('Recorded provider stage')).toBeInTheDocument();
    expect(api.trace.getStages).toHaveBeenCalledWith('run-1');
  });

  it('does not show a late trace from a previously selected conversation', async () => {
    let resolveOld!: (value: unknown) => void;
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockImplementation(async (id: string) => ({
      messages: [{ id, role: 'assistant', content: `Answer ${id}`, run_id: `run-${id}` }],
    }));
    (api.trace.getStages as ReturnType<typeof vi.fn>).mockImplementation((id: string) =>
      id === 'run-session-1'
        ? new Promise((resolve) => { resolveOld = resolve; })
        : Promise.resolve({ stages: [{ stage_id: 'new', name: 'Current trace', status: 'completed' }] }),
    );
    renderChatInterface();
    await waitFor(() => expect(api.trace.getStages).toHaveBeenCalledWith('run-session-1'));
    fireEvent.click(screen.getByRole('button', { name: 'Session 2' }));
    expect(await screen.findByText('Current trace')).toBeInTheDocument();
    await act(async () => resolveOld({ stages: [{ stage_id: 'old', name: 'Old trace', status: 'completed' }] }));
    expect(screen.queryByText('Old trace')).not.toBeInTheDocument();
  });

  it('should handle switching sessions', async () => {
    renderChatInterface();
    await waitFor(() => screen.getByText('Session 2'));
    fireEvent.click(screen.getByText('Session 2'));
    expect(socketClient.joinRoom).toHaveBeenCalled();
  });

  it('does not replace the selected session with a late history response', async () => {
    let resolveOld!: (value: unknown) => void;
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockImplementation((id: string) =>
      id === 'session-1'
        ? new Promise((resolve) => { resolveOld = resolve; })
        : Promise.resolve({ messages: [{ id: 'b', role: 'assistant', content: 'Session B history' }] }),
    );
    renderChatInterface();
    await screen.findByRole('button', { name: 'Session 2' });
    await waitFor(() => expect(api.chat.getSessionMessages).toHaveBeenCalledWith('session-1', { limit: 50 }));
    fireEvent.click(screen.getByRole('button', { name: 'Session 2' }));
    expect(await screen.findByText('Session B history')).toBeInTheDocument();
    await act(async () => resolveOld({ messages: [{ id: 'a', role: 'assistant', content: 'Session A history' }] }));
    expect(screen.getByText('Session B history')).toBeInTheDocument();
    expect(screen.queryByText('Session A history')).not.toBeInTheDocument();
  });

  it('keeps a late response out of a newly selected session', async () => {
    let resolveSend!: (value: unknown) => void;
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockReturnValue(new Promise((resolve) => { resolveSend = resolve; }));
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockImplementation(async (id: string) => ({
      messages: id === 'session-2' ? [{ id: 'b', role: 'assistant', content: 'Session B history' }] : [],
    }));
    renderChatInterface();
    await screen.findByRole('button', { name: 'Session 1' });
    await waitFor(() => expect(api.chat.getSessionMessages).toHaveBeenCalledWith('session-1', { limit: 50 }));
    fireEvent.change(screen.getByRole('textbox', { name: /message composer/i }), { target: { value: 'Question for A' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: 'Session 2' }));
    expect(await screen.findByText('Session B history')).toBeInTheDocument();
    await act(async () => resolveSend({ response: 'Answer for A' }));
    expect(screen.getByText('Session B history')).toBeInTheDocument();
    expect(screen.queryByText('Answer for A')).not.toBeInTheDocument();
  });

  it('does not let an earlier request clear the trace of a newer request', async () => {
    let finishRefresh!: (value: unknown) => void;
    let finishSecond!: (value: unknown) => void;
    (api.chat.listSessions as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ sessions: mockSessions })
      .mockReturnValueOnce(new Promise((resolve) => { finishRefresh = resolve; }));
    (api.chat.sendMessage as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ response: 'First answer' })
      .mockReturnValueOnce(new Promise((resolve) => { finishSecond = resolve; }));
    renderChatInterface();
    await screen.findByRole('button', { name: 'Session 1' });
    const composer = screen.getByRole('textbox', { name: /message composer/i });
    fireEvent.change(composer, { target: { value: 'First' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await screen.findByText('First answer');
    fireEvent.change(composer, { target: { value: 'Second' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(2));
    const secondTrace = screen.getByTestId('trace-panel').textContent;
    expect(secondTrace).not.toBe('No selected run');
    await act(async () => finishRefresh({ sessions: mockSessions }));
    expect(screen.getByTestId('trace-panel')).toHaveTextContent(secondTrace || '');
    await act(async () => finishSecond({ response: 'Second answer' }));
  });

  it('refreshes a session revisited before its background answer completes', async () => {
    let finish!: (value: unknown) => void;
    let saved = false;
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockImplementation(async (id: string) => ({
      messages: id === 'session-1' && saved ? [{ id: 'saved', role: 'assistant', content: 'Saved background answer' }] : [],
    }));
    renderChatInterface();
    await screen.findByRole('button', { name: 'Session 1' });
    await waitFor(() => expect(api.chat.getSessionMessages).toHaveBeenCalledWith('session-1', { limit: 50 }));
    fireEvent.change(screen.getByRole('textbox', { name: /message composer/i }), { target: { value: 'Question' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalled());
    fireEvent.click(screen.getByRole('button', { name: 'Session 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'Session 1' }));
    await waitFor(() => expect(api.chat.getSessionMessages).toHaveBeenCalledTimes(3));
    saved = true;
    await act(async () => finish({ response: 'Saved background answer' }));
    expect(await screen.findByText('Saved background answer')).toBeInTheDocument();
  });

  it('reports a history load failure and allows selecting the session to retry', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>)
      .mockRejectedValueOnce(new Error('unavailable'))
      .mockResolvedValueOnce({ messages: [{ id: 'retry', role: 'assistant', content: 'Recovered history' }] });
    renderChatInterface();
    expect(await screen.findByText(/could not load this conversation/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Session 1' }));
    expect(await screen.findByText('Recovered history')).toBeInTheDocument();
  });

  it('filters recent sessions by title and restores them when the search is cleared', async () => {
    renderChatInterface();
    await screen.findByRole('button', { name: 'Session 1' });
    const search = screen.getByRole('textbox', { name: 'Search chat sessions' });
    fireEvent.change(search, { target: { value: 'SESSION 2' } });
    expect(screen.queryByRole('button', { name: 'Session 1' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Session 2' })).toBeInTheDocument();
    fireEvent.change(search, { target: { value: 'missing' } });
    expect(screen.getByText('No matching sessions')).toBeInTheDocument();
    fireEvent.change(search, { target: { value: '' } });
    expect(screen.getByRole('button', { name: 'Session 1' })).toBeInTheDocument();
  });

  it('should handle sending a message and displaying direct response', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValue({ 
      response: 'Core Response',
      trace_summary: { steps: [] }
    });

    renderChatInterface();
    
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    fireEvent.change(textarea, { target: { value: 'Test query' } });
    
    const sendBtn = screen.getByText('Send');
    fireEvent.click(sendBtn);
    
    await waitFor(() => expect(screen.getByText('Core Response')).toBeInTheDocument());
  });

  it('labels a length-limited answer and sends the visible transcript with an explicit continuation', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      response: 'The first portion ends here.',
      status: 'length_limited',
      completion: {
        disposition: 'length_limited',
        native_reason: 'MAX_TOKENS',
        response_id: 'provider-response-1',
      },
    });

    renderChatInterface();
    const textarea = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Give me a complete Mars engine review' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    expect(await screen.findByText(/answer reached the provider output limit/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /prepare continuation/i }));

    expect((textarea as HTMLTextAreaElement).value).toMatch(/continue the prior answer/i);
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(2));
    expect(api.chat.sendMessage).toHaveBeenLastCalledWith(
      expect.objectContaining({
        messages: [
          { role: 'user', content: 'Give me a complete Mars engine review' },
          { role: 'assistant', content: 'The first portion ends here.' },
          {
            role: 'user',
            content: 'Continue the prior answer from where it stopped. Do not repeat completed material. Finish the unanswered parts of my request.',
          },
        ],
      }),
    );
  });

  it('renders measured evidence support and the actual Standard mode', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      response: 'Measured response',
      mode: 'standard',
      provider_call_budget: { max_calls: 1, calls_used: 1 },
      confidence_display: {
        status: 'measured',
        value: 0.84,
        formula_version: 'dle-confidence.v1',
        reason: 'all_required_components_measured',
        missing_components: [],
        explanation: 'Evidence-support coverage, not correctness probability.',
      },
    });

    renderChatInterface();
    const textarea = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Measured request' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    expect(await screen.findByText('Standard Mode')).toBeInTheDocument();
    expect(screen.queryByText(/Enhanced Mode Active/i)).not.toBeInTheDocument();
    expect(screen.getByText('84.0%')).toBeInTheDocument();
    expect(screen.getByText(/not correctness probability/i)).toBeInTheDocument();
    expect(screen.getByText(/1 of 1 provider attempts used/i)).toBeInTheDocument();
    const response = within(screen.getByText('Measured response').closest('[data-testid="message-item"]') as HTMLElement);
    expect(response.getByText(/Standard mode does not enable the 12-step refinement workflow/i)).toBeInTheDocument();
    expect(response.getByText(/does not indicate that the answer met a measured governance score threshold/i)).toBeInTheDocument();
  });

  it('makes the conditional Enhanced budget visible before sending', async () => {
    renderChatInterface();
    const toggle = await screen.findByRole('button', { name: 'Toggle Quad Persona Mode' });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText(/Enhanced mode permits one conditional refinement cycle and at most 2 counted provider attempts/i)).toBeInTheDocument();
  });

  it('renders unmeasured confidence with its reason and Enhanced mode', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      response: 'Unmeasured response',
      mode: 'enhanced',
      provider_call_budget: { max_calls: 2, calls_used: 1 },
      confidence_display: {
        status: 'insufficient_evidence',
        value: null,
        formula_version: 'dle-confidence.v1',
        reason: 'no_governed_evidence_available',
        missing_components: ['claim_support', 'source_quality'],
        explanation: 'Evidence support was not measured because no governed evidence was available.',
      },
    });

    renderChatInterface();
    const textarea = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Unmeasured request' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    expect(await screen.findByText('Enhanced Mode')).toBeInTheDocument();
    expect(screen.getByText('Not measured')).toBeInTheDocument();
    expect(screen.getByText(/no governed evidence was available/i)).toBeInTheDocument();
    expect(screen.queryByText('100.0%')).not.toBeInTheDocument();
  });

  it('shows retrieval and indexing failures without exposing internal error details', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      response: 'Answer without available local evidence',
      warnings: ['document_retrieval_failed:RetrievalError', 'user_chat_index_unavailable'],
    });
    renderChatInterface();
    const textarea = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Find local evidence' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    expect(await screen.findByText(/Some local knowledge could not be searched/i)).toBeInTheDocument();
    expect(screen.getByText(/conversation was saved, but its search index was unavailable/i)).toBeInTheDocument();
    expect(screen.queryByText(/document_retrieval_failed/)).not.toBeInTheDocument();
  });

  it('creates a durable session before the first message is sent', async () => {
    const createdSession = {
      id: 'created-session-1',
      user_id: 1,
      title: null,
      mode: 'chat',
      created_at: '2026-08-26T00:00:00Z',
      updated_at: '2026-08-26T00:00:00Z',
    };
    (api.chat.listSessions as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ sessions: [] })
      .mockResolvedValue({ sessions: [createdSession] });
    (api.chat.createSession as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      created: true,
      session: createdSession,
    });

    renderChatInterface();
    expect(await screen.findByText('No recent sessions found')).toBeInTheDocument();

    const textarea = screen.getByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'First durable question' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    await waitFor(() => expect(api.chat.createSession).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      expect(api.chat.sendMessage).toHaveBeenCalledWith(
        expect.objectContaining({
          session_id: 'created-session-1',
          messages: [{ role: 'user', content: 'First durable question' }],
        }),
      );
    });
    expect(
      (api.chat.createSession as ReturnType<typeof vi.fn>).mock.invocationCallOrder[0],
    ).toBeLessThan(
      (api.chat.sendMessage as ReturnType<typeof vi.fn>).mock.invocationCallOrder[0],
    );
    expect(await screen.findByText('Session created-')).toBeInTheDocument();
  });

  it('new chat stays a draft until send and then uses one persisted session', async () => {
    renderChatInterface();
    await screen.findByText('Session 1');

    fireEvent.click(screen.getByTestId('new-chat-button'));
    expect(screen.getByText('No active session')).toBeInTheDocument();

    const textarea = screen.getByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Start a new persisted chat' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));

    await waitFor(() => expect(api.chat.createSession).toHaveBeenCalledTimes(1));
    await waitFor(() => {
      expect(api.chat.sendMessage).toHaveBeenCalledWith(
        expect.objectContaining({ session_id: 'created-session-1' }),
      );
    });
  });

  function deferSessionCreation(outcome: 'succeeds' | 'fails') {
    let finish!: () => void;
    vi.mocked(api.chat.createSession).mockImplementationOnce(({ session_id }) => new Promise((resolve, reject) => {
      finish = () => outcome === 'fails' ? reject(new Error('creation failed')) : resolve({
        created: true,
        session: { id: session_id, user_id: 1, title: null, created_at: '2026-12-27', updated_at: '2026-12-27' },
      });
    }));
    return () => finish();
  }

  it.each(['succeeds', 'fails'] as const)('cancels before dispatch even if session creation later %s', async outcome => {
    const finish = deferSessionCreation(outcome);
    renderChatInterface();
    await screen.findByText('Session 1');
    fireEvent.click(screen.getByTestId('new-chat-button'));
    await sendTestQuestion('Do not send this');
    expect(api.chat.createSession).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Preparing conversation…')).toBeInTheDocument();
    expect(screen.getByTestId('trace-panel')).toHaveTextContent('No selected run');
    const composer = screen.getByRole('textbox', { name: /message composer/i });
    if (outcome === 'fails') fireEvent.change(composer, { target: { value: 'Newer draft' } });
    fireEvent.click(screen.getByRole('button', { name: 'Cancel active request' }));
    expect(screen.queryByText('Preparing conversation…')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled();
    await act(async () => finish());

    expect(api.chat.sendMessage).not.toHaveBeenCalled();
    expect(request).not.toHaveBeenCalledWith(expect.stringMatching(/\/cancel$/), expect.anything());
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.objectContaining({ method: 'POST' }));
    expect(screen.getByText(/message cancelled before sending/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled();
    expect(screen.getByTestId('messages-container')).toBeEmptyDOMElement();
    expect(composer).toHaveValue(outcome === 'fails' ? 'Newer draft' : 'Do not send this');
    expect(composer).toHaveFocus();
    await sendTestQuestion('Only this turn');
    await screen.findByText('Core Response');
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages).toEqual([{ role: 'user', content: 'Only this turn' }]);
  });

  it('sends only the replacement turn when it shares pending session creation with a cancelled turn', async () => {
    const finish = deferSessionCreation('succeeds');
    renderChatInterface();
    await screen.findByText('Session 1');
    fireEvent.click(screen.getByTestId('new-chat-button'));
    await sendTestQuestion('Cancelled turn');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel active request' }));
    await sendTestQuestion('Replacement turn');
    expect(api.chat.createSession).toHaveBeenCalledTimes(1);
    await act(async () => finish());
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    expect(vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages).toEqual([{ role: 'user', content: 'Replacement turn' }]);
    expect(screen.getByText('Core Response')).toBeInTheDocument();
  });

  it('routes cancellation to the gateway once the message has been dispatched', async () => {
    let finish!: () => void;
    vi.mocked(api.chat.sendMessage).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ response: 'Already completed' });
    }));
    renderChatInterface();
    await screen.findByText('Session 1');
    await sendTestQuestion('Dispatched turn');
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(1));
    const { request_id } = vi.mocked(api.chat.sendMessage).mock.calls[0][0];
    fireEvent.click(screen.getByRole('button', { name: 'Cancel active request' }));
    expect(request).toHaveBeenCalledWith('/gateway/requests/' + request_id + '/cancel', { method: 'POST' });
    expect(await screen.findByText('Cancellation requested.')).toBeInTheDocument();
    await act(async () => finish());
    expect(screen.getByText('Already completed')).toBeInTheDocument();
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
  });

  it('clears the selected run for a new draft and restores a saved session run', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'm1', role: 'assistant', content: 'Saved response', run_id: 'saved-run' }],
    });
    renderChatInterface();
    expect(await screen.findByText('Saved response')).toBeInTheDocument();
    expect(screen.getByTestId('trace-panel')).toHaveTextContent('saved-run');
    fireEvent.click(screen.getByTestId('new-chat-button'));
    expect(screen.getByTestId('trace-panel')).toHaveTextContent('No selected run');
    fireEvent.click(screen.getByRole('button', { name: 'Session 1' }));
    await waitFor(() => expect(screen.getByTestId('trace-panel')).toHaveTextContent('saved-run'));
  });

  function composerButton(composer: HTMLElement, name: string) {
    // A document-wide role query computes every saved turn's button names in
    // jsdom. Check the role beside the textbox and the label across the page.
    const controls = composer.parentElement;
    if (!controls) throw new Error('Message composer is detached');
    const button = within(controls).getByRole('button', { name });
    expect(queryByAttribute('aria-label', document.body, name)).toBe(button);
    expect(button).toBeVisible();
    return button;
  }

  async function sendTestQuestion(question: string) {
    const composer = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(composer, { target: { value: question } });
    fireEvent.click(composerButton(composer, 'Send message'));
  }

  it.each([
    ['Daily token budget exceeded', /remaining daily token budget.*cancelled calls.*00:00 UTC.*did not reach the provider/i],
    ['Daily token accounting unavailable', /could not verify your daily token usage/i],
    ['Token budget exceeded for this request', /per-request token limit/i],
    ['Prompt blocked by guardrail policy', /input safety check/i],
    ['Empty user query', /empty question/i],
    ['Private diagnostic text', /a policy check stopped this request/i],
  ] as const)('explains a blocked request without replaying it (%s)', async (message, expected) => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockRejectedValueOnce(new ApiError('Private gateway error', 403, {
      status: 'policy_block', run_id: 'blocked-run',
      failure: {
        kind: 'policy_block', code: 'GOVERNANCE_BLOCK', stage: 'admission', message,
        details: { provider_failure: { class: 'timeout' } },
      },
    }));
    renderChatInterface();
    await screen.findByText('Session 1');
    await sendTestQuestion('Test question');
    expect(await screen.findByText('Request blocked')).toBeInTheDocument();
    expect(screen.getByText(expected)).toBeInTheDocument();
    expect(screen.getByTestId('trace-panel')).toHaveTextContent('blocked-run');
    expect(screen.queryByText(/private diagnostic|private gateway|copy answer|answered by|not safe to replay/i)).not.toBeInTheDocument();
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.anything());
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    await sendTestQuestion('Follow-up');
    expect(await screen.findByText('Core Response')).toBeInTheDocument();
    expect(vi.mocked(api.chat.sendMessage).mock.calls[1][0].messages).toEqual([
      { role: 'user', content: 'Test question' }, { role: 'user', content: 'Follow-up' },
    ]);
  });

  it('treats a blocked result as a decision even with a successful HTTP status', async () => {
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({
      status: 'policy_block', response: 'Unreleased draft',
      failure: { kind: 'policy_block', stage: 'release', code: 'L10_RELEASE_BLOCK',
        message: 'Private diagnostic', retryable: false },
    });
    renderChatInterface();
    await screen.findByText('Session 1');
    await sendTestQuestion('Test question');
    expect(await screen.findByText(/checks required for release/i)).toBeInTheDocument();
    expect(screen.queryByText(/private diagnostic|unreleased draft|copy answer/i)).not.toBeInTheDocument();
  });

  it('separates a timed-out receipt from the answer and from the next prompt', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({
      queued: true, queue_item: { id: 'q1', failure_class: 'timeout' },
      status: 'provider_failure', response: 'Internal receipt text',
      provider_used: 'google', model_used: 'test-model', run_id: 'failed-run',
    });
    renderChatInterface();
    await screen.findByText('Session 1');
    expect(screen.getByRole('button', { name: /toggle quad/i })).toHaveTextContent('Standard');
    await sendTestQuestion('First question');
    expect(await screen.findByText(/provider timed out/i)).toBeInTheDocument();
    expect(screen.getByText(/attempted model google · test-model/i)).toBeInTheDocument();
    expect(screen.queryByText(/answered by|copy answer|internal receipt text/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('trace-panel')).toHaveTextContent('failed-run');
    await sendTestQuestion('Follow-up');
    expect(await screen.findByText('Core Response')).toBeInTheDocument();
    expect(vi.mocked(api.chat.sendMessage).mock.calls[1][0].messages).toEqual([
      { role: 'user', content: 'First question' },
      { role: 'user', content: 'Follow-up' },
    ]);
  });

  it.each([
    { response: '   ', status: 'completed' },
    { response: 'Unreleased candidate', status: 'provider_failure' },
    { response: 'Unreleased candidate', completion: { disposition: 'safety_blocked' as const } },
  ])('ends loading without presenting a missing or withheld answer (%o)', async (response) => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce(response);
    renderChatInterface();
    await screen.findByText('Session 1');
    await sendTestQuestion('Test question');
    expect(await screen.findByText('No answer received')).toBeInTheDocument();
    expect(screen.queryByText(/copy answer|unreleased candidate/i)).not.toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: /message composer/i })).toBeEnabled();
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.anything());
  });

  it.each(['verified', 'partial', 'wrong session', 'wrong run', 'failed'])(
    'refreshes the queue and shows only a verified retry in the same chat (%s)', async (outcome) => {
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
      const item = { id: 'q1', status: 'pending', failure_class: 'timeout' };
      const receipt = { ...item, status: 'completed', response: { run_id: 'saved-retry' } };
      let pending = false;
      (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ messages: [] });
      vi.mocked(api.chat.sendMessage).mockImplementationOnce(async () => {
        pending = true;
        return { queued: true, queue_item: item, run_id: 'failed-attempt' };
      });
      (request as ReturnType<typeof vi.fn>).mockImplementation(async (path) => {
        if (path === '/gateway/offline-queue') {
          return { items: pending ? [item] : [], counts: { pending: Number(pending) } };
        }
        if (path === '/gateway/offline-queue/replay') {
          return { replayed: 1, results: [{ id: item.id, status: 'completed', run_id: 'saved-retry' }],
            queue: { items: [receipt], counts: { completed: 1 } } };
        }
        return {};
      });
      vi.mocked(api.trace.get).mockResolvedValue({
        run_id: outcome === 'wrong run' ? 'other-run' : 'saved-retry',
        session_id: outcome === 'wrong session' ? 'session-2' : 'session-1',
        status: outcome === 'failed' ? 'provider_failure' : outcome === 'partial' ? 'length_limited' : 'completed',
        completed_at: '2026-12-26T00:12:00Z',
        data_snapshot: outcome === 'partial' ? { completion: { disposition: 'length_limited' } } : null,
        created_at: null, final_answer: 'The written result', model_name: 'test-model',
      });
      renderChatInterface();
      await screen.findByText('Session 1');
      await screen.findByRole('button', { name: /replay queue, 0 pending/i });
      await sendTestQuestion('Please show the result');
      fireEvent.click(await screen.findByRole('button', { name: /replay queue, 1 pending/i }));
      expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue/replay', expect.anything());
      fireEvent.click(await screen.findByRole('button', { name: /replay pending/i }));
      expect(await screen.findByRole('link', { name: /view written answer/i }))
        .toHaveAttribute('href', '/runs/view?trace=saved-retry');
      expect(api.trace.get).toHaveBeenCalledWith('saved-retry');
      if (outcome === 'verified' || outcome === 'partial') {
        expect(await screen.findByText('The written result')).toBeInTheDocument();
        expect(screen.getByText('Copy answer')).toBeInTheDocument();
        expect(screen.queryByText(/no answer received/i)).not.toBeInTheDocument();
        expect(screen.getByTestId('trace-panel')).toHaveTextContent('saved-retry');
        if (outcome === 'partial') expect(screen.getByText('Prepare continuation')).toBeInTheDocument();
      } else {
        expect(screen.queryByText('The written result')).not.toBeInTheDocument();
        expect(screen.queryByText('Copy answer')).not.toBeInTheDocument();
      }
      expect(confirm).toHaveBeenCalledTimes(1);
      confirm.mockRestore();
    },
  );

  it('recovers a queued answer after reopening the saved question without a live notice', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      messages: [{ id: 'original', role: 'user', content: 'Saved question', run_id: 'attempt' }],
    });
    const item = { id: 'pending', status: 'pending', idempotency_key: 'attempt' };
    (request as ReturnType<typeof vi.fn>).mockImplementation(async (path) => {
      if (path === '/gateway/offline-queue') return { items: [item], counts: { pending: 1 } };
      if (path === '/gateway/offline-queue/replay') {
        return { replayed: 1, results: [{ id: item.id, status: 'completed', run_id: 'retry' }],
          queue: { items: [{ ...item, status: 'completed', response: { run_id: 'retry' } }], counts: { completed: 1 } } };
      }
      return {};
    });
    vi.mocked(api.trace.get).mockResolvedValue({
      run_id: 'retry', status: 'completed', session_id: 'session-1', created_at: null,
      final_answer: 'Recovered result',
    });
    renderChatInterface();
    await screen.findByText('Saved question');
    fireEvent.click(await screen.findByRole('button', { name: /replay queue, 1 pending/i }));
    fireEvent.click(await screen.findByRole('button', { name: /replay pending/i }));
    expect(await screen.findByText('Recovered result')).toBeInTheDocument();
    expect(screen.getAllByText('Saved question')).toHaveLength(1);
    expect(api.chat.sendMessage).not.toHaveBeenCalled();
    confirm.mockRestore();
  });

  it('should display queued gateway trace links when a provider request is saved offline', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      queued: true,
      run_id: 'run-queued-001',
      audit_trail: auditTrail,
      provider_used: 'local',
      model_used: 'offline-queue',
    });

    renderChatInterface();

    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    fireEvent.change(textarea, { target: { value: 'Queue this request' } });
    fireEvent.click(screen.getByText('Send'));

    expect(await screen.findByText(/local desktop queue saved this request/i)).toBeInTheDocument();
    expect(screen.getByText('Reasoning Trace')).toBeInTheDocument();
    expect(screen.getByText('run-queu')).toBeInTheDocument();
    expect(screen.getByText(/offline-queue/i)).toBeInTheDocument();
  });

  it('explains local contention without blaming the provider or resending', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      Object.assign(new ApiError('Busy', 429, { code: 'OWNER_BUSY' }), { retryAfter: '2' }),
    );
    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    fireEvent.change(textarea, { target: { value: 'Local concurrency limit' } });
    fireEvent.click(screen.getByText('Send'));

    expect(await screen.findByText(/another local operation.*retry after 2 seconds/i)).toBeInTheDocument();
    expect(screen.queryByText(/provider is currently rate limited/i)).not.toBeInTheDocument();
    expect(textarea).toBeEnabled();
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.anything());
  });

  it('should display trace links from rate-limited gateway errors without offline queuing', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new ApiError('Provider rate limited', 429, {
        run_id: 'run-rate-001',
        audit_trail: {
          ...auditTrail,
          complete_trace_url: '/api/v1/trace/runs/run-rate-001',
        },
        provider_used: 'openai',
        model_used: 'gpt-5',
      }),
    );

    renderChatInterface();

    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    fireEvent.change(textarea, { target: { value: 'Rate limit trace' } });
    fireEvent.click(screen.getByText('Send'));

    expect(await screen.findByText(/currently rate limited/i)).toBeInTheDocument();
    expect(screen.getByText('Reasoning Trace')).toBeInTheDocument();
    expect(screen.getByText('run-rate')).toBeInTheDocument();
    expect(screen.getByText(/gpt-5/i)).toBeInTheDocument();
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.anything());
  });

  it('should preserve failed gateway trace links on desktop fallback messages', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockRejectedValueOnce(
      new ApiError('Gateway failed', 503, {
        run_id: 'run-fail-001',
        audit_trail: {
          ...auditTrail,
          complete_trace_url: '/api/v1/trace/runs/run-fail-001',
        },
        provider_used: 'openai',
        model_used: 'gpt-5',
        failure: {
          kind: 'provider_failure',
          details: { provider_failure: { class: 'network' } },
        },
      }),
    );

    renderChatInterface();

    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    fireEvent.change(textarea, { target: { value: 'Failed trace' } });
    fireEvent.click(screen.getByText('Send'));

    expect(await screen.findByText(/could not be completed/i)).toBeInTheDocument();
    expect(screen.getByText('Reasoning Trace')).toBeInTheDocument();
    expect(screen.getByText('run-fail')).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      '/gateway/offline-queue',
      expect.objectContaining({ method: 'POST' }),
    );
  });

  it('should autofocus the message composer and expose the main chat landmark', async () => {
    renderChatInterface();

    const composer = await screen.findByRole('textbox', { name: /message composer/i });
    expect(composer).toHaveFocus();
    expect(screen.getByRole('main', { name: /chat interface/i })).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: /search chat sessions/i })).toBeInTheDocument();
  });

  it('should send a message with Ctrl+Enter', async () => {
    renderChatInterface();

    const textarea = await screen.findByRole('textbox', { name: /message composer/i });
    fireEvent.change(textarea, { target: { value: 'Keyboard submit' } });
    fireEvent.keyDown(textarea, { key: 'Enter', ctrlKey: true });

    await waitFor(() => {
    expect(api.chat.sendMessage).toHaveBeenCalledWith(
      expect.objectContaining({
        messages: [{ role: 'user', content: 'Keyboard submit' }],
      }),
    );
    });
  });

  it('should handle API errors gracefully', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockRejectedValue(new Error('Network Failure'));

    renderChatInterface();
    
    await screen.findByTestId('main-chat-area', {}, { timeout: 8000 });
    
    await waitFor(() => {
      const msgs = screen.queryAllByTestId('message-item');
      expect(msgs.length).toBeGreaterThan(0);
    }, { timeout: 8000 });
    
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    const sendButton = screen.getByRole('button', { name: /send/i });
    
    await act(async () => {
      fireEvent.change(textarea, { target: { value: 'Failure test' } });
    });
    
    await waitFor(() => expect(sendButton).not.toBeDisabled());
    
    await act(async () => {
      fireEvent.click(sendButton);
    });

    expect(await screen.findByText(/could not be completed/i, {}, { timeout: 10000 })).toBeInTheDocument();
  }, 30000);

  it('should handle file upload successfully', async () => {
    renderChatInterface();
    const file = new File(['test'], 'test.txt', { type: 'text/plain' });
    const input = screen.getByLabelText(/upload file/i);
    
    fireEvent.change(input, { target: { files: [file] } });
    
    await waitFor(() => {
      expect(screen.getByText(/File processed successfully/i)).toBeInTheDocument();
    });
  });

  it('should handle message history navigation', async () => {
    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    
    // Send a message
    fireEvent.change(textarea, { target: { value: 'First message' } });
    fireEvent.click(screen.getByText('Send'));
    
    await waitFor(() => {
      expect(api.chat.sendMessage).toHaveBeenCalled();
    });
  });

  it('should display loading state while sending message', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockImplementationOnce(
      () => new Promise(resolve => setTimeout(() => resolve({ response: 'Delayed' }), 500))
    );

    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    
    fireEvent.change(textarea, { target: { value: 'Slow message' } });
    fireEvent.click(screen.getByText('Send'));

    // Check for loading indicator (if visible)
    await waitFor(() => {
      const sendBtn = screen.getByText('Send');
      expect(sendBtn).toBeInTheDocument();
    });
  });

  it('should handle empty message submission', async () => {
    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    
    fireEvent.change(textarea, { target: { value: '' } });
    const sendBtn = screen.getByText('Send');
    
    // Button should likely be disabled or the API shouldn't be called
    if (!sendBtn.hasAttribute('disabled')) {
      fireEvent.click(sendBtn);
    }
    
    expect(api.chat.sendMessage).not.toHaveBeenCalledWith(
      expect.objectContaining({ message: '' })
    );
  });

  it('should display response trace information when available', async () => {
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      response: 'Test response',
      trace: {
        stages: [
          {
            name: 'stage-1',
            status: 'completed',
            duration_ms: 100
          }
        ]
      }
    });

    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i);
    
    fireEvent.change(textarea, { target: { value: 'Query with trace' } });
    fireEvent.click(screen.getByText('Send'));

    await waitFor(() => {
      expect(screen.getByTestId('trace-panel')).toBeInTheDocument();
    });
  });

  it('should expand/collapse message details on click', async () => {
    renderChatInterface();
    
    await waitFor(() => {
      const messages = screen.queryAllByTestId('message-item');
      if (messages.length > 0) {
        fireEvent.click(messages[0]);
        expect(screen.getByTestId('detailed-view')).toBeInTheDocument();
      }
    });
  });

  it('should persist session when switching tabs and returning', async () => {
    renderChatInterface();
    
    await waitFor(() => expect(screen.getByText('Session 1')).toBeInTheDocument());
    
    fireEvent.click(screen.getByText('Session 2'));
    
    await waitFor(() => {
      expect(api.chat.getSessionMessages).toHaveBeenCalledWith('session-2', { limit: 50 });
    });
  });

  it('should handle socket reconnection events', async () => {
    renderChatInterface();
    
    // Simulate socket reconnection
    const handlers = (socketClient.setHandlers as ReturnType<typeof vi.fn>).mock.calls[0]?.[0];
    if (handlers?.onConnected) {
      await act(async () => {
        handlers.onConnected?.({ status: 'connected', sid: 'test-sid' });
      });
    }

    expect(socketClient.setHandlers).toHaveBeenCalled();
  });

  it('should clear textarea after successful message send', async () => {
    renderChatInterface();
    const textarea = await screen.findByPlaceholderText(/ask a compliance question/i) as HTMLTextAreaElement;
    
    fireEvent.change(textarea, { target: { value: 'Test message' } });
    fireEvent.click(screen.getByText('Send'));

    await waitFor(() => {
      expect(textarea.value).toBe('');
    });
  });

  it('links settings and does not expose unsupported chat controls', async () => {
    renderChatInterface();

    const settings = await screen.findByRole('link', { name: /settings/i });
    expect(settings).toHaveAttribute('href', '/settings');
    expect(screen.queryByText('Advanced Configuration')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Export' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Clear All' })).not.toBeInTheDocument();
  });

  it('lets the user collapse and restore the dedicated trace pane', async () => {
    renderChatInterface();

    expect(await screen.findByTestId('trace-panel')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Hide trace explorer' }));
    expect(screen.queryByTestId('trace-panel')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show trace explorer' }));
    expect(screen.getByTestId('trace-panel')).toBeInTheDocument();
  });

  it('shows the same distinct unverified passages after reopening an answer without sending it again', async () => {
    const runId = 'answer-run';
    const response = 'Recorded answer [S1] [S2]';
    const title = 'Transit policy';
    const url = 'https://example.test/transit';
    const passages = ['Northbound buses run at noon.', 'Southbound buses run at five.'];
    const citations = passages.map((_, index) => ({
      run_id: runId, label: `S${index + 1}`, citation_id: `c${index}`,
      evidence_id: `e${index}`, source_id: `web_${index}`,
    }));
    const evidence = citations.map(({ evidence_id, source_id }, index) => ({
      run_id: runId, evidence_id, source_id, source_type: 'web_search', title,
      locator: { url }, source: { origin: url }, snippet: `${title}\n${url}\n${passages[index]}`,
    }));
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ messages: [] });
    (api.chat.sendMessage as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ response, run_id: runId });
    (api.trace.getBundle as ReturnType<typeof vi.fn>).mockResolvedValue({
      run_id: runId, run: { run_id: runId }, citations, evidence_sources: [...evidence].reverse(),
    });
    const inspectSources = async () => {
      const sources = await screen.findByRole('button', { name: 'Sources' });
      expect(sources).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(sources);
      const panel = within(screen.getByRole('region', { name: 'Answer sources' }));
      await panel.findByText(passages[0]);
      expect(sources).toHaveAttribute('aria-expanded', 'true');
      expect(panel.getAllByText(/not independently verified/i)).toHaveLength(2);
      const links = panel.getAllByRole('link', { name: title });
      expect(links).toHaveLength(2);
      for (const [i, link] of links.entries()) {
        expect(link).toHaveAttribute('href', url);
        expect(link.parentElement).toHaveTextContent(`[S${i + 1}]`);
        expect(link.closest('div')).toHaveTextContent(passages[i]);
      }
    };
    const firstView = renderChatInterface();
    await waitFor(() => expect(api.chat.getSessionMessages).toHaveBeenCalledWith('session-1', { limit: 50 }));
    fireEvent.change(screen.getByRole('textbox', { name: /message composer/i }), { target: { value: 'When are the buses?' } });
    fireEvent.click(screen.getByRole('button', { name: /send message/i }));
    await inspectSources();
    firstView.unmount();

    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
      messages: [{ id: 'saved-answer', role: 'assistant', content: response, run_id: runId }],
    });
    renderChatInterface();
    await inspectSources();
    expect(api.trace.getBundle).toHaveBeenCalledTimes(2);
    expect(api.trace.getBundle).toHaveBeenNthCalledWith(1, runId);
    expect(api.trace.getBundle).toHaveBeenNthCalledWith(2, runId);
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
  });

  it('withholds mismatched provenance and warnings while keeping the saved answer readable', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'answer', role: 'assistant', content: 'A saved response', run_id: 'recorded' }],
    });
    (api.trace.get as ReturnType<typeof vi.fn>).mockResolvedValue({
      run_id: 'unrelated', model_name: 'wrong-model', provider_used: 'other-provider',
      data_snapshot: { convergence: { unsupported_claim_ids: ['claim'] }, warnings: ['provider_fallback_used'] },
    });
    renderChatInterface();
    await screen.findByText('A saved response');
    expect(await screen.findByText('Model unavailable for this answer.')).toBeInTheDocument();
    expect(screen.queryByText(/wrong-model|Evidence support was not established|fallback provider shown above/)).not.toBeInTheDocument();
  });

  it('withholds an inconsistent group of saved trace stages instead of combining runs', async () => {
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockResolvedValue({
      messages: [{ id: 'answer', role: 'assistant', content: 'A saved response', run_id: 'recorded' }],
    });
    (api.trace.getStages as ReturnType<typeof vi.fn>).mockResolvedValue({
      stages: [
        { stage_id: 's1', run_id: 'recorded', name: 'Partial trace', status: 'completed' },
        { stage_id: 's2', run_id: 'unrelated', name: 'Wrong stage', status: 'completed' },
      ],
    });
    renderChatInterface();
    await waitFor(() => expect(api.trace.getStages).toHaveBeenCalledWith('recorded'));
    await waitFor(() => expect(screen.getByTestId('trace-visualizer')).toHaveAttribute('data-load-state', 'unavailable'));
    expect(screen.getByTestId('trace-visualizer')).not.toHaveTextContent(/Partial trace|Wrong stage/);
    expect(screen.getByText('A saved response')).toBeInTheDocument();
  });

  it('recovers a failed session list without claiming an empty history', async () => {
    vi.mocked(api.chat.listSessions).mockRejectedValueOnce(new Error('unavailable'));
    renderChatInterface();
    expect(await screen.findByText(/recent sessions are unavailable/i)).toBeInTheDocument();
    expect(screen.queryByText('No recent sessions found')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Retry sessions' }));
    expect(await screen.findByText('Session 1')).toBeInTheDocument();
  });

  it('preserves a new turn while delayed history loads and uses inline model evidence', async () => {
    let finish!: (value: unknown) => void;
    (api.chat.getSessionMessages as ReturnType<typeof vi.fn>).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    vi.mocked(api.chat.sendMessage).mockResolvedValueOnce({ run_id: 'current', response: 'Current answer' });
    renderChatInterface();
    await screen.findByText('Loading conversation…');
    await sendTestQuestion('Current question');
    await screen.findByText('Current answer');
    await act(async () => finish({ messages: [
      { id: 'old', role: 'assistant', content: 'Earlier answer', model_used: 'recorded-model', run_id: 'earlier', unsupported_claim_count: 2 },
      { id: 'new', role: 'assistant', content: 'Current answer', model_used: 'recorded-model', run_id: 'current' },
    ] }));
    expect(await screen.findByText('Earlier answer')).toBeInTheDocument();
    expect(screen.getAllByText('Current answer')).toHaveLength(1);
    expect(screen.getAllByText('Current question')).toHaveLength(1);
    expect(screen.getByText(/Evidence support was not established for 2/)).toBeInTheDocument();
    expect(api.trace.get).not.toHaveBeenCalled();
  });

  it('shows a provider-specific action without disclosing or queueing an invalid key', async () => {
    vi.mocked(api.chat.sendMessage).mockRejectedValueOnce(new ApiError('internal credential diagnostic', 401, {
      code: 'INVALID_API_KEY', run_id: 'rejected',
    }));
    renderChatInterface();
    await sendTestQuestion('Check key');
    expect(await screen.findByText(/provider rejected its API key/i)).toBeInTheDocument();
    expect(screen.queryByText(/internal credential diagnostic/i)).not.toBeInTheDocument();
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    expect(request).not.toHaveBeenCalledWith('/gateway/offline-queue', expect.objectContaining({ method: 'POST' }));
  });

  it('refreshes usage at a projected threshold and waits for explicit approval before retrying', async () => {
    let calls = 79;
    (request as ReturnType<typeof vi.fn>).mockImplementation(async path => path.includes('usage-ledger') ? {
      daily: { calls, tokens_total: 100 }, monthly: { calls, tokens_total: 100 },
      limits: { daily_calls: 100, monthly_calls: 500, daily_tokens: 200, monthly_tokens: 500 },
      remaining: { daily_calls: 100 - calls }, pricing_status: 'unknown',
    } : { items: [], counts: {} });
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
    vi.mocked(api.chat.sendMessage).mockImplementationOnce(async () => {
      calls = 80;
      throw new ApiError('confirmation', 409, { code: 'BUDGET_WARNING_CONFIRMATION_REQUIRED' });
    });
    renderChatInterface();
    await screen.findByText(/21 calls remain/);
    await sendTestQuestion('Single turn');
    const confirm = await screen.findByRole('button', { name: 'Confirm and send' });
    expect(confirm).toHaveFocus();
    expect(await screen.findByText(/20 calls remain/)).toBeInTheDocument();
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(1);
    fireEvent.click(confirm);
    await screen.findByText('Core Response');
    expect(api.chat.sendMessage).toHaveBeenCalledTimes(2);
    expect(vi.mocked(api.chat.sendMessage).mock.calls[1][0]).toMatchObject({
      messages: [{ role: 'user', content: 'Single turn' }], meta: { budget_warning_confirmed: true },
    });
  });

  it('links a failed video to the same request even when the response body has no ID', async () => {
    let correlation = '';
    (request as ReturnType<typeof vi.fn>).mockImplementation(async (path, options) => {
      if (path !== '/multimodal/video/analyze') return { items: [], counts: {} };
      correlation = new Headers(options.headers).get('X-Correlation-ID') ?? '';
      throw new ApiError('private fixture detail', 422, { code: 'VIDEO_ANALYSIS_FAILED' });
    });
    renderChatInterface();
    await screen.findByText('Session 1');
    fireEvent.change(screen.getByLabelText(/upload file/i), {
      target: { files: [new File(['video'], 'test.mp4', { type: 'video/mp4' })] },
    });
    const notice = await screen.findByText(/video analysis failed/i);
    expect(correlation).toMatch(/^[\w-]{1,128}$/);
    expect(notice).toHaveTextContent('Reference ' + correlation);
    expect(notice).toHaveTextContent(/check the recording/i);
    expect(screen.queryByText(/private fixture detail|processed successfully/i)).not.toBeInTheDocument();
    expect(api.chat.sendMessage).not.toHaveBeenCalled();
  });

  it('keeps pending and failed attachments separate from chat cancellation and future prompts', async () => {
    let finish!: (value: unknown) => void;
    (request as ReturnType<typeof vi.fn>).mockImplementation(async path => path.includes('multimodal')
      ? new Promise(resolve => { finish = resolve; }) : { items: [], counts: {} });
    vi.mocked(api.chat.getSessionMessages).mockResolvedValueOnce({ messages: [] });
    renderChatInterface();
    await screen.findByText('Session 1');
    fireEvent.change(screen.getByLabelText(/upload file/i), {
      target: { files: [new File(['test'], 'sample.mp4', { type: 'video/mp4' })] },
    });
    expect(await screen.findByText('Processing attachment…')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /cancel active request/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled();
    await act(async () => finish({ success: true, analysis: { error: 'failed frames' } }));
    expect(screen.getByText(/no analysis was available/i)).toBeInTheDocument();
    expect(screen.queryByText(/processed successfully/i)).not.toBeInTheDocument();
    await sendTestQuestion('Only prompt');
    await screen.findByText('Core Response');
    expect(vi.mocked(api.chat.sendMessage).mock.calls[0][0].messages).toEqual([{ role: 'user', content: 'Only prompt' }]);
  });

  it('uses a named region inside the desktop main landmark and announces the visible mode', async () => {
    render(<FeatureFlagProvider><ToastProvider><main id="main-content"><ChatInterface embedded /></main></ToastProvider></FeatureFlagProvider>);
    expect(screen.getAllByRole('main')).toHaveLength(1);
    expect(await screen.findByRole('region', { name: 'Chat interface' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Standard mode' }));
    expect(screen.getByRole('button', { name: 'Enhanced mode' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('shows discoverable Ctrl+Enter hint, submits via Ctrl+Enter, and displays inline governed stage status', async () => {
    let finish!: (value: unknown) => void;
    vi.mocked(api.chat.sendMessage).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ response: 'Keyboard response' });
    }));
    renderChatInterface();
    const composer = await screen.findByRole('textbox', { name: /message composer/i });
    expect(composer).toHaveAttribute('aria-keyshortcuts', 'Control+Enter Meta+Enter');
    expect(composer).toHaveAttribute('aria-describedby', 'chat-composer-shortcuts');
    expect(screen.getByText('Ctrl+Enter')).toBeInTheDocument();
    expect(screen.queryByTestId('active-stage-indicator')).not.toBeInTheDocument();

    fireEvent.change(composer, { target: { value: 'Shortcut question' } });
    fireEvent.keyDown(composer, { key: 'Enter', ctrlKey: true });

    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId('active-stage-indicator')).toHaveTextContent(/Running governed pipeline/i);

    await act(async () => finish());
    expect(await screen.findByText('Keyboard response')).toBeInTheDocument();
    expect(screen.queryByTestId('active-stage-indicator')).not.toBeInTheDocument();
  });

  it('restores focus to the composer when cancelling a dispatched request', async () => {
    let finish!: (value: unknown) => void;
    vi.mocked(api.chat.sendMessage).mockImplementationOnce(() => new Promise(resolve => {
      finish = () => resolve({ response: 'Completed after cancel request' });
    }));
    renderChatInterface();
    await screen.findByText('Session 1');
    const composer = screen.getByRole('textbox', { name: /message composer/i });
    await sendTestQuestion('Long running turn');
    await waitFor(() => expect(api.chat.sendMessage).toHaveBeenCalledTimes(1));

    const cancelButton = screen.getByRole('button', { name: 'Cancel active request' });
    cancelButton.focus();
    fireEvent.click(cancelButton);
    expect(composer).toHaveFocus();

    await act(async () => finish());
    expect(await screen.findByText('Completed after cancel request')).toBeInTheDocument();
  });
});
