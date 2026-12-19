'use client';

import React, { Suspense, useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import { Button } from "@/components/ui/button";

import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  Settings as SettingsIcon, Shield,
  Brain, Network, Monitor, Sun, Lock, Database, PanelLeftClose, PanelLeftOpen,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { useTheme } from '@/contexts/ThemeContext';

const ClientGatewayConfig = dynamic(
  () => import("@/components/settings/ClientGatewayConfig").then((module) => ({ default: module.ClientGatewayConfig })),
  { loading: () => <div className="p-6 text-sm text-muted-foreground">Loading Client Gateway...</div> }
);
const DatabaseSettings = dynamic(
  () => import("@/components/settings/DatabaseSettings"),
  { loading: () => <div className="p-6 text-sm text-muted-foreground">Loading storage configuration...</div> }
);
const AiModelSettings = dynamic(
  () => import("@/components/settings/AiModelSettings"),
  { loading: () => <div className="p-6 text-sm text-muted-foreground">Loading AI model controls...</div> }
);
const DatasetExporterSettings = dynamic(
  () => import("@/components/settings/DatasetExporterSettings"),
  { loading: () => <div className="p-6 text-sm text-muted-foreground">Loading dataset exporter...</div> }
);

const SETTINGS_TABS = ['general', 'gateway', 'storage', 'security', 'ai', 'exporter'] as const;
const KNOWLEDGE_MOVED = 'knowledge-moved';

/** Map a requested tab, including retired ones, to a current settings tab. */
function resolveSettingsTab(requested: string | null): string {
  if (!requested) return 'general';
  if (requested === 'providers') return 'ai';
  if (requested === 'knowledge') return KNOWLEDGE_MOVED;
  return (SETTINGS_TABS as readonly string[]).includes(requested) ? requested : 'general';
}

const enterpriseThemeOptions = [
  { id: 'default', label: 'Default' },
  { id: 'azure', label: 'Azure' },
  { id: 'government', label: 'Government' },
  { id: 'high-contrast', label: 'High Contrast' },
] as const;

function SettingsPageContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const requestedTab = resolveSettingsTab(searchParams.get('tab'));
  const [activeTab, setActiveTab] = useState(requestedTab === KNOWLEDGE_MOVED ? 'general' : requestedTab);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(false);
  const { theme, setTheme, resolvedTheme, enterpriseTheme, setEnterpriseTheme } = useTheme();

  // Knowledge sources moved to the Knowledge page; keep old deep links working.
  useEffect(() => {
    if (requestedTab === KNOWLEDGE_MOVED) router.replace('/knowledge?tab=sources');
  }, [requestedTab, router]);

  return (
    <div className="min-h-full bg-background text-foreground font-sans">
      <div className="min-h-full bg-[url('/grid-pattern.svg')] bg-[size:40px_40px] bg-fixed">
         
         {/* Acrylic Header */}
         <div className="h-16 border-b border-white/5 fluent-acrylic sticky top-0 z-10 flex items-center justify-between px-8 backdrop-blur-3xl">
            <h1 className="text-title font-bold text-slate-900 dark:text-gray-100 flex items-center gap-3">
               <SettingsIcon className="h-5 w-5 text-slate-500 dark:text-gray-400" />
               Settings 
               <span className="text-sm font-normal text-slate-500 dark:text-gray-400">/ Configuration</span>
            </h1>
            <span className="text-xs text-slate-500 dark:text-gray-400">Changes save within each section</span>
         </div>

         <div className="max-w-[1600px] w-full mx-auto p-8 space-y-8 animate-connected-enter">
            
            <Tabs value={activeTab} onValueChange={setActiveTab} className="flex gap-8 items-start">
               
               {/* Settings Sidebar */}
               <div className={`${isSidebarCollapsed ? "w-16" : "w-64"} shrink-0 space-y-4 sticky top-24 transition-all duration-300`}>
                  <Button
                    data-testid="settings-sidebar-toggle"
                    variant="outline"
                    size="sm"
                    onClick={() => setIsSidebarCollapsed((prev) => !prev)}
                    className="w-full justify-center gap-2 border-slate-300/70 dark:border-white/10 bg-white/80 dark:bg-black/20"
                    aria-label={isSidebarCollapsed ? "Expand settings sidebar" : "Collapse settings sidebar"}
                    title={isSidebarCollapsed ? "Expand settings sidebar" : "Collapse settings sidebar"}
                  >
                    {isSidebarCollapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
                    {!isSidebarCollapsed && <span>Collapse</span>}
                  </Button>
                  <TabsList className="flex flex-col h-auto bg-transparent space-y-1 p-0">
                     {[
                        { id: 'general', label: 'General', icon: Monitor },
                        { id: 'gateway', label: 'Client Gateway', icon: Network },
                        { id: 'storage', label: 'Storage', icon: Database },
                        { id: 'security', label: 'Security', icon: Shield },
                        { id: 'ai', label: 'AI Models', icon: Brain },
                        { id: 'exporter', label: 'Dataset Exporter', icon: Database },
                     ].map(tab => (
                        <TabsTrigger 
                           key={tab.id} 
                           value={tab.id}
                           className={`w-full ${isSidebarCollapsed ? "justify-center px-0" : "justify-start px-4"} py-3 h-auto text-sm font-medium text-slate-700 dark:text-gray-300 data-[state=active]:bg-blue-600 data-[state=active]:text-white data-[state=active]:shadow-lg hover:bg-slate-200/70 dark:hover:bg-white/5 rounded-xl transition-all`}
                           title={tab.label}
                        >
                           <tab.icon className={`h-4 w-4 ${isSidebarCollapsed ? "" : "mr-3"}`} />
                           {!isSidebarCollapsed && tab.label}
                        </TabsTrigger>
                     ))}
                  </TabsList>

                  {!isSidebarCollapsed && (
                    <Card className="fluent-card bg-gradient-to-br from-purple-900/20 to-blue-900/20 border-blue-500/20">
                       <CardContent className="p-4 space-y-3">
                          <div className="flex items-center gap-2 text-blue-400 font-semibold text-sm">
                             <Shield className="h-4 w-4" /> Stored on this device
                          </div>
                          <p className="text-xs text-slate-600 dark:text-gray-400">Settings are saved by this installation on this computer.</p>
                       </CardContent>
                    </Card>
                  )}
               </div>

               {/* Content Area */}
               <div className="flex-1 space-y-6 min-w-0">
                  
                  {/* GENERAL SETTINGS */}
                  <TabsContent value="general" className="space-y-6 m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <Card className="fluent-card">
                        <CardHeader>
                           <CardTitle>Appearance</CardTitle>
                           <CardDescription>Customize the interface look and feel.</CardDescription>
                        </CardHeader>
                        <CardContent className="space-y-6">
                           <div className="flex items-center justify-between p-4 rounded-xl bg-white/70 dark:bg-black/20 border border-slate-200 dark:border-white/5">
                              <div className="flex items-center gap-4">
                                 <div className="h-10 w-10 rounded-full bg-slate-200/70 dark:bg-white/5 flex items-center justify-center">
                                    <Sun className="h-5 w-5 text-yellow-400" />
                                 </div>
                                 <div>
                                    <div className="font-medium text-slate-900 dark:text-gray-200">Theme Preference</div>
                                    <div className="text-xs text-slate-500 dark:text-gray-400">Select your preferred system theme</div>
                                 </div>
                              </div>
                              <div className="flex gap-2">
                                 <Button
                                   variant="outline"
                                   size="sm"
                                   onClick={() => setTheme('dark')}
                                   className={resolvedTheme === 'dark' && theme !== 'light' ? "bg-blue-600/20 border-blue-500/50 text-blue-800 dark:text-blue-400" : "text-slate-700 dark:text-gray-400"}
                                 >
                                   Dark
                                 </Button>
                                 <Button
                                   variant="ghost"
                                   size="sm"
                                   onClick={() => setTheme('light')}
                                   className={resolvedTheme === 'light' ? "bg-blue-600/20 border-blue-500/50 text-blue-800 dark:text-blue-400" : "text-slate-600 dark:text-gray-400"}
                                 >
                                   Light
                                 </Button>
                              </div>
                           </div>
                           <div className="space-y-3 p-4 rounded-xl bg-white/70 dark:bg-black/20 border border-slate-200 dark:border-white/5">
                              <div className="flex items-center justify-between gap-3">
                                <div>
                                <div className="font-medium text-slate-900 dark:text-gray-200">Enterprise Theme Preset</div>
                                <div className="text-xs text-slate-500 dark:text-gray-400">Apply organization-level token overrides.</div>
                                </div>
                                <div
                                  className="h-8 w-8 rounded-full border border-white/20 shadow-inner"
                                  style={{ backgroundColor: 'var(--accent)' }}
                                  aria-label="Current accent preview"
                                  title="Current accent preview"
                                />
                              </div>
                              <div className="grid grid-cols-2 gap-2">
                                {enterpriseThemeOptions.map((option) => (
                                  <Button
                                    key={option.id}
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setEnterpriseTheme(option.id)}
                                    className={
                                      enterpriseTheme === option.id
                                        ? 'bg-blue-600/20 border-blue-500/50 text-blue-800 dark:text-blue-400'
                                        : 'text-slate-700 dark:text-gray-400'
                                    }
                                  >
                                    {option.label}
                                  </Button>
                                ))}
                              </div>
                           </div>
                        </CardContent>
                     </Card>
                  </TabsContent>

                  {/* CLIENT GATEWAY */}
                  <TabsContent value="gateway" className="space-y-6 m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <ClientGatewayConfig />
                  </TabsContent>

                  {/* STORAGE */}
                  <TabsContent value="storage" className="m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <DatabaseSettings />
                  </TabsContent>

                  {/* SECURITY */}
                  <TabsContent value="security" className="m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <Card className="fluent-card">
                        <CardHeader>
                           <CardTitle className="flex items-center gap-2"><Lock className="h-5 w-5" /> Privacy & Security</CardTitle>
                           <CardDescription>Control what this installation keeps about you and export or delete your data.</CardDescription>
                        </CardHeader>
                        <CardContent className="flex flex-wrap gap-3">
                           <Button asChild className="bg-blue-600 hover:bg-blue-700">
                             <Link href="/settings/privacy">Open Privacy Controls</Link>
                           </Button>
                           <Button asChild variant="outline">
                             <Link href="/profile">View account summary</Link>
                           </Button>
                        </CardContent>
                     </Card>
                  </TabsContent>

                  {/* AI MODELS */}
                  <TabsContent value="ai" className="m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <AiModelSettings />
                  </TabsContent>

                  {/* DATASET EXPORTER */}
                  <TabsContent value="exporter" className="m-0 focus-visible:ring-0 animate-in fade-in slide-in-from-right-4 duration-500">
                     <DatasetExporterSettings />
                  </TabsContent>

               </div>
            </Tabs>
         </div>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <Suspense fallback={<div className="p-8 text-sm text-muted-foreground">Loading settings…</div>}>
      <SettingsPageContent />
    </Suspense>
  );
}
