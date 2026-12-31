'use client';

import { Suspense, useEffect, useRef, useState, type KeyboardEvent } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { api } from '@/lib/api';
import { belongsToRun, isRecord, matchesExport, policyBlockReason, releasedAnswer } from '@/lib/traceEvidence';
import { needsAbstentionCheck, savedAbstention } from '@/lib/abstention';
import { AbstentionReason, ClaimEvidence } from './ClaimEvidence';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge, type BadgeProps } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { AnswerContent } from '@/components/Chat/AnswerContent';
import { ConfidenceDisplayCard } from '@/components/Chat/ConfidenceDisplayCard';
import { RefinementDispositionCard } from '@/components/Chat/RefinementDispositionCard';
import { AnalystContributions } from '@/components/Chat/AnalystContributions';
import type {
  TraceAxisVector,
  TraceBundle,
  TraceRefinementReceipt,
  TraceRefinementStep,
  TraceStage,
} from '@/lib/api/types';

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function formatDateTime(value?: string | null): string {
  if (!value) return 'Unknown time';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unknown time' : date.toLocaleString();
}

function formatTime(value?: string | null): string {
  if (!value) return 'Unknown time';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unknown time' : date.toLocaleTimeString();
}

function formatCount(value: unknown, fallback = 0): string {
  return isFiniteNumber(value) ? String(value) : String(fallback);
}

function formatMs(value: unknown): string {
  return isFiniteNumber(value) ? String(value) + ' ms' : '--';
}

function scoreToFixed(value: unknown): string {
  return isFiniteNumber(value) ? value.toFixed(2) : '--';
}

function statusVariant(status?: string | null): BadgeProps['variant'] {
  const normalized = status?.toLowerCase();
  if (normalized === 'pass' || normalized === 'completed' || normalized === 'success') return 'success';
  if (normalized === 'fail' || normalized === 'failed' || normalized === 'error') return 'destructive';
  return 'secondary';
}

function StatusBadge({ status }: { status?: string | null }) {
  const variant = statusVariant(status);
  const contrast = variant === 'destructive' ? 'bg-red-700 hover:bg-red-800'
    : variant === 'success' ? 'bg-green-800 hover:bg-green-900' : '';
  return <Badge variant={variant} className={contrast}>{statusLabel(status)}</Badge>;
}

function statusPillClass(status?: string | null): string {
  const normalized = status?.toLowerCase();
  if (normalized === 'pass' || normalized === 'completed' || normalized === 'success') {
    return 'bg-green-100 text-green-700';
  }
  if (normalized === 'fail' || normalized === 'failed' || normalized === 'error') {
    return 'bg-red-100 text-red-700';
  }
  return 'bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-100';
}

function statusLabel(status?: string | null): string {
  return status || 'unknown';
}

function stageIndicator(step: TraceStage): string | null {
  if (step.stage_type === 'layer' && step.layer_index != null) return 'L' + step.layer_index;
  if (step.stage_type === 'step' && step.step_index != null) return 'S' + step.step_index;
  if (step.layer_index != null) return 'L' + step.layer_index;
  if (step.step_index != null) return 'S' + step.step_index;
  return null;
}

function jsonPreview(value: unknown): string | null {
  if (value == null) return null;
  try {
    const serialized = typeof value === 'string' ? value : JSON.stringify(value);
    if (!serialized) return null;
    return serialized.length > 100 ? serialized.slice(0, 100) + '...' : serialized;
  } catch {
    return '[unserializable output]';
  }
}

function arrayOrEmpty<T>(value: T[] | null | undefined): T[] {
  return Array.isArray(value) ? value : [];
}

function stringArray(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : [];
}

function unknownArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function refinementStep(value: unknown, index: number): TraceRefinementStep | null {
  if (!isRecord(value)) return null;
  const rawStep = value.step;
  const step = isFiniteNumber(rawStep) ? rawStep : index + 1;
  const stepId = typeof value.step_id === 'string' ? value.step_id : 'step_' + step;
  const name = typeof value.name === 'string' ? value.name : stepId;
  const status = typeof value.status === 'string' ? value.status : 'unknown';
  return {
    step,
    step_id: stepId,
    name,
    status,
    reason: typeof value.reason === 'string' ? value.reason : null,
    candidate_ka_ids: stringArray(value.candidate_ka_ids),
    selected_ka_ids: Array.isArray(value.selected_ka_ids) ? stringArray(value.selected_ka_ids) : undefined,
    executed_ka_ids: Array.isArray(value.executed_ka_ids) ? stringArray(value.executed_ka_ids) : undefined,
    reused_ka_ids: Array.isArray(value.reused_ka_ids) ? stringArray(value.reused_ka_ids) : undefined,
    findings: Array.isArray(value.findings) ? unknownArray(value.findings).filter(isRecord) : undefined,
    constraints: Array.isArray(value.constraints) ? stringArray(value.constraints) : undefined,
    effects: Array.isArray(value.effects) ? unknownArray(value.effects).filter(isRecord) : undefined,
  };
}

function refinementReceipts(stages: TraceStage[]): TraceRefinementReceipt[] {
  const receipts: TraceRefinementReceipt[] = [];
  stages.forEach((stage) => {
    const candidate = isRecord(stage.outputs) ? stage.outputs.refinement : null;
    if (!isRecord(candidate) || candidate.schema_version !== 'dle.canonical-refinement-result.v1') return;
    const steps = unknownArray(candidate.steps)
      .map(refinementStep)
      .filter((step): step is TraceRefinementStep => step !== null);
    receipts.push({
      schema_version: 'dle.canonical-refinement-result.v1',
      registry_version: typeof candidate.registry_version === 'string' ? candidate.registry_version : 'unknown',
      status: typeof candidate.status === 'string' ? candidate.status : 'unknown',
      steps,
      step_count: isFiniteNumber(candidate.step_count) ? candidate.step_count : steps.length,
      step_status_counts: isRecord(candidate.step_status_counts)
        ? Object.fromEntries(Object.entries(candidate.step_status_counts).filter((entry): entry is [string, number] => isFiniteNumber(entry[1])))
        : {},
      rewrite_authorized: candidate.rewrite_authorized === true,
      rewrite_constraints: stringArray(candidate.rewrite_constraints),
      provider_subcalls_used: isFiniteNumber(candidate.provider_subcalls_used) ? candidate.provider_subcalls_used : undefined,
      max_provider_rewrites: isFiniteNumber(candidate.max_provider_rewrites) ? candidate.max_provider_rewrites : undefined,
      blocked_by_step: typeof candidate.blocked_by_step === 'string' ? candidate.blocked_by_step : null,
    });
  });
  return receipts;
}

function axisEntries(axisVector: TraceAxisVector | null): Array<[string, { name?: string | null; selected?: boolean | null }]> {
  const axes = axisVector?.axes;
  if (!axes || typeof axes !== 'object' || Array.isArray(axes)) return [];
  return Object.entries(axes).filter(([, axis]) => axis && typeof axis === 'object') as Array<[
    string,
    { name?: string | null; selected?: boolean | null },
  ]>;
}

function TraceDetailContent() {
  const searchParams = useSearchParams();
  const runId = searchParams.get('id') || searchParams.get('trace');

  if (!runId) return <div role="alert" className="p-8 text-center text-red-500">No trace ID provided</div>;
  return <RunDetails key={runId} runId={runId} />;
}

function navigateTabs(event: KeyboardEvent<HTMLDivElement>) {
  const tabs = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
  const current = tabs.findIndex((tab) => tab === event.target);
  if (current < 0) return;
  const index: Record<string, number> = {
    Home: 0, End: tabs.length - 1,
    ArrowRight: (current + 1) % tabs.length,
    ArrowLeft: (current + tabs.length - 1) % tabs.length,
  };
  const tab = tabs[index[event.key]];
  if (!tab) return;
  event.preventDefault();
  tab.focus();
  tab.click();
}

function RunDetails({ runId }: { runId: string }) {
  const mounted = useRef(false);
  const [attempt, setAttempt] = useState(0);
  const [bundle, setBundle] = useState<TraceBundle | null>(null);
  const [activeTab, setActiveTab] = useState('stages');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    mounted.current = true;
    const loadBundle = async () => {
      try {
        const saved = await api.trace.getBundle(runId);
        if (!current) return;
        if (saved?.run_id !== runId || !belongsToRun(saved, runId)) {
          setLoadError('Trace details do not match the requested run.');
          return;
        }
        setBundle(saved);
      } catch (err) {
        if (current) setLoadError(err instanceof Error && err.message ? err.message : 'Trace details are unavailable.');
      }
    };
    void loadBundle();
    return () => { current = false; mounted.current = false; };
  }, [runId, attempt]);

  const exportTrace = async () => {
    setExportError(null);
    try {
      const exported = await api.trace.export(runId);
      if (!mounted.current) return;
      const data: unknown = typeof exported === 'string' ? JSON.parse(exported) : exported;
      if (!matchesExport(data, runId)) {
        setExportError('Trace export unavailable for this run.');
        return;
      }
      const blob = new Blob([typeof exported === 'string' ? exported : JSON.stringify(exported, null, 2)], {
        type: 'application/json',
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      try {
        anchor.href = url;
        anchor.download = 'trace_' + runId + '.json';
        document.body.appendChild(anchor);
        anchor.click();
      } finally {
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 0);
      }
    } catch {
      if (mounted.current) setExportError('Trace export unavailable for this run.');
    }
  };

  if (loadError) {
    return (
      <div className="space-y-4 p-8 text-center [overflow-wrap:anywhere]">
        <p role="alert" className="text-red-700 dark:text-red-300">{loadError}</p>
        <Button onClick={() => { setLoadError(null); setAttempt((n) => n + 1); }}>Retry</Button>
      </div>
    );
  }
  if (!bundle) {
    return <div role="status" className="p-8 text-center text-gray-600 dark:text-gray-300">Loading trace details...</div>;
  }

  const trace = bundle.run ?? { run_id: runId, status: bundle.status, created_at: null };
  const traceId = trace.run_id;
  const answer = bundle.status === trace.status ? releasedAnswer(trace) : null;
  const blocked = bundle.status === 'policy_block' && trace.status === bundle.status
    ? policyBlockReason(trace.data_snapshot?.failure) : null;
  const personas = arrayOrEmpty(bundle.personas);
  const axes = bundle.axes || bundle.coordinate || null;
  const stages = bundle.stages?.length ? bundle.stages : arrayOrEmpty(bundle.frost_layers);
  const evidence = bundle.evidence_sources?.length ? bundle.evidence_sources : arrayOrEmpty(bundle.evidence);
  // Historical traces may omit both arrays. A missing count cannot establish zero sources.
  const evidenceCount = Array.isArray(bundle.evidence_sources) || Array.isArray(bundle.evidence)
    ? evidence.length : undefined;
  const abstention = bundle.run && bundle.status === trace.status
    ? savedAbstention(trace, evidenceCount, bundle.citations) : undefined;
  const missingSources = abstention?.noSources ? abstention.explanation : undefined;
  const kas = bundle.ka_invocations?.length ? bundle.ka_invocations : arrayOrEmpty(bundle.kas);
  const policyDecisions = arrayOrEmpty(bundle.policy_decisions);
  const memoryEvents = arrayOrEmpty(bundle.memory_events);
  const metrics = bundle.metrics;
  const coordinateAxes = axisEntries(axes);
  const refinements = refinementReceipts(stages);

  return (
    <div className="container mx-auto max-w-7xl space-y-6 [overflow-wrap:anywhere]">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-bold text-gray-900 dark:text-white">Trace Detail</h1>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span className="break-all font-mono text-gray-600 dark:text-gray-300">{traceId}</span>
            <StatusBadge status={trace.status} />
          </div>
        </div>
        <Button variant="outline" onClick={() => void exportTrace()}>Download Trace</Button>
      </header>
      {exportError && <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{exportError}</div>}

      {answer && needsAbstentionCheck(answer) && missingSources ? (
        <details className="rounded-lg border p-4">
          <summary className="cursor-pointer font-medium">Original abstention message</summary>
          <AnswerContent text={answer} />
        </details>
      ) : answer ? (
        <section aria-labelledby="saved-response" className="space-y-3 rounded-lg border p-5">
          <h2 id="saved-response" className="text-xl font-semibold">
            {trace.status === 'abstained' ? 'Abstention message' : trace.status === 'completed' ? 'Final answer' : 'Partial answer'}
          </h2>
          {trace.status === 'length_limited' && <p>The provider reached its output limit. You can prepare a continuation in chat.</p>}
          {trace.status === 'provider_incomplete' && <p>The provider did not confirm that the response finished.</p>}
          <AnswerContent text={answer} />
        </section>
      ) : (
        <p className="rounded-lg border p-4 text-gray-700 dark:text-gray-200">
          {blocked ? <><strong>Request blocked</strong> {blocked}</> : 'No written answer is available for this run.'}
        </p>
      )}
      <AbstentionReason bundle={bundle} missingSources={missingSources} />
      <RefinementDispositionCard
        disposition={trace.data_snapshot?.refinement_disposition}
      />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <Tabs defaultValue="stages" value={activeTab} onValueChange={setActiveTab}>
            <TabsList
              aria-label="Trace sections"
              onKeyDown={navigateTabs}
              className="flex h-auto w-full flex-wrap justify-start gap-1 text-gray-600 dark:text-gray-300 [&>button]:min-h-10 [&>button]:whitespace-normal"
            >
              <TabsTrigger id="tab-trigger-stages" value="stages">Stages</TabsTrigger>
              <TabsTrigger id="tab-trigger-evidence" value="evidence">Evidence</TabsTrigger>
              <TabsTrigger id="tab-trigger-personas" value="personas">Expert Analysis</TabsTrigger>
              <TabsTrigger id="tab-trigger-kas" value="kas">KAs</TabsTrigger>
              <TabsTrigger id="tab-trigger-coordinates" value="coordinates">Coordinates</TabsTrigger>
            </TabsList>

            <TabsContent tabIndex={0} value="stages" className="mt-4 space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>Reasoning Trace</CardTitle>
                  <CardDescription>
                    Ordered public stage receipts. These summaries describe recorded work without exposing private chain-of-thought.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  {!stages.length && <p className="italic text-gray-600 dark:text-gray-300">No detailed stage information available.</p>}
                  {stages.map((step, i) => {
                    const indicator = stageIndicator(step);
                    const outputPreview = step.outputs?.refinement ? null : jsonPreview(step.outputs);
                    return (
                      <div key={step.stage_id || 'stage-' + i} className="relative overflow-hidden rounded-lg border bg-white p-4 dark:bg-gray-900">
                        {indicator && (
                          <div className="absolute right-0 top-0 rounded-bl-lg bg-gray-100 px-2 py-1 font-mono text-xs text-gray-600 dark:text-gray-300 dark:bg-gray-800">
                            {indicator}
                          </div>
                        )}

                        <div className="mb-2 flex flex-wrap justify-between gap-3 pr-8">
                          <h4 className="text-sm font-semibold">{step.algorithm_name || step.name || 'Processing'}</h4>
                          <span className={'rounded-full px-2 py-0.5 text-xs ' + statusPillClass(step.status)}>
                            {statusLabel(step.status)}
                          </span>
                        </div>
                        <p className="text-sm text-gray-600 dark:text-gray-300">
                          Started: {formatTime(step.started_at || step.start_time)}
                        </p>
                        {step.narrative && (
                          <p className="mt-2 text-sm leading-relaxed text-gray-700 dark:text-gray-200">
                            {step.narrative}
                          </p>
                        )}
                        {outputPreview && (
                          <div className="mt-2 rounded bg-gray-50 p-2 font-mono text-xs text-gray-600 dark:text-gray-300 dark:bg-gray-950">
                            {outputPreview}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </CardContent>
              </Card>
              {refinements.map((receipt, receiptIndex) => (
                <Card key={receipt.registry_version + '-' + receiptIndex}>
                  <CardHeader>
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <CardTitle>12-Step Refinement Receipt</CardTitle>
                        <CardDescription>
                          Canonical nested workflow {receipt.registry_version}; {receipt.step_count} recorded steps.
                        </CardDescription>
                      </div>
                      <StatusBadge status={receipt.status} />
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
                      <div className="rounded-lg border p-3">
                        <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Rewrite</div>
                        <div className="mt-1 font-medium">{receipt.rewrite_authorized ? 'Authorized' : 'Not authorized'}</div>
                      </div>
                      <div className="rounded-lg border p-3">
                        <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Provider subcalls</div>
                        <div className="mt-1 font-medium">{receipt.provider_subcalls_used ?? 'Not recorded'}</div>
                      </div>
                      <div className="rounded-lg border p-3">
                        <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Blocked by</div>
                        <div className="mt-1 break-words font-medium">{receipt.blocked_by_step || 'None'}</div>
                      </div>
                    </div>
                    <ol aria-label="Canonical refinement steps" className="space-y-3">
                      {receipt.steps.map((step) => {
                        const selected = step.selected_ka_ids;
                        const executed = step.executed_ka_ids;
                        const reused = step.reused_ka_ids;
                        return (
                          <li key={step.step_id} className="rounded-lg border bg-white p-4 dark:bg-gray-900">
                            <div className="flex flex-wrap items-start justify-between gap-3">
                              <div>
                                <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Step {step.step}</div>
                                <h4 className="font-semibold">{step.name}</h4>
                                <div className="mt-1 font-mono text-xs text-gray-600 dark:text-gray-300">{step.step_id}</div>
                              </div>
                              <span className={'rounded-full px-2 py-0.5 text-xs ' + statusPillClass(step.status)}>
                                {statusLabel(step.status)}
                              </span>
                            </div>
                            {step.reason && <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">{step.reason}</p>}
                            <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-xs text-gray-600 dark:text-gray-300 empty:hidden">
                              {selected && <span>Selected KAs: {selected.length ? selected.join(', ') : 'None'}</span>}
                              {executed && <span>Executed KAs: {executed.length ? executed.join(', ') : 'None'}</span>}
                              {reused && <span>Reused KAs: {reused.length ? reused.join(', ') : 'None'}</span>}
                              {step.findings && <span>Findings: {step.findings.length}</span>}
                              {step.constraints && <span>Constraints: {step.constraints.length}</span>}
                              {step.effects && <span>Effects: {step.effects.length}</span>}
                            </div>
                          </li>
                        );
                      })}
                    </ol>
                  </CardContent>
                </Card>
              ))}
            </TabsContent>

            <TabsContent tabIndex={0} value="evidence" className="mt-4 space-y-4">
              <ClaimEvidence bundle={{ ...bundle, evidence_sources: evidence }} />
              <Card>
                <CardHeader>
                  <CardTitle>Evidence Sources</CardTitle>
                  <CardDescription>All retrieved sources, including those the answer did not cite.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  {evidence.map((item, index) => (
                    <div key={(item.evidence_id || item.source_id || 'evidence') + '-' + index} className="rounded-lg border bg-white p-4 dark:bg-gray-900">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <h4 className="font-semibold">{item.title || item.source_id || 'Evidence source'}</h4>
                          <p className="mt-1 whitespace-pre-wrap text-sm text-gray-600 dark:text-gray-300">{item.snippet || 'No snippet recorded.'}</p>
                        </div>
                        <Badge variant="outline">{item.evidence_tier || 'UNVERIFIED'}</Badge>
                      </div>
                      <div className="mt-3 flex flex-wrap gap-2 text-xs text-gray-600 dark:text-gray-300">
                        <span>Source: {item.source_type || 'unknown'}</span>
                        <span>KA: {item.ka_that_invoked || 'N/A'}</span>
                        {Array.isArray(item.claims_supported) && <span>Linked claims: {item.claims_supported.length}</span>}
                        {item.source_id?.startsWith('ki_') && (
                          <Link className="text-blue-600 hover:underline dark:text-blue-400" href={`/graph?search=${encodeURIComponent(item.source_id)}`}>
                            Open source in graph
                          </Link>
                        )}
                      </div>
                    </div>
                  ))}
                  {!evidence.length && (
                    <div className="rounded-lg border border-dashed p-8 text-center text-gray-600 dark:text-gray-300">
                      No evidence sources found for this run.
                    </div>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent tabIndex={0} value="personas" className="mt-4 space-y-4">
              <div>
                <AnalystContributions personas={personas} runStatus={trace.status} />
                {!personas.length && (
                  <div className="rounded-lg border border-dashed p-8 text-center text-gray-600 dark:text-gray-300">
                    No persona activation data found for this run.
                  </div>
                )}
              </div>
            </TabsContent>

            <TabsContent tabIndex={0} value="coordinates" className="mt-4 space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>17-Axis Vector</CardTitle>
                  <CardDescription>Multidimensional logic coordinates.</CardDescription>
                </CardHeader>
                <CardContent>
                  {coordinateAxes.length ? (
                    <div className="grid grid-cols-2 gap-2 md:grid-cols-3">
                      {coordinateAxes.map(([id, axis]) => (
                        <div key={id} className={'rounded-lg border p-3 ' + (axis.selected ? 'border-blue-200 bg-blue-50/50 dark:border-blue-800 dark:bg-blue-900/20' : 'border-gray-100 bg-gray-50 dark:border-gray-800 dark:bg-gray-900/50')}>
                          <div className="mb-1 text-xs font-bold uppercase text-gray-600 dark:text-gray-300">Axis {id}</div>
                          <div className="truncate text-sm font-medium" title={axis.name || 'Unnamed axis'}>{axis.name || 'Unnamed axis'}</div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="rounded-lg border border-dashed p-8 text-center text-gray-600 dark:text-gray-300">
                      No coordinate vector data found for this run.
                    </div>
                  )}
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent tabIndex={0} value="kas" className="mt-4 space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle>Knowledge Algorithm Feed</CardTitle>
                  <CardDescription>KA invocations, policy decisions, and memory events.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="space-y-2">
                    {kas.map((ka, index) => (
                      <div key={ka.invocation_id || 'ka-' + index} className="flex items-center justify-between rounded-lg border bg-white px-4 py-3 dark:bg-gray-900">
                        <div>
                          <div className="font-semibold">{ka.ka_id || 'Unknown KA'}</div>
                          <div className="text-sm text-gray-600 dark:text-gray-300">{ka.ka_name || 'Unnamed KA'}</div>
                        </div>
                        <div className="text-right">
                          <Badge variant="outline">{statusLabel(ka.status)}</Badge>
                          <div className="mt-1 text-xs text-gray-600 dark:text-gray-300">{formatMs(ka.timing?.duration_ms)}</div>
                        </div>
                      </div>
                    ))}
                    {!kas.length && <p className="text-sm text-gray-600 dark:text-gray-300">No KA invocations recorded.</p>}
                  </div>
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="rounded-lg border p-3">
                      <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Policy Decisions</div>
                      <div className="mt-1 text-2xl font-bold">{policyDecisions.length}</div>
                    </div>
                    <div className="rounded-lg border p-3">
                      <div className="text-xs font-semibold uppercase text-gray-600 dark:text-gray-300">Memory Events</div>
                      <div className="mt-1 text-2xl font-bold">{memoryEvents.length}</div>
                    </div>
                  </div>
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Metadata</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4 text-sm">
              <div className="flex justify-between gap-3">
                <span className="text-gray-600 dark:text-gray-300">KA ID</span>
                <span className="rounded bg-gray-100 px-1 font-mono dark:bg-gray-800">{trace.ka_id || 'N/A'}</span>
              </div>
              <div className="flex justify-between gap-3">
                <span className="text-gray-600 dark:text-gray-300">Created</span>
                <span className="font-medium">{formatDateTime(trace.created_at)}</span>
              </div>
              {trace.scores && (
                <>
                  <ConfidenceDisplayCard display={trace.data_snapshot?.confidence_display} />
                  <div className="flex justify-between gap-3">
                    <span className="text-gray-600 dark:text-gray-300">Bias Risk</span>
                    <span className="font-medium">{scoreToFixed(trace.scores.bias_risk)}</span>
                  </div>
                </>
              )}
              {metrics && (
                <>
                  <div className="flex justify-between gap-3">
                    <span className="text-gray-600 dark:text-gray-300">Stages</span>
                    <span className="font-medium">{formatCount(metrics.stage_count, stages.length)}</span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-gray-600 dark:text-gray-300">Duration</span>
                    <span className="font-medium">{formatMs(metrics.total_duration_ms)}</span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-gray-600 dark:text-gray-300">Retrievals</span>
                    <span className="font-medium">{formatCount(metrics.total_retrievals)}</span>
                  </div>
                </>
              )}
              {(trace.model_name || trace.provider_used) && (
                <>
                  <div className="mt-1 border-t border-white/5 pt-3" />
                  {trace.model_name && (
                    <div className="flex justify-between gap-3">
                      <span className="text-gray-600 dark:text-gray-300">Model</span>
                      <span className="font-mono text-xs">{trace.model_name}</span>
                    </div>
                  )}
                  {trace.provider_used && (
                    <div className="flex justify-between gap-3">
                      <span className="text-gray-600 dark:text-gray-300">Provider</span>
                      <span className="font-medium capitalize">{trace.provider_used}</span>
                    </div>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

export default function TraceDetailPage() {
  return (
    <main className="min-h-screen bg-gray-50/50 p-3 dark:bg-gray-950 sm:p-6 md:p-8">
      <Suspense fallback={<div className="p-8 text-center text-gray-600 dark:text-gray-300">Loading...</div>}>
        <TraceDetailContent />
      </Suspense>
    </main>
  );
}
