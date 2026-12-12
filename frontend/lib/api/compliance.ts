import { request } from "./client";

export interface ComplianceStandard {
  uid: string;
  id: string;
  name: string;
  description: string;
  type: string;
}

/** Shape of GET /compliance/standards (axis-7 compliance hierarchy). */
/** One node of the registry hierarchy (mega > large > medium > small > granular). */
export interface ComplianceHierarchyEntry {
  standard?: Partial<ComplianceStandard> & { label?: string } & Record<string, unknown>;
  large_standards?: Record<string, ComplianceHierarchyEntry>;
  medium_standards?: Record<string, ComplianceHierarchyEntry>;
  small_standards?: Record<string, ComplianceHierarchyEntry>;
}

export interface ComplianceHierarchyResponse {
  status?: string;
  standard_type?: string;
  hierarchy?: Record<string, ComplianceHierarchyEntry>;
  total_standards?: number;
}

/** Result of an audit-log export: a CSV file was saved, or there was nothing to export. */
export type AuditExportResult =
  | { kind: 'downloaded'; filename: string }
  | { kind: 'empty'; message: string };

export const compliance = {
  standards: (type?: string) => {
    const endpoint = type
      ? `/compliance/standards?type=${encodeURIComponent(type)}`
      : `/compliance/standards`;
    return request<ComplianceHierarchyResponse>(endpoint);
  },

  /**
   * Fetch the audit CSV and save it through a download link. The desktop app
   * denies window.open, so opening the export URL in a new window did nothing.
   */
  exportAuditLogs: async (days: number = 30): Promise<AuditExportResult> => {
    const body = await request<unknown>(`/compliance/audit/export?days=${days}`);
    if (typeof body !== 'string') {
      const message =
        body && typeof body === 'object' && typeof (body as { message?: unknown }).message === 'string'
          ? (body as { message: string }).message
          : 'No audit records were found for the selected period.';
      return { kind: 'empty', message };
    }
    const stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15);
    const filename = `audit_export_${stamp}.csv`;
    const url = URL.createObjectURL(new Blob([body], { type: 'text/csv' }));
    try {
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
    } finally {
      URL.revokeObjectURL(url);
    }
    return { kind: 'downloaded', filename };
  },
};
