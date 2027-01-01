import policy from '@/lib/chat-upload-policy.json';
import { validateUploadFile } from '@/lib/security/input-sanitization';
import { isRecord } from '@/lib/traceEvidence';
import type { ChatMessage } from './types';

export const uploadHints = {
  accept: [...Object.keys(policy.document.mime_by_extension), ...Object.keys(policy.video.mime_by_extension)].join(','),
  description: 'PDF, DOCX, TXT, PNG or JPEG up to 10 MiB. Image OCR supports English. MP4, MOV, WebM or AVI up to 50 MiB. The default server request limit is 16 MiB including upload framing.',
};

export function chatUpload(file: Pick<File, 'name' | 'size' | 'type'>) {
  const dot = file.name.lastIndexOf('.');
  const ext = dot > 0 ? file.name.slice(dot).toLowerCase() : '';
  const video = Object.hasOwn(policy.video.mime_by_extension, ext);
  const rules = video ? policy.video : policy.document;
  const mime = (rules.mime_by_extension as Record<string, string>)[ext];
  if (!mime) return { valid: false, reason: uploadHints.description, video };
  // Some Windows file pickers omit MIME. The service still verifies file content.
  const validation = validateUploadFile({ name: file.name, size: file.size, type: file.type || mime }, {
    allowedMimeTypes: [mime], allowedMimePrefixes: [], maxSizeBytes: rules.max_bytes,
  });
  return { ...validation, video };
}

export function uploadResult(data: unknown, video: boolean): string | null {
  if (!isRecord(data) || data.success === false || data.error) return null;
  const result = video ? data.analysis : data.result;
  if (video) {
    if (!isRecord(result) || result.status !== 'completed' || result.error ||
        typeof result.summary !== 'string' || !result.summary.trim() ||
        /^(?:Vision analysis (?:error|exception):|Error performing visual analysis)|\(Gateway not connected\)/i.test(result.summary)) return null;
    return result.summary.trim();
  }
  if (isRecord(result)) {
    if (result.error || (isRecord(result.metadata) && result.metadata.error)) return null;
    if (typeof result.text === 'string') return result.text.trim() || null;
  }
  return typeof data.message === 'string' ? data.message.trim() || null : null;
}

// Reuse the locale data when a saved conversation contains thousands of rows.
const messageClock = new Intl.DateTimeFormat([], {
  year: 'numeric', month: 'numeric', day: 'numeric',
  hour: 'numeric', minute: '2-digit', timeZoneName: 'shortOffset',
});

export function formatMessageTimestamp(value?: string | null): string {
  if (!value) return 'Time unavailable';
  // Older gateways returned a clock reading with no date or offset.
  if (/^\d{2}:\d{2}$/.test(value)) return value;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return 'Time unavailable';
  // A local clock reading can occur twice when daylight saving time ends.
  return messageClock.format(parsed);
}

export const historyPageSize = 50;

export function historyPageStart(history: ChatMessage[], end: number): number {
  const start = Math.max(0, end - historyPageSize);
  // An unanswered question or a notice can put the cut between a pair.
  return start > 0 && history[start].role === 'assistant' && history[start - 1].role === 'user'
    ? start - 1 : start;
}

export function reconcileHistory(history: ChatMessage[], current: ChatMessage[]): ChatMessage[] {
  const key = (message: ChatMessage) => message.role + ':' + (message.runId ?? message.id);
  if (!current.length) return history;
  // Keep the server's order (including timestamp ties). A snapshot can contain
  // the saved answer before its optimistic question has been persisted.
  const saved = new Set(history.map(key));
  const before = new Map<string, ChatMessage[]>();
  let pending: ChatMessage[] = [];
  for (const message of current) {
    const identity = key(message);
    if (!saved.has(identity)) pending.push(message);
    else if (pending.length) {
      before.set(identity, pending);
      pending = [];
    }
  }
  const merged: ChatMessage[] = [];
  for (const message of history) {
    const preceding = before.get(key(message));
    if (preceding) {
      merged.push(...preceding);
      before.delete(key(message));
    }
    merged.push(message);
  }
  return merged.concat(pending);
}

export function quotaMessage(code?: string, retryAfter?: string): string {
  if (code?.startsWith('DAILY_')) return 'Daily provider allowance exhausted. Check usage before the 00:00 UTC reset.';
  if (code?.startsWith('MONTHLY_')) return 'Monthly provider allowance exhausted. Review usage before the next UTC month.';
  const delay = retryAfter && /^\d+$/.test(retryAfter) ? ' Retry after ' + retryAfter + ' seconds.' : ' Please wait a moment and try again.';
  if (code === 'OWNER_BUSY') return 'Another local operation is using this resource.' + delay;
  return 'The AI provider is currently rate limited.' + delay;
}
