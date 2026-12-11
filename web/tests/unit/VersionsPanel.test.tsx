// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import VersionsPanel from '../../src/components/VersionsPanel';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function version(versionNumber: number) {
  return { id: String(versionNumber), versionNumber, note: null, createdAt: '2026-12-01T00:00:00Z' };
}

it('keeps loaded versions after an error, retries the page and stops at the end', async () => {
  const fetchMock = vi.fn<(request: Request) => Promise<Response>>()
    .mockResolvedValueOnce(Response.json(Array.from({ length: 50 }, (_, i) => version(51 - i))))
    .mockResolvedValueOnce(Response.json({ message: 'Try again' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json([version(2), version(1)]));
  vi.stubGlobal('fetch', fetchMock);
  render(<VersionsPanel diagramId="sample" diagramType="ERD" shareToken="view-token" canEdit={false}
    currentVersion={1} dirty={false} onRestored={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Load older versions' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Try again');
  expect(within(screen.getByRole('list')).getAllByRole('listitem')).toHaveLength(50);
  fireEvent.click(screen.getByRole('button', { name: 'Retry loading versions' }));

  const rows = within(screen.getByRole('list'));
  await rows.findByText('v1', { exact: true });
  expect(rows.getAllByRole('listitem')).toHaveLength(51);
  expect(screen.queryByRole('button', { name: 'Load older versions' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Restore' })).toBeNull();
  expect(fetchMock.mock.calls.map(([request]) => {
    const url = new URL(request.url);
    return url.pathname + url.search;
  })).toEqual([
    '/api/v1/diagrams/sample/versions?page=0&size=50',
    '/api/v1/diagrams/sample/versions?page=1&size=50',
    '/api/v1/diagrams/sample/versions?page=1&size=50',
  ]);
  expect(fetchMock.mock.calls.every(([request]) => request.headers.get('X-Share-Token') === 'view-token'))
    .toBe(true);
});
