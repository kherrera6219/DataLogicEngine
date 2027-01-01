'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { api, type TraceRun } from '@/lib/api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge, type BadgeProps } from '@/components/ui/badge';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { Button } from '@/components/ui/button';
import { PageLayout } from '@/components/ui/page-layout';

const TRACE_LIMIT = 30;

type GateVerdict = 'Allowed' | 'Blocked' | 'Review' | 'Not recorded';

function formatTraceDate(value?: string | null): string {
  if (!value) return 'Unknown time';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Unknown time' : date.toLocaleString();
}

function shortRunId(value?: string | null): string {
  return value ? value.slice(0, 8) : 'unknown';
}

function statusVariant(status?: string | null): BadgeProps['variant'] {
  const normalized = status?.toLowerCase();
  if (normalized === 'pass' || normalized === 'completed' || normalized === 'success') return 'success';
  if (normalized === 'fail' || normalized === 'failed' || normalized === 'error') return 'destructive';
  return 'secondary';
}

function statusLabel(status?: string | null): string {
  return status || 'unknown';
}

/** Map the recorded truth-gate decision to a reviewer-facing verdict. */
function gateVerdict(decision?: string | null): GateVerdict {
  const normalized = (decision || '').toLowerCase();
  if (normalized === 'allow' || normalized === 'pass' || normalized === 'release') return 'Allowed';
  if (normalized === 'block' || normalized === 'fail') return 'Blocked';
  if (normalized === 'escalate' || normalized === 'hitl' || normalized === 'warn') return 'Review';
  return 'Not recorded';
}

function verdictVariant(verdict: GateVerdict): BadgeProps['variant'] {
  if (verdict === 'Allowed') return 'success';
  if (verdict === 'Blocked') return 'destructive';
  if (verdict === 'Review') return 'secondary';
  return 'outline';
}

function measuredConfidence(run: TraceRun): number | null {
  const value = run.scores?.confidence;
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function formatPercent(value: number | null): string {
  return value === null ? 'Not measured' : `${(value * 100).toFixed(1)}%`;
}

export default function TraceRunsPage() {
  const [runs, setRuns] = useState<TraceRun[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    api.trace.list(TRACE_LIMIT)
      .then((data) => {
        if (!mounted) return;
        setRuns(data || []);
        setError(null);
        setIsLoading(false);
      })
      .catch(() => {
        if (!mounted) return;
        setError('Trace list is unavailable.');
        setIsLoading(false);
      });
    return () => { mounted = false; };
  }, []);

  const summary = useMemo(() => {
    const confidences = runs.map(measuredConfidence).filter((value): value is number => value !== null);
    const failed = runs.filter((run) => ['fail', 'failed', 'error'].includes((run.status || '').toLowerCase())).length;
    const blocked = runs.filter((run) => gateVerdict(run.audit_bundle?.truthgate_decision) === 'Blocked').length;
    return {
      averageConfidence: confidences.length ? confidences.reduce((sum, value) => sum + value, 0) / confidences.length : null,
      measured: confidences.length,
      total: runs.length,
      failedRate: runs.length ? failed / runs.length : null,
      blocked,
    };
  }, [runs]);

  const summaryValue = (value: string) => (isLoading ? '--' : error ? 'Unavailable' : value);

  return (
    <PageLayout
      title="Trace Explorer"
      description="Recent governed runs with their gate verdicts, governance scores and execution details."
      breadcrumbs={[{ label: 'Dashboard', href: '/dashboard' }, { label: 'Trace Explorer' }]}
    >
      <div className="mb-6 grid grid-cols-1 gap-4 md:grid-cols-3" data-testid="trace-summary">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Average governance score</CardDescription>
            <CardTitle className="text-3xl">{summaryValue(formatPercent(summary.averageConfidence))}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {error ? 'Trace data unavailable' : `${summary.measured} measured of ${summary.total} recent runs. Not a measure of factual accuracy.`}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Blocked by the gate</CardDescription>
            <CardTitle className="text-3xl">{summaryValue(String(summary.blocked))}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {error ? 'Trace data unavailable' : `Of the last ${summary.total} runs.`}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Failed run rate</CardDescription>
            <CardTitle className="text-3xl">{summaryValue(formatPercent(summary.failedRate))}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            {error ? 'Trace data unavailable' : 'Runs that ended with an operational failure status.'}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Recent Runs</CardTitle>
          <CardDescription>Up to {TRACE_LIMIT} recent traces. Open a run to see every stage, its evidence and the full gate record.</CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Run ID</TableHead>
                <TableHead>Question</TableHead>
                <TableHead>Start Time</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Gate verdict</TableHead>
                <TableHead className="text-right">Governance score</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Action</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isLoading && (
                <TableRow>
                  <TableCell colSpan={8} className="py-8 text-center text-slate-600 dark:text-gray-400">
                    Loading traces...
                  </TableCell>
                </TableRow>
              )}
              {!isLoading && error && (
                <TableRow>
                  <TableCell colSpan={8} className="py-8 text-center text-red-600">
                    {error}
                  </TableCell>
                </TableRow>
              )}
              {!isLoading && !error && runs.length === 0 && (
                <TableRow>
                  <TableCell colSpan={8} className="py-8 text-center text-slate-600 dark:text-gray-400">
                    No traces found.
                  </TableCell>
                </TableRow>
              )}
              {runs.map((run, index) => {
                const runId = run.run_id || '';
                const verdict = gateVerdict(run.audit_bundle?.truthgate_decision);
                const confidence = measuredConfidence(run);
                const question = run.input_message || run.ka_id || '';
                return (
                  <TableRow key={runId || `trace-row-${index}` }>
                    <TableCell className="font-mono text-xs">{shortRunId(runId)}</TableCell>
                    <TableCell className="max-w-[28rem] truncate" title={question || undefined}>{question ? question.slice(0, 96) : 'N/A'}</TableCell>
                    <TableCell className="text-gray-500">{formatTraceDate(run.created_at)}</TableCell>
                    <TableCell>
                      <Badge variant={statusVariant(run.status)}>{statusLabel(run.status)}</Badge>
                    </TableCell>
                    <TableCell>
                      <Badge variant={verdictVariant(verdict)}>{verdict}</Badge>
                    </TableCell>
                    <TableCell className="text-right font-mono text-xs">
                      {confidence === null ? '--' : `${(confidence * 100).toFixed(1)}%`}
                    </TableCell>
                    <TableCell>
                      {run.model_name ? (
                        <span className="font-mono text-xs text-muted-foreground">{run.model_name}</span>
                      ) : (
                        <span className="text-xs text-muted-foreground">N/A</span>
                      )}
                    </TableCell>
                    <TableCell className="text-right">
                      {runId ? (
                        <Button size="sm" variant="outline" asChild>
                          <Link href={`/runs/view?id=${encodeURIComponent(runId)}`}>View Trace</Link>
                        </Button>
                      ) : (
                        <Button size="sm" variant="outline" disabled>Unavailable</Button>
                      )}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </PageLayout>
  );
}
