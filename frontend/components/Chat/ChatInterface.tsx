'use client';

import React, { useState, useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Plus, Search, Calendar,
  Settings, Paperclip, Zap, ArrowUp, ArrowDown, Target, Bot, X,
  PanelRightClose, PanelRightOpen
} from "lucide-react";
import { ChatMessage, TracePipeline } from './types';
import { ApiChatMessage, ChatSession } from '@/lib/api/chat';
import { api, request, ApiError } from '@/lib/api';
import type { ChatResponse, Message as GatewayMessage, TraceStage } from '@/lib/api/types';
import { policyBlockReason, releasedAnswer } from '@/lib/traceEvidence';
import { explainAbstention, needsAbstentionCheck, savedAbstention, searchExplanation } from '@/lib/abstention';
import { useMessageViewport } from './useMessageViewport';
import { socketClient, useSocket } from '@/lib/socket';
import {
  sanitizeFileName,
  sanitizeTextInput,
} from '@/lib/security/input-sanitization';
import { useFeatureFlags } from '@/contexts/FeatureFlagContext';
import { reportClientError } from '@/lib/telemetry/client-errors';
import { useToast } from '@/components/ui/use-toast';
import { LiveTracePanel } from './LiveTracePanel';
import { DetailedResponseView } from './DetailedResponseView';
import { TraceVisualizer } from './TraceVisualizer';
import { ChatTracePanel } from './ChatTracePanel';
import { OfflineQueueManager } from './OfflineQueueManager';
import { ConfidenceDisplayCard } from './ConfidenceDisplayCard';
import { chatUpload, formatMessageTimestamp, historyPageStart, quotaMessage, reconcileHistory, uploadHints, uploadResult } from './chatOperations';
import { readCompleteHistory, readHistoryWindow, refreshWindow, type SavedWindow } from './sessionHistory';
import { AnswerContent } from './AnswerContent';
import { AnswerSources } from './AnswerSources';
import { readLocalStorageItem } from '@/lib/state/storage';

interface ChatInterfaceProps {
  autoOpenUpload?: boolean;
  embedded?: boolean;
}

function buildGatewayMessages(
  history: ChatMessage[],
  currentMessage: ChatMessage,
): GatewayMessage[] {
  return [...history, currentMessage]
    .filter((message) => !message.notice)
    .map((message) => ({
      role: message.role,
      content: (message.content || message.finalAnswer || '').trim(),
    }))
    .filter((message) => message.content.length > 0);
}

type GatewayTracePayload = {
  run_id?: string | null;
  trace_id?: string | null;
  audit_trail?: ChatMessage['auditTrail'];
  provider_used?: string | null;
  model_used?: string | null;
  completion?: ChatMessage['completion'];
  mode?: ChatMessage['governedMode'];
  confidence_display?: ChatMessage['confidenceDisplay'];
  provider_call_budget?: ChatMessage['providerCallBudget'];
  failure?: {
    kind?: string;
    details?: {
      provider_failure?: { class?: string };
    };
  } | null;
};

function hasWrittenAnswer(data?: ChatResponse): data is ChatResponse & { response: string } {
  return !!data && !data.queued && !data.failure && !data.error &&
    (!data.status || ['completed', 'abstained', 'length_limited', 'provider_incomplete'].includes(data.status)) &&
    data.completion?.disposition !== 'safety_blocked' && data.completion?.disposition !== 'failed' &&
    typeof data.response === 'string' && data.response.trim().length > 0;
}

function queueReceipt(item: unknown) {
  if (!item || typeof item !== 'object') return {};
  const fields = item as { id?: unknown; failure_class?: unknown };
  return {
    queueId: typeof fields.id === 'string' ? fields.id : undefined,
    failureClass: typeof fields.failure_class === 'string' ? fields.failure_class : undefined,
  };
}

function unsupportedClaimCount(value: unknown): number | undefined {
  if (!value || typeof value !== 'object') return undefined;
  const claims = (value as { unsupported_claim_ids?: unknown }).unsupported_claim_ids;
  return Array.isArray(claims) ? claims.length : undefined;
}

function fallbackDescription(warnings: string[]): string {
  const primary = warnings.find((item) => item.startsWith('provider_fallback_from:'))?.split(':')[1];
  const reason = warnings.find((item) => item.startsWith('provider_fallback_reason:'))?.split(':')[1];
  const reasons: Record<string, string> = { network: 'network error', provider_outage: 'service outage', timeout: 'timeout', rate_limited: 'rate limit' };
  return `${primary || 'The primary provider'} was unavailable${reason && reasons[reason] ? ` (${reasons[reason]})` : ''}. The answer used the fallback provider shown above.`;
}

type ChatTraceFields = Pick<ChatMessage, 'runId' | 'providerUsed' | 'modelUsed' | 'auditTrail'>;

type ProviderBudgetSnapshot = {
  limits: {
    daily_calls: number;
    monthly_calls: number;
    daily_tokens: number;
    monthly_tokens: number;
  };
  daily: { calls: number; tokens_total: number };
  monthly: { calls: number; tokens_total: number; unknown_price_calls: number };
  remaining: { daily_calls: number; monthly_calls: number; daily_tokens: number; monthly_tokens: number };
  pricing_status: 'available' | 'unknown';
};

function extractGatewayTraceFields(payload?: GatewayTracePayload | null): Partial<ChatTraceFields> {
  if (!payload) return {};
  const runId = payload.run_id || payload.trace_id || undefined;
  return {
    runId,
    providerUsed: payload.provider_used ?? undefined,
    modelUsed: payload.model_used ?? undefined,
    auditTrail: payload.audit_trail,
  };
}

function getGatewayErrorPayload(error: unknown): GatewayTracePayload | undefined {
  if (!(error instanceof ApiError) || !error.payload || typeof error.payload !== 'object') {
    return undefined;
  }
  return error.payload as GatewayTracePayload;
}

function replayableFailureClass(
  error: unknown,
  payload?: GatewayTracePayload,
): 'network' | 'provider_outage' | 'timeout' | null {
  const classified = payload?.failure?.details?.provider_failure?.class;
  if (classified === 'network' || classified === 'provider_outage' || classified === 'timeout') {
    return classified;
  }
  if (payload?.failure?.kind === 'timeout') return 'timeout';
  if (!(error instanceof ApiError) && error instanceof Error && /failed to fetch|network|reachable/i.test(error.message)) {
    return 'network';
  }
  return null;
}

function normalizeApiMessage(message: ApiChatMessage): ChatMessage {
  const unavailable = message.role === 'assistant' && !hasWrittenAnswer({
    response: message.content, completion: message.completion,
  });
  return {
    id: message.id,
    role: message.role,
    content: unavailable ? 'This saved message has no released answer.' : message.content,
    notice: unavailable ? { kind: 'failed' } : undefined,
    finalAnswer: message.role === 'assistant' && !unavailable ? message.content : undefined,
    timestamp: formatMessageTimestamp(message.created_at ?? message.timestamp),
    modelUsed: message.model_used ?? undefined,
    providerUsed: message.provider_used ?? undefined,
    modelStatus: message.model_used === null ? 'unavailable'
      : message.role === 'assistant' && message.run_id && !unavailable && !message.model_used
        ? 'loading' : undefined,
    unsupportedClaimCount: message.unsupported_claim_count,
    warnings: message.warnings,
    isEnhanced: message.is_enhanced,
    governedMode: message.mode
      ?? (message.role === 'assistant'
        ? (message.is_enhanced ? 'enhanced' : 'standard')
        : undefined),
    runId: message.run_id ?? undefined,
    completion: message.completion,
    confidenceDisplay: message.confidence_display,
    providerCallBudget: message.provider_call_budget,
  };
}

// Keep a full reading column when both side panels are docked.
const WIDE_VIEWPORT_QUERY = '(min-width: 1800px)';

function subscribeToWideViewport(onChange: () => void): () => void {
  if (typeof window.matchMedia !== 'function') return () => {};
  const query = window.matchMedia(WIDE_VIEWPORT_QUERY);
  query.addEventListener('change', onChange);
  return () => query.removeEventListener('change', onChange);
}

function readWideViewport(): boolean {
  return typeof window.matchMedia !== 'function' || window.matchMedia(WIDE_VIEWPORT_QUERY).matches;
}

export function ChatInterface({ autoOpenUpload = false, embedded = false }: ChatInterfaceProps) {
  const ChatArea = embedded ? 'section' : 'main';
  const { isEnabled } = useFeatureFlags();
  const { toast } = useToast();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputValue, setInputValue] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [activeRequestId, setActiveRequestId] = useState<string | null>(null);
  const [activeStageName, setActiveStageName] = useState<string | null>(null);
  const [providerBudget, setProviderBudget] = useState<ProviderBudgetSnapshot | null>(null);
  const [mode, setMode] = useState<'chat' | 'quad'>('chat');
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  // Keep the opening boundary fixed when live replies arrive.
  const [historyWindow, setHistoryWindow] = useState<SavedWindow & {
    active: () => boolean;
    loadTraces: (rows: ChatMessage[]) => void;
  } | null>(null);
  const [earlierState, setEarlierState] = useState<'idle' | 'loading' | 'failed'>('idle');
  const [contextError, setContextError] = useState(false);
  const savedWindowRef = useRef<SavedWindow | null>(null);
  useEffect(() => { savedWindowRef.current = historyWindow; }, [historyWindow]);
  const hiddenCount = historyWindow?.start ?? 0;
  const visibleMessages = useMemo(
    () => hiddenCount ? messages.slice(hiddenCount) : messages, [messages, hiddenCount],
  );
  const { viewport: messageViewport, showJumpToLatest, jumpToLatest, preserveReadingPosition } =
    useMessageViewport(visibleMessages, currentSessionId);
  const [historyRefresh, setHistoryRefresh] = useState(0);
  const [queueRevision, setQueueRevision] = useState(0);
  const [historyError, setHistoryError] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [sessionState, setSessionState] = useState<'loading' | 'failed' | 'ready'>('loading');
  const [sessionRetry, setSessionRetry] = useState(0);
  const [uploading, setUploading] = useState(false);
  const uploadAbort = useRef<AbortController | null>(null);
  const [budgetRevision, setBudgetRevision] = useState(0);
  const [confirmation, setConfirmation] = useState<{ prompt: string; mode: 'chat' | 'quad' } | null>(null);
  const confirmationButton = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (confirmation) confirmationButton.current?.focus(); }, [confirmation]);
  const [recordedTrace, setRecordedTrace] = useState<{ runId: string; trace: TracePipeline | null; stages?: TraceStage[]; unavailable: boolean } | null>(null);
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [sessionSearch, setSessionSearch] = useState('');
  const isWideViewport = useSyncExternalStore(subscribeToWideViewport, readWideViewport, () => false);
  const [sessionsOpen, setSessionsOpen] = useState(false);
  const sessionField = useRef<HTMLInputElement>(null);
  const traceToggle = useRef<HTMLButtonElement>(null);
  const [tracePanePreference, setTracePanePreference] = useState<boolean | null>(null);
  const tracePaneOpen = tracePanePreference ?? isWideViewport;
  const composerRef = useRef<HTMLTextAreaElement>(null);
  const draftSessionIdRef = useRef<string | null>(null);
  const sessionCreationRef = useRef<Promise<ChatSession> | null>(null);
  const freshSessionIdsRef = useRef<Set<string>>(new Set());
  const viewGenerationRef = useRef(0);
  const activeRequestRef = useRef<string | null>(null);
  const cancelOriginRef = useRef<{ requestId: string; button: HTMLButtonElement } | null>(null);
  const pendingSendRef = useRef<{ id: string; prompt: string; cancelled: boolean } | null>(null);
  const visibleSessionRef = useRef<string | null>(null);
  const pendingHistoryRefreshRef = useRef<Set<string>>(new Set());
  useEffect(() => () => {
    uploadAbort.current?.abort();
    activeRequestRef.current = null;
  }, []);

  const strictInputSanitization = isEnabled('strictInputSanitization');
  const filteredSessions = sessions.filter((session) =>
    (session.title || 'Untitled Session').toLocaleLowerCase().includes(sessionSearch.trim().toLocaleLowerCase()),
  );

  // WebSocket Integration
  useSocket({
    onChatResponse: (data) => {
      if (data.session_id === currentSessionId && hasWrittenAnswer(data)) {
        const assistantMsg: ChatMessage = {
          id: crypto.randomUUID(),
          role: 'assistant',
          content: data.response,
          finalAnswer: data.response,
          abstention: explainAbstention(data),
          timestamp: formatMessageTimestamp(new Date().toISOString()),
          governedMode: data.mode,
          confidenceDisplay: data.confidence_display,
          providerCallBudget: data.provider_call_budget,
          ...extractGatewayTraceFields(data as GatewayTracePayload),
        };
        setMessages(prev => assistantMsg.runId && prev.some((msg) => msg.role === 'assistant' && msg.runId === assistantMsg.runId)
          ? prev : [...prev, assistantMsg]);
        if (!activeRequestRef.current) setIsLoading(false);
      }
    },
    onChatTyping: (data) => {
      if (data.session_id === currentSessionId) {
        // Handle typing indicator if needed
      }
    }
  });

  useEffect(() => {
    let disposed = false;
    const generation = viewGenerationRef.current;
    void api.chat.listSessions().then(({ sessions: loaded }) => {
      if (disposed) return;
      if (!Array.isArray(loaded)) throw new Error('Invalid session list');
      setSessionState('ready');
      if (generation === viewGenerationRef.current && !activeRequestRef.current && !draftSessionIdRef.current) {
        setSessions(loaded);
        setCurrentSessionId((selected) => selected ?? loaded[0]?.id ?? null);
      } else {
        setSessions(current => [...current, ...loaded.filter(s => !current.some(item => item.id === s.id))]);
      }
    }).catch(err => {
      if (disposed) return;
      setSessionState('failed');
      reportClientError(err, { module: 'ChatInterface', action: 'listSessions' });
    });
    return () => { disposed = true; };
  }, [sessionRetry]);

  useEffect(() => {
    let disposed = false;
    request<ProviderBudgetSnapshot>('/gateway/usage-ledger?days=30')
      .then((result) => {
        if (!disposed) setProviderBudget(
          result?.daily && result?.monthly && result?.limits && result?.remaining ? result : null
        );
      })
      .catch(() => { if (!disposed) setProviderBudget(null); });
    return () => { disposed = true; };
  }, [budgetRevision]);

  // Hydrate history when session changes
  useEffect(() => {
    if (!currentSessionId) return;
    let cancelled = false;
    const generation = viewGenerationRef.current;
    const active = () => !cancelled && generation === viewGenerationRef.current;
    
    // Join WebSocket room for this session
    socketClient.joinRoom(`chat_${currentSessionId}`);

    const isFreshSession = freshSessionIdsRef.current.delete(currentSessionId);
    const fetchHistory = async () => {
      if (isFreshSession) return;
      setLoadingHistory(true);
      setEarlierState('idle');
      try {
        const newest = await readHistoryWindow(currentSessionId, normalizeApiMessage, active);
        if (!newest || !active()) return;
        const previous = savedWindowRef.current;
        const page = refreshWindow(newest, previous);
        pendingHistoryRefreshRef.current.delete(currentSessionId);
        setHistoryError(false);
        const previousIds = new Set(previous?.saved.map(message => message.id));
        setMessages(current => reconcileHistory(page.saved, current.filter(message => !previousIds.has(message.id))));
        if (page.saved.length) {
          const history = page.saved;
          // Walk only the displayed part of this snapshot, newest first.
          // Repeated clicks extend the same four-worker queue.
          const requested = new Set<string>();
          const queue: ChatMessage[] = [];
          let workers = 0;
          const loadTraceMetadata = async () => {
            while (active() && queue.length) {
              const saved = queue.pop()!;
              const runId = saved.runId;
              if (saved.role !== 'assistant' || !runId || saved.notice || requested.has(runId)
                || (saved.modelStatus !== 'loading' && !needsAbstentionCheck(saved.content))) continue;
              requested.add(runId);
              try {
                const trace = await api.trace.get(runId);
                if (!active()) return;
                // Older records can omit the ID. Never attribute another run's metadata.
                if ((trace.run_id != null && trace.run_id !== runId)
                  || (trace.session_id != null && trace.session_id !== currentSessionId)) {
                  throw new Error('Saved answer trace identity mismatch');
                }
                const model = trace.model_name?.trim();
                const available = model && !['unknown', 'none', 'offline-queue'].includes(model.toLowerCase());
                setMessages((current) => current.map((message) => {
                  if (message.role !== 'assistant' || message.runId !== runId || message.notice) return message;
                  const matches = trace.run_id === runId && releasedAnswer(trace) === message.content;
                  const metadata = message.modelStatus === 'loading' ? {
                    modelUsed: available ? model : undefined,
                    providerUsed: available ? trace.provider_used || undefined : undefined,
                    modelStatus: available ? undefined : 'unavailable' as const,
                    unsupportedClaimCount: unsupportedClaimCount(trace.data_snapshot?.convergence) ?? message.unsupportedClaimCount,
                    warnings: Array.isArray(trace.data_snapshot?.warnings)
                      ? trace.data_snapshot.warnings.filter((warning): warning is string => typeof warning === 'string')
                      : message.warnings,
                  } : {};
                  return { ...message, ...metadata, abstention: matches ? savedAbstention(trace) : message.abstention };
                }));
              } catch {
                if (!active()) return;
                setMessages((current) => current.map((message) => (
                  message.role === 'assistant' && message.runId === runId && message.modelStatus === 'loading'
                    ? { ...message, modelStatus: 'unavailable' }
                    : message
                )));
              }
            }
          };
          const loadTraces = (rows: ChatMessage[]) => {
            queue.unshift(...rows);
            while (active() && workers < 4 && queue.length) {
              workers++;
              void loadTraceMetadata().finally(() => { workers--; });
            }
          };
          setHistoryWindow({ ...page, active, loadTraces });
          loadTraces(history.slice(page.start));
        } else {
          setHistoryWindow(null);
        }
      } catch {
        if (!active()) return;
        setHistoryError(true);
        reportClientError('Conversation read failed', { module: 'ChatInterface', action: 'getSessionMessages' });
      } finally {
        if (active()) setLoadingHistory(false);
      }
    };
    fetchHistory();

    return () => {
      cancelled = true;
      socketClient.leaveRoom(`chat_${currentSessionId}`);
    };
  }, [currentSessionId, historyRefresh]);

  const loadEarlier = async (button: HTMLButtonElement) => {
    if (!currentSessionId || !historyWindow?.active() || earlierState === 'loading') return;
    const { saved, start, cursor, active, loadTraces } = historyWindow;
    try {
      if (cursor) setEarlierState('loading');
      const page = cursor
        ? await readHistoryWindow(currentSessionId, normalizeApiMessage, active, historyWindow)
        : { saved, cursor, start: historyPageStart(saved, start) };
      if (!page || !active()) return;
      const added = page.saved.length - saved.length;
      preserveReadingPosition(button);
      if (added) {
        const older = page.saved.slice(0, added);
        setMessages(current => reconcileHistory(older, current));
      }
      setHistoryWindow({ ...page, active, loadTraces });
      setEarlierState('idle');
      loadTraces(page.saved.slice(page.start, added + start));
    } catch {
      if (!active()) return;
      setEarlierState('failed');
      reportClientError('Earlier messages unavailable', { module: 'ChatInterface', action: 'loadEarlier' });
    }
  };

  useEffect(() => {
    visibleSessionRef.current = currentSessionId;
  }, [currentSessionId]);

  const ensureCurrentSession = async (generation: number): Promise<string> => {
    if (currentSessionId) return currentSessionId;

    if (!draftSessionIdRef.current) {
      draftSessionIdRef.current = crypto.randomUUID();
    }
    if (!sessionCreationRef.current) {
      const creation = api.chat.createSession({
        session_id: draftSessionIdRef.current,
        mode,
      }).then(({ session }) => {
        if (generation === viewGenerationRef.current) {
          freshSessionIdsRef.current.add(session.id);
          setCurrentSessionId(session.id);
        }
        setSessions((existing) => [
          session,
          ...existing.filter((item) => item.id !== session.id),
        ]);
        return session;
      }).finally(() => {
        if (sessionCreationRef.current === creation) sessionCreationRef.current = null;
      });
      sessionCreationRef.current = creation;
    }
    return (await sessionCreationRef.current).id;
  };

  const showReplayAnswer = async (queueId: string, runId: string, requestId?: string) => {
    setBudgetRevision(value => value + 1);
    // Reopened sessions contain the original user turn, without an in-memory notice.
    const isNotice = (msg: ChatMessage) => msg.notice?.queueId === queueId;
    const isQuestion = (msg: ChatMessage) => !!requestId && msg.role === 'user' && msg.runId === requestId;
    if (!currentSessionId || !messages.some((msg) => isNotice(msg) || isQuestion(msg))) return;
    const generation = viewGenerationRef.current;
    try {
      const trace = await api.trace.get(runId);
      if (generation !== viewGenerationRef.current || currentSessionId !== visibleSessionRef.current) return;
      const answer = releasedAnswer(trace);
      if (trace.run_id !== runId || trace.session_id !== currentSessionId || !answer) {
        throw new Error('Replay answer could not be matched to this conversation.');
      }
      const snapshot = trace.data_snapshot;
      const replayed: ChatMessage = {
        id: runId,
        role: 'assistant',
        content: answer,
        finalAnswer: answer,
        abstention: savedAbstention(trace),
        timestamp: formatMessageTimestamp(trace.completed_at ?? undefined),
        runId,
        modelUsed: trace.model_name ?? undefined,
        providerUsed: trace.provider_used ?? undefined,
        governedMode: snapshot?.governed_mode ?? messages.find(isNotice)?.governedMode,
        completion: snapshot?.completion,
        warnings: Array.isArray(snapshot?.warnings)
          ? snapshot.warnings.filter((warning): warning is string => typeof warning === 'string') : undefined,
        confidenceDisplay: snapshot?.confidence_display,
        providerCallBudget: snapshot?.provider_call_budget,
        unsupportedClaimCount: unsupportedClaimCount(snapshot?.convergence),
      };
      setMessages((previous) => {
        if (previous.some((msg) => msg.role === 'assistant' && msg.runId === runId)) {
          return previous.filter((msg) => !isNotice(msg));
        }
        if (previous.some(isNotice)) return previous.map((msg) => isNotice(msg) ? replayed : msg);
        return previous.some(isQuestion) ? [...previous, replayed] : previous;
      });
    } catch {
      if (generation === viewGenerationRef.current) {
        toast('Replay completed. Open the saved run in Replay Queue to verify the answer.', 'warning');
      }
    }
  };

  const handleSend = async (approvedPrompt?: string) => {
    const normalizedInput = approvedPrompt ?? (strictInputSanitization
      ? sanitizeTextInput(inputValue)
      : inputValue.trim());

    if (!normalizedInput || uploading || isLoading || activeRequestRef.current || (confirmation && !approvedPrompt)) return;

    const fallbackPreference = readLocalStorageItem('dle.desktop.providerFallback');
    if (!fallbackPreference.ok) {
      toast('The provider fallback setting is unavailable. Check your settings before sending.', 'error');
      return;
    }
    const desktopFallbackEnabled = fallbackPreference.value === 'enabled';

    const budgetRatios = providerBudget
      ? [
          providerBudget.daily.calls / Math.max(1, providerBudget.limits.daily_calls),
          providerBudget.monthly.calls / Math.max(1, providerBudget.limits.monthly_calls),
          providerBudget.daily.tokens_total / Math.max(1, providerBudget.limits.daily_tokens),
          providerBudget.monthly.tokens_total / Math.max(1, providerBudget.limits.monthly_tokens),
        ]
      : [];
    const budgetWarningRequired = Math.max(0, ...budgetRatios) >= 0.8;
    const budgetWarningConfirmed = approvedPrompt ? true : budgetWarningRequired
      ? window.confirm('Provider usage has crossed an 80% warning threshold. Send this governed request within the remaining server limit?')
      : false;
    if (budgetWarningRequired && !budgetWarningConfirmed) return;

    const requestId = crypto.randomUUID();
    const userMsg: ChatMessage = {
      id: requestId,
      role: 'user',
      content: normalizedInput,
      timestamp: formatMessageTimestamp(new Date().toISOString())
    };

    setConfirmation(null);
    setContextError(false);
    if (approvedPrompt) composerRef.current?.focus();
    setIsLoading(true);
    activeRequestRef.current = requestId;
    const generation = viewGenerationRef.current;
    const isCurrentView = () => viewGenerationRef.current === generation && activeRequestRef.current === requestId;
    const restoreCancelFocus = () => {
      // Cancel hands focus to the composer while awaiting a response. On a
      // confirmed cancellation, return to the same control as it becomes Send
      // unless the user has moved on or started a draft.
      const origin = cancelOriginRef.current;
      const composer = composerRef.current;
      if (isCurrentView() && origin?.requestId === requestId && composer &&
          document.activeElement === composer && !composer.value) {
        origin.button.focus();
      }
    };
    const pending = { id: requestId, prompt: normalizedInput, cancelled: false };
    pendingSendRef.current = pending;
    let sessionId = currentSessionId ?? undefined;
    let transcript = messages;
    if (sessionId && (historyWindow?.cursor || loadingHistory || historyError)) {
      try {
        transcript = await readCompleteHistory(sessionId, normalizeApiMessage, messages, historyWindow);
      } catch {
        if (!isCurrentView()) return;
        pendingSendRef.current = null;
        activeRequestRef.current = null;
        setIsLoading(false);
        setContextError(true);
        composerRef.current?.focus();
        reportClientError('Conversation context unavailable', { module: 'ChatInterface', action: 'loadSendContext' });
        return;
      }
      if (!isCurrentView()) return;
    }
    setMessages(prev => [...prev, userMsg]);
    setInputValue(current => current === inputValue ? '' : current);
    const gatewayMessages = buildGatewayMessages(transcript, userMsg);
    const sentMode = mode === 'quad' ? 'enhanced' : 'standard';
    // Saved question/answer IDs are independent of the client request ID.
    // Both rows share the gateway run, even if only the question was saved.
    const bindQuestion = (payload?: GatewayTracePayload) => {
      const runId = extractGatewayTraceFields(payload).runId;
      if (runId && isCurrentView()) {
        setMessages(current => current.map(message =>
          message.id === requestId ? { ...message, runId } : message));
      }
    };

    try {
      // A later send can share this session promise. Cancel only this turn.
      sessionId = await ensureCurrentSession(generation).finally(() => {
        if (pendingSendRef.current === pending) pendingSendRef.current = null;
      });
      if (pending.cancelled || !isCurrentView()) return;
      setActiveRequestId(requestId);
      // Use the centralized API
      const data = await api.chat.sendMessage({
        messages: gatewayMessages,
        request_id: requestId,
        mode: mode,
        session_id: sessionId,
        run_ukg_pipeline: true,
        meta: { budget_warning_confirmed: budgetWarningConfirmed, ...(desktopFallbackEnabled ? { desktop_fallback_enabled: true } : {}) },
      });
      bindQuestion(data);
      
      if (hasWrittenAnswer(data)) {
        const traceFields = extractGatewayTraceFields(data);
        const assistantMsg: ChatMessage = {
          id: crypto.randomUUID(),
          role: 'assistant',
          content: data.response,
          finalAnswer: data.response,
          abstention: explainAbstention(data),
          timestamp: formatMessageTimestamp(new Date().toISOString()),
          governedMode: data.mode,
          traces: data.trace_summary as TracePipeline | undefined,
          ...traceFields,
          completion: data.completion,
          confidenceDisplay: data.confidence_display,
          providerCallBudget: data.provider_call_budget,
          warnings: data.warnings,
          unsupportedClaimCount: unsupportedClaimCount(data.convergence),
        };
        if (isCurrentView()) {
          setMessages(prev => assistantMsg.runId && prev.some((msg) => msg.role === 'assistant' && msg.runId === assistantMsg.runId)
            ? prev.map((msg) => msg.role === 'assistant' && msg.runId === assistantMsg.runId ? assistantMsg : msg)
            : [...prev, assistantMsg]);
        }
      } else {
        if (data?.status === 'cancelled') restoreCancelFocus();
        const blocked = policyBlockReason(data?.failure);
        const queued = !blocked && data?.queued;
        const receipt = queueReceipt(data?.queue_item);
        const timedOut = (receipt.failureClass || replayableFailureClass(null, data)) === 'timeout';
        const reason = timedOut ? 'The provider timed out.' : 'The request returned no written answer.';
        if (queued) setQueueRevision((value) => value + 1);
        const notice: ChatMessage = {
          id: crypto.randomUUID(),
          role: 'assistant',
          notice: queued ? { kind: 'queued', queueId: receipt.queueId } : { kind: blocked ? 'blocked' : 'failed' },
          content: blocked ?? (queued
            ? `${reason} The local desktop queue saved this request. Check provider usage before retrying from Replay Queue to avoid duplicate charges.`
            : `${reason} Check the trace before resubmitting.`),
          governedMode: data?.mode ?? sentMode,
          timestamp: formatMessageTimestamp(new Date().toISOString()),
          ...extractGatewayTraceFields(data),
        };
        if (isCurrentView()) setMessages(prev => [...prev, notice]);
      }
      if (isCurrentView()) {
        setIsLoading(false);
        activeRequestRef.current = null;
        setActiveRequestId(null);
        if (sessionId && pendingHistoryRefreshRef.current.has(sessionId)) {
          setHistoryRefresh((value) => value + 1);
        }
      } else if (hasWrittenAnswer(data) && sessionId) {
        pendingHistoryRefreshRef.current.add(sessionId);
        if (visibleSessionRef.current === sessionId && !activeRequestRef.current) {
          setHistoryRefresh((value) => value + 1);
        }
      }

      // Sidebar refresh is independent of the completed chat request.
      const sessionData = await api.chat.listSessions().catch(() => null);
      if (generation === viewGenerationRef.current && !activeRequestRef.current) {
        if (Array.isArray(sessionData?.sessions)) {
          setSessions(sessionData.sessions);
          setSessionState('ready');
        } else {
          setSessionState('failed');
        }
      }

    } catch (error) {
      if (pending.cancelled) return;
      reportClientError(error, {
        module: 'ChatInterface',
        action: 'sendMessage',
      });
      const errorPayload = getGatewayErrorPayload(error);
      bindQuestion(errorPayload);
      const blocked = policyBlockReason(errorPayload?.failure);
      const code = (errorPayload as { code?: string } | undefined)?.code;
      const keyRejected = error instanceof ApiError && error.status === 401 && code === 'INVALID_API_KEY';
      const requestCancelled = error instanceof ApiError && error.status === 409 && code === 'REQUEST_CANCELLED';
      const needsConfirmation = error instanceof ApiError && error.status === 409 && code === 'BUDGET_WARNING_CONFIRMATION_REQUIRED';
      const failureClass = blocked || keyRejected || requestCancelled || needsConfirmation ? null : replayableFailureClass(error, errorPayload);
      if (needsConfirmation && isCurrentView()) {
        setMessages(current => current.filter(message => message.id !== userMsg.id));
        setConfirmation({ prompt: normalizedInput, mode });
        setInputValue(current => current || normalizedInput);
        setIsLoading(false);
        activeRequestRef.current = null;
        setActiveRequestId(null);
        return;
      }

      // Explain local contention and provider limits without queuing a replay.
      if (error instanceof ApiError && error.status === 429) {
        const rateLimitMsg: ChatMessage = {
          id: crypto.randomUUID(),
          role: 'assistant',
          content: quotaMessage(code, error.retryAfter),
          notice: { kind: 'failed' },
          governedMode: sentMode,
          timestamp: formatMessageTimestamp(new Date().toISOString()),
          ...extractGatewayTraceFields(errorPayload),
        };
        if (isCurrentView()) {
          setMessages(prev => [...prev, rateLimitMsg]);
          setIsLoading(false);
          activeRequestRef.current = null;
          setActiveRequestId(null);
        }
        return;
      }

      let receipt: ChatResponse | null = null;
      if (failureClass && sessionId) {
        receipt = await request<ChatResponse>('/gateway/offline-queue', {
          method: 'POST',
          body: JSON.stringify({
            failure_class: failureClass,
            payload: {
              request_id: requestId,
              messages: gatewayMessages,
              mode,
              session_id: sessionId,
              run_ukg_pipeline: true,
            },
          }),
        }).catch(() => null);
      }
      const queuedLocally = receipt?.queued === true;
      if (queuedLocally) setQueueRevision((value) => value + 1);
      let content: string;
      if (requestCancelled) {
        restoreCancelFocus();
        content = 'The request was cancelled. Check the trace and provider usage before resubmitting.';
      } else if (keyRejected) {
        content = 'The model provider rejected its API key. Check the provider key in Settings before sending again.';
      } else if (blocked) {
        content = blocked;
      } else if (queuedLocally) {
        content = 'Your request could not be completed and was added to the encrypted local replay queue.';
      } else if (failureClass) {
        content = 'Your request could not be completed. Encrypted replay is disabled or unavailable, so it was not queued.';
      } else {
        content = 'Your request could not be completed. This failure is not safe to replay automatically.';
      }
      const errorMsg: ChatMessage = {
        id: crypto.randomUUID(),
        role: 'assistant',
        content,
        notice: queuedLocally ? { kind: 'queued', queueId: queueReceipt(receipt?.queue_item).queueId } : { kind: blocked ? 'blocked' : 'failed' },
        governedMode: sentMode,
        timestamp: formatMessageTimestamp(new Date().toISOString()),
        ...extractGatewayTraceFields(errorPayload),
      };
      if (isCurrentView()) {
        setMessages(prev => [...prev, errorMsg]);
        setIsLoading(false);
        activeRequestRef.current = null;
        setActiveRequestId(null);
      }
    } finally {
      if (cancelOriginRef.current?.requestId === requestId) cancelOriginRef.current = null;
      if (!pending.cancelled) setBudgetRevision(value => value + 1);
    }
  };

  const handleCancel = async (button: HTMLButtonElement) => {
    const pending = pendingSendRef.current;
    if (pending && pending.id === activeRequestRef.current) {
      pending.cancelled = true;
      pendingSendRef.current = null;
      activeRequestRef.current = null;
      setMessages(current => current.filter(message => message.id !== pending.id));
      setInputValue(current => current || pending.prompt);
      setIsLoading(false);
      composerRef.current?.focus();
      toast('Message cancelled before sending.', 'info');
      return;
    }
    if (!activeRequestId) return;
    cancelOriginRef.current = { requestId: activeRequestId, button };
    composerRef.current?.focus();
    await request(`/gateway/requests/${activeRequestId}/cancel`, { method: 'POST' })
      .then(() => toast('Cancellation requested.', 'info', 2500))
      .catch(() => toast('The request already finished or could not be cancelled.', 'warning', 3000));
  };

  const handleNewChat = () => {
    viewGenerationRef.current += 1;
    uploadAbort.current?.abort();
    uploadAbort.current = null;
    setUploading(false);
    setConfirmation(null);
    setLoadingHistory(false);
    setHistoryError(false);
    setContextError(false);
    if (pendingSendRef.current) setInputValue('');
    pendingSendRef.current = null;
    activeRequestRef.current = null;
    setCurrentSessionId(null);
    setHistoryWindow(null);
    draftSessionIdRef.current = null;
    sessionCreationRef.current = null;
    setMessages([]);
    setIsLoading(false);
    setActiveRequestId(null);
    setActiveStageName(null);
  };

  const selectSession = (id: string) => {
    if (id === currentSessionId) {
      if (historyError) setHistoryRefresh((value) => value + 1);
      return;
    }
    viewGenerationRef.current += 1;
    uploadAbort.current?.abort();
    uploadAbort.current = null;
    setUploading(false);
    setConfirmation(null);
    setLoadingHistory(true);
    setHistoryError(false);
    setContextError(false);
    if (pendingSendRef.current) setInputValue('');
    pendingSendRef.current = null;
    activeRequestRef.current = null;
    setMessages([]);
    setIsLoading(false);
    setActiveRequestId(null);
    setActiveStageName(null);
    setHistoryWindow(null);
    setCurrentSessionId(id);
  };

  const prepareContinuation = () => {
    setInputValue(
      'Continue the prior answer from where it stopped. Do not repeat completed material. Finish the unanswered parts of my request.',
    );
    window.requestAnimationFrame(() => composerRef.current?.focus());
  };

  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!autoOpenUpload) return;
    const timer = window.setTimeout(() => {
      fileInputRef.current?.click();
    }, 150);

    return () => {
      window.clearTimeout(timer);
    };
  }, [autoOpenUpload]);

  useEffect(() => {
    if (autoOpenUpload) {
      return;
    }

    composerRef.current?.focus();
  }, [autoOpenUpload]);

  const handleFileUpload = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    const control = event.currentTarget;
    control.value = '';
    if (activeRequestRef.current || uploadAbort.current) return;
    const validation = chatUpload(file);
    const fileNotice = (message: string) => setMessages(current => [...current, {
      id: crypto.randomUUID(), role: 'assistant', content: message, notice: { kind: 'failed' },
      timestamp: formatMessageTimestamp(new Date().toISOString()),
    }]);
    if (!validation.valid) {
      fileNotice(validation.reason || 'Unsupported file upload.');
      return;
    }

    const controller = new AbortController();
    // Retain the same correlation ID the API client sends. Video failures
    // have a closed response body and may only echo the ID in headers.
    const uploadReference = crypto.randomUUID();
    uploadAbort.current = controller;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const endpoint = validation.video ? '/multimodal/video/analyze' : '/multimodal/document/process';
      const data = await request<unknown>(endpoint, {
        method: 'POST', body: formData, signal: controller.signal,
        headers: { 'X-Correlation-ID': uploadReference },
      });
      if (controller.signal.aborted) return;
      const result = uploadResult(data, validation.video);
      if (!result) {
        fileNotice('No analysis was available. Check the file format and processing service before trying again.');
        return;
      }
      const timestamp = formatMessageTimestamp(new Date().toISOString());
      setMessages(current => [...current, {
        id: crypto.randomUUID(), role: 'user', content: 'Uploaded file: ' + sanitizeFileName(file.name), timestamp,
      }, {
        id: crypto.randomUUID(), role: 'assistant', content: 'File processed successfully. Analysis: ' + result, timestamp,
      }]);
    } catch (error) {
      if (controller.signal.aborted) return;
      reportClientError(error, { module: 'ChatInterface', action: 'fileUpload' });
      const details = error instanceof ApiError ? error.payload as { request_id?: unknown; code?: string; max_size_bytes?: number } : null;
      const ref = details?.request_id ?? (details?.code === 'VIDEO_ANALYSIS_FAILED' ? uploadReference : undefined);
      const reference = typeof ref === 'string' && /^[\w-]{1,128}$/.test(ref) ? ' Reference ' + ref + '.' : '';
      const reason = error instanceof ApiError && error.status === 413 && typeof details?.max_size_bytes === 'number'
        ? 'Upload exceeds the server limit of ' + (details.max_size_bytes / 1048576).toLocaleString() + ' MiB. Choose a smaller file.'
        : details?.code === 'VIDEO_ANALYSIS_FAILED'
        ? 'Video analysis failed. Check the recording and configured vision model before trying again.'
        : error instanceof ApiError && [400, 413, 415, 422].includes(error.status)
        ? 'Check file size, format and content. ' + uploadHints.description
        : 'File processing is unavailable. Check the service in Settings before trying again.';
      fileNotice(reason + reference);
    } finally {
      if (uploadAbort.current === controller) {
        uploadAbort.current = null;
        setUploading(false);
      }
    }
  };

  const hasExecutedQuery = useMemo(
    () => messages.some((message) => message.role === 'user'),
    [messages]
  );
  const selectedTraceId = activeRequestId || visibleMessages.findLast((message) => message.runId)?.runId || null;
  const searchNote = searchExplanation(recordedTrace?.stages, recordedTrace?.runId);

  useEffect(() => {
    let cancelled = false;
    if (!selectedTraceId || activeRequestId) return () => { cancelled = true; };
    void api.trace.getStages(selectedTraceId).then(({ stages }) => {
      if (cancelled) return;
      if (stages?.some((stage) => stage.run_id != null && stage.run_id !== selectedTraceId)) {
        setRecordedTrace({ runId: selectedTraceId, trace: null, unavailable: true });
        return;
      }
      const steps: TracePipeline['steps'] = (stages || []).map((stage) => {
        const status: TracePipeline['steps'][number]['status'] =
          ['completed', 'success', 'ok', 'pass'].includes(stage.status) ? 'completed' :
          ['running', 'processing'].includes(stage.status) ? 'processing' :
          ['failed', 'error'].includes(stage.status) ? 'error' :
          ['cancelled', 'canceled'].includes(stage.status) ? 'cancelled' :
          stage.status === 'blocked' ? 'blocked' :
          ['skipped', 'not_enabled'].includes(stage.status) ? 'skipped' : 'pending';
        return { id: stage.stage_id, name: stage.name, status, durationMs: stage.duration_ms ?? undefined,
          percentage: status === 'completed' ? 100 : 0, timestamp: stage.occurred_at || stage.start_time || '', details: stage.outputs };
      });
      setRecordedTrace({ runId: selectedTraceId, stages, trace: { steps, currentStepId: steps.at(-1)?.id || '', totalDurationMs: 0, estimatedTotalMs: 0, overallProgress: 0 }, unavailable: false });
    }).catch(() => { if (!cancelled) setRecordedTrace({ runId: selectedTraceId, trace: null, unavailable: true }); });
    return () => { cancelled = true; };
  }, [selectedTraceId, activeRequestId]);

  const sessionPicker = (
    <aside
      className={isWideViewport
        ? 'flex w-56 shrink-0 flex-col border-r border-slate-200 dark:border-white/10'
        : 'relative flex min-w-0 flex-wrap items-center gap-2'}
      aria-label="Recent chat sessions"
      onBlur={event => {
        if (!event.currentTarget.contains(event.relatedTarget)) setSessionsOpen(false);
      }}
      onKeyDown={event => {
        if (!isWideViewport && event.key === 'Escape' && sessionsOpen) {
          sessionField.current?.focus();
          setSessionsOpen(false);
        }
      }}
    >
         <Button
           className={cn('h-9 gap-2 rounded-xl bg-blue-600 px-3 text-white hover:bg-blue-700', isWideViewport && 'mx-3 mt-3')}
           onClick={() => { setSessionsOpen(false); void handleNewChat(); }}
           data-testid="new-chat-button"
         >
            <Plus className="h-4 w-4" /> New Chat
         </Button>
         <div className={cn('relative', isWideViewport ? 'm-3' : 'min-w-0 flex-1 basis-40')}>
            <Search className="pointer-events-none absolute left-2.5 top-2.5 z-10 h-4 w-4 text-slate-500 dark:text-gray-400" aria-hidden="true" />
            <Input
              ref={sessionField}
              placeholder="Recent chats"
              aria-label="Search chat sessions"
              aria-controls="chat-session-list"
              value={sessionSearch}
              onFocus={() => setSessionsOpen(true)}
              onClick={() => setSessionsOpen(true)}
              onChange={event => { setSessionSearch(event.target.value); setSessionsOpen(true); }}
              className="h-9 rounded-xl border-slate-300 bg-transparent pl-8 dark:border-white/15"
            />
         </div>
         <div
           id="chat-session-list"
           hidden={!isWideViewport && !sessionsOpen}
           className={isWideViewport ? 'min-h-0 flex-1' : 'absolute left-0 top-full z-40 mt-2 h-[min(24rem,55vh)] w-[min(21rem,100%)] rounded-xl border border-slate-200 bg-white shadow-xl dark:border-white/15 dark:bg-slate-900'}
         >
         <ScrollArea className="h-full">
            <div className="p-4 space-y-6">
               <div>
                  <h3 className="text-xs font-bold text-slate-500 dark:text-gray-400 uppercase tracking-wider mb-2 flex items-center gap-2">
                     <Calendar className="h-3 w-3" /> Recent Sessions
                  </h3>
                  <div className="space-y-1">
                     {sessionState === 'loading' && <p role="status">Loading recent sessions…</p>}
                     {sessionState === 'failed' && (
                       <div role="alert">
                         Recent sessions are unavailable.
                         <Button type="button" variant="outline" onClick={() => {
                           setSessionState('loading');
                           setSessionRetry(value => value + 1);
                         }}>Retry sessions</Button>
                       </div>
                     )}
                     {filteredSessions.length > 0 ? (
                       filteredSessions.map((s) => (
                        <Button 
                          key={s.id} 
                          variant="ghost" 
                          className={cn(
                            "w-full justify-start text-sm h-10 px-2 font-normal hover:bg-slate-200/70 dark:hover:bg-white/5 hover:text-slate-900 dark:hover:text-white rounded-md truncate",
                            currentSessionId === s.id ? "bg-slate-200 dark:bg-white/10 text-slate-900 dark:text-white font-medium border border-slate-300/70 dark:border-white/5" : "text-slate-600 dark:text-gray-400"
                          )}
                          aria-current={s.id === currentSessionId ? 'true' : undefined}
                          onClick={() => {
                            selectSession(s.id);
                            setSessionsOpen(false);
                            composerRef.current?.focus();
                          }}
                        >
                           {s.title || "Untitled Session"}
                        </Button>
                       ))
                     ) : sessionState === 'ready' && (
                       <div className="text-xs text-slate-500 dark:text-gray-400 px-2 italic py-4">{sessions.length ? 'No matching sessions' : 'No recent sessions found'}</div>
                     )}
                  </div>
               </div>
            </div>
         </ScrollArea>
         </div>
    </aside>
  );

  return (
    <div className="relative flex h-full overflow-hidden font-sans text-gray-900 dark:text-white">
      {isWideViewport && sessionPicker}
      <ChatArea className="relative flex min-w-0 flex-1 flex-col" data-testid="main-chat-area" aria-label="Chat interface">
         <div className="relative z-30 flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3 py-2 dark:border-white/10">
            {!isWideViewport && sessionPicker}
            <h1 className="flex min-w-0 flex-wrap items-center gap-2 text-sm font-semibold text-slate-900 dark:text-gray-100" data-testid="app-header">
               <span>DataLogicEngine AI Assistant</span>
            </h1>
            <div className="flex min-w-0 flex-wrap items-center gap-2">
               <span className="sr-only">
                 {currentSessionId ? `Session ${currentSessionId.slice(0, 8)}` : 'No active session'}
               </span>
               <Button asChild variant="ghost" size="sm" className="h-8 gap-2 border border-slate-300/70 dark:border-white/10 hover:bg-slate-200/70 dark:hover:bg-white/5 text-slate-700 dark:text-gray-300">
                  <Link href="/settings" title="Settings"><Settings className="h-4 w-4" /><span className="sr-only">Settings</span></Link>
               </Button>
               <Button
                 type="button"
                 variant="ghost"
                 size="icon"
                 className="h-8 w-auto gap-1.5 border border-slate-300/70 px-2 text-xs dark:border-white/10"
                 aria-label={tracePaneOpen ? 'Hide trace explorer' : 'Show trace explorer'}
                 ref={traceToggle}
                 aria-controls="chat-trace-explorer-pane"
                 aria-expanded={tracePaneOpen}
                 onClick={() => setTracePanePreference(!tracePaneOpen)}
               >
                 {tracePaneOpen
                   ? <PanelRightClose className="h-4 w-4" aria-hidden="true" />
                   : <PanelRightOpen className="h-4 w-4" aria-hidden="true" />}
                 Trace
               </Button>
                <OfflineQueueManager refreshKey={queueRevision} onReplayed={showReplayAnswer} />
             </div>
         </div>

         {uploading && <p className="px-6 py-2" role="status">Processing attachment…</p>}
         {isLoading && !activeRequestId && <p className="px-6 py-2" role="status">Preparing conversation…</p>}
         {loadingHistory && <p className="px-6 py-2" role="status">Loading conversation…</p>}
         {!loadingHistory && historyError && (
           <div className="px-6 py-2" role="alert">
             Could not load this conversation.
             <Button variant="outline" onClick={() => setHistoryRefresh(value => value + 1)}>Retry conversation</Button>
           </div>
         )}
         {contextError && (
           <p className="px-6 py-2" role="alert">
             Could not load the complete conversation. Your message was not sent. Try sending again.
           </p>
         )}
         {/* Messages */}
         {!messages.length && !loadingHistory && !historyError && !isLoading && (
              <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 overflow-auto px-3 text-center">
                <Bot className="h-10 w-10 rounded-2xl bg-blue-600 p-2 text-white" aria-hidden="true" />
                <p className="text-2xl font-semibold tracking-tight">What can I help you with?</p>
                <p className="max-w-md text-sm text-slate-600 dark:text-slate-400">Ask a question or attach a document to review.</p>
              </div>
         )}
         <div ref={messageViewport} className={cn('min-h-0 space-y-6 overflow-y-auto overscroll-contain px-4 sm:px-6', messages.length ? 'flex-1 py-5' : 'h-0')} data-testid="messages-container" aria-live="polite" aria-busy={isLoading}>
            {historyWindow && (hiddenCount > 0 || historyWindow.cursor) && (
              <div className="flex flex-col items-center gap-2">
                {earlierState === 'failed' && <p role="alert">Could not load earlier messages. Try again.</p>}
                <Button type="button" variant="outline" className="gap-2 rounded-full text-sm"
                  aria-disabled={earlierState === 'loading' || loadingHistory}
                  onClick={event => void loadEarlier(event.currentTarget)}>
                  <ArrowUp aria-hidden="true" className="h-4 w-4" />
                  {earlierState === 'loading' ? 'Loading earlier messages…' : 'Load earlier messages'}
                  {!historyWindow.cursor && (
                    <span className="text-xs text-slate-600 dark:text-slate-400">({hiddenCount.toLocaleString()} left)</span>
                  )}
                </Button>
              </div>
            )}
            {visibleMessages.map((msg) => (
                <div key={msg.id} data-testid="message-item" tabIndex={-1} className="mx-auto flex max-w-4xl gap-3 focus-visible:outline-2 focus-visible:outline-blue-500">
                   <div className={cn('min-w-0 space-y-2 [overflow-wrap:anywhere]', msg.role === 'user'
                     ? 'ml-auto max-w-[85%] rounded-2xl rounded-br-md bg-blue-50 px-4 py-3 dark:bg-blue-950/60'
                     : 'flex-1')}>
                      <div className="flex flex-wrap items-center gap-2">
                         {msg.role === 'assistant' && <Bot className="h-6 w-6 rounded-lg bg-blue-600 p-1 text-white" aria-hidden="true" />}
                         <span className="text-sm font-semibold text-slate-900 dark:text-gray-200">{msg.notice ? 'Request status' : msg.role === 'assistant' ? 'DataLogicEngine Assistant' : 'User'}</span>
                         <span className="text-xs text-slate-500 dark:text-gray-400">{msg.timestamp}</span>
                      {msg.role === 'assistant' && msg.governedMode && (
                         <div className="flex items-center gap-2 text-xs text-blue-600 dark:text-blue-400 bg-blue-500/10 px-2 py-1 rounded-md max-w-full border border-blue-500/20">
                            <Zap className="h-3 w-3" />
                            {msg.governedMode === 'enhanced'
                              ? 'Enhanced Mode'
                              : msg.governedMode === 'local_review'
                                ? 'Local Review Mode'
                                : 'Standard Mode'}
                         </div>
                      )}

                      {msg.role === 'assistant' && msg.modelUsed && !['unknown', 'none', 'offline-queue'].includes(msg.modelUsed.toLowerCase()) && (
                         <div className="flex items-center gap-1.5 text-xs text-violet-700 dark:text-violet-300 bg-violet-500/10 px-2 py-1 rounded-md min-w-0 max-w-full border border-violet-500/20">
                            <Target className="h-3 w-3 shrink-0" />
                            <span>
                              {msg.notice || msg.abstention ? 'Attempted model' : 'Answered by'} {msg.providerUsed ? `${msg.providerUsed} · ` : ''}{msg.modelUsed}
                            </span>
                         </div>
                      )}
                      {msg.role === 'assistant' && msg.modelStatus === 'unavailable' && (
                        <p className="text-xs text-slate-500">Model unavailable for this answer.</p>
                      )}
                      {msg.role === 'assistant' && msg.modelUsed === 'offline-queue' && (
                        <p className="text-xs text-slate-500">Queue: offline-queue (no model has answered yet).</p>
                      )}

                      </div>
                      <div data-message-body className={cn('text-base leading-relaxed text-slate-800 dark:text-slate-200', msg.role === 'user' && 'whitespace-pre-wrap')}>
                         {msg.notice ? (
                            <div className="space-y-3">
                              <div role="status" className="rounded-md border border-amber-500/50 bg-amber-500/10 p-3">
                                <strong>{msg.notice.kind === 'blocked' ? 'Request blocked' : msg.notice.kind === 'queued' ? 'No answer received · Queued' : 'No answer received'}</strong>
                                <p>{msg.content}</p>
                              </div>
                              {(msg.runId || msg.auditTrail) && (
                                <ChatTracePanel runId={msg.runId} auditTrail={msg.auditTrail} />
                              )}
                            </div>
                         ) : msg.role === 'assistant' ? (
                            <div className="space-y-4">
                               {msg.abstention ? (
                                 <div role="status" className="space-y-2 rounded-lg border border-amber-500/50 bg-amber-500/10 p-3 text-amber-950 dark:text-amber-100">
                                   <strong>Answer withheld</strong>
                                   <p>{msg.abstention.explanation}</p>
                                   {msg.abstention.noSources && recordedTrace?.runId === msg.runId && searchNote && <p>{searchNote}</p>}
                                   <div className="flex flex-wrap gap-4 text-sm font-medium">
                                     {msg.abstention.noSources && (
                                       <button type="button" className="inline-flex items-center gap-1 underline underline-offset-4" disabled={isLoading || uploading}
                                         aria-describedby="chat-upload-guidance" onClick={() => fileInputRef.current?.click()}>
                                         <Paperclip className="h-4 w-4" aria-hidden="true" /> Attach a document
                                       </button>
                                     )}
                                     {msg.runId && <Link className="underline underline-offset-4" href={'/runs/view?id=' + encodeURIComponent(msg.runId)}>Review this trace</Link>}
                                   </div>
                                 </div>
                               ) : <AnswerContent text={msg.finalAnswer || msg.content} />}
                               <button type="button" className="text-xs underline" onClick={() => {
                                 if (!navigator.clipboard?.writeText) {
                                   toast('Could not copy the answer.', 'error');
                                   return;
                                 }
                                 void navigator.clipboard.writeText(msg.abstention?.explanation || msg.finalAnswer || msg.content).then(
                                   () => toast(msg.abstention ? 'Explanation copied.' : 'Answer copied.', 'success'),
                                   () => toast('Could not copy the answer.', 'error'),
                                 );
                               }}>{msg.abstention ? 'Copy explanation' : 'Copy answer'}</button>
                               {typeof msg.unsupportedClaimCount === 'number' && msg.unsupportedClaimCount > 0 && (
                                 <p role="status" className="text-xs text-amber-700 dark:text-amber-300">Evidence support was not established for {msg.unsupportedClaimCount} identified claims. This does not mean those claims are false.</p>
                               )}
                               {msg.runId && !msg.abstention?.noSources && <AnswerSources runId={msg.runId} />}
                               {msg.warnings?.includes('provider_fallback_used') && (
                                 <p role="status" className="text-xs text-amber-700 dark:text-amber-300">{fallbackDescription(msg.warnings)}</p>
                               )}

                               {msg.warnings?.some((warning) => /^(?:document|knowledge|chat_memory|truth_memory)_retrieval_failed:|^retrieval_unavailable:/.test(warning)) && (
                                 <p role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                                   Some local knowledge could not be searched for this answer. Check the trace and storage connection before relying on the absence of sources.
                                 </p>
                               )}
                               {msg.warnings?.some((warning) => /^(?:user|assistant)_chat_index_unavailable$/.test(warning)) && (
                                 <p role="status" className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                                   This conversation was saved, but its search index was unavailable. It may not appear in later cross-session recall.
                                 </p>
                               )}

                               {msg.governedMode && (
                                 <div className="text-xs text-slate-500 dark:text-slate-400">
                                   {msg.providerCallBudget
                                     ? `${msg.providerCallBudget.calls_used} of ${msg.providerCallBudget.max_calls} provider attempts used for this governed run.`
                                     : 'Provider-attempt budget was not recorded for this historical message.'}
                                   {msg.governedMode === 'standard' && (
                                     <p className="mt-1">Standard mode does not enable the 12-step refinement workflow. This does not indicate that the answer met a measured governance score threshold.</p>
                                   )}
                                   {msg.governedMode === 'enhanced' && (
                                     <p className="mt-1">Enhanced mode permits one conditional refinement cycle. Open Reasoning Trace to see whether it ran and why.</p>
                                   )}
                                 </div>
                               )}

                               {msg.confidenceDisplay && (
                                 <ConfidenceDisplayCard display={msg.confidenceDisplay} compact />
                               )}

                               {!msg.abstention && msg.completion?.disposition === 'length_limited' && (
                                 <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-amber-800 dark:text-amber-200">
                                   <p className="font-medium">Answer reached the provider output limit.</p>
                                   <p className="mt-1 text-xs">
                                     This response is incomplete. Continuing uses another governed provider attempt and remains subject to the displayed usage budget.
                                   </p>
                                   <Button
                                     type="button"
                                     variant="outline"
                                     size="sm"
                                     className="mt-3"
                                     aria-label="Prepare continuation"
                                     onClick={prepareContinuation}
                                   >
                                     Prepare continuation
                                   </Button>
                                 </div>
                               )}

                               {!msg.abstention && msg.completion?.disposition === 'provider_incomplete' && (
                                 <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                                   The provider returned content but did not confirm that the response completed normally.
                                 </div>
                               )}

                               {/* Detailed Response Analysis */}
                               <DetailedResponseView message={msg} />

                               {(msg.runId || msg.auditTrail) && (
                                  <ChatTracePanel runId={msg.runId} auditTrail={msg.auditTrail} />
                               )}
                            </div>
                         ) : (
                            msg.content
                         )}
                      </div>
                   </div>
                </div>
            ))}
         </div>

         {showJumpToLatest && (
           <button type="button"
             className="mx-auto mb-1 inline-flex shrink-0 items-center gap-1.5 rounded-full border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium shadow-sm dark:border-slate-600 dark:bg-slate-800"
             onClick={event => {
               jumpToLatest();
               if (event.detail === 0) composerRef.current?.focus({ preventScroll: true });
             }}>
             <ArrowDown aria-hidden="true" className="h-4 w-4" /> Jump to latest
           </button>
         )}

         {/* Input Area */}
         <div className="max-h-[50%] shrink-0 overflow-y-auto px-3 pb-2 pt-1 sm:px-6">
            <div className="relative mx-auto max-w-4xl rounded-2xl border border-slate-300 bg-white p-2 shadow-sm focus-within:border-blue-500 focus-within:ring-1 focus-within:ring-blue-500/40 dark:border-slate-700 dark:bg-[#15181e] dark:focus-within:border-blue-400">
               {confirmation && (
                 <div className="p-2" role="alert">
                   Provider usage will reach the warning threshold. Check the remaining allowance below. Daily limits reset at 00:00 UTC.
                   {confirmation.mode === mode && inputValue.trim() === confirmation.prompt && (
                     <Button ref={confirmationButton} type="button" onClick={() => void handleSend(confirmation.prompt)}>
                       Confirm and send
                     </Button>
                   )}
                   <Button variant="outline" onClick={() => { setConfirmation(null); composerRef.current?.focus(); }}>Dismiss</Button>
                 </div>
               )}
               <textarea 
                  ref={composerRef}
                  rows={1}
                  className="block max-h-28 min-h-9 w-full resize-none border-none bg-transparent px-2 py-1 text-base leading-6 text-slate-900 placeholder:text-slate-500 focus:ring-0 dark:text-gray-100 dark:placeholder:text-slate-400 [field-sizing:content]"
                  placeholder="Ask a compliance question..."
                  aria-label="Message composer"
                  aria-keyshortcuts="Control+Enter Meta+Enter"
                  aria-describedby="chat-composer-shortcuts"
                  value={inputValue}
                  onChange={(e) => {
                    const nextValue = strictInputSanitization
                      ? sanitizeTextInput(e.target.value, { trim: false })
                      : e.target.value;
                    setConfirmation(null);
                    setInputValue(nextValue);
                  }}
                  onKeyDown={(event) => {
                    if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
                      event.preventDefault();
                      void handleSend();
                    }
                  }}
               />
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  <input 
                    type="file"
                    accept={uploadHints.accept}
                    disabled={uploading || isLoading}
                    className="hidden" 
                    ref={fileInputRef} 
                    onChange={handleFileUpload}
                    aria-label="Upload file for analysis"
                    title="Upload file"
                  />
                  <Button 
                    variant="ghost" 
                    size="icon" 
                    className="h-8 w-8 text-slate-600 dark:text-gray-400 hover:text-slate-900 dark:hover:text-white hover:bg-slate-200/70 dark:hover:bg-white/5 rounded-lg"
                    onClick={() => fileInputRef.current?.click()}
                    disabled={uploading || isLoading}
                    aria-describedby="chat-upload-guidance"
                    title={uploadHints.description}
                    aria-label="Attach file"
                  >
                    <Paperclip className="h-4 w-4" />
                  </Button>
                  <Button 
                    variant="ghost" 
                    size="sm"
                    className={`h-8 gap-1.5 rounded-lg px-2 text-xs transition-colors ${mode === 'quad' ? 'text-amber-700 dark:text-yellow-400 bg-yellow-400/10' : 'text-amber-700 dark:text-yellow-500/80 hover:text-amber-800 dark:hover:text-yellow-400 hover:bg-yellow-400/10'}`}
                    onClick={() => setMode(prev => prev === 'chat' ? 'quad' : 'chat')}
                    disabled={isLoading || uploading || !!confirmation}
                    aria-label={embedded ? (mode === 'quad' ? 'Enhanced mode' : 'Standard mode') : 'Toggle Quad Persona Mode'}
                    aria-pressed={mode === 'quad'}
                    title="Enhanced mode permits one conditional refinement cycle and at most two provider attempts."
                  >
                    <Zap className="h-4 w-4" /> {mode === 'quad' ? 'Enhanced' : 'Standard'}
                  </Button>
                  {isLoading && (
                    <span
                      role="status"
                      aria-live="polite"
                      data-testid="active-stage-indicator"
                      className="inline-flex min-w-0 max-w-full items-center gap-1.5 rounded-md border border-blue-500/20 bg-blue-500/10 px-2 py-0.5 text-[11px] font-medium text-blue-700 dark:text-blue-300"
                    >
                      <span
                        className="h-1.5 w-1.5 shrink-0 rounded-full bg-blue-500 motion-safe:animate-pulse"
                        aria-hidden="true"
                      />
                      <span className="truncate">
                        {!activeRequestId
                          ? 'Preparing governed request…'
                          : activeStageName
                            ? `Stage: ${activeStageName}`
                            : 'Running governed pipeline…'}
                      </span>
                    </span>
                  )}
                  <span
                    id="chat-composer-shortcuts"
                    className="ml-auto hidden items-center gap-1 text-[11px] text-slate-500 dark:text-slate-400 sm:inline-flex"
                  >
                    <kbd className="rounded border border-slate-300 bg-slate-100 px-1 py-0.5 font-mono text-[10px] text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-300">Ctrl+Enter</kbd>
                    <span>to send</span>
                  </span>
                  <Button
                    className="ml-auto h-9 gap-2 rounded-xl bg-blue-600 px-4 text-sm font-semibold text-white hover:bg-blue-700 sm:ml-1"
                    disabled={uploading || !!confirmation}
                    onClick={(event) => void (isLoading ? handleCancel(event.currentTarget) : handleSend())}
                    aria-label={isLoading ? 'Cancel active request' : 'Send message'}
                  >
                    {isLoading ? 'Cancel' : 'Send'} {isLoading ? <X className="h-3 w-3" /> : <ArrowUp className="h-4 w-4" />}
                  </Button>
                </div>
            </div>
            
            <div className="mx-auto mt-2 max-w-4xl space-y-1 text-xs leading-4 text-slate-600 dark:text-slate-400">
              <p>
                Your provider receives your prompt and may receive attachments, retrieved text, persona context and tool results.
                {' '}{mode === 'quad' ? 'Enhanced mode permits one conditional refinement cycle and at most 2 counted provider attempts.' : 'Standard chat permits 1 counted provider attempt without refinement.'}
                {' '}Dynamic personas can add four calls. Hosted search may use queries derived from your request.
              </p>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <p className="flex min-w-0 items-center gap-1.5">
                  <span className={cn('h-2 w-2 shrink-0 rounded-full', providerBudget ? 'bg-emerald-500' : 'bg-amber-500')} aria-hidden="true" />
                  {providerBudget
                    ? `Today · ${providerBudget.remaining.daily_calls} calls remain · ${providerBudget.daily.tokens_total.toLocaleString()}/${providerBudget.limits.daily_tokens.toLocaleString()} tokens · Pricing ${providerBudget.pricing_status}`
                    : 'Usage unavailable. Requests stop if the server cannot verify the budget.'}
                </p>
                <details className="group grow">
                  <summary className="cursor-pointer text-right font-medium text-blue-700 dark:text-blue-300">Usage and file limits</summary>
                  <div className="mt-2 space-y-1 rounded-xl bg-slate-100 p-3 dark:bg-slate-900">
                    {providerBudget && <p>Today you have used {providerBudget.daily.calls} of {providerBudget.limits.daily_calls} calls. Unknown pricing does not mean zero cost.</p>}
                    <p id="chat-upload-guidance">{uploadHints.description}</p>
                    <p>Graph relationships are used when an eligible local source is retrieved. Saved chats are not automatically verified graph facts.</p>
                    <p>Review cited pages under Sources. Verify generated responses before critical use.</p>
                  </div>
                </details>
              </div>
            </div>
         </div>
      </ChatArea>

      {tracePaneOpen && (
        <aside
          id="chat-trace-explorer-pane"
          className="absolute inset-y-0 right-0 z-40 flex w-[min(100%,24rem)] max-w-full shrink-0 flex-col overflow-auto border-l border-slate-200 bg-white dark:border-white/10 dark:bg-[#11141a] xl:static xl:min-w-80 xl:max-w-[32vw]"
          onKeyDown={event => {
            if (event.key === 'Escape' && !event.defaultPrevented) {
              setTracePanePreference(false);
              traceToggle.current?.focus();
            }
          }}
          style={{ resize: 'horizontal' }}
          aria-label="Trace explorer pane"
        >
          <button type="button" className="flex items-center justify-end gap-1 p-2 text-sm xl:hidden"
            onClick={() => { setTracePanePreference(false); traceToggle.current?.focus(); }}>
            <X className="h-4 w-4" aria-hidden="true" /> Close trace
          </button>
          <div className="border-b border-white/5 p-3">
            <TraceVisualizer trace={recordedTrace?.runId === selectedTraceId && !activeRequestId ? recordedTrace.trace : null} hasExecutedQuery={hasExecutedQuery} loadState={activeRequestId ? 'loading' : selectedTraceId ? recordedTrace?.runId !== selectedTraceId ? 'loading' : recordedTrace.unavailable ? 'unavailable' : undefined : undefined} />
          </div>
          <div className="min-h-[32rem] flex-1">
            <LiveTracePanel
              key={`${selectedTraceId || 'empty'}-${activeRequestId ? 'live' : 'saved'}`}
              activeRunId={selectedTraceId}
              scopeToRun
              isRequestActive={!!activeRequestId}
              savedStages={activeRequestId ? undefined : recordedTrace?.runId === selectedTraceId ? recordedTrace.stages : null}
              onActiveStageChange={setActiveStageName}
            />
          </div>
        </aside>
      )}

    </div>
  );
}
