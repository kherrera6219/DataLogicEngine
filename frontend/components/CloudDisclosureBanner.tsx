'use client';

import { providerNames } from '@/lib/provider-disclosure';
import React, { useState } from 'react';
import { Cloud, X, ExternalLink, ShieldCheck } from 'lucide-react';
import Link from 'next/link';
import { Button } from '@/components/ui/button';
import { getLocalStorageItem, setLocalStorageItem } from '@/lib/state/storage';

export function CloudDisclosureBanner() {
  const [isVisible, setIsVisible] = useState(() => {
    // Check during initial render (client-side only)
    if (typeof window !== 'undefined') {
      return !getLocalStorageItem('ukg_cloud_disclosure_dismissed');
    }
    return false;
  });


  const handleDismiss = () => {
    setLocalStorageItem('ukg_cloud_disclosure_dismissed', 'true');
    setIsVisible(false);
  };

  if (!isVisible) return null;

  return (
    <div className="bg-blue-600 text-white py-3 px-4 relative z-[100] animate-in slide-in-from-top duration-500">
      <div className="container mx-auto flex flex-col md:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="bg-white/20 p-2 rounded-lg backdrop-blur-sm">
            <Cloud className="h-5 w-5" />
          </div>
          <div>
            <p className="text-sm font-bold flex items-center gap-2">
              Cloud AI Data Notice
              <ShieldCheck className="h-3 w-3" />
            </p>
            <p className="text-xs text-white/95 font-medium leading-tight">
              Local data stays in app-owned services on this device at rest. Cloud requests may send prompts, selected context and tool results to your configured provider ({providerNames}). Provider-hosted web search is on by default.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <Button 
            variant="ghost" 
            size="sm" 
            asChild
            className="text-white hover:bg-white/20 transition-colors border border-white/20 h-8 text-[11px] font-bold"
          >
            <Link href="/about/cloud-services" className="inline-flex items-center gap-1">
              LEARN MORE <ExternalLink className="h-3 w-3" />
            </Link>
          </Button>
          
          <button 
            onClick={handleDismiss}
            className="p-1 hover:bg-white/20 rounded-md transition-all outline-none focus-visible:ring-2 focus-visible:ring-white"
            aria-label="Dismiss cloud disclosure"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>
    </div>
  );
}
