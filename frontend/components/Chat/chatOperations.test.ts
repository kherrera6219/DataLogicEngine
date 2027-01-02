import { describe, expect, it } from 'vitest';
import policy from '@/lib/chat-upload-policy.json';
import { chatUpload, formatMessageTimestamp, historyPageStart, quotaMessage, reconcileHistory, uploadHints, uploadResult } from './chatOperations';

describe('Chat upload contracts', () => {
  for (const [kind, { max_bytes, mime_by_extension }] of Object.entries(policy)) {
    it.each(Object.entries(mime_by_extension))('checks %s against the published byte limit', (extension, type) => {
      const file = { name: 'file' + extension, type, size: max_bytes };
      expect(uploadHints.accept.split(',')).toContain(extension);
      expect(chatUpload(file)).toMatchObject({ valid: true, video: kind === 'video' });
      expect(chatUpload({ ...file, size: max_bytes + 1 }).valid).toBe(false);
      expect(chatUpload({ ...file, size: 0 }).valid).toBe(false);
      expect(chatUpload({ ...file, type: 'application/x-unrecognized' }).valid).toBe(false);
    });
  }

  it('rejects unsupported formats and handles legacy video failure responses safely', () => {
    expect(chatUpload({ name: 'sample.xlsx', type: 'text/plain', size: 1 }).valid).toBe(false);
    expect(uploadHints.description).toContain('OCR supports English');
    expect(uploadResult({ success: true, analysis: { error: 'no frames' } }, true)).toBeNull();
    expect(uploadResult({ analysis: { status: 'completed', summary: 'Vision analysis error: no model' } }, true)).toBeNull();
    expect(uploadResult({ result: { text: 'placeholder', metadata: { error: 'OCR unavailable' } } }, false)).toBeNull();
    expect(uploadResult({ analysis: { status: 'completed', summary: 'Video content' } }, true)).toBe('Video content');
  });
});

describe('Chat history', () => {
  it.each([50, 500, 5000])('preserves every tied turn when reading back through %i pairs', pairs => {
    const history = Array.from({ length: pairs * 2 + 1 }, (_, index) => ({
      id: String(index), content: String(index), timestamp: '12:00',
      role: index % 2 ? 'assistant' as const : 'user' as const,
    }));
    const pages = [];
    for (let end = history.length; end > 0;) {
      const start = historyPageStart(history, end);
      expect(history[start].role).toBe('user');
      expect(end - start).toBeGreaterThan(0);
      expect(end - start).toBeLessThanOrEqual(51);
      pages.unshift(history.slice(start, end));
      end = start;
    }
    expect(pages.at(-1)?.at(-1)).toBe(history.at(-1));
    expect(pages.flat().map(message => message.id)).toEqual(history.map(message => message.id));
  });

  it('keeps a newly saved reply after the last saved question on refresh', () => {
    const question = { id: 'q1', content: 'first', role: 'user' as const, timestamp: '12:00' };
    const answer = { ...question, id: 'a1', role: 'assistant' as const };
    const next = { ...question, id: 'q2', content: 'second' };
    const latest = { ...answer, id: 'a2', content: 'new answer' };
    const snapshot = [question, answer, next, latest];
    expect(reconcileHistory(snapshot, [question, answer, next])).toEqual(snapshot);
    expect(reconcileHistory(snapshot, [question, answer, next, latest])).toEqual(snapshot);
    expect(reconcileHistory([question, answer, latest], [question, answer, next, latest])).toEqual(snapshot);
  });

  it('shows the local offset for each occurrence of a repeated hour', () => {
    const zone = new Intl.DateTimeFormat([], { timeZoneName: 'shortOffset' });
    const labels = ['2026-11-01T01:30:00-07:00', '2026-11-01T01:30:00-08:00'].map(value => {
      const instant = new Date(value);
      const label = formatMessageTimestamp(value);
      const offset = zone.formatToParts(instant).find(part => part.type === 'timeZoneName');
      expect(offset).toBeDefined();
      expect(label).toContain(offset?.value);
      expect(label).toBe(formatMessageTimestamp(instant.toISOString()));
      return label;
    });
    expect(labels[0]).not.toBe(labels[1]);
  });

  it('displays the same instant across midnight and the daylight-saving boundary', () => {
    expect(formatMessageTimestamp('2026-12-27T00:30:00Z')).toBe(formatMessageTimestamp('2026-12-26T16:30:00-08:00'));
    expect(formatMessageTimestamp('2026-03-08T03:00:00-07:00')).toBe(formatMessageTimestamp('2026-03-08T10:00:00Z'));
    expect(formatMessageTimestamp('12:54')).toBe('12:54');
    expect(formatMessageTimestamp(null)).toBe('Time unavailable');
  });

  it('reconciles persisted user and streamed answer separately even when they share a run', () => {
    const user = { role: 'user' as const, id: 'turn', timestamp: '12:54', content: 'question' };
    const answer = { role: 'assistant' as const, id: 'stream', runId: 'turn', timestamp: '12:54', content: 'answer' };
    const saved = [{ ...user, id: 'stored-id', runId: 'turn' }, { ...answer, id: 'recorded-id' }];
    expect(reconcileHistory(saved, [user, answer])).toEqual(saved);
    expect(reconcileHistory([], [user, answer])).toEqual([user, answer]);
  });

  it('distinguishes quota reset windows from transient retry delays', () => {
    expect(quotaMessage('DAILY_TOKENS_HARD_LIMIT')).toContain('00:00 UTC');
    expect(quotaMessage('MONTHLY_SPEND_USD_HARD_LIMIT')).toContain('UTC month');
    expect(quotaMessage('RATE_LIMIT', '8')).toContain('8 seconds');
  });
});
