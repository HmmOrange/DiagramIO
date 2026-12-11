// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { api, getRefreshToken, setSessionLostHandler, setTokens, shareHeaders } from '../../src/api/client';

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
  const outgoing: { path: string; method: string; auth: string | null; body: unknown }[] = [];
  const fetchMock = vi.fn(async (request: Request) => {
    const path = new URL(request.url).pathname;
    const auth = request.headers.get('Authorization');
    const body: unknown = request.body ? await request.json() : null;
    outgoing.push({ path, method: request.method, auth, body });
    if (path.endsWith('/auth/refresh-token')) return refresh;
    if (auth === 'Bearer old-access') {
      return Response.json({ message: 'Expired' }, { status: 401 });
    }
    return Response.json({ path });
  });
  vi.stubGlobal('fetch', fetchMock);

  const body = { diagramType: 'UML', title: 'Draft', version: 4, data: { nodes: [], edges: [] } };
  const pending = Promise.all([
    api.GET('/users/me'), api.PUT('/diagrams/{id}', { params: { path: { id: 'example' } }, body }),
  ]);
  await vi.waitFor(() => expect(outgoing).toHaveLength(3));
  finishRefresh(Response.json(fresh));

  const result = await pending;
  expect(result.map(({ data }) => data)).toEqual([
    { path: '/api/v1/users/me' }, { path: '/api/v1/diagrams/example' },
  ]);
  expect(outgoing.filter(({ path }) => path.endsWith('/auth/refresh-token'))).toEqual([{
    path: '/api/v1/auth/refresh-token', method: 'POST', auth: null, body: { refreshToken: 'old-refresh' },
  }]);
  expect(outgoing.slice(3)).toEqual(expect.arrayContaining([
    { path: '/api/v1/users/me', method: 'GET', auth: 'Bearer new-access', body: null },
    { path: '/api/v1/diagrams/example', method: 'PUT', auth: 'Bearer new-access', body },
  ]));
  expect(outgoing).toHaveLength(5);
  expect(getRefreshToken()).toBe('new-refresh');
});

it('clears the session when refresh is denied and surfaces the original response', async () => {
  setTokens(stale);
  const sessionLost = vi.fn();
  setSessionLostHandler(sessionLost);
  const fetchMock = vi.fn(async () => Response.json({ message: 'Session expired' }, { status: 401 }));
  vi.stubGlobal('fetch', fetchMock);

  await expect(api.GET('/users/me')).rejects.toMatchObject({ status: 401, message: 'Session expired' });
  expect(sessionLost).toHaveBeenCalledTimes(1);
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(getRefreshToken()).toBeNull();
});

it('sends the share token alongside account auth and preserves the API error', async () => {
  setTokens(fresh);
  const fetchMock = vi.fn(async (request: Request) => {
    expect(new URL(request.url).pathname).toBe('/api/v1/diagrams/example/versions');
    expect(request.headers.get('Authorization')).toBe('Bearer new-access');
    expect(request.headers.get('X-Share-Token')).toBe('edit-link');
    return Response.json({ message: 'Diagram changed' }, { status: 409 });
  });
  vi.stubGlobal('fetch', fetchMock);
  await expect(api.POST('/diagrams/{id}/versions', {
    params: { path: { id: 'example' } }, headers: shareHeaders('edit-link'), body: { version: 1 },
  })).rejects.toMatchObject({ status: 409, message: 'Diagram changed' });
  expect(fetchMock).toHaveBeenCalledTimes(1);
});

it('escapes a share path parameter and omits account auth on the anonymous endpoint', async () => {
  setTokens(fresh);
  const fetchMock = vi.fn(async (request: Request) => {
    expect(new URL(request.url).pathname).toBe('/api/v1/shares/one%2Ftwo');
    expect(request.method).toBe('GET');
    expect(request.headers.has('Authorization')).toBe(false);
    return new Response('Not found', { status: 404 });
  });
  vi.stubGlobal('fetch', fetchMock);
  await expect(api.GET('/shares/{token}', { params: { path: { token: 'one/two' } } }))
    .rejects.toMatchObject({ status: 404, message: 'Request failed (404)' });
  expect(fetchMock).toHaveBeenCalledTimes(1);
});
