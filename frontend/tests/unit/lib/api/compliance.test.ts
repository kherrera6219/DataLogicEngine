import { describe, it, expect, vi, beforeEach } from 'vitest';
import { compliance } from '@/lib/api/compliance';
import { request, buildApiUrl } from '@/lib/api/client';

vi.mock('@/lib/api/client', () => ({
    request: vi.fn(),
    buildApiUrl: vi.fn((endpoint: string) => `http://localhost:5000/api/v1${endpoint}`)
}));

describe('Compliance API Client', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        vi.stubGlobal('window', { open: vi.fn() });
    });

    it('standards should call /compliance/standards', async () => {
        const mockStandards = [{ id: 's1', name: 'GDPR' }];
        vi.mocked(request).mockResolvedValue(mockStandards);

        const result = await compliance.standards();
        
        expect(request).toHaveBeenCalledWith('/compliance/standards');
        expect(result).toEqual(mockStandards);
    });

    it('standards should support type filter', async () => {
        await compliance.standards('regulatory');
        expect(request).toHaveBeenCalledWith('/compliance/standards?type=regulatory');
    });

    it('exportAuditLogs fetches the CSV and saves it through a download link', async () => {
        // The desktop app denies window.open, so the export must not depend on it.
        vi.unstubAllGlobals();
        const open = vi.spyOn(window, 'open');
        vi.mocked(request).mockResolvedValue('timestamp,event\n2026-12-11,login\n');
        const createObjectURL = vi.fn(() => 'blob:audit');
        const revokeObjectURL = vi.fn();
        vi.stubGlobal('URL', Object.assign(URL, { createObjectURL, revokeObjectURL }));
        const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

        const result = await compliance.exportAuditLogs(15);

        expect(request).toHaveBeenCalledWith('/compliance/audit/export?days=15');
        expect(result.kind).toBe('downloaded');
        expect(result.kind === 'downloaded' && result.filename).toMatch(/^audit_export_\d{8}T\d{6}\.csv$/);
        expect(click).toHaveBeenCalledTimes(1);
        expect(revokeObjectURL).toHaveBeenCalledWith('blob:audit');
        expect(open).not.toHaveBeenCalled();
        expect(buildApiUrl).not.toHaveBeenCalled();
    });

    it('exportAuditLogs reports an empty period instead of claiming a download', async () => {
        vi.mocked(request).mockResolvedValue({ status: 'success', message: 'No logs found for the specified period', count: 0 });

        const result = await compliance.exportAuditLogs(7);

        expect(result).toEqual({ kind: 'empty', message: 'No logs found for the specified period' });
    });
});
