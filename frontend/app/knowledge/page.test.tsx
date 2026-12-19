import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import KnowledgePage from './page';

const { replace, searchParams } = vi.hoisted(() => ({
  replace: vi.fn(),
  searchParams: { value: new URLSearchParams() },
}));

vi.mock('next/navigation', () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => searchParams.value,
}));

vi.mock('next/dynamic', () => ({
  default: () => () => <div>Knowledge graph workspace</div>,
}));

vi.mock('@/components/settings/KnowledgeIngestionSettings', () => ({
  default: () => <div>Authoritative ingestion workspace</div>,
}));

vi.mock('@/components/settings/MemoryManagementSettings', () => ({
  default: () => <div>Memory management controls</div>,
}));

describe('KnowledgePage', () => {
  beforeEach(() => {
    replace.mockReset();
    searchParams.value = new URLSearchParams();
  });

  it('opens on the Sources tab with ingestion and memory controls', () => {
    render(<KnowledgePage />);

    expect(screen.getByRole('heading', { name: 'Knowledge' })).toBeInTheDocument();
    expect(screen.getByRole('tab', { name: /Sources/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Authoritative ingestion workspace')).toBeInTheDocument();
    expect(screen.getByText('Memory management controls')).toBeInTheDocument();
    expect(screen.queryByText('Knowledge graph workspace')).not.toBeInTheDocument();
  });

  it('switches to the Graph tab and records it in the URL', () => {
    render(<KnowledgePage />);

    fireEvent.click(screen.getByRole('tab', { name: /Graph/ }));

    expect(screen.getByText('Knowledge graph workspace')).toBeInTheDocument();
    expect(screen.queryByText('Authoritative ingestion workspace')).not.toBeInTheDocument();
    expect(replace).toHaveBeenCalledWith('/knowledge?tab=graph', { scroll: false });
  });

  it('honours a deep link to the Graph tab', () => {
    searchParams.value = new URLSearchParams('tab=graph&search=finance');
    render(<KnowledgePage />);

    expect(screen.getByRole('tab', { name: /Graph/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Knowledge graph workspace')).toBeInTheDocument();
  });
});
