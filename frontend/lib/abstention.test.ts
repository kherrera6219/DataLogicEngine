import { describe, expect, it } from 'vitest';
import { explainAbstention, searchExplanation } from './abstention';

const decision = {
  action: 'abstain', reason: 'evidence_insufficient_or_contradicted',
  unsupported_claim_ids: ['a'], contradicted_claim_ids: [],
};
const held = { status: 'abstained', convergence: decision };

describe('abstention explanations', () => {
  it('distinguishes missing evidence from missing metadata and conflicting sources', () => {
    expect(explainAbstention({ ...held, evidence_count: 0 })?.noSources).toBe(true);
    expect(explainAbstention({ ...held, source_ids: [] })?.noSources).toBe(true);
    for (const metadata of [
      {}, { source_ids: [], evidence_count: 1 }, { evidence_count: 0, source_ids: ['p'] },
      { evidence_count: 0, citations: [{ label: 'S1' }] },
      { evidence_count: 0, convergence: { ...decision, contradicted_claim_ids: ['a'] } },
      { evidence_count: 0, convergence: { ...decision, reason: 'other' } },
    ]) {
      expect(explainAbstention({ ...held, ...metadata })?.noSources).toBe(false);
    }
    expect(explainAbstention({ ...held, status: 'completed', evidence_count: 0 })).toBeUndefined();
    expect(explainAbstention({ ...held, status: 'provider_failure' })).toBeUndefined();
    expect(explainAbstention({ ...held, response: 'The sources disagree.' })?.explanation)
      .toBe('The sources disagree.');
  });

  it('only explains an unambiguous completed public search receipt for the same run', () => {
    const note = 'Web search was requested, but the provider returned no usable search references.';
    const stage = {
      run_id: 'r', stage_id: 's', name: 'Provider execution', status: 'completed',
      narrative: 'Completed Provider execution. ' + note,
    };
    expect(searchExplanation([stage], 'r')).toBe(note);
    expect(searchExplanation([stage], 'wrong')).toBeUndefined();
    expect(searchExplanation([stage, stage], 'r')).toBeUndefined();
    expect(searchExplanation([{ ...stage, status: 'failed' }], 'r')).toBeUndefined();
    expect(searchExplanation([{ ...stage, narrative: 'Completed Provider execution.' }], 'r')).toBeUndefined();
    expect(searchExplanation([{ ...stage, narrative: stage.narrative + ' private' }], 'r')).toBeUndefined();
  });
});
