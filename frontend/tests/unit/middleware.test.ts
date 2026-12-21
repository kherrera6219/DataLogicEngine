import { describe, it, expect, vi, beforeEach } from 'vitest';
import { proxy } from '../../proxy';
import { NextRequest, NextResponse } from 'next/server';

// Mock NextResponse
vi.mock('next/server', () => {
    const nextFn = vi.fn((init) => ({
      cookies: { set: vi.fn() },
      headers: new Headers(init?.headers),
      status: 200, 
    }));
    
    const redirectFn = vi.fn((url) => ({
        headers: new Headers({ Location: url.toString() }),
        status: 307
    }));
    const jsonFn = vi.fn((body, init) => ({
      body,
      headers: new Headers(init?.headers),
      status: init?.status ?? 200,
    }));

    return {
        NextResponse: {
            next: nextFn,
            redirect: redirectFn,
            json: jsonFn,
        },
        NextRequest: vi.fn()
    };
});

describe('Proxy', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });

    const createRequest = (
        pathname: string,
        cookies: Record<string, string> = {},
        headers: Record<string, string> = {},
    ) => {
        const url = new URL(`http://localhost${pathname}`);
        // Add clone to the URL object to mimic NextURL
        (url as any).clone = () => new URL(url.toString());
        
        return {
            nextUrl: url,
            url: url.toString(),
            cookies: {
                get: (name: string) => cookies[name] ? { value: cookies[name] } : undefined
            },
            headers: new Headers(headers),
        } as unknown as NextRequest;
    };

    it('should redirect to login if session is missing on protected route', () => {
        const req = createRequest('/dashboard');
        proxy(req);
        expect(NextResponse.redirect).toHaveBeenCalled();
        const redirectUrl = vi.mocked(NextResponse.redirect).mock.calls[0][0] as URL;
        expect(redirectUrl.pathname).toBe('/login');
    });

    it('should allow access if session cookie is present', () => {
        const req = createRequest('/dashboard', { session: 'valid-token' });
        proxy(req);
        // Should call next()
        expect(NextResponse.next).toHaveBeenCalled();
    });
    
    it('should allow access if session_id cookie is present', () => {
        const req = createRequest('/dashboard', { session_id: 'valid-token' });
        proxy(req);
        expect(NextResponse.next).toHaveBeenCalled();
    });

    it('should set security headers on successful response', () => {
         const req = createRequest('/dashboard', { session: 'valid-token' });
         // We need to capture the response object returned by next()
         // In our mock, next returns an object with headers.
         // However, the real middleware modifies that object. 
         // Let's Spy on the response object returned by our mock next()
         
         const mockResHeaderSet = vi.fn();
         const mockResponse = {
             headers: {
                 set: mockResHeaderSet
             }
         };
         
         vi.mocked(NextResponse.next).mockReturnValue(mockResponse as any);

         proxy(req);

         expect(mockResHeaderSet).toHaveBeenCalledWith('X-Frame-Options', 'DENY');
         expect(mockResHeaderSet).toHaveBeenCalledWith('X-Content-Type-Options', 'nosniff');
         expect(mockResHeaderSet).toHaveBeenCalledWith('Content-Security-Policy', expect.stringContaining("default-src 'self'"));
    });

    it('should remove unsafe-eval in production CSP', () => {
        const req = createRequest('/dashboard', { session: 'valid-token' });
        const originalNodeEnv = process.env.NODE_ENV;
        process.env.NODE_ENV = 'production';

        const mockResHeaderSet = vi.fn();
        vi.mocked(NextResponse.next).mockReturnValue({
            headers: {
                set: mockResHeaderSet
            }
        } as any);

        try {
            proxy(req);
            const cspCall = mockResHeaderSet.mock.calls.find((call) => call[0] === 'Content-Security-Policy');
            expect(cspCall?.[1]).toContain("script-src");
            expect(cspCall?.[1]).not.toContain("'unsafe-eval'");
            expect(cspCall?.[1]).not.toContain("'unsafe-inline'");
        } finally {
            process.env.NODE_ENV = originalNodeEnv;
        }
    });

    it('limits the production CSP to same-origin and the loopback backend', () => {
        const req = createRequest('/dashboard', { session: 'valid-token' });
        const originalNodeEnv = process.env.NODE_ENV;
        process.env.NODE_ENV = 'production';

        const mockResHeaderSet = vi.fn();
        vi.mocked(NextResponse.next).mockReturnValue({
            headers: {
                set: mockResHeaderSet
            }
        } as any);

        try {
            proxy(req);
            const csp = String(mockResHeaderSet.mock.calls.find((call) => call[0] === 'Content-Security-Policy')?.[1]);
            const connectSrc = csp.split(';').find((directive) => directive.trim().startsWith('connect-src')) ?? '';
            expect(connectSrc.trim().split(/\s+/).slice(1)).toEqual([
                "'self'",
                'http://localhost:5000',
                'http://127.0.0.1:5000',
                'ws://localhost:5000',
                'ws://127.0.0.1:5000',
            ]);
            expect(csp).not.toMatch(/googleapis|gstatic|unsplash/);
        } finally {
            process.env.NODE_ENV = originalNodeEnv;
        }
    });

    it('should not permit desktop bypass when runtime mode is cloud', () => {
        const req = createRequest('/dashboard', {}, { 'x-datalogic-desktop': 'true' });
        const originalRuntimeMode = process.env.NEXT_PUBLIC_APP_RUNTIME_MODE;
        const originalBypass = process.env.NEXT_PUBLIC_DESKTOP_AUTH_BYPASS;

        process.env.NEXT_PUBLIC_APP_RUNTIME_MODE = 'cloud';
        process.env.NEXT_PUBLIC_DESKTOP_AUTH_BYPASS = 'true';

        try {
            proxy(req);
            expect(NextResponse.redirect).toHaveBeenCalled();
            const redirectUrl = vi.mocked(NextResponse.redirect).mock.calls[0][0] as URL;
            expect(redirectUrl.pathname).toBe('/login');
        } finally {
            process.env.NEXT_PUBLIC_APP_RUNTIME_MODE = originalRuntimeMode;
            process.env.NEXT_PUBLIC_DESKTOP_AUTH_BYPASS = originalBypass;
        }
    });

    it('should fail closed with 503 on internal error', () => {
        // Force an error
        const req = createRequest('/dashboard');

        req.cookies.get = () => { throw new Error('Simulation Error'); };
        
        const res = proxy(req) as unknown as { status: number };
        expect(NextResponse.json).toHaveBeenCalled();
        expect(res.status).toBe(503);
    });
});
