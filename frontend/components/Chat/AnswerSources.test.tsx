import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AnswerSources } from './AnswerSources';
import { api } from '@/lib/api';

vi.mock('@/lib/api', () => ({ api: { trace: { getBundle: vi.fn() } } }));

describe('AnswerSources', () => {
  it('identifies a cited earlier conversation as conversation history', async () => {
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [{ citation_id: 'c1', label: 'S1', evidence_id: 'e1' }],
      evidence_sources: [{ evidence_id: 'e1', run_id: 'run-1', source_type: 'chat_memory', title: 'Previous question' }],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText('Prior conversation history; not independent evidence.')).toBeInTheDocument();
    expect(screen.getByText('[S1] Previous question')).toBeInTheDocument();
  });

  it('links a web source once and says it was not verified', async () => {
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [
        { citation_id: 'c1', label: 'S1', evidence_id: 'e1' },
        { citation_id: 'c2', label: 'S1', evidence_id: 'e1' },
      ],
      evidence_sources: [{
        evidence_id: 'e1', run_id: 'run-1', source_type: 'web_search', title: 'NASA ion propulsion',
        locator: { url: 'https://www.nasa.gov/ion' },
      }],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    const link = await screen.findByRole('link', { name: 'NASA ion propulsion' });
    expect(link).toHaveAttribute('href', 'https://www.nasa.gov/ion');
    expect(screen.getAllByRole('link')).toHaveLength(1);
    expect(screen.getByText(/not independently verified/)).toBeInTheDocument();
  });

  it('shows an unavailable state when a trace cannot be read', async () => {
    vi.mocked(api.trace.getBundle).mockRejectedValueOnce(new Error('unavailable'));
    render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText(/Recorded sources are unavailable/)).toBeInTheDocument();
  });

  const url = 'https://example.org/schedule';
  const title = 'Work schedule';
  const webSource = {
    run_id: 'run-1', source_id: 'web_a', evidence_id: 'e1', source_type: 'web_search',
    title, locator: { url }, source: { origin: url },
  };

  it('keeps distinct provider quotes from one URL with their own labels and renders plain text', async () => {
    const first = 'The café opens at dawn.\n  Closed on Sundays.';
    const second = '<b>Weekend hours</b> begin at noon.';
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [
        { citation_id: 'c1', label: 'S1', evidence_id: 'e1', source_id: 'web_a' },
        { citation_id: 'c2', label: 'S2', evidence_id: 'e2', source_id: 'web_b' },
        { citation_id: 'c3', label: 'S1', evidence_id: 'e1', source_id: 'web_a' },
      ],
      evidence_sources: [
        { ...webSource, evidence_id: 'e2', source_id: 'web_b', snippet: `${title}\n${url}\n${second}` },
        { ...webSource, snippet: `${title}\n${url}\n${first}` },
      ],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    const { container } = render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    const links = await screen.findAllByRole('link', { name: title });
    expect(links).toHaveLength(2);
    const quotes = container.querySelectorAll('blockquote');
    expect(quotes).toHaveLength(2);
    expect(quotes[0].textContent).toBe(first);
    expect(quotes[1].textContent).toBe(second);
    expect(quotes[0].parentElement).toHaveTextContent('[S1]');
    expect(quotes[1].parentElement).toHaveTextContent('[S2]');
    expect(quotes[1].querySelector('b')).toBeNull();
    expect(screen.getAllByText(/not independently verified/i)).toHaveLength(2);
  });

  it.each([
    title, url, `${title}\n${url}`, `${title}\n${url}\n  `, `${title}\n${url}\n${title}`,
    `${title}\n${url}\n${url}`, `Other title\n${url}\nWrong excerpt`,
    `${title}\nhttps://example.org/other\nWrong excerpt`, 'Unattributed excerpt',
  ])('does not invent a provider quote from %j', async (snippet) => {
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [{ citation_id: 'c1', label: 'S1', evidence_id: 'e1' }],
      evidence_sources: [{ ...webSource, snippet }],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    const { container } = render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText(/not independently verified/i)).toBeInTheDocument();
    expect(container.querySelector('blockquote')).toBeNull();
    expect(screen.queryByText(/excerpt/)).not.toBeInTheDocument();
  });

  it.each(['run', 'source', 'origin', 'ambiguous'])('rejects a conflicting %s binding', async (conflict) => {
    const source = { ...webSource, snippet: `${title}\n${url}\nWrong excerpt` };
    if (conflict === 'run') source.run_id = 'run-2';
    if (conflict === 'source') source.source_id = 'web_b';
    if (conflict === 'origin') source.source = { origin: 'https://example.org/other' };
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [{ citation_id: 'c1', label: 'S1', evidence_id: 'e1', source_id: 'web_a' }],
      evidence_sources: conflict === 'ambiguous' ? [source, { ...source, snippet: 'Other' }] : [source],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText(/Source details unavailable/)).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByText(/Wrong excerpt/)).not.toBeInTheDocument();
  });

  it('never reuses a loaded passage for another run', async () => {
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', status: 'completed',
      citations: [{ citation_id: 'c1', label: 'S1', evidence_id: 'e1' }],
      evidence_sources: [{ evidence_id: 'e1', run_id: 'run-1', source_type: 'doc', snippet: 'Local quotation' }],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    const { rerender } = render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText('Local quotation')).toBeInTheDocument();
    rerender(<AnswerSources runId="run-2" />);
    expect(screen.queryByText('Local quotation')).not.toBeInTheDocument();
  });

  it('withholds excerpts when the saved run inside the bundle contradicts the response ID', async () => {
    vi.mocked(api.trace.getBundle).mockResolvedValueOnce({
      run_id: 'run-1', run: { run_id: 'run-2' }, status: 'completed',
      citations: [{ citation_id: 'c1', label: 'S1', evidence_id: 'e1' }],
      evidence_sources: [{ evidence_id: 'e1', run_id: 'run-1', source_type: 'doc', snippet: 'Wrong passage' }],
    } as Awaited<ReturnType<typeof api.trace.getBundle>>);
    render(<AnswerSources runId="run-1" />);
    fireEvent.click(screen.getByRole('button', { name: 'Sources' }));
    expect(await screen.findByText(/Recorded sources are unavailable/)).toBeInTheDocument();
    expect(screen.queryByText('Wrong passage')).not.toBeInTheDocument();
  });
});
