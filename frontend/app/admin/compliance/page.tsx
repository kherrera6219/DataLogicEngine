'use client';

import { useState } from 'react';
import { api } from '@/lib/api';
import { ApiError } from '@/lib/api/client';
import useSWR from 'swr';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ArrowLeft, Download, ShieldCheck, FileText } from 'lucide-react';
import { useRouter } from 'next/navigation';
import { useToast } from '@/components/ui/use-toast';

const AUDIT_EXPORT_LIMIT = 'More than 100,000 audit events match. Choose a shorter date range.';

export default function ComplianceDashboard() {
  const router = useRouter();
  const { toast } = useToast();
  const [exporting, setExporting] = useState(false);
  const [days, setDays] = useState(30);

  const { data: standardsResponse, error } = useSWR('compliance.standards', () => api.compliance.standards());
  // 503 means the axis-7 compliance registry is not initialised in this build,
  // which is different from a request that failed.
  const registryUnavailable = error instanceof ApiError && error.status === 503;
  // Show each framework (the registry's 'large' level) under its publisher,
  // with how many domains it has, rather than only the top-level publisher.
  const standards = Object.entries(standardsResponse?.hierarchy ?? {}).flatMap(([megaId, mega]) => {
    const publisher = String(mega.standard?.label ?? mega.standard?.name ?? megaId);
    const frameworks = Object.entries(mega.large_standards ?? {});
    if (frameworks.length === 0) return [{ id: megaId, name: publisher, detail: '' }];
    return frameworks.map(([frameworkId, framework]) => {
      const domains = Object.keys(framework.medium_standards ?? {}).length;
      return {
        id: frameworkId,
        name: String(framework.standard?.label ?? framework.standard?.name ?? frameworkId),
        detail: `${publisher} · ${domains} ${domains === 1 ? 'domain' : 'domains'}`,
      };
    });
  });

  const handleExport = async () => {
    try {
      setExporting(true);
      const result = await api.compliance.exportAuditLogs(days);
      if (result.kind === 'downloaded') {
        toast(`Saved ${result.filename}.`, 'success');
      } else {
        toast(result.message, 'info');
      }
    } catch (e) {
      if (e instanceof ApiError && e.status === 422 && e.message === AUDIT_EXPORT_LIMIT) {
        toast(days === 1
          ? 'More than 100,000 audit events match the last 24 hours. No CSV was saved. Contact support about the export limit.'
          : AUDIT_EXPORT_LIMIT, 'error');
        return;
      }
      console.error('Export failed', e);
      toast('Failed to trigger export. Please try again.', 'error');
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="container mx-auto p-8 space-y-8">
      <div className="flex items-center gap-4">
        <Button variant="ghost" size="icon" onClick={() => router.back()}>
          <ArrowLeft className="h-5 w-5" />
        </Button>
        <div>
           <h1 className="text-3xl font-bold tracking-tight">Compliance Dashboard</h1>
           <p className="text-muted-foreground">Manage centralized security policies and audit trails.</p>
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        {/* Audit Export Card */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <FileText className="h-5 w-5 text-primary" />
              <CardTitle>Audit Logs</CardTitle>
            </div>
            <CardDescription>
              Export system-wide audit trails for SIEM integration or compliance review.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex items-center gap-4">
               <div className="flex flex-col gap-1">
                 <label htmlFor="audit-export-days" className="text-sm font-medium">Time Range</label>
                 <select
                   id="audit-export-days"
                   className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background"
                   value={days}
                   disabled={exporting}
                   onChange={(e) => setDays(Number(e.target.value))}
                 >
                   <option value={1}>Last 24 hours</option>
                   <option value={7}>Last 7 Days</option>
                   <option value={30}>Last 30 Days</option>
                   <option value={90}>Last 90 Days</option>
                   <option value={365}>Last 1 Year</option>
                 </select>
               </div>
               <div className="flex-1 flex items-end">
                 <Button className="w-full" onClick={handleExport} disabled={exporting}>
                   {exporting ? 'Exporting...' : (
                      <>
                        <Download className="mr-2 h-4 w-4" />
                        Export to CSV
                      </>
                   )}
                 </Button>
               </div>
            </div>
            <p className="text-xs text-muted-foreground mt-2">
              Exports include: User Logins, Data Access, System Changes, and API Usage.
            </p>
          </CardContent>
        </Card>

        {/* Configured standards */}
        <Card>
          <CardHeader>
             <div className="flex items-center gap-2">
                <ShieldCheck className="h-5 w-5 text-green-600" />
                <CardTitle>Configured Standards</CardTitle>
             </div>
             <CardDescription>
                Standards returned by the current compliance registry. Presence is not certification.
             </CardDescription>
          </CardHeader>
          <CardContent>
             {registryUnavailable ? (
                <div className="p-4 rounded-md border border-border bg-muted text-sm text-foreground">
                   The compliance standards registry is not available in this build, so no standards are
                   configured. Audit log export above is unaffected.
                </div>
             ) : error ? (
                <div className="p-4 rounded-md bg-destructive/10 text-destructive text-sm">
                   Could not load standards data: {error instanceof Error ? error.message : 'unknown error'}
                </div>
             ) : !standardsResponse ? (
                <div className="text-sm text-muted-foreground">Loading compliance data...</div>
             ) : standards.length > 0 ? (
                <div className="space-y-2">
                   {standards.map((standard) => (
                      <div key={standard.id} className="flex justify-between items-center p-2 rounded-md border">
                         <span>
                            <span className="font-medium">{standard.name}</span>
                            {standard.detail && <span className="block text-xs text-muted-foreground">{standard.detail}</span>}
                         </span>
                         <Badge variant="outline">In registry</Badge>
                      </div>
                   ))}
                </div>
             ) : (
                <div className="text-sm text-muted-foreground">No standards are configured.</div>
             )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
