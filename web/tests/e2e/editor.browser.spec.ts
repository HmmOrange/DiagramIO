import { expect, test, type Page, type Route } from '@playwright/test';

const diagram = {
  id: 'sample', ownerId: 'owner', title: 'Original', diagramType: 'UML', version: 4, isPublic: false,
  data: {
    schema: { revision: 2 },
    nodes: [{ id: 'class', position: { x: 20.25, y: 18.75 }, data: { label: 'Customer', tags: ['external'] } }],
    edges: [],
  },
};

async function openEditor(page: Page, put: (route: Route) => Promise<void>) {
  await page.route('**/api/v1/**', async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith('/shares/edit-token')) return route.fulfill({ json: { ...diagram, role: 'edit' } });
    if (pathname.endsWith('/versions')) return route.fulfill({ json: [] });
    if (pathname.endsWith('/diagrams/sample')) {
      if (route.request().method() === 'PUT') return put(route);
      return route.fulfill({ json: diagram });
    }
    await route.abort();
  });
  await page.goto('/s/edit-token');
  return page.locator('.title-input');
}

test('keeps edits made during a save and sends them with the next version', async ({ page }) => {
  let finishFirstSave!: () => void;
  const firstSave = new Promise<void>((resolve) => { finishFirstSave = resolve; });
  let saves = 0;
  const title = await openEditor(page, async (route) => {
    const version = diagram.version + ++saves;
    if (saves === 1) await firstSave;
    await route.fulfill({ json: { ...diagram, version } });
  });
  const save = page.getByRole('button', { name: 'Save', exact: true });

  await title.fill('First edit');
  const [first] = await Promise.all([page.waitForRequest((request) => request.method() === 'PUT'), save.click()]);
  try {
    expect(first.postDataJSON()).toMatchObject({ title: 'First edit', version: 4, data: diagram.data });
    await title.fill('Second edit');
    await expect(page.getByRole('button', { name: 'Saving…', exact: true })).toBeDisabled();
  } finally {
    finishFirstSave();
  }

  await expect(save).toBeEnabled();
  await expect(page.getByText('Unsaved changes', { exact: true })).toBeVisible();
  const [second] = await Promise.all([page.waitForRequest((request) => request.method() === 'PUT'), save.click()]);
  expect(second.postDataJSON()).toMatchObject({ title: 'Second edit', version: 5 });
  await expect(page.getByText('Saved', { exact: true })).toBeVisible();
});

test('preserves local edits when the save conflicts with a newer diagram', async ({ page }) => {
  const title = await openEditor(page, (route) => route.fulfill({ status: 409, json: { message: 'Conflict' } }));
  await title.fill('Still editing');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByText('Someone else changed this diagram.', { exact: false })).toBeVisible();
  await expect(title).toHaveValue('Still editing');
  await expect(page.getByText('Unsaved changes', { exact: true })).toBeVisible();
});
