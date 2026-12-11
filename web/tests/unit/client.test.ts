// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { api, getRefreshToken, setSessionLostHandler, setTokens } from '../../src/api/client';

const stale = { accessToken: 'old-access', refreshToken: 'old-refresh', tokenType: 'Bearer' };
const fresh = { accessToken: 'new-access', refreshToken: 'new-refresh', tokenType: 'Bearer' };

afterEach(() => {
  vi.unstubAllGlobals();
  setTokens(null);
  setSessionLostHandler(() => {});
});

it('refreshes concurrent 401s once and retries both with the rotated token', async () => {
  setTokens(stale);
  let finishRefresh!: (response: Response) => void;
  const refresh = new Promise<Response>((resolve) => { finishRefresh = resolve; });
  const fetchMock = vi.fn(async (path: string, request: RequestInit) => {
    if (path === '/api/v1/auth/refresh-token') return refresh;
    if (new Headers(request.headers).get('Authorization') === 'Bearer old-access') {
      return Response.json({ message: 'Expired' }, { status: 401 });
    }
    return Response.json({ path });
  });
  vi.stubGlobal('fetch', fetchMock);

  const pending = Promise.all([api('/users/me'), api('/diagrams')]);
  await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
  finishRefresh(Response.json(fresh));

  await expect(pending).resolves.toEqual([{ path: '/api/v1/users/me' }, { path: '/api/v1/diagrams' }]);
  const refreshRequests = fetchMock.mock.calls.filter(([path]) => path.endsWith('/auth/refresh-token'));
  expect(refreshRequests).toEqual([['/api/v1/auth/refresh-token', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refreshToken: 'old-refresh' }),
  }]]);
  expect(fetchMock.mock.calls.slice(3).map(([, request]) => new Headers(request.headers).get('Authorization')))
    .toEqual(['Bearer new-access', 'Bearer new-access']);
  expect(getRefreshToken()).toBe('new-refresh');
});

it('clears the session when refresh is denied and surfaces the original response', async () => {
  setTokens(stale);
  const sessionLost = vi.fn();
  setSessionLostHandler(sessionLost);
  const fetchMock = vi.fn(async () => Response.json({ message: 'Session expired' }, { status: 401 }));
  vi.stubGlobal('fetch', fetchMock);

  await expect(api('/users/me')).rejects.toMatchObject({ status: 401, message: 'Session expired' });
  expect(sessionLost).toHaveBeenCalledTimes(1);
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(getRefreshToken()).toBeNull();
});
