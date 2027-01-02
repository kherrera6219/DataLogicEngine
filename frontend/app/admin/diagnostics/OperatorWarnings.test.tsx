import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import OperatorWarnings from './OperatorWarnings';
import { readQueue, type QueueReading } from './queueReading';

const auth = vi.hoisted(() => vi.fn());
vi.mock('@/contexts/AuthContext', () => ({ useAuth: auth }));
vi.mock('./queueReading', () => ({ readQueue: vi.fn() }));

const read = vi.mocked(readQueue);
const start = Date.parse('2027-01-01T12:00:00Z');
const minute = 60_000;
const overdue: QueueReading = { state: 'overdue', checkedAt: start, oldestAt: start - 3 * minute, count: 2, overdue: 1 };
const empty: QueueReading = { state: 'empty', checkedAt: start + 10 * minute, oldestAt: null, count: 0, overdue: 0 };
const unknown: QueueReading = { state: 'unknown', checkedAt: start + 2 * minute, oldestAt: null, count: null, overdue: null };
const warning = 'Overdue work still unresolved';

describe('Local queue warning lifecycle', () => {
  beforeEach(() => {
    // The shared test double lacks length, key() and Storage's prototype.
    // Use jsdom's independent Storage object to exercise all three.
    vi.stubGlobal('localStorage', window.sessionStorage);
    localStorage.clear();
    read.mockReset();
    auth.mockReturnValue({ user: { id: 12 }, isAuthenticated: true });
    vi.spyOn(Date, 'now').mockReturnValue(start + minute);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  it('preserves an acknowledged warning through reload, unknown and pending checks until an empty queue', async () => {
    read.mockResolvedValueOnce(overdue).mockResolvedValueOnce(unknown)
      .mockResolvedValueOnce({ ...overdue, state: 'pending', checkedAt: start + 5 * minute, overdue: 0 })
      .mockResolvedValueOnce(empty).mockResolvedValueOnce({ ...overdue, checkedAt: start + 11 * minute });
    const original = render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(/2 queued.*Oldest wait 3 min.*1 past deadline/)).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge warning' }));
    expect(screen.getByText(warning)).toBeVisible();
    expect(localStorage.length).toBe(1);
    expect(JSON.parse(localStorage.getItem(localStorage.key(0)!)!)).toEqual({
      lastCompleteAt: start, openedAt: start, acknowledgedAt: start + minute, recoveredAt: null,
    });
    original.unmount();
    const { rerender } = render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(/check was incomplete/)).toBeVisible();
    expect(screen.getByText(/warning remains open/)).toBeVisible();
    expect(screen.getByText(/Last complete queue check/)).toHaveTextContent(new Date(start).toLocaleString());
    rerender(<OperatorWarnings revision={1} />);
    expect(await screen.findByText(/No deadlines passed/)).toBeVisible();
    expect(screen.getByText(/open for 5 min/)).toBeVisible();
    rerender(<OperatorWarnings revision={2} />);
    expect(await screen.findByText(/Last queue recovery.*after 10 min/)).toBeVisible();
    expect(screen.queryByText(warning)).toBeNull();
    rerender(<OperatorWarnings revision={3} />);
    expect(await screen.findByText(warning)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Acknowledge warning' })).toBeEnabled();
    expect(screen.queryByText(/Last queue recovery/)).toBeNull();
  });

  it('keeps account history separate and never samples while signed out', async () => {
    read.mockResolvedValueOnce(overdue).mockResolvedValueOnce(empty);
    const { rerender } = render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(warning)).toBeVisible();
    auth.mockReturnValue({ user: { id: 13 }, isAuthenticated: true });
    rerender(<OperatorWarnings revision={0} />);
    expect(await screen.findByText('Your queue is empty.')).toBeVisible();
    expect(screen.queryByText(/Last queue recovery/i)).toBeNull();
    expect(screen.queryByText(warning)).toBeNull();
    auth.mockReturnValue({ user: null, isAuthenticated: false });
    rerender(<OperatorWarnings revision={1} />);
    expect(screen.getByText(/Sign in to check/)).toBeVisible();
    expect(read).toHaveBeenCalledTimes(2);
  });

  it('discards an aborted empty reading arriving after a newer fault', async () => {
    let finish!: (reading: QueueReading) => void;
    read.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }))
      .mockResolvedValueOnce(overdue);
    const { rerender } = render(<OperatorWarnings revision={0} />);
    rerender(<OperatorWarnings revision={1} />);
    expect(read.mock.calls[0][0]?.aborted).toBe(true);
    expect(await screen.findByText(warning)).toBeVisible();
    await act(async () => finish(empty));
    expect(screen.getByText(warning)).toBeVisible();
    expect(screen.queryByText('Your queue is empty.')).toBeNull();
  });

  it('rejects apparent recovery when the clock moves backwards', async () => {
    read.mockResolvedValueOnce(overdue).mockResolvedValueOnce({ ...empty, checkedAt: start - minute });
    const { rerender } = render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(warning)).toBeVisible();
    rerender(<OperatorWarnings revision={1} />);
    expect(await screen.findByText(/Check the system clock/)).toBeVisible();
    expect(screen.getByText(warning)).toBeVisible();
    expect(screen.queryByText('Your queue is empty.')).toBeNull();
  });

  it('discloses write failure while retaining the in-memory warning', async () => {
    const setItem = vi.fn(() => { throw new DOMException('quota', 'QuotaExceededError'); });
    vi.stubGlobal('localStorage', {
      getItem: () => null,
      setItem,
      clear: () => window.sessionStorage.clear(),
    });
    read.mockResolvedValueOnce(overdue).mockResolvedValueOnce(unknown);
    const { rerender } = render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(/Changes may be lost/)).toBeVisible();
    expect(setItem).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: 'Acknowledge warning' }));
    rerender(<OperatorWarnings revision={1} />);
    expect(await screen.findByText(/check was incomplete/)).toBeVisible();
    expect(screen.getByText(/warning remains open/)).toBeVisible();
  });

  it('never trusts malformed saved history or presents it as a recovery', async () => {
    localStorage.setItem('dle.diagnostics.queue.v1.12', JSON.stringify({ lastCompleteAt: start, recoveredAt: 'bad' }));
    read.mockResolvedValueOnce(unknown);
    render(<OperatorWarnings revision={0} />);
    expect(await screen.findByText(/Changes may be lost/)).toBeVisible();
    expect(screen.getByText(/Last complete queue check unknown/)).toBeVisible();
    expect(screen.queryByText(/Last queue recovery/)).toBeNull();
  });
});
