import React from 'react';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError } from '@/lib/api/client';
import ComplianceDashboard from './page';

const mocks = vi.hoisted(() => ({
  swr: { data: undefined as unknown, error: undefined as unknown },
}));

vi.mock('swr', () => ({
  default: () => ({ data: mocks.swr.data, error: mocks.swr.error, isLoading: false, mutate: vi.fn() }),
}));

vi.mock('@/lib/api', () => ({
  api: { compliance: { standards: vi.fn(), exportAuditLogs: vi.fn() } },
}));

vi.mock('next/navigation', () => ({ useRouter: () => ({ back: vi.fn() }) }));
vi.mock('@/components/ui/use-toast', () => ({ useToast: () => ({ toast: vi.fn() }) }));

describe('Compliance dashboard standards card', () => {
  beforeEach(() => {
    mocks.swr.data = undefined;
    mocks.swr.error = undefined;
  });

  it('says the registry is unavailable when the backend answers 503', () => {
    mocks.swr.error = new ApiError('Compliance manager not yet initialized', 503);
    render(<ComplianceDashboard />);
    expect(screen.getByText(/compliance standards registry is not available in this build/i)).toBeInTheDocument();
    expect(screen.queryByText(/could not load standards data/i)).not.toBeInTheDocument();
  });

  it('shows the failure reason for any other error', () => {
    mocks.swr.error = new ApiError('boom', 500);
    render(<ComplianceDashboard />);
    expect(screen.getByText(/could not load standards data: boom/i)).toBeInTheDocument();
  });

  it('lists the top-level standards from the hierarchy response', () => {
    mocks.swr.data = {
      status: 'success',
      hierarchy: { 'iso-27001': { standard: { name: 'ISO/IEC 27001' } }, 'nist-csf': { standard: {} } },
      total_standards: 2,
    };
    render(<ComplianceDashboard />);
    expect(screen.getByText('ISO/IEC 27001')).toBeInTheDocument();
    expect(screen.getByText('nist-csf')).toBeInTheDocument();
  });

  it('lists each framework under its publisher with a domain count', () => {
    mocks.swr.data = {
      status: 'success',
      hierarchy: {
        nist: {
          standard: { label: 'NIST Cybersecurity and Privacy Standards' },
          large_standards: {
            'nist-csf-2.0': {
              standard: { label: 'NIST Cybersecurity Framework (CSF) 2.0' },
              medium_standards: { GV: {}, ID: {}, PR: {}, DE: {}, RS: {}, RC: {} },
            },
            'nist-sp-800-53-r5': { standard: { label: 'NIST SP 800-53 Rev. 5' }, medium_standards: { AC: {} } },
          },
        },
      },
      total_standards: 1,
    };
    render(<ComplianceDashboard />);
    expect(screen.getByText('NIST Cybersecurity Framework (CSF) 2.0')).toBeInTheDocument();
    expect(screen.getByText('NIST Cybersecurity and Privacy Standards · 6 domains')).toBeInTheDocument();
    expect(screen.getByText('NIST Cybersecurity and Privacy Standards · 1 domain')).toBeInTheDocument();
  });

  it('says nothing is configured for an empty hierarchy', () => {
    mocks.swr.data = { status: 'success', hierarchy: {}, total_standards: 0 };
    render(<ComplianceDashboard />);
    expect(screen.getByText('No standards are configured.')).toBeInTheDocument();
  });
});
