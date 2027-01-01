import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';
import { request } from '@/lib/api';
import type {
  ConfidenceDisplay,
  KAExecutionFeed,
  KAExecutionFeedItem,
  TraceRefinementDisposition,
} from '@/lib/api/types';
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Badge } from "@/components/ui/badge";
import {
  Activity,
  Clock,
  RefreshCw,
  ShieldCheck,
  AlertCircle,
  ChevronRight
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { ConfidenceDisplayCard } from './ConfidenceDisplayCard';
import { useTraceStream } from '@/hooks/useTraceStream';
import { RefinementDispositionCard } from './RefinementDispositionCard';

interface TraceRunRecord {
  run_id: string;
  status?: string;
  created_at?: string;
  completed_at?: string;
  input_message?: string;
  scores?: {
    confidence?: number;
    entropy?: number;
    bias_risk?: number;
  };
  data_snapshot?: {
    confidence_display?: ConfidenceDisplay | null;
    refinement_disposition?: TraceRefinementDisposition | null;
  } | null;
}

interface TraceStageRecord {
  run_id?: string;
  stage_id: string;
  name: string;
  status?: string;
  stage_type?: string;
  layer_index?: number | null;
  step_index?: number | null;
  occurred_at?: string | null;
  error_code?: string | null;
  timing?: {
    start_time?: string | null;
    end_time?: string | null;
    duration_ms?: number | null;
  };
  sequence?: number;
  narrative?: string;
}

interface ReasoningLayerProgress {
  active_run_id: string | null;
  status: string;
  current_layer: number | null;
  layer_name: string | null;
  kas_running: Array<{
    ka_id: string;
    ka_name?: string | null;
    status?: string;
    confidence?: number | null;
    duration_ms?: number | null;
  }>;
  confidence_so_far: number | null;
  confidence_display?: ConfidenceDisplay | null;
  persona_confidences: Array<{
    persona: string;
    confidence: number;
    status?: string;
  }>;
  frost_snapshot_count: number;
}

function formatStatus(value?: string): string {
  if (!value) return 'unknown';
  return value.replace(/_/g, ' ');
}

function stopped(status?: string): boolean {
  const normalized = status?.toLowerCase() ?? '';
  return normalized.endsWith('_failure') || [
    'error', 'failed', 'fail', 'blocked', 'policy_block', 'cancelled', 'timeout', 'capability_unavailable',
  ].includes(normalized);
}

function statusClass(status?: string): string {
  const normalized = (status || '').toLowerCase();
  if (normalized === 'pass' || normalized === 'completed') return 'text-green-500';
  if (normalized === 'running') return 'text-blue-400';
  if (normalized === 'warn' || normalized === 'blocked' || normalized === 'cancelled' || normalized === 'unavailable') return 'text-yellow-500';
  if (stopped(normalized)) return 'text-red-700 dark:text-red-400';
  return 'text-slate-500 dark:text-gray-400';
}

function statusBadgeClass(status?: string): string {
  const normalized = (status || '').toLowerCase();
  if (normalized === 'pass' || normalized === 'completed') {
    return 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300';
  }
  if (normalized === 'running') {
    return 'border-blue-500/40 bg-blue-500/10 text-blue-700 dark:text-blue-300';
  }
  if (normalized === 'warn' || normalized === 'blocked' || normalized === 'cancelled' || normalized === 'unavailable') {
    return 'border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300';
  }
  if (stopped(normalized)) {
    return 'border-red-500/40 bg-red-500/10 text-red-700 dark:text-red-300';
  }
  return 'border-slate-300 bg-slate-200/60 text-slate-600 dark:border-slate-600 dark:bg-slate-800/60 dark:text-slate-300';
}

const INPUT_PREVIEW_THRESHOLD = 100;

function scoreToPercent(value?: number): string {
  if (typeof value !== 'number' || Number.isNaN(value)) return '--';
  const normalized = value <= 1 ? value * 100 : value;
  return `${normalized.toFixed(1)}%`;
}

function confidenceValue(display?: ConfidenceDisplay | null): string {
  return display?.status === 'measured'
    ? scoreToPercent(display.value ?? undefined)
    : 'Not measured';
}

function formatExecutionDuration(value?: number | null): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '';
  return ` (${Math.max(0, Math.round(value))}ms)`;
}

function formatElapsedTime(totalSeconds: number): string {
  const safe = Math.max(0, Math.floor(totalSeconds));
  const hours = Math.floor(safe / 3600);
  const minutes = Math.floor((safe % 3600) / 60);
  const seconds = safe % 60;
  const pad = (value: number) => String(value).padStart(2, '0');
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${pad(minutes)}:${pad(seconds)}`;
}

function kaFeedItemKey(item: KAExecutionFeedItem): string {
  return item.uid || `${item.id}-${item.ka_id || 'unknown'}-${item.started_at || 'unstarted'}`;
}

interface LiveTracePanelProps {
  activeRunId?: string | null;
  scopeToRun?: boolean;
  isRequestActive?: boolean;
  // null means the parent is loading the saved stages. Omission keeps standalone loading.
  savedStages?: TraceStageRecord[] | null;
  onActiveStageChange?: (stageName: string | null) => void;
}

export function LiveTracePanel({ activeRunId = null, scopeToRun = false, isRequestActive = true, savedStages, onActiveStageChange }: LiveTracePanelProps) {
  const [runs, setRuns] = useState<TraceRunRecord[]>([]);
  const [stages, setStages] = useState<TraceStageRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [telemetryErrors, setTelemetryErrors] = useState<string[]>([]);
  const [reasoningProgress, setReasoningProgress] = useState<ReasoningLayerProgress | null>(null);
  const [kaFeed, setKaFeed] = useState<KAExecutionFeed | null>(null);
  const [promptExpanded, setPromptExpanded] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [prevActiveRunId, setPrevActiveRunId] = useState(activeRunId);
  const traceStream = useTraceStream(isRequestActive ? activeRunId : null);

  if (prevActiveRunId !== activeRunId) {
    setPrevActiveRunId(activeRunId);
    setPromptExpanded(false);
    setElapsedSeconds(0);
  }

  const loadTraceData = useCallback(async (refresh = false) => {
    setError(null);
    setTelemetryErrors([]);
    try {
      if (scopeToRun) {
        if (!activeRunId) {
          setRuns([]);
          setStages([]);
          setReasoningProgress(null);
          setKaFeed(null);
          return;
        }
        if (!refresh && savedStages === null) return;
        const selectedRun = await api.trace.get(activeRunId) as TraceRunRecord;
        if (selectedRun.run_id !== activeRunId) throw new Error('Trace identity mismatch.');
        const stages = !refresh && savedStages ? savedStages : (await api.trace.getStages(activeRunId)).stages;
        if (!Array.isArray(stages) || stages.some(stage => stage.run_id != null && stage.run_id !== activeRunId)) {
          throw new Error('The selected trace stages are unavailable.');
        }
        setRuns([selectedRun]);
        setStages(stages);
        setReasoningProgress(null);
        setKaFeed(null);
        return;
      }
      const runsPromise = api.trace.list(12) as Promise<TraceRunRecord[]>;

      // IPC calls use invokeWithTimeout which throws on a 5-second timeout.
      // Capture those individually so a slow auxiliary feed doesn't blank the
      // whole panel, while still surfacing the failure visibly.
      const auxiliaryErrors: string[] = [];
      const captureAuxiliaryError = (label: string) => (err: unknown) => {
        const message = err instanceof Error ? err.message : String(err);
        auxiliaryErrors.push(`${label}: ${message}`);
        return null;
      };

      const progressPromise = window.electronAPI?.getReasoningLayerProgress
        ? window.electronAPI.getReasoningLayerProgress().catch(captureAuxiliaryError('Reasoning progress unavailable'))
        : request<ReasoningLayerProgress>('/trace/live-progress').catch(captureAuxiliaryError('Reasoning progress unavailable'));

      const feedPromise = window.electronAPI?.getKAExecutionFeed
        ? window.electronAPI.getKAExecutionFeed().catch(captureAuxiliaryError('KA execution feed unavailable'))
        : request<KAExecutionFeed>('/trace/ka-execution-feed?limit=20').catch(captureAuxiliaryError('KA execution feed unavailable'));

      const [recentRuns, progressPayload, feedPayload] = await Promise.all([
        runsPromise,
        progressPromise,
        feedPromise,
      ]) as [
        TraceRunRecord[],
        ReasoningLayerProgress | null,
        KAExecutionFeed | null,
      ];
      setRuns(recentRuns || []);

      const selectedRun = (recentRuns || []).find((run) => run.status === 'running') || recentRuns?.[0];
      const stagePayload: { stages?: TraceStageRecord[] } = selectedRun
        ? await api.trace.getStages(selectedRun.run_id) as { stages?: TraceStageRecord[] }
        : { stages: [] as TraceStageRecord[] };

      setStages(stagePayload.stages || []);
      setReasoningProgress(progressPayload);
      setKaFeed(feedPayload);
      setTelemetryErrors(auxiliaryErrors);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load local trace diagnostics');
      setTelemetryErrors([]);
      setRuns([]);
      setStages([]);
      setReasoningProgress(null);
      setKaFeed(null);
    }
  }, [activeRunId, scopeToRun, savedStages]);

  useEffect(() => {
    let cancelled = false;
    async function init() {
      setLoading(true);
      await loadTraceData();
      if (!cancelled) {
        setLoading(false);
      }
    }
    void init();

    return () => {
      cancelled = true;
    };
  }, [loadTraceData]);

  const currentRun = useMemo(() => {
    if (activeRunId) {
      const virtualRun: TraceRunRecord = {
        run_id: activeRunId,
        status: 'running',
        input_message: 'The governed request is running. Stage receipts will appear below.',
      };
      return runs.find((run) => run.run_id === activeRunId) || (isRequestActive ? virtualRun : undefined);
    }
    return scopeToRun ? undefined : runs.find((run) => run.status === 'running') || runs[0];
  }, [activeRunId, isRequestActive, runs, scopeToRun]);

  const hasActiveRun = useMemo(() => {
    if (!isRequestActive) return false;
    if (scopeToRun) {
      if (!activeRunId) return false;
      const loadedRun = runs.find((run) => run.run_id === activeRunId);
      return !loadedRun || loadedRun.status?.toLowerCase() === 'running';
    }
    return (
      currentRun?.status?.toLowerCase() === 'running'
      || reasoningProgress?.status?.toLowerCase() === 'running'
    );
  }, [activeRunId, currentRun, isRequestActive, reasoningProgress, runs, scopeToRun]);

  useEffect(() => {
    if (!hasActiveRun) {
      return undefined;
    }
    const interval = window.setInterval(() => {
      void loadTraceData();
    }, 15000);

    return () => {
      window.clearInterval(interval);
    };
  }, [hasActiveRun, loadTraceData]);

  useEffect(() => {
    if (!hasActiveRun) {
      return undefined;
    }
    const parsedStart = currentRun?.created_at ? Date.parse(currentRun.created_at) : Number.NaN;
    const startMs = Number.isFinite(parsedStart) ? parsedStart : Date.now();
    const timer = window.setInterval(() => {
      setElapsedSeconds(Math.max(0, Math.floor((Date.now() - startMs) / 1000)));
    }, 1000);

    return () => {
      window.clearInterval(timer);
    };
  }, [hasActiveRun, currentRun?.run_id, currentRun?.created_at]);

  const completedDurationSeconds = (() => {
    if (hasActiveRun || !currentRun?.created_at || !currentRun?.completed_at) return null;
    const startMs = Date.parse(currentRun.created_at);
    const endMs = Date.parse(currentRun.completed_at);
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs < startMs) return null;
    return Math.floor((endMs - startMs) / 1000);
  })();

  const displayedStages = useMemo<TraceStageRecord[]>(
    () => isRequestActive && activeRunId && traceStream.layers.length ? traceStream.layers : stages,
    [activeRunId, isRequestActive, stages, traceStream.layers],
  );

  const runStopped = stopped(currentRun?.status);
  const failedStage = displayedStages.find((stage) => stopped(stage.status));
  const currentStage = (runStopped && failedStage)
    || displayedStages.find((stage) => stage.status === 'running')
    || displayedStages.find((stage) => stage.status !== 'pass' && stage.status !== 'completed')
    || displayedStages[displayedStages.length - 1];

  useEffect(() => {
    if (!onActiveStageChange) return;
    if (isRequestActive && activeRunId && currentStage?.name) {
      onActiveStageChange(currentStage.name);
    } else {
      onActiveStageChange(null);
    }
  }, [activeRunId, currentStage?.name, isRequestActive, onActiveStageChange]);

  const currentConfidenceDisplay = useMemo<ConfidenceDisplay | null>(() => {
    const recorded = currentRun?.data_snapshot?.confidence_display;
    if (recorded) return recorded;
    if (runStopped) return null;
    const legacyValue = currentRun?.scores?.confidence;
    if (typeof legacyValue !== 'number' || Number.isNaN(legacyValue)) return null;
    return {
      status: 'measured',
      measurement_status: 'measured',
      value: legacyValue,
      formula_version: null,
      reason: 'legacy_trace_measurement',
      missing_components: [],
      explanation: 'Versioned evidence-support measurement recorded by this historical trace.',
    };
  }, [currentRun, runStopped]);

  const progress = useMemo(() => {
    const status = currentRun?.status?.toLowerCase();
    if (status === 'pass' || status === 'completed') return 100;
    if (status !== 'running' || !displayedStages.length) return null;
    const finished = displayedStages.filter((stage) =>
      ['pass', 'completed', 'warn', 'skipped'].includes((stage.status || '').toLowerCase())
    ).length;
    // A stream can finish its latest known stage before the next one starts.
    const percent = Math.round((finished / displayedStages.length) * 100);
    return percent === 100 ? null : percent;
  }, [currentRun, displayedStages]);

  const handleRefresh = async () => {
    setRefreshing(true);
    await loadTraceData(true);
    setRefreshing(false);
  };

  return (
    <div className="h-full flex flex-col bg-slate-100/80 dark:bg-gray-900/50 text-gray-900 dark:text-white font-sans overflow-hidden">
      <div className="p-4 border-b border-white/10 flex items-center justify-between">
        <h2 className="text-sm font-bold flex items-center gap-2">
          <Activity className={`h-4 w-4 ${statusClass(currentRun?.status)}`} />
          Live Trace
        </h2>
        <div className="flex items-center gap-2">
          {currentRun ? (
            <Badge variant="outline" className={`text-[10px] px-1.5 py-0 h-5 ${statusBadgeClass(currentRun.status)}`}>
              {formatStatus(currentRun.status).toUpperCase()}
            </Badge>
          ) : (
            <Badge variant="outline" className={`text-[10px] px-1.5 py-0 h-5 ${statusBadgeClass()}`}>
              IDLE
            </Badge>
          )}
          <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => void handleRefresh()} disabled={refreshing} aria-label="Refresh local trace diagnostics">
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          </Button>
        </div>
      </div>

      <div className="px-4 py-1.5 border-b border-slate-200/70 dark:border-white/10 flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-600 dark:text-slate-400">
        <Badge
          variant="outline"
          data-testid="local-diagnostics-badge"
          className="text-[10px] px-1.5 py-0 h-5 border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
        >
          Local-only diagnostics · Zero telemetry
        </Badge>
        {(hasActiveRun || completedDurationSeconds !== null) && (
          <span
            className="inline-flex items-center gap-1 font-mono tabular-nums text-slate-700 dark:text-slate-300"
            aria-label={hasActiveRun ? 'Elapsed run time' : 'Total run duration'}
            aria-live="off"
            data-testid="trace-elapsed-timer"
          >
            <Clock className="h-3 w-3 shrink-0" aria-hidden="true" />
            {formatElapsedTime(hasActiveRun ? elapsedSeconds : completedDurationSeconds!)}
          </span>
        )}
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-6">
        {loading && <div className="text-xs text-slate-500 dark:text-gray-400">Loading local trace diagnostics...</div>}
        {!loading && error && (
          <div role="alert" className="text-xs text-red-600 dark:text-red-400 border border-red-500/20 rounded-md p-2">
            {typeof error === 'string' ? error : 'Failed to load local trace diagnostics'}
          </div>
        )}
        {!loading && !error && traceStream.error && (
          <div role="alert" className="text-xs text-amber-700 dark:text-amber-300 border border-amber-500/30 bg-amber-500/10 rounded-md p-2">
            {traceStream.error}
          </div>
        )}
        {!loading && !error && telemetryErrors.length > 0 && (
          <div role="alert" className="text-xs text-amber-700 dark:text-amber-300 border border-amber-500/30 bg-amber-500/10 rounded-md p-2 space-y-1">
            {telemetryErrors.map((message) => (
              <div key={message}>{message}</div>
            ))}
          </div>
        )}
        {!loading && !error && !currentRun && (
          <div className="text-xs text-slate-600 dark:text-gray-400 border border-slate-300 dark:border-white/10 rounded-md p-3">
            No trace runs found yet. Run a query to populate local trace diagnostics.
          </div>
        )}

        {!loading && currentRun && (
          <>
            <div className="space-y-2">
              <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">{currentRun.status === 'running' ? 'Active Run' : 'Recorded Run'}</div>
              <Card className="bg-white/70 dark:bg-black/40 border border-slate-200 dark:border-white/10">
                <CardContent className="p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-mono text-slate-700 dark:text-gray-300 truncate">{currentRun.run_id}</span>
                    <Badge variant="outline" className={`text-[10px] px-1.5 py-0 h-5 uppercase font-semibold shrink-0 ${statusBadgeClass(currentRun.status)}`}>
                      {formatStatus(currentRun.status)}
                    </Badge>
                  </div>
                  <div className="space-y-1">
                    <p
                      className={`text-xs text-slate-600 dark:text-gray-400 whitespace-pre-wrap break-words ${
                        promptExpanded ? '' : 'line-clamp-6'
                      }`}
                    >
                      {currentRun.input_message || 'No captured input text for this run.'}
                    </p>
                    {currentRun.input_message && currentRun.input_message.length > INPUT_PREVIEW_THRESHOLD && (
                      <button
                        type="button"
                        onClick={() => setPromptExpanded((prev) => !prev)}
                        aria-expanded={promptExpanded}
                        className="text-[11px] font-medium text-blue-600 hover:underline dark:text-blue-400"
                      >
                        {promptExpanded ? 'Show less' : 'Show full prompt'}
                      </button>
                    )}
                  </div>
                  <div className="text-[10px] text-slate-500 dark:text-gray-400">
                    Created: {currentRun.created_at ? new Date(currentRun.created_at).toLocaleString() : 'Unknown'}
                  </div>
                </CardContent>
              </Card>
            </div>

            <div className="space-y-2">
              {runStopped && (
                <p role="status" className="text-xs font-medium text-red-700 dark:text-red-300">
                  Run stopped{failedStage ? ` at ${failedStage.name}` : ''}. No answer was released.
                </p>
              )}
              {progress !== null && (
                <>
                  <div className="flex justify-between items-end">
                    <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">Pipeline Progress</div>
                    <div className="text-xs font-mono text-blue-400">{progress}%</div>
                  </div>
                  <Progress value={progress} className="h-1.5 bg-blue-900/30 [&>div]:bg-blue-500" />
                </>
              )}
              <div className="flex justify-between mt-1 text-[10px] text-slate-500 dark:text-gray-400">
                <span>{displayedStages.length ? `${displayedStages.filter((stage) => (stage.status || '').toLowerCase() === 'running').length} active` : 'No stages'}</span>
                <span>{displayedStages.length ? `${displayedStages.length} total` : 'Waiting for stage data'}</span>
              </div>
            </div>

            {reasoningProgress && (
              <div className="space-y-2">
                <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">Reasoning Feed</div>
                <Card className="bg-white/70 dark:bg-black/40 border border-slate-200 dark:border-white/10">
                  <CardContent className="p-3 space-y-3">
                    <div className="grid grid-cols-3 gap-2 text-center">
                      <div>
                        <div className="text-[10px] uppercase text-slate-500 dark:text-gray-400">Layer</div>
                        <div className="text-sm font-semibold">{reasoningProgress.current_layer ?? '--'}</div>
                      </div>
                      <div>
                        <div className="text-[10px] uppercase text-slate-500 dark:text-gray-400">Governance score</div>
                        <div className="text-sm font-semibold">{confidenceValue(reasoningProgress.confidence_display)}</div>
                      </div>
                      <div>
                        <div className="text-[10px] uppercase text-slate-500 dark:text-gray-400">FROST</div>
                        <div className="text-sm font-semibold">{reasoningProgress.frost_snapshot_count}</div>
                      </div>
                    </div>
                    <div className="text-xs text-slate-600 dark:text-gray-400">
                      {reasoningProgress.layer_name || 'No active reasoning layer'}
                    </div>
                    <div className="space-y-1">
                      {reasoningProgress.kas_running.slice(0, 5).map((ka) => (
                        <div key={`${ka.ka_id}-${ka.status}`} className="flex items-center justify-between text-xs">
                          <span className="truncate">{ka.ka_name || ka.ka_id}</span>
                          <span className={statusClass(ka.status)}>{formatStatus(ka.status)}</span>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              </div>
            )}

            {reasoningProgress?.persona_confidences?.length ? (
              <div className="space-y-2">
                <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">Persona Profile Coverage</div>
                <p className="text-[10px] text-slate-500 dark:text-slate-400">
                  Profile construction coverage is not an answer governance score.
                </p>
                <div className="space-y-2">
                  {reasoningProgress.persona_confidences.slice(0, 6).map((persona) => {
                    const pct = Math.max(0, Math.min(100, (persona.confidence <= 1 ? persona.confidence * 100 : persona.confidence)));
                    return (
                      <div key={persona.persona} className="space-y-1">
                        <div className="flex justify-between text-xs">
                          <span className="truncate">{persona.persona}</span>
                          <span>{pct.toFixed(1)}%</span>
                        </div>
                        <Progress value={pct} className="h-1 bg-slate-200 dark:bg-white/10 [&>div]:bg-emerald-500" />
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : null}

            {currentStage && (
              <div className="space-y-2">
                <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">Current Stage</div>
                <Card className="bg-blue-900/10 border-blue-500/20">
                  <CardContent className="p-3">
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-sm font-bold text-blue-300 flex items-center gap-2">
                        <ChevronRight className="h-3 w-3" /> {currentStage.name}
                      </span>
                      <span className="text-xs text-blue-400 font-mono">
                        {typeof currentStage.timing?.duration_ms === 'number' ? `${currentStage.timing.duration_ms}ms` : '--'}
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {typeof currentStage.layer_index === 'number' && (
                        <Badge
                          variant="outline"
                          className="text-[10px] font-mono px-1.5 py-0 h-5 border-indigo-500/40 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300"
                        >
                          Layer {currentStage.layer_index}
                        </Badge>
                      )}
                      <Badge
                        variant="outline"
                        className={`text-[10px] px-1.5 py-0 h-5 uppercase font-semibold ${statusBadgeClass(currentStage.status)}`}
                      >
                        {formatStatus(currentStage.status)}
                      </Badge>
                    </div>
                    {currentStage.narrative && (
                      <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-gray-400">
                        {currentStage.narrative}
                      </p>
                    )}
                  </CardContent>
                </Card>
              </div>
            )}

            {displayedStages.length > 0 && (
              <div className="space-y-2">
                <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">Trace Log</div>
                <div className="max-h-[28rem] space-y-1 overflow-y-auto overscroll-contain pr-1" role="region" aria-label="Complete trace stage log">
                  {displayedStages.map((stage) => (
                    <details key={stage.stage_id} className="rounded border border-transparent p-1.5 text-xs transition-colors open:border-slate-200 open:bg-slate-100 dark:open:border-white/10 dark:open:bg-white/5">
                      <summary className="flex min-h-9 cursor-pointer list-none items-center justify-between gap-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                        <div className="flex min-w-0 items-center gap-2">
                        {['pass', 'completed'].includes((stage.status || '').toLowerCase()) ? (
                          <ShieldCheck className="h-3 w-3 shrink-0 text-green-500" />
                        ) : stopped(stage.status) ? (
                          <AlertCircle className="h-3 w-3 shrink-0 text-red-500" />
                        ) : ['warn', 'blocked', 'cancelled', 'unavailable'].includes((stage.status || '').toLowerCase()) ? (
                          <AlertCircle className="h-3 w-3 shrink-0 text-yellow-500" />
                        ) : (
                          <Clock className="h-3 w-3 shrink-0 text-blue-400" />
                        )}
                        {typeof stage.layer_index === 'number' && (
                          <Badge
                            variant="outline"
                            className="shrink-0 px-1 py-0 h-4 font-mono text-[10px] border-indigo-500/40 bg-indigo-500/10 text-indigo-700 dark:text-indigo-300"
                          >
                            L{stage.layer_index}
                          </Badge>
                        )}
                        <span className={`truncate ${statusClass(stage.status)}`}>{stage.name}</span>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <Badge
                            variant="outline"
                            className={`px-1.5 py-0 h-4 text-[9px] uppercase ${statusBadgeClass(stage.status)}`}
                          >
                            {formatStatus(stage.status)}
                          </Badge>
                          <span className="text-[10px] text-slate-500 dark:text-gray-400 font-mono">
                            {typeof stage.timing?.duration_ms === 'number' ? `${stage.timing.duration_ms}ms` : '--'}
                          </span>
                        </div>
                      </summary>
                      {stage.narrative && (
                        <p className="mt-1 pl-5 text-[11px] leading-relaxed text-slate-500 dark:text-gray-400">
                          {stage.narrative}
                        </p>
                      )}
                      {!stage.narrative && (
                        <p className="mt-1 pl-5 text-[11px] text-slate-500 dark:text-gray-400">No public narrative was recorded for this stage.</p>
                      )}
                      <div
                        role="group"
                        aria-label={`Local TraceSpan details for ${stage.name}`}
                        data-testid="trace-span-inspector"
                        className="mt-2 ml-5 rounded border border-slate-200/80 bg-white/70 p-2 text-[10px] text-slate-600 dark:border-white/10 dark:bg-black/30 dark:text-slate-300"
                      >
                        <div className="mb-1 font-mono uppercase tracking-wider text-slate-500 dark:text-slate-400">
                          Local TraceSpan
                        </div>
                        <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 font-mono">
                          <dt className="text-slate-500 dark:text-slate-400">stage_id</dt>
                          <dd className="break-all">{stage.stage_id}</dd>
                          {typeof stage.sequence === 'number' && (
                            <>
                              <dt className="text-slate-500 dark:text-slate-400">sequence</dt>
                              <dd>{stage.sequence}</dd>
                            </>
                          )}
                          {typeof stage.layer_index === 'number' && (
                            <>
                              <dt className="text-slate-500 dark:text-slate-400">layer</dt>
                              <dd>{stage.layer_index}</dd>
                            </>
                          )}
                          {typeof stage.step_index === 'number' && (
                            <>
                              <dt className="text-slate-500 dark:text-slate-400">step</dt>
                              <dd>{stage.step_index}</dd>
                            </>
                          )}
                          {stage.stage_type && (
                            <>
                              <dt className="text-slate-500 dark:text-slate-400">type</dt>
                              <dd>{stage.stage_type}</dd>
                            </>
                          )}
                          <dt className="text-slate-500 dark:text-slate-400">duration</dt>
                          <dd>{typeof stage.timing?.duration_ms === 'number' ? `${stage.timing.duration_ms}ms` : 'Not measured'}</dd>
                          {(stage.timing?.start_time || stage.occurred_at) && (
                            <>
                              <dt className="text-slate-500 dark:text-slate-400">recorded</dt>
                              <dd className="break-all">{stage.timing?.start_time || stage.occurred_at}</dd>
                            </>
                          )}
                          {stage.error_code && (
                            <>
                              <dt className="text-red-600 dark:text-red-400">error_code</dt>
                              <dd className="break-all text-red-700 dark:text-red-300">{stage.error_code}</dd>
                            </>
                          )}
                        </dl>
                        <p className="mt-1 text-[10px] text-slate-500 dark:text-slate-400">
                          Stored locally in TraceStore. Zero external telemetry exported.
                        </p>
                      </div>
                    </details>
                  ))}
                </div>
              </div>
            )}

            <div className="space-y-2 pt-2 border-t border-white/10">
              <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider mb-3">Run Scores</div>
              <div className="grid grid-cols-1 gap-2">
                <ConfidenceDisplayCard display={currentConfidenceDisplay} compact />
                <div className="p-2 bg-white/70 dark:bg-white/5 rounded border border-slate-200 dark:border-white/5 flex items-center justify-between">
                  <span className="text-[10px] text-slate-500 dark:text-gray-400 uppercase">Entropy</span>
                  <span className="text-sm font-semibold">{runStopped ? 'Not measured' : scoreToPercent(currentRun.scores?.entropy)}</span>
                </div>
                <div className="p-2 bg-white/70 dark:bg-white/5 rounded border border-slate-200 dark:border-white/5 flex items-center justify-between">
                  <span className="text-[10px] text-slate-500 dark:text-gray-400 uppercase">Bias Risk</span>
                  <span className="text-sm font-semibold">{runStopped ? 'Not measured' : scoreToPercent(currentRun.scores?.bias_risk)}</span>
                </div>
              </div>
            </div>
            <RefinementDispositionCard
              disposition={currentRun.data_snapshot?.refinement_disposition}
              compact
            />
          </>
        )}

        {!loading && !error && kaFeed?.items?.length ? (
          <div className="space-y-2">
            <div className="text-xs text-slate-500 dark:text-gray-400 font-mono uppercase tracking-wider">KA Execution Feed</div>
            <div className="space-y-1">
              {kaFeed.items.slice(0, 6).map((item) => (
                <div key={kaFeedItemKey(item)} className="flex items-center justify-between gap-3 text-xs p-1.5 rounded bg-white/60 dark:bg-white/5">
                  <span className="font-mono truncate">{item.ka_id || 'unknown KA'}</span>
                  <span className={statusClass(item.status || undefined)}>
                    {formatStatus(item.status || undefined)}{formatExecutionDuration(item.execution_time_ms)}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : null}

      </div>
    </div>
  );
}
