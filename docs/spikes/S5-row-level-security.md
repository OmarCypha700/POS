# Spike S5 — PostgreSQL row-level security with Django (ADR-039)

**Date:** 8 December 2026 · **Status:** Done (step 8.0). **RLS is workable.** The design below is built in step 8.2. The separate runtime database role couldn't be tried here (see Limits).

## Question

Can PostgreSQL row-level security (RLS) act as a second lock behind the scoped managers, so that a query hides other businesses' rows even when code forgets to filter by tenant? What does it break, and what does it cost?

## How it was tested

PostgreSQL 18.7 on this PC. A pytest plugin in the session scratchpad ran the **whole backend suite** with these changes:
- After migrations, **all 66 tables with a `tenant_id` column** had RLS enabled and **forced**. The test role owns the tables, and without forcing, owners bypass RLS.
- **One policy per table:** a row is visible and writable when `tenant_id = current_setting('app.tenant_id')`, or when `app.platform = 'on'`. With neither set, **nothing is visible** (default deny).
- **A Django execute wrapper** copied the request's tenant and platform scope from the Python context into `app.tenant_id` / `app.platform` before every query.
- **Logging:** every query on an RLS table with no tenant and no platform scope was logged, together with the line of app code that ran it.

| Run | Result | What it showed |
|---|---|---|
| 1 | 139 failed, 429 errors | **568 errors had one cause: role templates.** They are shared platform rows with no tenant (`tenant_id` NULL), read by a business while it copies them at sign-up |
| 2: shared rows readable by everyone, writable only in platform scope | 200 failed, 352 errors | Sign-up works. **Sign-in token lookups** decide the tenant, so they run before one is set, and RLS hid the tokens |
| 3: token lookups in an explicit platform scope | **914 passed, 44 failed, 2 errors.** Only 49 of 539,715 queries ran with no context | The rest are the cases listed below |

### What the remaining failures mean

| Kind | Where | Meaning |
|---|---|---|
| **Deliberate cross-business code paths that need an explicit platform scope** | Payment webhook account lookup (`find_account_for_webhook`); `import_package` creating the business; audit `verify_chain` across businesses; `check_payments`; the shared-account checks (one sign-in used by two businesses); local server status and backup totals | This is the code that legitimately looks across businesses. Today it uses `all_tenants`. Under RLS it must say so with `platform_scope()`. **This is the list step 8.2 works through** |
| **ID-collision checks** | A sync event reusing an expense ID that belongs to another business | Under RLS the existence check can't see the other business's row. The insert then hits the primary key and the whole sync batch fails with a 500. The check must run in platform scope so the event is refused cleanly, as it is today. **The one finding that matters for correctness** |
| Test harness artefacts | Raw-SQL append-only tests (the `UPDATE`/`DELETE` now touches 0 hidden rows, so the trigger never fires); a test that expires a token with no tenant set; `SET TRANSACTION ISOLATION LEVEL` refused because the wrapper ran a query first | The tests must set a tenant. The real wrapper must not run before `SET TRANSACTION` |

No test showed a row from another business becoming visible.

## What it costs

| Measure | Result |
|---|---|
| A lookup by tenant and SKU on 400,000 rows (two tenants) | No measurable difference with RLS (0.56 ms vs 0.60 ms median). The plan folds the policy into a one-time filter and **still uses the `(tenant_id, sku)` index** |
| The same query **without** a tenant filter, under RLS | Tenant A sees only its 200,000 rows and 0 of B's. With no tenant set, 0 rows |
| `set_config` round trip | 0.09 ms raw. **0.37 ms per query** through the spike's wrapper, which set it before *every* query: 202 s of a 26-minute test run, about 13% |

The per-query setting is the only real cost, and it is avoidable (design below).

## Design for step 8.2 (amends ADR-039 item 4)

1. **A migration operation adds the policy to every tenant-owned table.** A test fails if any table with `tenant_id` lacks it. For tables with shared platform rows (today only `access_control_role`), a second policy allows **reading** rows where `tenant_id IS NULL`. Writing them needs platform scope.
2. **The setting is synced per connection and cached, not set per query.** A small database backend subclass runs one `set_config` only when the tenant or platform scope differs from what the connection last had. The cache is cleared on rollback, savepoint rollback and close, because a rolled-back `set_config` reverts. It never runs before `SET TRANSACTION` statements.
   - Settings are session-level, which is safe because we run no transaction pooler (one PostgreSQL per VPS, few connections; ADR-055).
   - If PgBouncer in transaction mode is ever added, switch to `set_config(…, true)` at the start of each transaction. ADR-039's original "SET LOCAL" note is kept for that case.
3. **Roles:**
   - the **runtime role** doesn't own the tables, so RLS applies to it without `FORCE`;
   - the **migration role** owns them and bypasses RLS, so data migrations keep working;
   - the test suite uses `FORCE`, as here, so every test runs under the policies.
4. **Every deliberate cross-business path is wrapped in `platform_scope()`:**
   - the token, refresh and logout lookups;
   - the payment webhook lookup;
   - import;
   - the audit chain check;
   - the shared-account checks;
   - the ID-collision checks in sync;
   - the local server status and backups;
   - `check_payments`.

   `all_tenants` stays as the ORM signal. RLS makes the database agree with it.
5. **New tests:**
   - a scoped manager deliberately bypassed (`Model.all_tenants` inside tenant A) returns no rows of tenant B;
   - a write of tenant B's row from tenant A's context is refused by the database;
   - an ID reused across businesses is refused cleanly, not with a 500.

## Limits

- **The separate runtime role was not tried.** The project's database account can create databases but not roles, and I don't use the PostgreSQL administrator password. Step 8.2 tests the role split on the staging VPS. Alternatively, you could give the project account the right to create roles yourself.
- RLS guards against **mistakes in our own queries**. It is not a guard against SQL injection: code able to run arbitrary SQL could also change `app.tenant_id`. Parameterised queries remain the guard there.
- Times come from this PC. Staging measures them again under the S8 load profiles.
