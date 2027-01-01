import { request } from '@/lib/api/client';
import {
  ChatRequest,
  ChatResponse,
  ConfidenceDisplay,
  GovernedMode,
  ProviderCallBudget,
  ProviderCompletion,
} from './types';

export interface ChatSession {
  id: string;
  user_id: number;
  title: string | null;
  mode?: string;
  created_at: string;
  updated_at: string;
}

export interface CreateChatSessionRequest {
  session_id: string;
  mode: 'chat' | 'quad';
}

export interface CreateChatSessionResponse {
  session: ChatSession;
  created: boolean;
}

export interface ApiChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: string;
  created_at?: string | null;
  model_used?: string | null;
  provider_used?: string | null;
  warnings?: string[];
  unsupported_claim_count?: number;
  is_enhanced?: boolean;
  run_id?: string;
  completion?: ProviderCompletion | null;
  mode?: GovernedMode | null;
  confidence_display?: ConfidenceDisplay | null;
  provider_call_budget?: ProviderCallBudget | null;
}

export interface SessionMessages {
  messages: ApiChatMessage[];
  next_cursor?: string | null;
}

export const chat = {
  /**
   * List all chat sessions for the current user
   */
  listSessions: async () => {
    return request<{ sessions: ChatSession[] }>('/gateway/sessions');
  },

  /**
   * Omit the page for callers that need the complete transcript.
   */
  getSessionMessages: async (sessionId: string, page?: { limit: number; before?: string }) => {
    const path = `/gateway/sessions/${sessionId}/messages`;
    if (!page) return request<SessionMessages>(path);
    const params = new URLSearchParams({ limit: String(page.limit) });
    if (page.before !== undefined) params.set('before', page.before);
    const result = await request<SessionMessages>(`${path}?${params}`);
    if (result.next_cursor === undefined || !Array.isArray(result.messages)
      || result.messages.length > page.limit
      || (result.next_cursor !== null && result.messages.length !== page.limit)) {
      throw new Error('Incomplete conversation page');
    }
    return result;
  },

  /**
   * Create or idempotently resolve a principal-owned desktop chat session.
   */
  createSession: async (payload: CreateChatSessionRequest) => {
    return request<CreateChatSessionResponse>('/gateway/sessions', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /**
   * Send a message to the gateway
   */
  sendMessage: async (payload: ChatRequest): Promise<ChatResponse> => {
    return request<ChatResponse>('/gateway/chat', {
      method: 'POST',
      body: JSON.stringify(payload)
    });
  },

  /**
   * Get gateway health status
   */
  getHealth: async () => {
    return request<{ active_providers: number, message: string }>('/gateway/health');
  }
};
