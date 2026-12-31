import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import type { TraceBundle, TraceEvidenceSource } from '@/lib/api/types';
import { isRecord, providerPassage, resolveSource } from '@/lib/traceEvidence';
import { savedAbstention, searchExplanation } from '@/lib/abstention';

type Row = Record<string, unknown>;

function text(value: unknown) {
  return typeof value === 'string' && value.trim() ? value : undefined;
}

export function AbstentionReason({ bundle }: { bundle: TraceBundle }) {
  const decision = bundle.run?.data_snapshot?.convergence;
  const saved = bundle.quality_decisions?.find((row) =>
    row.decision_type === 'convergence' && row.terminal === true && row.status === 'abstain');
  if (bundle.run?.status !== 'abstained' && bundle.status !== 'abstained' && decision?.action !== 'abstain' && !saved) return null;
  const reason = decision?.action === 'abstain' ? text(decision.reason) : undefined;
  const evidence = bundle.evidence_sources?.length ? bundle.evidence_sources : bundle.evidence;
  const explanation = bundle.run && bundle.status === bundle.run.status
    ? savedAbstention(bundle.run, evidence?.length, bundle.citations) : undefined;
  const search = explanation?.noSources && searchExplanation(bundle.stages?.length ? bundle.stages : bundle.frost_layers, bundle.run_id);
  return (
    <section aria-label="Abstention" className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-amber-950 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100">
      <h2 className="font-semibold">Why the system abstained</h2>
      <p className="mt-1 whitespace-pre-wrap text-sm">
        {explanation?.noSources ? explanation.explanation : reason ?? text(saved?.rationale) ?? 'Reason unavailable for this run.'}
      </p>
      {search && <p className="mt-1 text-sm">{search}</p>}
    </section>
  );
}

function citationMatches(claim: Row, citation: Row) {
  if (citation.claim_id !== claim.claim_id || !text(citation.source_id) || !text(citation.label)) return false;
  const { answer_span_start: start, answer_span_end: end } = citation;
  // Older records may omit both offsets. If supplied, check the exact label at the
  // saved Python character positions, including any non-BMP characters before it.
  if (start == null && end == null) return true;
  const span = claim.answer_span;
  if (!isRecord(span) || typeof claim.text !== 'string' || typeof span.start !== 'number'
    || typeof start !== 'number' || typeof end !== 'number'
    || ![start, end, span.start].every(Number.isSafeInteger) || span.start < 0 || start < span.start) return false;
  const chars = Array.from(claim.text);
  return span.start + chars.length === span.end && end <= span.end
    && chars.slice(start - span.start, end - span.start).join('') === '[' + citation.label + ']';
}

function relationship(validator: Row | undefined, item: TraceEvidenceSource) {
  const rows = isRecord(validator?.outputs) && validator.outputs.relationships;
  if (!Array.isArray(rows)) return;
  // Older validators may use pre-persistence identifiers. Do not guess a
  // relationship from a source name or revision shared by multiple passages.
  const matches = rows.filter((link) => isRecord(link) && link.evidence_id === item.evidence_id && link.source_id === item.source_id);
  if (matches.length !== 1) return;
  if (matches[0].relationship === 'contradicts') return 'Contradicts';
  if (matches[0].relationship === 'supports') return 'Supports';
}

function Passage({ item, caption, validator }: { item: TraceEvidenceSource; caption: string; validator?: Row }) {
  const revision = item.locator?.revision;
  const web = item.source_type === 'web_search';
  const passage = web ? providerPassage(item) : text(item.snippet);
  const relation = relationship(validator, item);
  return (
    <figure className="space-y-2 rounded-md border border-gray-300 p-3 text-sm dark:border-gray-600">
      <figcaption className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <strong>{caption}</strong>
        {relation && <span className="font-semibold">{relation}</span>}
        <span>{item.title || item.source_id}</span>
        <span className="text-xs text-gray-600 dark:text-gray-300">
          {text(revision) || typeof revision === 'number' ? 'Revision ' + revision : 'Revision unavailable'}
        </span>
      </figcaption>
      {web && <p>Provider web search. This source was not independently verified.</p>}
      {item.source_type === 'chat_memory' && <p>Prior conversation history. No independent verification.</p>}
      {passage
        ? <blockquote className="whitespace-pre-wrap border-l-2 border-blue-500 pl-3">{passage}</blockquote>
        : <p>Excerpt unavailable.</p>}
    </figure>
  );
}

function ClaimSources({ claim, support, bundle }: { claim: Row; support: Row; bundle: TraceBundle }) {
  if (claim.run_id !== bundle.run_id || !text(claim.claim_id)
    || bundle.claims.filter((row) => row.claim_id === claim.claim_id).length !== 1) {
    return <p>Claim links unavailable.</p>;
  }
  const validators = bundle.validators?.filter((row) => row.claim_id === claim.claim_id && row.validator_type === 'claim_support');
  const validator = validators?.length === 1 ? validators[0] : undefined;
  const ids = Array.isArray(support.citation_ids) ? support.citation_ids : [];
  const references = ids.map((id) => {
    const matches = bundle.citations?.filter((row) => row.citation_id === id);
    const row = text(id) && matches?.length === 1 ? matches[0] : undefined;
    const item = row && citationMatches(claim, row) ? resolveSource(bundle, row) : undefined;
    return { row, item };
  });
  const cited = new Set(references.map(({ row }) => row?.evidence_id));
  const complete = Array.isArray(support.citation_ids) && Array.isArray(bundle.citations)
    && references.every(({ item }) => item)
    && !bundle.citations.some((row) => row.claim_id === claim.claim_id && !ids.includes(row.citation_id));
  const links = Array.isArray(support.evidence_ids) ? [...new Set(support.evidence_ids)] : [];
  if (!links.length && !references.length) return <p>No linked passages recorded.</p>;
  return (
    <>
      {references.map(({ item, row }, index) => item && row
        ? <Passage key={index} item={item} caption={'Cited [' + row.label + ']'} validator={validator} />
        : <p key={index}>Citation unavailable for this claim.</p>)}
      {links.filter((id) => !cited.has(id)).map((id, index) => {
        const item = resolveSource(bundle, { evidence_id: id });
        return item
          ? <Passage key={index} item={item} caption={complete ? 'Uncited' : 'Linked passage'} validator={validator} />
          : <p key={index}>Linked passage unavailable.</p>;
      })}
    </>
  );
}

export function ClaimEvidence({ bundle }: { bundle: TraceBundle }) {
  return (
    <Card>
      <CardHeader><CardTitle>Claims and evidence</CardTitle></CardHeader>
      <CardContent className="space-y-5">
        {!bundle.claims?.length && <p>No claims recorded for this run.</p>}
        {bundle.claims?.map((claim, index) => {
          const support = isRecord(claim.support) ? claim.support : {};
          const status = text(support.status) ?? 'unavailable';
          return (
            <article key={index} aria-label={'Claim ' + (index + 1)} className="space-y-3 border-b pb-5 last:border-0 last:pb-0">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <h3 className="font-semibold">Claim {index + 1}</h3>
                <span className={'rounded-md px-2 py-1 ' + (status === 'contradicted'
                  ? 'bg-red-100 text-red-900 dark:bg-red-950 dark:text-red-100'
                  : 'bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-100')}>
                  {status[0].toUpperCase() + status.slice(1)}
                </span>
              </div>
              <p className="whitespace-pre-wrap">{text(claim.text) ?? 'Claim text unavailable.'}</p>
              <ClaimSources claim={claim} support={support} bundle={bundle} />
            </article>
          );
        })}
      </CardContent>
    </Card>
  );
}
