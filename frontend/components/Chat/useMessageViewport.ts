import { useLayoutEffect, useRef } from 'react';
import type { ChatMessage } from './types';

export function useMessageViewport(messages: ChatMessage[], currentSessionId: string | null) {
  const viewport = useRef<HTMLDivElement>(null);
  const following = useRef(true);
  const openingTail = useRef<string | null>(null);

  useLayoutEffect(() => {
    following.current = true;
    openingTail.current = null;
  }, [currentSessionId]);

  useLayoutEffect(() => {
    const pane = viewport.current;
    if (!pane) return;

    if (following.current && messages.length && pane.clientHeight) {
      // A saved conversation may end with an unanswered question. Keep
      // the same target when its saved model metadata arrives a little later.
      const latest = messages[messages.length - 1];
      openingTail.current ??= latest.id;
      const assistant = latest.id === openingTail.current ? messages.findLastIndex(m => m.role === 'assistant') : -1;
      const index = assistant >= 0 ? assistant : messages.length - 1;
      const row = pane.querySelectorAll('[data-testid="message-item"]')[index];
      const body = row?.querySelector('[data-message-body]') ?? row;
      if (body) {
        const bounds = body.getBoundingClientRect();
        const top = pane.getBoundingClientRect().top + pane.clientTop;
        const inset = Math.min(12, pane.clientHeight / 4);
        const start = bounds.top - top - inset;
        const end = bounds.bottom - top - pane.clientHeight + inset;
        // Keep short answers in context. For a long reply reveal its first
        // line, even when the model badges above it fill the entire pane.
        const delta = start < 0 ? start : Math.min(start, Math.max(0, end));
        if (delta) pane.scrollTop += delta;
      }
    }

    // A programmatic scroll event can arrive after layout. Only a subsequent
    // movement away from the bottom pauses following in this conversation.
    let position = pane.scrollTop;
    const onScroll = () => {
      if (position === pane.scrollTop) return;
      position = pane.scrollTop;
      following.current = pane.scrollHeight - pane.clientHeight - position <= 1;
    };
    pane.addEventListener('scroll', onScroll);
    return () => pane.removeEventListener('scroll', onScroll);
  }, [messages, currentSessionId]);

  return viewport;
}
