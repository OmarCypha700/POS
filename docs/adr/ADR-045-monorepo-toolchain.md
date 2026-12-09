# ADR-045: Monorepo and toolchain

**Status:** Proposed (layout confirmed by product owner, 30 Nov 2026)

## Decision
A monorepo at `D:\POS` (named `D:\POS Backend` until 5 Dec 2026) (backend, frontend, electron, mobile, contracts, deploy, control-centre, docs). `D:\POS Frontend` is not used.

Toolchain, with versions confirmed against current releases at scaffold time:
- Backend: Python 3.12, Django 5.2 LTS, DRF, drf-spectacular, PostgreSQL 16 or 17.
- Frontend: current Node LTS, npm workspaces, current stable Next.js in JavaScript, Tailwind CSS, shadcn/ui, Dexie.
- Testing and linting: Vitest, Playwright, ruff, pytest, import-linter.
- CI: GitHub Actions, or the provider in use.

## Rationale
Shared contracts and one CI pipeline; the spec's folder layout maps directly onto it.
