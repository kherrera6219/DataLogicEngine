import { api } from '@/lib/api';
import type { ApiChatMessage, SessionMessages } from '@/lib/api/chat';
import { historyPageSize, historyPageStart, reconcileHistory } from './chatOperations';
import type { ChatMessage } from './types';

export type SavedWindow = {
  saved: ChatMessage[];
  start: number;
  cursor: string | null;
};

type Normalize = (message: ApiChatMessage) => ChatMessage;

function checkedRows(data: SessionMessages, normalize: Normalize, seen = new Set<string>()) {
  if (!Array.isArray(data.messages)) throw new Error('Invalid message history');
  return data.messages.map(message => {
    if (!message || typeof message.id !== 'string' || !message.id.trim() || seen.has(message.id)
      || !['user', 'assistant', 'system'].includes(message.role) || typeof message.content !== 'string') {
      throw new Error('Invalid or repeated conversation message');
    }
    seen.add(message.id);
    return normalize(message);
  });
}

// Keep server order, including ties. A failed read never advances the visible cursor.
export async function readHistoryWindow(
  sessionId: string, normalize: Normalize, active: () => boolean, previous?: SavedWindow,
): Promise<SavedWindow | null> {
  const seen = new Set(previous?.saved.map(message => message.id));
  let saved = previous?.saved ?? [];
  let end = previous?.start ?? 0;
  let cursor = previous?.cursor;
  do {
    const page = await api.chat.getSessionMessages(sessionId, {
      limit: historyPageSize, ...(cursor ? { before: cursor } : {}),
    });
    if (!active()) return null;
    const rows = checkedRows(page, normalize, seen);
    if ((cursor && !rows.length)
      || (page.next_cursor != null && page.next_cursor !== rows[0]?.id)) {
      throw new Error('Invalid conversation cursor');
    }
    cursor = page.next_cursor ?? null;
    saved = rows.concat(saved);
    end += rows.length;
    // If a cut separates a question from its reply, read the preceding
    // page and keep everything except that question hidden until requested.
  } while (cursor && end === historyPageSize && saved[0].role === 'assistant');
  return { saved, cursor, start: historyPageStart(saved, end) };
}

// A background reply can refresh the newest page after the user has already
// scrolled back. Keep the older prefix only if the snapshots share an anchor.
export function refreshWindow(page: SavedWindow, previous: SavedWindow | null): SavedWindow {
  if (!previous || !page.cursor) return page;
  const offset = previous.saved.findIndex(message => message.id === page.cursor);
  if (offset < 0) return page;
  return {
    saved: previous.saved.slice(0, offset).concat(page.saved),
    cursor: previous.cursor,
    start: Math.min(previous.start, offset + page.start),
  };
}

// The desktop gateway rebuilds stored context, but private chats and offline
// replay can rely on the submitted transcript. Never queue a partial body.
export async function readCompleteHistory(
  sessionId: string, normalize: Normalize, current: ChatMessage[], window: SavedWindow | null,
) {
  const data = await api.chat.getSessionMessages(sessionId);
  const ids = new Set<string>();
  const saved = checkedRows(data, normalize, ids);
  if (data.next_cursor != null || window?.saved.some(message => !ids.has(message.id))
    || (window?.cursor && (saved.length <= window.saved.length || saved[0]?.id === window.cursor))) {
    throw new Error('Incomplete conversation context');
  }
  return reconcileHistory(saved, current);
}
