import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatMessage } from './types';
import { useMessageViewport } from './useMessageViewport';

type Turn = ChatMessage & { top: number; height: number };

function reply(id: string, top: number, height: number): Turn {
  return { id, role: 'assistant', content: id, timestamp: '12:00', top, height };
}

function Conversation({ turns, session = 'one' }: { turns: Turn[]; session?: string }) {
  const ref = useMessageViewport(turns, session);
  return (
    <div data-testid="pane" ref={ref}>
      {turns.map(turn => (
        <div key={turn.id} data-testid="message-item">
          <span>Model and status</span>
          <div data-message-body data-top={turn.top} data-height={turn.height}>{turn.content}</div>
        </div>
      ))}
    </div>
  );
}

describe('message viewport', () => {
  // Simulate a message pane 180px below the top of the page. The body
  // coordinates include variable-height headers and preceding turns.
  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(200);
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(1800);
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
      if (this.dataset.testid === 'pane') return new DOMRect(0, 180, 300, 200);
      const pane = this.closest('[data-testid="pane"]')!;
      return new DOMRect(0, 180 + Number(this.dataset.top) - pane.scrollTop, 300, Number(this.dataset.height));
    });
  });

  afterEach(() => { vi.restoreAllMocks(); });

  it('reveals an asynchronous reply without scrolling the page or losing the start of a long answer', () => {
    const question: Turn = { ...reply('question', 20, 40), role: 'user' };
    const { rerender } = render(<Conversation turns={[question]} />);
    const pane = screen.getByTestId('pane');
    expect(pane.scrollTop).toBe(0);
    rerender(<Conversation turns={[question, reply('answer', 280, 950)]} />);
    const body = screen.getByText('answer');
    expect(body.getBoundingClientRect().top).toBe(192);
    expect(body.scrollIntoView).not.toHaveBeenCalled();
    fireEvent.scroll(pane);
    rerender(<Conversation turns={[question, reply('answer', 320, 1050)]} />);
    expect(body.getBoundingClientRect().top).toBe(192);
  });

  it('moves just far enough for the entire failure notice, preserving earlier context', () => {
    const notice: Turn = { ...reply('No answer received', 166, 74), notice: { kind: 'failed' } };
    render(<Conversation turns={[notice]} />);
    expect(screen.getByTestId('pane').scrollTop).toBe(52);
    expect(screen.getByText(notice.content).getBoundingClientRect().bottom).toBe(368);
  });

  it('keeps manual scrollback during follow-up updates and resumes at the bottom', () => {
    const first = reply('first', 600, 700);
    const { rerender } = render(<Conversation turns={[first]} />);
    const pane = screen.getByTestId('pane');
    pane.scrollTop = 145;
    fireEvent.scroll(pane);
    const next = reply('second', 1350, 150);
    rerender(<Conversation turns={[first, next]} />);
    expect(pane.scrollTop).toBe(145);
    pane.scrollTop = pane.scrollHeight - pane.clientHeight;
    fireEvent.scroll(pane);
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockReturnValue(2050);
    rerender(<Conversation turns={[first, next, reply('third', 1880, 60)]} />);
    expect(screen.getByText('third').getBoundingClientRect().bottom).toBe(368);
  });

  it('resets follow mode on session change and locates the last saved reply after delayed hydration', () => {
    const { rerender } = render(<Conversation turns={[reply('old', 940, 120)]} />);
    const pane = screen.getByTestId('pane');
    pane.scrollTop = 48;
    fireEvent.scroll(pane);
    rerender(<Conversation session="two" turns={[]} />);
    const pending: Turn = { ...reply('pending', 1270, 40), role: 'user' };
    rerender(<Conversation session="two" turns={[reply('older', 100, 40), reply('latest', 470, 690), pending]} />);
    expect(screen.getByText('latest').getBoundingClientRect().top).toBe(192);
    const hydrated = { ...reply('latest', 510, 690), modelUsed: 'recorded-model' };
    rerender(<Conversation session="two" turns={[reply('older', 100, 40), hydrated, pending]} />);
    expect(screen.getByText('latest').getBoundingClientRect().top).toBe(192);
  });
});
