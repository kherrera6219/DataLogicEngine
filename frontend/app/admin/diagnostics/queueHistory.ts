import { readLocalStorageItem, setLocalStorageItem } from '@/lib/state/storage';

import type { QueueReading } from './queueReading';

// Only timestamps for the most recent incident and complete check survive a refresh.
export type QueueHistory = {
  lastCompleteAt: number | null;
  openedAt: number | null;
  acknowledgedAt: number | null;
  recoveredAt: number | null;
};

const initial: QueueHistory = {
  lastCompleteAt: null, openedAt: null, acknowledgedAt: null, recoveredAt: null,
};

function key(owner: number) {
  return `dle.diagnostics.queue.v1.${owner}`;
}

function validTime(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 && value <= 8.64e15;
}

function parseHistory(raw: string): QueueHistory | null {
  try {
    const { lastCompleteAt, openedAt, acknowledgedAt, recoveredAt } = JSON.parse(raw);
    if (!validTime(lastCompleteAt)) return null;
    if (openedAt !== null && (!validTime(openedAt) || openedAt > lastCompleteAt)) return null;
    if (recoveredAt !== null && (!validTime(recoveredAt) || !openedAt ||
        recoveredAt < openedAt || recoveredAt > lastCompleteAt)) return null;
    if (acknowledgedAt !== null && (!validTime(acknowledgedAt) || !openedAt ||
        acknowledgedAt < openedAt || (recoveredAt && acknowledgedAt > recoveredAt))) return null;
    return { lastCompleteAt, openedAt, acknowledgedAt, recoveredAt };
  } catch {
    return null;
  }
}

export function loadHistory(owner: number) {
  const saved = readLocalStorageItem(key(owner));
  if (saved.ok && saved.value === null) return { history: initial, available: true };
  const history = saved.ok && saved.value !== null ? parseHistory(saved.value) : null;
  return { history: history ?? initial, available: history !== null };
}

export function saveHistory(owner: number, history: QueueHistory) {
  return setLocalStorageItem(key(owner), JSON.stringify(history));
}

export function active(history: QueueHistory) {
  return history.openedAt !== null && history.recoveredAt === null;
}

export function observe(history: QueueHistory, reading: QueueReading) {
  const { checkedAt, state } = reading;
  // A clock change must never let an earlier observation close a later incident.
  if (checkedAt < Math.max(history.lastCompleteAt ?? 0, history.acknowledgedAt ?? 0)) return null;
  if (state === 'unknown') return history;
  if (state === 'overdue' && !active(history)) {
    return { ...initial, lastCompleteAt: checkedAt, openedAt: checkedAt };
  }
  if (state === 'empty' && active(history)) {
    return { ...history, lastCompleteAt: checkedAt, recoveredAt: checkedAt };
  }
  return { ...history, lastCompleteAt: checkedAt };
}
