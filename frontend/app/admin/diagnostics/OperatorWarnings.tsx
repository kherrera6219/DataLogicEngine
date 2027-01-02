'use client';

import { useEffect, useRef, useState } from 'react';

import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useAuth } from '@/contexts/AuthContext';

import { active, loadHistory, observe, saveHistory } from './queueHistory';
import { readQueue, type QueueReading } from './queueReading';

function duration(ms: number) {
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return 'under a minute';
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function localTime(at: number) {
  return new Date(at).toLocaleString();
}

function QueueWarning({ owner, revision }: { owner: number; revision: number }) {
  const latest = useRef<ReturnType<typeof loadHistory> | null>(null);
  const [sample, setSample] = useState<{
    reading: QueueReading;
    revision: number;
    clockChanged: boolean;
    history: ReturnType<typeof loadHistory>['history'];
    available: boolean;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    latest.current ??= loadHistory(owner);
    void readQueue(controller.signal).then((reading) => {
      if (controller.signal.aborted || !latest.current) return;
      const previous = latest.current;
      const next = observe(previous.history, reading);
      const history = next ?? previous.history;
      const available = previous.available &&
        (history === previous.history || saveHistory(owner, history));
      latest.current = { history, available };
      setSample({ reading, revision, history, available, clockChanged: next === null });
    });
    return () => controller.abort();
  }, [owner, revision]);

  if (!sample) return <p role="status">Checking your queue…</p>;
  const { reading, history, clockChanged, available } = sample;
  const checking = sample.revision !== revision;
  const unresolved = active(history);
  const acknowledge = () => {
    const acknowledgedAt = Date.now();
    if (acknowledgedAt < reading.checkedAt) {
      setSample({ ...sample, clockChanged: true });
      return;
    }
    const updated = { ...history, acknowledgedAt };
    const saved = available && saveHistory(owner, updated);
    latest.current = { history: updated, available: saved };
    setSample({ ...sample, history: updated, available: saved });
  };

  return (
    <section aria-label="Your queued jobs" className="space-y-2">
      <h3 className="font-semibold">Your queued jobs</h3>
      <div role="status">
        {checking ? 'Checking your queue…' : clockChanged ? (
          'Queue status unknown. Check the system clock and refresh diagnostics.'
        ) : reading.state === 'unknown' ? (
          'Queue status unknown. The check was incomplete. Check the local gateway and refresh diagnostics.'
        ) : reading.state === 'empty' ? 'Your queue is empty.' : (
          <p>
            {reading.count} queued. Oldest wait {duration(reading.checkedAt - reading.oldestAt)}.
            {' '}{reading.overdue ? `${reading.overdue} past deadline.` : 'No deadlines passed. Refresh to check progress.'}
          </p>
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        Last complete queue check {history.lastCompleteAt ? localTime(history.lastCompleteAt) : 'unknown'}.
      </p>
      {unresolved && history.openedAt && (
        <div role="alert" className="space-y-2 rounded-md border border-amber-500/60 bg-amber-500/10 p-3">
          <p className="font-medium">Overdue work still unresolved</p>
          <p>First detected {localTime(history.openedAt)}
            {!clockChanged && ` · open for ${duration(reading.checkedAt - history.openedAt)} at last check`}.</p>
          <p>Check the local worker and refresh until the queue drains. Verify the original job before retrying.</p>
          {history.acknowledgedAt ? (
            <p>Acknowledged {localTime(history.acknowledgedAt)}. The warning remains open.</p>
          ) : (
            <Button size="sm" variant="outline" disabled={checking || clockChanged} onClick={acknowledge}>
              Acknowledge warning
            </Button>
          )}
        </div>
      )}
      {history.recoveredAt && history.openedAt && (
        <p>Last queue recovery {localTime(history.recoveredAt)} after {duration(history.recoveredAt - history.openedAt)}.</p>
      )}
      {!available && <p role="alert">Local warning history is unavailable. Changes may be lost on reload.</p>}
    </section>
  );
}

export default function OperatorWarnings({ revision }: { revision: number }) {
  const { user, isAuthenticated } = useAuth();
  return (
    <Card>
      <CardHeader>
        <CardTitle>Local operator checks</CardTitle>
        <CardDescription>Use Refresh diagnostics to recheck your queue. Verify backups and audit copies separately.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-5 text-sm lg:grid-cols-3">
        {isAuthenticated && user && Number.isSafeInteger(user.id) ? (
          <QueueWarning key={user.id} owner={user.id} revision={revision} />
        ) : <p>Queue status unknown. Sign in to check your jobs.</p>}
        <section className="space-y-2">
          <h3 className="font-semibold">Protected backup · Unknown</h3>
          <p>Ask the recovery owner for the latest protected receipt. Confirm all six encrypted components were
            verified and the separate protected copy is less than 24 hours old.</p>
        </section>
        <section className="space-y-2">
          <h3 className="font-semibold">Audit replica · Unknown</h3>
          <p>Have an authorized operator run <code className="break-words">DataLogic_Backend.exe --verify-audit-log</code> locally.
            Confirm replica verification was enabled. Preserve logs and escalate any integrity failure.</p>
        </section>
      </CardContent>
    </Card>
  );
}
