# AetherUI 3D

**AetherUI 3D** is an offline-capable, security-hardened spatial UI analysis, frontend synthesis, and AI-assisted development workbench powered by Python 3.12, FastAPI, Pydantic v2, Google Gen AI SDK (`google-genai`), and React + TypeScript + Vite.

---

## Implemented Capabilities (Phases 1–5)

- **Deterministic Computer Vision & WCAG 2.1 Engine (Phase 2):** Image validation/sanitization, dominant color clustering, WCAG luminance & contrast evaluation (AA/AAA), accessibility scoring, and OpenCV layout region detection.
- **Visual Intelligence & Recommendation Engine (Phases 3.1–3.2):** Structured Gemini multimodal interpretation with offline `demo_mock` mode, fail-closed live credentials (`GEMINI_API_KEY`), strict evidence reconciliation, and deterministic recommendations.
- **Authoritative AI Code Synthesis (Phase 3.3):** Framework-neutral `DesignSpecIR`, injection-hardened prompt templates (`wrap_untrusted_text`), static HTML/CSS/TS/TSX bundle validation (`execution_performed=false`), and quality scoring.
- **Controlled Workspace & Isolated Static Preview (Phase 4):** Multi-project lifecycle management, relative-path/symlink chroot enforcement, atomic writes with SHA-256 optimistic concurrency, React multi-tab source editor, and `<iframe sandbox="" srcDoc=...>` static preview with strict Content Security Policy (`script-src 'none'; connect-src 'none'; frame-ancestors 'none'`).
- **Accounts & Private Workspaces:** SQLite-backed scrypt password hashes, opaque expiring HttpOnly sessions, CSRF-checked API requests, account rate limiting, and server-enforced per-account project ownership.
- **AI Project Understanding, Multi-File Planning, Safe Change Management, Validation & Diagnosis (Phase 5):**
  - Secret-excluding & bounded context collection (`.env`, keys, tokens, host paths scrubbed before AI use).
  - Language-aware parsing (`ast.parse` for Python, `json.loads` for JSON configs, `HTMLParser` for HTML/SVG, comment-masked JS/TS/CSS lexical dependency & cycle graphs).
  - Review-before-apply multi-file change plans (`create`/`modify`/`delete` diffs, static bundle validation, optimistic SHA-256 conflict checks, transactional application, and conflict-safe rollback).
  - Zero-execution static quality validation & command discovery (`execution_performed=false` — never auto-runs untrusted shell commands).
  - Intelligent error diagnosis separating confirmed deterministic errors from probabilistic AI hypotheses.

---

## Architecture Summary

```text
aetherui-3d/
├── backend/
│   ├── ai/                  # Provider abstractions, Gemini & deterministic mock providers
│   ├── api/                 # FastAPI route handlers & sliding-window rate limiters
│   ├── core/                # Config, secret redaction, logging, HTTP payload limits
│   ├── dev_intelligence/    # Phase 5 analyzer, context collector, changesets, validator, diagnoser
│   ├── engines/             # Protected Phase 2 CV/WCAG engines & Phase 3.3 static code validator
│   ├── prompts/             # Untrusted-data wrapped prompt builders
│   ├── schemas/             # Pydantic v2 contracts across Phases 1–5
│   ├── services/            # Visual intelligence & code synthesis orchestrators
│   ├── workspace/           # Phase 4 project storage, fs_guard, handoff, and preview engine
│   └── tests/               # Pytest + direct-ASGI verification suites (no httpx)
└── frontend/
    └── src/
        ├── api/             # Typed workspaceClient & devClient fetch wrappers
        ├── components/      # Explorer, Editor, Isolated Preview, AI Engineering & Modals
        ├── styles/          # Obsidian tokens & responsive desktop/tablet/mobile grid
        └── __tests__/       # Vitest + React Testing Library integration tests
```

---

## Key API Endpoints (`/api/v1`)

- **Analysis & Synthesis:** `GET /health`, `GET /ai/status`, `POST /analyze`, `POST /synthesize`
- **Authentication:** `GET /auth/csrf`, `GET /auth/session`, `POST /auth/signup`, `POST /auth/login`, `GET /auth/me`, `POST /auth/logout`. `/auth/session` returns the current user's safe profile or `null` when signed out; all private application APIs require a valid session and CSRF token.
- **Workspaces & Preview:** `GET/POST /workspaces`, `POST /workspaces/init-from-synthesis`, `POST /workspaces/synthesize-and-init`, `GET/PATCH/DELETE /workspaces/{id}`, `POST /workspaces/{id}/reset`, `GET /workspaces/{id}/tree`, `GET /workspaces/{id}/file`, `POST/PUT/DELETE /workspaces/{id}/files`, `PUT /workspaces/{id}/files/batch`, `POST /workspaces/{id}/files/move`, `POST /workspaces/{id}/preview`
- **Phase 5 AI Development Intelligence:**
  - `POST /workspaces/{id}/dev/analyze` — codebase stack, dependency graph, cycle detection, and AI insights
  - `POST /workspaces/{id}/dev/plan` — multi-file implementation plan + static validation (`pending_review`)
  - `GET /workspaces/{id}/dev/plans` — project plan history and rollback availability
  - `POST /workspaces/{id}/dev/plans/{plan_id}/apply` — explicit approval (`approve=true`) + conflict-checked apply
  - `POST /workspaces/{id}/dev/plans/{plan_id}/rollback` — explicit confirmation (`confirm=true`) conflict-safe rollback
  - `POST /workspaces/{id}/dev/validate` — zero-execution static checks & command discovery
  - `POST /workspaces/{id}/dev/diagnose` — redacted diagnosis separating confirmed errors from AI hypotheses

---

## Security Boundaries & Limitations

- **Zero Arbitrary Code Execution:** Generated HTML/CSS previews run inside `<iframe sandbox="">` with `script-src 'none'`; Phase 5 validation never executes generated JS/TS/Python or `package.json` shell commands inside backend requests.
- **Mock vs. Live Execution:** Set `DEMO_MOCK_MODE=true` for offline deterministic development. Setting `DEMO_MOCK_MODE=false` requires a valid `GEMINI_API_KEY` and fails closed with HTTP 503 if unavailable.
- **Account recovery:** Password-reset email delivery is not configured. The UI clearly directs users to their workspace administrator; it does not pretend to send recovery email.
- **Account activation and scale:** Sign-up activates the account immediately because no email-verification service is configured. The SQLite account/session store and its rate limits are suitable for a single-host deployment with a local persistent volume; move them to a shared transactional database before running backend replicas across hosts.
- **Existing workspaces:** Existing project files and manifests are preserved, but projects without an `owner_id` are not visible to new accounts. After creating the intended account, explicitly migrate selected IDs with `python -m backend.auth.migrate_legacy_projects --email user@example.com --project proj_...`; already-owned projects are never reassigned.
- **UI Scope:** Frontend delivers the cohesive obsidian workbench integrating Phases 4 & 5; Three.js 3D spatial scene rendering belongs to future visual expansion and is not active here.

---

# Running Locally, Deployment & Testing

```bash
# Backend (Uvicorn ASGI server)
backend/.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000

# Frontend dev server (proxies /api -> http://127.0.0.1:8000)
npm --prefix frontend run dev

# Backend tests (offline mock mode, no httpx required)
backend/.venv/bin/python -m pytest backend/tests -q

# Dependency & compilation verification
backend/.venv/bin/python -m pip check
backend/.venv/bin/python -m compileall -q backend

# Frontend checks, unit tests, and production bundle
npm --prefix frontend run test
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

## Production Deployment Notes

- **Backend:** Deploy `backend.main:app` on a Python 3.12 ASGI host (`uvicorn backend.main:app --host 0.0.0.0 --port 8000`) with persistent disk storage for both `WORKSPACE_ROOT` (default `backend/.workspaces`) and `AUTH_DATABASE_PATH` (default `backend/.auth/accounts.sqlite3`). Keep the authentication database on a private persistent volume shared by backend workers. Serve over HTTPS in staging/production so session cookies are Secure. Health check: `GET /api/v1/health`.
- **Synthesis timeouts:** `AI_TIMEOUT_SECONDS` and `AI_SYNTHESIS_TIMEOUT_SECONDS` each default to a 60-second total budget shared by the primary Gemini model and one fallback. Workspace screenshot synthesis runs visual analysis and code generation sequentially, so configure any reverse proxy or hosting request timeout for at least 120 seconds plus image-processing and workspace-validation overhead.
- **Frontend:** Build static assets via `npm --prefix frontend run build` (`frontend/dist/`) and serve behind a reverse proxy routing `/api/*` to the backend ASGI service (or configure `CORS_ORIGINS` on the backend).
- **Environment:** Set `DEMO_MOCK_MODE=false` and `GEMINI_API_KEY=<key>` in server environment for live Gemini mode; leave `DEMO_MOCK_MODE=true` for offline deterministic operation. `AUTH_SESSION_TTL_SECONDS` defaults to 43200 (12 hours). When deployed behind a proxy, configure Uvicorn's trusted proxy IPs so rate limiting uses the actual client address; do not trust arbitrary forwarded headers.
