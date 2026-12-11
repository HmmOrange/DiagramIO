import { randomUUID } from 'node:crypto';
import { expect, test } from '@playwright/test';

test('logs in, saves, shares and restores a diagram against the Compose backend', async ({ page, browser }) => {
  test.setTimeout(60_000);
  const username = `e2e-${randomUUID()}`;
  const email = `${username}@example.com`;
  const password = 'Test account password 42';
  const registered = await page.request.post('/api/v1/auth/register', { data: { username, email, password } });
  expect(registered.status()).toBe(201);

  await test.step('Log in and refresh the session on reload', async () => {
    await page.goto('/login');
    await page.getByLabel('Email').fill(email);
    await page.getByLabel('Password').fill(password);
    await page.getByRole('button', { name: 'Log in' }).click();
    await expect(page.getByRole('heading', { name: 'My diagrams' })).toBeVisible();

    const [refresh] = await Promise.all([
      page.waitForResponse((response) => new URL(response.url()).pathname === '/api/v1/auth/refresh-token'),
      page.reload(),
    ]);
    expect(refresh.status()).toBe(200);
    await expect(page.getByRole('link', { name: username })).toBeVisible();
  });

  await test.step('Create a UML diagram, save it and capture a snapshot', async () => {
    await page.getByPlaceholder('New diagram title').fill('Smoke diagram');
    await page.getByRole('button', { name: 'Create', exact: true }).click();
    await page.locator('.title-input').fill('Saved diagram');
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    await expect(page.getByText('Saved', { exact: true })).toBeVisible();
    await page.getByPlaceholder('Note').fill('Before adding a class');
    await page.getByRole('button', { name: 'Save version' }).click();
    await expect(page.getByText('Before adding a class', { exact: false })).toBeVisible();
  });

  const sharing = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Sharing', exact: true }) });
  const link = sharing.getByRole('textbox');
  const guest = await browser.newPage();
  try {
    await test.step('Open a read-only link and revoke it', async () => {
      await sharing.getByRole('button', { name: 'Create link' }).click();
      await guest.goto(await link.inputValue());
      await expect(guest.getByRole('heading', { name: 'Saved diagram' })).toBeVisible();
      await expect(guest.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);
      await expect(guest.getByRole('heading', { name: 'Sharing', exact: true })).toHaveCount(0);

      page.once('dialog', (dialog) => dialog.accept());
      await sharing.getByRole('button', { name: 'Revoke' }).click();
      await expect(link).toHaveCount(0);
      await guest.reload();
      await expect(guest.getByText('This link is invalid or has been revoked.')).toBeVisible();
    });

    await test.step('Open an edit link and reject a stale save', async () => {
      await sharing.getByRole('combobox').selectOption('edit');
      await sharing.getByRole('button', { name: 'Create link' }).click();
      await guest.goto(await link.inputValue());
      const guestTitle = guest.locator('.title-input');
      await expect(guestTitle).toHaveValue('Saved diagram');
      await expect(guest.getByRole('heading', { name: 'Sharing', exact: true })).toHaveCount(0);

      await page.getByRole('button', { name: 'Add class' }).click();
      await page.getByRole('button', { name: 'Save', exact: true }).click();
      await expect(page.getByText('Saved', { exact: true })).toBeVisible();
      await expect(page.locator('.react-flow__node')).toHaveCount(1);

      await guestTitle.fill('Guest draft');
      const [conflict] = await Promise.all([
        guest.waitForResponse((response) => response.request().method() === 'PUT'),
        guest.getByRole('button', { name: 'Save', exact: true }).click(),
      ]);
      expect(conflict.status()).toBe(409);
      await expect(guest.getByText('Someone else changed this diagram.', { exact: false })).toBeVisible();
      await expect(guestTitle).toHaveValue('Guest draft');
    });
  } finally {
    await guest.close();
  }

  await test.step('Restore the snapshot and show the automatic backup', async () => {
    const snapshot = page.getByRole('listitem').filter({ hasText: 'Before adding a class' });
    page.once('dialog', (dialog) => dialog.accept());
    await snapshot.getByRole('button', { name: 'Restore' }).click();
    await expect(page.getByText('Auto backup before restoring version 1', { exact: false })).toBeVisible();
    await expect(page.locator('.react-flow__node')).toHaveCount(0);
  });
});
