import type { TraceBundle, TraceEvidenceSource, TraceRun } from '@/lib/api/types';

// A stopped run may still contain a draft. Only replay a released response.
export function releasedAnswer(trace: TraceRun): string | null {
  const disposition = trace.data_snapshot?.completion?.disposition;
  if (trace.data_snapshot?.failure || disposition === 'safety_blocked' || disposition === 'failed') return null;
  const partial = trace.status === 'length_limited' || trace.status === 'provider_incomplete';
  if (partial) {
    if (!trace.completed_at || disposition !== trace.status) return null;
  } else if (trace.status !== 'completed' && trace.status !== 'abstained') return null;
  const answer = trace.final_answer;
  return typeof answer === 'string' && answer.trim() ? answer : null;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value);
}

// The gateway can include diagnostic text from policy services. Only display
// recognized decisions, never arbitrary failure messages or a withheld draft.
export function policyBlockReason(failure: unknown): string | null {
  if (!isRecord(failure) || failure.kind !== 'policy_block') return null;
  if (failure.code === 'GOVERNANCE_BLOCK' && failure.stage === 'admission') {
    switch (failure.message) {
      case 'Daily token budget exceeded':
        return 'This request exceeds your remaining daily token budget. Timed-out or cancelled calls can still count. The budget resets at 00:00 UTC. This attempt did not reach the provider.';
      case 'Daily token accounting unavailable':
        return 'The app could not verify your daily token usage. Check the usage ledger for missing counts before trying again. This attempt did not reach the provider.';
      case 'Token budget exceeded for this request':
        return 'This request exceeds the per-request token limit. Shorten the question or reduce the requested answer length.';
      case 'Prompt blocked by guardrail policy':
        return 'The input safety check blocked this question. Review the question and any pasted instructions before resubmitting.';
      case 'Empty user query':
        return 'The app received an empty question. Enter a question before sending.';
    }
  }
  switch (failure.code) {
    case 'TRUTHGATE_ENTRY_BLOCK':
    case 'L1_INPUT_BLOCKED':
      return 'The request did not pass the input policy check. Review the policy decision in the trace.';
    case 'L3_EVIDENCE_PLAN_BLOCKED':
      return 'The policy did not allow the proposed evidence sources. Review the evidence plan in the trace.';
    case 'L8_TRUST_POLICY_BLOCK':
    case 'L9_CONVERGENCE_BLOCK':
    case 'L10_RELEASE_BLOCK':
      return 'The answer did not pass the checks required for release. Review the policy decision in the trace.';
    default:
      return 'A policy check stopped this request. Review the policy decision in the trace before trying again.';
  }
}

// The saved view and the export use different names for some of the same sections.
const traceSections = [
  'frost_layers', 'stages', 'evidence_sources', 'evidence', 'claims', 'citations',
  'validators', 'quality_decisions', 'persona_positions', 'personas', 'ka_invocations',
  'kas', 'policy_decisions', 'policy', 'memory_events', 'memory',
];

export function belongsToRun(value: unknown, runId: string): boolean {
  if (!isRecord(value) || !('run_id' in value || 'run' in value)) return false;
  if ('run_id' in value && value.run_id !== runId) return false;
  if ('run' in value && (!isRecord(value.run) || value.run.run_id !== runId)) return false;
  const consistent = (row: unknown) =>
    isRecord(row) && (!('run_id' in row) || row.run_id === runId);
  if (value.axes != null && !consistent(value.axes)) return false;
  if (value.coordinate != null && !consistent(value.coordinate)) return false;
  return traceSections.every((key) => {
    const rows = value[key];
    return rows === undefined || (Array.isArray(rows) && rows.every(consistent));
  });
}

export function matchesExport(document: unknown, runId: string): boolean {
  if (!isRecord(document)) return false;
  // The default export envelope stores the ID in bundle.run.run_id.
  // Older callers also return the unwrapped bundle or a serialized object.
  if (!('bundle' in document)) return !('manifest' in document) && belongsToRun(document, runId);
  if (('run_id' in document || 'run' in document) && !belongsToRun(document, runId)) return false;
  return belongsToRun(document.bundle, runId);
}

export function resolveSource(bundle: TraceBundle, citation: Record<string, unknown>) {
  if (citation.run_id != null && citation.run_id !== bundle.run_id) return;
  if (typeof citation.evidence_id !== 'string' || !citation.evidence_id) return;
  const matches = bundle.evidence_sources?.filter((item) => item.evidence_id === citation.evidence_id);
  if (matches?.length !== 1) return;
  const item = matches[0];
  if (item.run_id !== bundle.run_id) return;
  if (citation.source_id != null && citation.source_id !== item.source_id) return;
  if (item.source_type === 'web_search' && item.source?.origin != null && item.source.origin !== item.locator?.url) return;
  return item;
}

export function providerPassage(item: TraceEvidenceSource) {
  const { title, snippet } = item;
  const url = item.locator?.url;
  if (!title || typeof snippet !== 'string' || typeof url !== 'string' || !/^https?:\/\//.test(url)) return;
  // web_evidence.py stores title and URL first, then an optional provider excerpt.
  const header = `${title}\n${url}\n`;
  if (!snippet.startsWith(header)) return;
  const passage = snippet.slice(header.length);
  if (!passage.trim() || passage.trim() === title || passage.trim() === url) return;
  return passage;
}
