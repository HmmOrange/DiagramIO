# DiagramIO Web

Browser client for the DiagramIO REST API: React + TypeScript, built with Vite. Diagrams are drawn with [React Flow](https://reactflow.dev) (`@xyflow/react`).

## Requirements

- Node.js 20.19 or newer (includes npm).
- The backend running on `http://127.0.0.1:8080`. Set the four secrets in `.env` as described in section 5 of the [root README](../README.md), then run `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait` from the repository root.

## Run in development

```bash
cd web
npm install
npm run dev
```

Open http://localhost:5173.

The Vite dev server forwards every `/api` request to `http://127.0.0.1:8080` (see [vite.config.ts](vite.config.ts)), so the browser and the API share one origin and no CORS setup is needed. It uses `127.0.0.1` rather than `localhost` because `localhost` may resolve to IPv6 `::1` first. On Windows with WSL running, WSL's port relay can hold `::1:8080` and return an empty reply instead of reaching the Docker container. If the backend runs on another address, change the `proxy` target in `vite.config.ts`.

## Scripts

| Command | What it does |
|---|---|
| `npm run dev` | Start the dev server with hot reload on port 5173 |
| `npm run build` | Type-check and build static files into `dist/` |
| `npm run preview` | Serve the built `dist/` locally (uses the same `/api` proxy) |
| `npm run lint` | Run ESLint |
| `npm run typecheck` | Run the TypeScript compiler without emitting files |
| `npm run gen:api` | Regenerate `src/api/schema.d.ts` from `../docs/openapi.yaml` |
| `npm test` | Run Vitest and Testing Library tests |
| `npm run test:e2e` | Run Chromium regressions with API responses supplied by the tests |
| `npm run test:e2e:compose` | Run the browser smoke test against a running API and PostgreSQL |

## Run tests

```bash
cd web
npm ci
npm test
npx playwright install chromium
npm run test:e2e
```

Playwright starts Vite on port 4173. The Vitest suite and `test:e2e` run without a backend. They cover JSON round trips, token refresh, history paging, overlapping edits during saves and conflicts.

If Windows policy blocks Playwright from stopping its server, run `npm run dev -- --host 127.0.0.1 --port 4173 --strictPort` in a separate terminal. Set `PLAYWRIGHT_REUSE_SERVER=1` in the test terminal (`$env:PLAYWRIGHT_REUSE_SERVER = '1'` in PowerShell), then run the tests and stop Vite manually.

To run `test:e2e:compose`, first start the backend on port 8080 using Docker Compose and a disposable local database. The smoke test registers a test account and creates a diagram. It verifies login and refresh, saving, view and edit links, revocation, conflicts and restore. The `web` GitHub Actions job starts its own Compose database for this test and removes it afterwards.

## Update the API contract

When the backend contract changes, export `docs/openapi.yaml`, run `npm run gen:api` in `web/`, then commit the spec and the generated declarations together. The `web` job regenerates the declarations and fails if they differ from the committed file. Application requests use `api.GET`, `api.POST` and the other typed methods from `src/api/client.ts`.

## Deploying the build

`npm run build` produces plain static files in `dist/`. The server that hosts them must:

- serve `index.html` for any path that is not a file (the app uses client-side routes such as `/diagrams/{id}` and `/s/{token}`);
- forward `/api` to the backend on the same origin.

## Pages

| Path | Page |
|---|---|
| `/login`, `/register` | Log in, create an account |
| `/` | My diagrams: create (UML or ERD), search by title, filter by type, delete |
| `/public` | Public diagrams |
| `/account` | Account details, change password |
| `/diagrams/{id}` | Diagram editor: add classes/tables, connect them, edit names, members and labels, save; versions; sharing (owner only) |
| `/s/{token}` | Open a diagram through a share link (view or edit, depending on the link) |

## Notes

- The access token is kept only in memory. The refresh token is stored in `localStorage` so a reload keeps you logged in. When several requests get a 401 at once, they wait for a single refresh, because each refresh token can be used only once.
- Saving sends the diagram `version` that was loaded. If someone else saved first, the API returns 409 and the editor asks you to reload instead of overwriting their changes.
- Share links built by the app have the form `http://<web host>/s/{token}`. The `shareUrl` field returned by the API still points at `/api/v1/shares/{token}` (CHECKLIST H7), so the app does not use it.
- Buttons are hidden based on your role (owner, editor, viewer) only for convenience; the backend enforces every permission.
