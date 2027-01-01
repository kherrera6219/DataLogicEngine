import React from 'react';
import { act, render, screen, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { AppSidebar } from './AppSidebar';
import { useAuth } from '@/contexts/AuthContext';

// Mock routing
vi.mock('next/navigation', () => ({
  usePathname: vi.fn(() => '/dashboard')
}));

vi.mock('next/link', () => ({
  default: ({ children, href, ...props }: any) => <a href={href} {...props}>{children}</a>,
}));

vi.mock('@/contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

// Mock icons
vi.mock('lucide-react', () => ({
  LayoutDashboard: () => <svg data-testid="icon-dashboard" />,
  MessageSquare: () => <svg data-testid="icon-chat" />,
  Database: () => <svg data-testid="icon-db" />,
  Folder: () => <svg data-testid="icon-folder" />,
  FlaskConical: () => <svg data-testid="icon-simulations" />,
  BookOpen: () => <svg data-testid="icon-knowledge" />,
  History: () => <svg data-testid="icon-history" />,
  Binary: () => <svg data-testid="icon-algorithms" />,
  ScrollText: () => <svg data-testid="icon-runs" />,
  BarChart3: () => <svg data-testid="icon-analytics" />,
  ClipboardCheck: () => <svg data-testid="icon-compliance" />,
  Activity: () => <svg data-testid="icon-diagnostics" />,
  ShieldAlert: () => <svg data-testid="icon-shield" />,
  Settings: () => <svg data-testid="icon-settings" />,
  Hexagon: () => <svg data-testid="icon-hexagon" />,
  PanelLeftClose: () => <svg data-testid="icon-panel-close" />,
  PanelLeftOpen: () => <svg data-testid="icon-panel-open" />,
}));

describe('AppSidebar', () => {
  const mockLogout = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    (useAuth as any).mockReturnValue({
      user: {
        username: 'Test User',
        role: 'admin',
        is_admin: true,
      },
      logout: mockLogout,
    });
  });

  it('should render sidebar items', () => {
    render(<AppSidebar />);
    expect(screen.getByText('Dashboard')).toBeInTheDocument();
    expect(screen.getByText('Governed Chat')).toBeInTheDocument();
    expect(screen.getByText('Diagnostics')).toBeInTheDocument();
  });

  it('groups Diagnostics, Algorithms and Run History under Tools for an admin', () => {
    render(<AppSidebar />);
    expect(screen.getByText('Tools')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Algorithms' })).toHaveAttribute('href', '/algorithms');
    expect(screen.getByRole('link', { name: 'Run History' })).toHaveAttribute('href', '/tools/history');
  });

  it('shows one Knowledge entry and no separate graph or Truth Engine pages', () => {
    render(<AppSidebar />);
    expect(screen.getByRole('link', { name: 'Knowledge' })).toHaveAttribute('href', '/knowledge');
    expect(screen.queryByText('Knowledge Graph')).not.toBeInTheDocument();
    expect(screen.queryByText('Knowledge Base')).not.toBeInTheDocument();
    expect(screen.queryByText('Truth Engine')).not.toBeInTheDocument();
  });

  it('hides Algorithms from a non-admin', () => {
    // The page can create, confirm, and execute durable plans that produce
    // effect proposals, so it is gated with the other operator surfaces
    // rather than sitting beside read-only Knowledge pages.
    (useAuth as any).mockReturnValue({
      user: { username: 'Standard User', role: 'user', is_admin: false },
      logout: mockLogout,
    });
    render(<AppSidebar />);
    expect(screen.queryByText('Algorithms')).not.toBeInTheDocument();
    expect(screen.queryByText('Diagnostics')).not.toBeInTheDocument();
    expect(screen.queryByText('Run History')).not.toBeInTheDocument();
    expect(screen.queryByText('Tools')).not.toBeInTheDocument();
    expect(screen.getByText('Knowledge')).toBeInTheDocument();
  });

  it('should highlight active route', () => {
    render(<AppSidebar />);
    // "Dashboard" should be active based on mock pathname
    const dashboardLink = screen.getByRole('link', { name: 'Dashboard' });
    expect(dashboardLink.firstElementChild).toHaveClass('bg-white/5');
  });

  it('should toggle collapse', () => {
    render(<AppSidebar />);
    const toggle = screen.getByRole('button', { name: /collapse sidebar/i });
    fireEvent.click(toggle);

    expect(screen.queryByText(/DataLogicEngine/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Dashboard')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /expand sidebar/i })).toBeInTheDocument();
  });

  it('keeps navigation named at high zoom and preserves the wide-window preference', () => {
    const media = Object.assign(new EventTarget(), { matches: true });
    vi.stubGlobal('matchMedia', () => media);
    try {
      const { unmount } = render(<AppSidebar />);
      const toggle = screen.getByRole('button', { name: 'Expand sidebar' });
      const chat = screen.getByRole('link', { name: 'Governed Chat' });
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(toggle);
      expect(toggle).toHaveAttribute('aria-expanded', 'true');
      chat.focus();
      fireEvent.keyDown(chat, { key: 'Escape' });
      expect(toggle).toHaveFocus();
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(toggle);
      fireEvent.blur(toggle, { relatedTarget: document.body });
      expect(toggle).toHaveAttribute('aria-expanded', 'false');
      expect(window.localStorage.getItem('ukg.sidebar.collapsed')).toBeNull();
      act(() => {
        media.matches = false;
        media.dispatchEvent(new Event('change'));
      });
      expect(toggle).toHaveAccessibleName('Collapse sidebar');
      unmount();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
