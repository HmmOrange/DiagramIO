import createClient from 'openapi-fetch';
import type { paths } from './schema';
import { readTokens, type TokenResponse } from './types';

const REFRESH_KEY = 'diagramio.refreshToken';

// The spec already includes the prefix. Strip it from path literals so the client can own the base URL.
type ApiPaths = {
  [Path in keyof paths as Path extends `/api/v1${infer Endpoint}` ? Endpoint : never]: paths[Path];
};

const anonymousPaths: ReadonlySet<string> = new Set<keyof ApiPaths>([
  '/auth/login', '/auth/register', '/auth/refresh-token', '/diagrams/public', '/shares/{token}', '/health',
]);

// The access token lives in memory. The refresh token survives a reload in localStorage.
let accessToken: string | null = null;
let refreshInFlight: Promise<boolean> | null = null;
let onSessionLost: () => void = () => {};

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export function setTokens(tokens: TokenResponse | null) {
  accessToken = tokens?.accessToken ?? null;
  if (tokens) localStorage.setItem(REFRESH_KEY, tokens.refreshToken);
  else localStorage.removeItem(REFRESH_KEY);
}

export function getRefreshToken() {
  return localStorage.getItem(REFRESH_KEY);
}

export function setSessionLostHandler(handler: () => void) {
  onSessionLost = handler;
}

export function shareHeaders(token?: string) {
  return token ? { 'X-Share-Token': token } : undefined;
}

// Share a single refresh call because the server rotates the token after each use.
function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const refreshToken = getRefreshToken();
      if (!refreshToken) return false;
      try {
        const { data } = await api.POST('/auth/refresh-token', { body: { refreshToken } });
        setTokens(readTokens(data));
        return true;
      } catch (error) {
        if (!(error instanceof ApiError)) throw error;
        setTokens(null);
        onSessionLost();
        return false;
      }
    })().finally(() => { refreshInFlight = null; });
  }
  return refreshInFlight;
}

async function toApiError(response: Response): Promise<ApiError> {
  const body: unknown = await response.json().catch(() => undefined);
  const message = body && typeof body === 'object' && 'message' in body && typeof body.message === 'string'
    ? body.message
    : response.statusText;
  return new ApiError(response.status, message || `Request failed (${response.status})`);
}

export const api = createClient<ApiPaths>({
  baseUrl: new URL('/api/v1', window.location.origin).href,
  fetch: (request) => fetch(request),
});

const retries = new WeakMap<Request, Request>();

api.use({
  async onRequest({ request, schemaPath }) {
    if (anonymousPaths.has(schemaPath)) return;
    if (!accessToken && getRefreshToken()) await refreshSession();
    if (accessToken) request.headers.set('Authorization', `Bearer ${accessToken}`);
    // Clone before fetch consumes the body so a write can also be retried once.
    if (getRefreshToken()) retries.set(request, request.clone());
  },
  async onResponse({ request, response, options }) {
    const retry = retries.get(request);
    retries.delete(request);
    if (response.status === 401 && retry && getRefreshToken()) {
      const alreadyRefreshed = accessToken !== null && retry.headers.get('Authorization') !== `Bearer ${accessToken}`;
      if (alreadyRefreshed || await refreshSession()) {
        retry.headers.set('Authorization', `Bearer ${accessToken}`);
        response = await options.fetch(retry);
      }
    }
    if (!response.ok) throw await toApiError(response);
    return response;
  },
});

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
