import React, { useState } from 'react';
import { api } from '@/lib/api';
import { providerPassage, resolveSource } from '@/lib/traceEvidence';
import type { TraceBundle } from '@/lib/api/types';

export function AnswerSources({ runId }: { runId: string }) {
  return <RunSources key={runId} runId={runId} />;
}

function RunSources({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  const [bundle, setBundle] = useState<TraceBundle | null>(null);
  const [loading, setLoading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (!next || bundle || loading) return;
    setLoading(true);
    setUnavailable(false);
    try {
      const trace = await api.trace.getBundle(runId);
      if (trace.run_id !== runId || (trace.run?.run_id != null && trace.run.run_id !== runId)) {
        setUnavailable(true);
      } else {
        setBundle(trace);
      }
    } catch {
      setUnavailable(true);
    } finally {
      setLoading(false);
    }
  }

  // One row per cited source, even when the answer cites it several times.
  const citations = (bundle?.citations || []).filter((citation, index, all) =>
    all.findIndex((other) => other.evidence_id === citation.evidence_id) === index);
  return (
    <section className="text-xs" aria-label="Answer sources">
      <button type="button" onClick={() => void toggle()} aria-expanded={open} className="font-medium underline">Sources</button>
      {open && <div className="mt-2 space-y-2">
        {loading && <p>Loading recorded sources…</p>}
        {unavailable && <p role="status">Recorded sources are unavailable. Close and reopen to retry.</p>}
        {bundle && citations.length === 0 && <p>No resolved citations were recorded for this answer.</p>}
        {bundle && citations.map((citation, index) => {
          const evidence = resolveSource(bundle, citation);
          const label = typeof citation.label === 'string' ? citation.label : 'Citation';
          const isChat = evidence?.source_type === 'chat_memory';
          const isWeb = evidence?.source_type === 'web_search';
          const passage = isWeb ? providerPassage(evidence) : undefined;
          const url = typeof evidence?.locator?.url === 'string' && evidence.locator.url.startsWith('https://') ? evidence.locator.url : null;
          const kind = isChat
            ? 'Prior conversation history; not independent evidence.'
            : isWeb
              ? 'Web source found by the model provider\'s search; not independently verified.'
              : evidence?.source_type || 'Source type unavailable.';
          return <div key={String(citation.citation_id || index)} className="rounded border p-2">
            <p className="font-medium">[{label}] {url
              ? <a href={url} target="_blank" rel="noopener noreferrer" className="underline">{evidence?.title || url}</a>
              : evidence?.title || 'Source details unavailable'}</p>
            <p>{kind}</p>
            {passage && <blockquote className="mt-1 whitespace-pre-wrap break-words border-l-2 pl-2">{passage}</blockquote>}
            {!isWeb && evidence?.snippet && <p className="mt-1 whitespace-pre-wrap">{evidence.snippet}</p>}
          </div>;
        })}
      </div>}
    </section>
  );
}
