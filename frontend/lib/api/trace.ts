import { request } from '@/lib/api/client';
import { isRecord } from '@/lib/traceEvidence';
import type {
  TraceAxisVector,
  TraceAnalytics,
  TraceAnalyticsFilters,
  TraceBundle,
  TraceEvidenceSource,
  TraceKAInvocation,
  TracePersona,
  TraceRun,
  TraceStage,
} from './types';

export type TraceRunPage = {
  runs: TraceRun[];
  total: number;
  page: number;
  per_page: number;
  pages: number;
};

const DEFAULT_TRACE_LIMIT = 20;
const MAX_TRACE_LIMIT = 100;

function boundedLimit(limit: number): number {
  if (!Number.isFinite(limit)) return DEFAULT_TRACE_LIMIT;
  return Math.min(Math.max(Math.trunc(limit), 1), MAX_TRACE_LIMIT);
}

function traceRunPath(id: string): string {
  return `/trace/runs/${encodeURIComponent(id)}`;
}

function traceRunsFromResponse(data: unknown): TraceRun[] {
  // Desktop releases have returned both bare arrays and envelopes.
  const runs = isRecord(data) ? data.runs : data;
  if (!Array.isArray(runs) || !runs.every((run): run is TraceRun =>
    isRecord(run) && typeof run.run_id === 'string' && !!run.run_id.trim() &&
    typeof run.status === 'string' && !!run.status.trim() &&
    (run.created_at === null || typeof run.created_at === 'string'))) {
    throw new Error('Invalid trace list response.');
  }
  return runs;
}

async function listPage({ page = 1, perPage = DEFAULT_TRACE_LIMIT, status }: {
  page?: number;
  perPage?: number;
  status?: string;
} = {}): Promise<TraceRunPage> {
  if (!Number.isSafeInteger(page) || page < 1) throw new RangeError('Trace page must be a positive integer.');
  const limit = boundedLimit(perPage);
  const params = new URLSearchParams({ page: String(page), per_page: String(limit) });
  if (status) params.set('status', status);
  const data = await request<unknown>(`/trace/runs?${params}`);
  const runs = traceRunsFromResponse(data);
  if (!isRecord(data) || data.page !== page || data.per_page !== limit ||
      typeof data.total !== 'number' || !Number.isSafeInteger(data.total) || data.total < 0 ||
      data.pages !== Math.ceil(data.total / limit) || runs.length !== Math.max(0, Math.min(limit, data.total - (page - 1) * limit))) {
    throw new Error('Invalid trace pagination response.');
  }
  return { runs, page, per_page: limit, total: data.total, pages: data.pages };
}

export const trace = {
  listPage,
  list: (limit: number = DEFAULT_TRACE_LIMIT) =>
    request<unknown>(`/trace/runs?per_page=${boundedLimit(limit)}`).then(traceRunsFromResponse),
  get: (id: string) => request<TraceRun>(traceRunPath(id)),
  getBundle: (id: string) => request<TraceBundle>(`${traceRunPath(id)}/bundle`),
  analytics: (filters: TraceAnalyticsFilters = {}) => {
    const params = new URLSearchParams();
    if (filters.days !== undefined) params.set('days', String(filters.days));
    if (filters.limit !== undefined) params.set('limit', String(filters.limit));
    if (filters.status) params.set('status', filters.status);
    if (filters.mode) params.set('mode', filters.mode);
    if (filters.provider) params.set('provider', filters.provider);
    if (filters.scope) params.set('scope', filters.scope);
    const suffix = params.toString();
    return request<TraceAnalytics>(`/trace/analytics${suffix ? `?${suffix}` : ''}`);
  },
  getStages: (id: string) => request<{ stages: TraceStage[] }>(`${traceRunPath(id)}/stages`),
  getEvidence: (id: string) => request<{ evidence: TraceEvidenceSource[] }>(`${traceRunPath(id)}/evidence`),
  getPersonas: (id: string) => request<{ personas: TracePersona[] }>(`${traceRunPath(id)}/personas`),
  getAxes: (id: string) => request<{ axes: TraceAxisVector | null }>(`${traceRunPath(id)}/axes`),
  getKAs: (id: string) => request<{ kas: TraceKAInvocation[] }>(`${traceRunPath(id)}/kas`),
  getMetrics: (id: string) => request<{ metrics: TraceBundle['metrics'] }>(`${traceRunPath(id)}/metrics`),
  export: (id: string) => request<unknown>(`${traceRunPath(id)}/export`, { method: 'POST' }).catch(() => null),
};
