'use client';

import { Suspense, useCallback, useState } from 'react';
import dynamic from 'next/dynamic';
import { useRouter, useSearchParams } from 'next/navigation';
import { BookOpen, FileStack, Network } from 'lucide-react';
import KnowledgeIngestionSettings from '@/components/settings/KnowledgeIngestionSettings';
import MemoryManagementSettings from '@/components/settings/MemoryManagementSettings';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';

const KnowledgeGraphWorkspace = dynamic(() => import('@/components/knowledge/KnowledgeGraphWorkspace'), {
  ssr: false,
  loading: () => <div className="p-6 text-sm text-muted-foreground">Loading knowledge graph…</div>,
});

const KNOWLEDGE_TABS = ['sources', 'graph'] as const;
type KnowledgeTab = (typeof KNOWLEDGE_TABS)[number];

function isKnowledgeTab(value: string | null): value is KnowledgeTab {
  return value !== null && (KNOWLEDGE_TABS as readonly string[]).includes(value);
}

function KnowledgePageContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requested = searchParams.get('tab');
  const [activeTab, setActiveTab] = useState<KnowledgeTab>(isKnowledgeTab(requested) ? requested : 'sources');

  const changeTab = useCallback((value: string) => {
    if (!isKnowledgeTab(value)) return;
    setActiveTab(value);
    const next = new URLSearchParams(searchParams.toString());
    next.set('tab', value);
    router.replace(`/knowledge?${next.toString()}`, { scroll: false });
  }, [router, searchParams]);

  return (
    <div className="flex min-h-full flex-col bg-background text-foreground">
      <header className="sticky top-0 z-10 flex min-h-16 flex-wrap items-center justify-between gap-4 border-b border-white/5 px-4 backdrop-blur-3xl sm:px-8">
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-blue-500/20 bg-blue-500/10 p-2">
            <BookOpen className="h-5 w-5 text-blue-500" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-title font-bold">Knowledge</h1>
            <p className="text-xs text-slate-600 dark:text-gray-400">Sources, revisions and retrieval status, plus the relationship graph built from them</p>
          </div>
        </div>
      </header>

      <Tabs value={activeTab} onValueChange={changeTab} className="flex flex-1 flex-col">
        <div className="px-4 pt-4 sm:px-8">
          <TabsList aria-label="Knowledge views" className="bg-slate-100 text-slate-700 dark:bg-gray-800 dark:text-gray-300">
            <TabsTrigger value="sources" className="gap-2 px-4">
              <FileStack className="h-4 w-4" aria-hidden="true" />
              Sources
            </TabsTrigger>
            <TabsTrigger value="graph" className="gap-2 px-4">
              <Network className="h-4 w-4" aria-hidden="true" />
              Graph
            </TabsTrigger>
          </TabsList>
        </div>

        <TabsContent value="sources" className="m-0 focus-visible:ring-0">
          <main className="mx-auto w-full max-w-[1600px] space-y-6 p-4 sm:p-8">
            <KnowledgeIngestionSettings />
            <MemoryManagementSettings />
          </main>
        </TabsContent>

        <TabsContent value="graph" className="m-0 mt-4 h-[calc(100vh-9rem)] min-h-[520px] focus-visible:ring-0">
          <KnowledgeGraphWorkspace />
        </TabsContent>
      </Tabs>
    </div>
  );
}

export default function KnowledgePage() {
  return (
    <Suspense fallback={<div className="p-8 text-sm text-muted-foreground">Loading knowledge…</div>}>
      <KnowledgePageContent />
    </Suspense>
  );
}
