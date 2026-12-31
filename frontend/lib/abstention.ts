import type { ChatResponse, TraceRun, TraceStage } from './api/types';

// Older chat history has no status. These fixed local notices only select
// records for a trace lookup. The matching trace decides the outcome.
const insufficient = 'DataLogicEngine could not produce an evidence-supported answer from the available sources. Review the cited evidence or provide additional sources.';
const notices = new Set([
  insufficient,
  'The available evidence conflicts with the proposed answer. Review the source passages before relying on this claim.',
  'A cited source is stale. I could not verify the answer against current evidence. Please provide an up-to-date source.',
]);

export function needsAbstentionCheck(content: string) {
  return notices.has(content.trim());
}

export function explainAbstention(result: Pick<ChatResponse,
  'status' | 'convergence' | 'response' | 'mode' | 'source_ids' | 'evidence_count' | 'citations'
>) {
  if (result.status !== 'abstained') return;
  const decision = result.convergence;
  const unsupported = decision?.unsupported_claim_ids;
  const contradicted = decision?.contradicted_claim_ids;
  const empty = (items: unknown) => Array.isArray(items) && items.length === 0;
  const noEvidence = (result.evidence_count === 0 || empty(result.source_ids))
    && (result.evidence_count === undefined || result.evidence_count === 0)
    && (result.source_ids === undefined || empty(result.source_ids))
    && (result.citations === undefined || empty(result.citations));
  if (decision?.action === 'abstain' && decision.reason === 'evidence_insufficient_or_contradicted'
    && Array.isArray(unsupported) && unsupported.length && noEvidence
    && empty(contradicted)) {
    const requirement = result.mode === 'enhanced' ? 'Enhanced mode requires supporting evidence. ' : '';
    return {
      explanation: `${requirement}This run recorded no supporting sources. Attach a relevant document or add one in Knowledge, then ask again.`,
      noSources: true,
    };
  }
  const original = result.response?.trim();
  return {
    explanation: original && original !== insufficient
      ? original
      : 'The available evidence could not verify the proposed answer. Open the trace to check the evidence or provide a relevant source.',
    noSources: false,
  };
}

export function savedAbstention(trace: TraceRun, evidenceCount?: number, citations?: ChatResponse['citations']) {
  const snapshot = trace.data_snapshot;
  return explainAbstention({
    status: trace.status, response: trace.final_answer ?? undefined, evidence_count: evidenceCount, citations,
    convergence: snapshot?.convergence, mode: snapshot?.governed_mode ?? undefined,
    source_ids: Array.isArray(snapshot?.source_ids) ? snapshot.source_ids : undefined,
  });
}

const missingReferences = 'Web search was requested, but the provider returned no usable search references.';

export function searchExplanation(stages: TraceStage[] | undefined, runId?: string) {
  if (!runId || !Array.isArray(stages)) return;
  // Only use the public receipt. A stage can describe one of several attempts.
  const attempts = stages.filter(stage => stage?.name === 'Provider execution');
  if (attempts.length !== 1) return;
  const [attempt] = attempts;
  if (attempt.run_id === runId && attempt.status === 'completed' &&
    attempt.narrative === `Completed Provider execution. ${missingReferences}`) return missingReferences;
}
