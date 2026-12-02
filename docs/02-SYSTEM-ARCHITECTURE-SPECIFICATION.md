# System Architecture Specification
## Alfa Calix Universal POS and Business Management Platform

**Document status:** Updated architecture baseline  
**Version:** 2.0  
**Date:** 30 November 2026

---

## 1. Architecture Goals

The architecture must support:
- One maintainable product codebase.
- Shared cloud hosting for a large population of small mobile businesses.
- Dedicated application instances and databases for Business POS customers.
- Multiple isolated Business POS instances on one managed VPS.
- Dedicated infrastructure for selected Enterprise customers.
- Local/offline-only and hybrid deployments.
- Reliable migration and synchronisation between deployment models.
- Secure business, branch, register and user-level access.
- Extensible payment, hardware and industry modules.

Start with a modular monolith. Do not introduce microservices unless measurable scale, team boundaries or operational requirements justify them.

## 2. High-Level Technology Stack

| Layer | Preferred technology |
|---|---|
| Frontend | Next.js, React, JavaScript (not TypeScript), Tailwind CSS, shadcn/ui |
| Backend | Python, Django, Django REST Framework |
| API documentation | OpenAPI |
| Cloud database | PostgreSQL |
| Browser offline storage | IndexedDB with Dexie.js |
| Native mobile local storage | SQLite through a maintained Capacitor plugin |
| Desktop packaging | Electron, where required |
| Local multi-till database | PostgreSQL |
| Background jobs | Celery + Redis where required |
| Realtime | Django Channels/WebSockets only where justified |
| Containers | Docker and Docker Compose |
| Reverse proxy | Traefik or Caddy |
| Object/file storage | S3-compatible storage or controlled local storage |
| Monitoring | Structured application logs, metrics, health checks and alerting |
| DNS/security edge | Cloudflare may be used where appropriate |

All source code must use JavaScript rather than TypeScript unless the product owner explicitly changes this requirement.

## 3. Logical Architecture

```text
PWA / Browser       Capacitor Mobile       Electron Desktop
      |                    |                     |
 IndexedDB/Dexie       Native SQLite       Local data service
      |                    |                     |
      +--------------------+---------------------+
                           |
                    Application/API layer
                           |
                  Django REST Framework
                           |
       +-------------------+--------------------+
       |                   |                    |
  Domain modules       Sync services       Integration adapters
       |                   |                    |
       +-------------------+--------------------+
                           |
                       PostgreSQL
                           |
              Background jobs / file storage
```

The frontend must not contain authoritative business rules. The backend enforces permissions, prices, stock rules, payment status, approvals and financial integrity.

## 4. Modular Backend Design

Suggested Django domain apps (names may be refined during planning):

- `platform_core`: platform configuration and shared primitives.
- `organisations`: businesses, organisation settings and branches.
- `accounts`: users, authentication, memberships and role assignments.
- `access_control`: permissions, scopes, policies and approval rules.
- `catalogue`: products, categories, variants, units, SKUs and barcodes.
- `pricing`: price lists, promotions, price recommendations and price history.
- `sales`: carts, sales, sale lines, returns, refunds and reversals.
- `payments`: tenders, payment attempts, provider transactions and reconciliation.
- `inventory`: stock ledger, transfers, adjustments, batches and stocktakes.
- `purchasing`: suppliers, purchase orders, goods received and supplier balances.
- `customers`: customer profiles, credit and loyalty.
- `cash_management`: registers, shifts, cash movements and reconciliation.
- `expenses`: expense records and categories.
- `reporting`: reports and read models.
- `labels`: label templates, barcode generation and print jobs.
- `approvals`: approval requests, decisions and policy evaluation.
- `audit`: append-oriented audit events.
- `sync`: device registration, sync cursors, outbox/inbox and conflict handling.
- `migration`: exports, imports, validation and cutover jobs.
- `subscriptions`: plans, entitlements and licences.
- `integrations`: payment, hardware and external service adapters.
- `industry_modules`: optional restaurant, salon, mall and other vertical modules.

Keep business logic in domain/service layers rather than duplicating it in API views or frontend components.

## 5. Organisational and Tenant Data Model

Separate these concepts:

- **Tenant:** isolation boundary for a business customer in shared cloud mode.
- **Organisation:** legal or operating business entity.
- **Branch/location:** physical operating location.
- **Outlet:** optional sub-location or department.
- **Register/terminal:** checkout device or point of sale.
- **User:** person who authenticates.
- **Membership:** relationship between a user and an organisation, with role and scope.
- **Device:** registered mobile, desktop or terminal installation.

In shared mode, a tenant normally maps to a customer business account and owns its organisation data. In a dedicated installation, the deployment may be provisioned for one tenant/organisation. Keep the tenant and organisation concepts in the schema where useful so that code paths and migration formats remain consistent.

A branch is not a tenant. A register is not a branch. Do not create separate tenants for every branch of one company.

Every tenant-owned database record must carry a tenant/organisation ownership relationship as appropriate. Enforce scoping in backend querysets, service methods, serializers and permission checks. Never rely only on frontend filtering.

## 6. Deployment Topologies

### 6.1 Shared cloud (Mobile POS)

```text
Internet
   |
Reverse proxy / edge
   |
Shared Next.js frontend and Django API
   |
Shared PostgreSQL cluster
   |-- tenant/business A records
   |-- tenant/business B records
   |-- tenant/business C records
   |
Shared background workers and object storage
```

Requirements:
- Strict tenant isolation.
- Tenant-scoped query and write paths.
- Automated tests for cross-tenant access.
- Tenant-aware backups and export.
- Plan entitlements enforced server-side.
- Rate limits and resource controls.
- Shared infrastructure monitoring.

### 6.2 Dedicated application instances on a shared VPS (Business POS)

Several independent customer stacks may share one physical VPS:

```text
VPS
 |-- reverse proxy (shared)
 |-- monitoring/agent (shared)
 |-- backup agent (shared)
 |
 |-- customer A frontend container
 |-- customer A backend container
 |-- customer A database (or dedicated DB in shared PostgreSQL server)
 |
 |-- customer B frontend container
 |-- customer B backend container
 |-- customer B database
 |
 |-- customer C frontend container
 |-- customer C backend container
 |-- customer C database
```

Recommended starting model:
- One PostgreSQL server process per VPS, with a separate database and least-privilege database role per customer.
- Separate frontend and backend containers/configuration per customer.
- Separate environment secrets, file volumes, domains and backup jobs.
- Shared reverse proxy, monitoring and backup orchestration.
- Resource limits and capacity monitoring per customer.
- No shared application database role across customers.
- No direct public exposure of PostgreSQL.
- A customer may be moved to a separate VPS when resource, security, contractual or availability requirements justify it.

Separate databases on one PostgreSQL server provide logical database separation, not physical infrastructure isolation. Customers still share the VPS host, kernel, CPU, RAM, storage and network. For higher isolation requirements, use separate PostgreSQL containers or dedicated VPS infrastructure.

Do not run an unbounded number of instances on a VPS. Establish capacity limits through load testing and monitoring.

### 6.3 Dedicated Enterprise infrastructure

A customer may receive:
- Dedicated VPS or server.
- Dedicated application stack.
- Dedicated PostgreSQL instance.
- Dedicated storage and backups.
- Optional customer-managed infrastructure.

Use the same codebase and release artefacts. Configuration must not require a customer-specific code fork.

### 6.4 Local/offline-only

Single-device local deployment:
- SQLite may be acceptable for a low-concurrency standalone installation after workload testing.
- Use local authentication, backup and schema migration.
- Core operation must not require a licence server on every transaction.

Multi-checkout local deployment:
- One local server runs Django and PostgreSQL.
- Checkout clients connect over LAN.
- Use stable LAN addressing and network reliability.
- Do not maintain separate independent databases on every till and merge them later.

### 6.5 Hybrid

A local application/server continues supported operations during internet outages and synchronises with cloud when connectivity returns. Define which system is authoritative for each data domain and how conflicts are resolved.

## 7. Frontend and Delivery Architecture

### 7.1 Shared frontend
Use one Next.js JavaScript codebase with responsive layouts and capability-based modules. Keep mobile and desktop experiences appropriate to their form factors.

Suggested structure:

```text
frontend/
  app/
  components/
  features/
    checkout/
    catalogue/
    inventory/
    customers/
    payments/
    pricing/
    labels/
    reports/
    settings/
  services/
  hooks/
  lib/
  offline/
  public/

electron/
  main.js
  preload.js
  ipc/
  hardware/
  packaging/

mobile/
  capacitor configuration and native integration
```

Exact folder structure should follow the repository's established conventions if an existing project is present.

### 7.2 PWA
- Service worker caches app shell and required static assets.
- IndexedDB/Dexie stores local catalogue, permitted settings and transactions.
- Do not assume Background Sync is universally available.
- Build explicit retry and foreground sync mechanisms.
- Handle storage quota, eviction risk, device backup and local data recovery.
- Clearly indicate offline and sync state.

### 7.3 Capacitor
- Use native SQLite through a maintained plugin after validation.
- Define native/browser storage adapters behind a common repository interface.
- Test schema upgrades, app upgrades, backup/restore and device compatibility.
- Do not assume all web APIs or Next.js server-side features run inside a native packaged application.
- Decide whether the mobile build uses a static-export-compatible frontend or another supported client rendering approach.

### 7.4 Electron
- Use secure preload and validated IPC.
- Enable context isolation.
- Disable Node integration in renderer.
- Apply a strict Content Security Policy.
- Isolate hardware bridge operations.
- Do not describe a remote website wrapper as a fully offline desktop application.
- Define packaging, code signing and update process.

## 8. Offline Data and Synchronisation Architecture

### 8.1 Local database adapters
Define a common repository/data-access contract for:
- IndexedDB/Dexie (PWA).
- SQLite (Capacitor).
- SQLite or another local store (Electron).
- PostgreSQL (server).

Do not force identical SQL implementations across browser and native environments. The domain and sync contracts should be shared while storage adapters remain platform-specific.

### 8.2 Sync primitives
Core entities:
- `DeviceRegistration`
- `SyncCursor`
- `OutboxEvent`
- `InboxEvent`
- `SyncBatch`
- `SyncAcknowledgement`
- `ConflictRecord`
- `SchemaVersion`

Each offline-created record receives a stable UUID. Transaction submission uses idempotency keys. Server acknowledgements are required before local records are marked synced.

### 8.3 Sync flow
1. Local transaction is committed to local storage.
2. A corresponding outbox event is committed atomically where the storage design permits.
3. Sync worker submits a batch.
4. Server authenticates device and business membership.
5. Server validates schema, permissions, business rules and idempotency.
6. Server commits accepted records transactionally.
7. Server returns acknowledgements and server versions/cursor.
8. Client marks accepted records synced.
9. Client downloads incremental changes.
10. Conflicts are stored and surfaced for resolution where automatic policies are unsafe.

### 8.4 Conflict rules
- Financial events are immutable or corrected by linked reversal/adjustment records.
- Stock movements must not be silently overwritten.
- Product descriptions may use explicit last-writer or manager-review rules, but not device timestamps alone.
- Price changes should use server versions and approval policies.
- Customer and supplier balances should be derived from ledger events where practical.
- Concurrent selling of the last item across disconnected devices requires a defined policy; local multi-till deployments should coordinate through a local server.
- Conflict records must be auditable and actionable.

### 8.5 Offline payment rules
Cash and manual tender recording may work offline. An electronic payment must remain pending/unverified unless the provider confirms it through a supported, authenticated process. Do not infer payment success from screenshots, redirect pages or client-only status.

## 9. Data Migration Architecture

Migration must be a first-class subsystem.

### 9.1 Migration paths
- Shared tenant to dedicated instance.
- Offline mobile to shared cloud.
- Offline mobile to dedicated instance.
- Local single-device to cloud.
- Local multi-till server to cloud/hybrid.
- Dedicated VPS to another VPS.
- Dedicated instance to customer-controlled infrastructure.

### 9.2 Versioned migration package
Use a documented, versioned export format (for example, compressed JSONL/CSV with a manifest and checksums, or another format selected after profiling). Include:
- Source installation and schema version.
- Export timestamp and migration ID.
- Tenant/organisation identifiers.
- Entity counts.
- Data files and relationship references.
- File attachments where applicable.
- Checksums.
- Export validation summary.

Do not assume a raw SQLite file can simply replace or be copied into PostgreSQL. Import through a controlled transformation and validation process.

### 9.3 Migration process
1. Provision destination.
2. Take and verify source backup.
3. Run initial export.
4. Validate package and schema.
5. Transform and import in dependency order.
6. Reconcile counts and financial/stock totals.
7. Produce exceptions report.
8. For cutover, pause or freeze source writes briefly, or use a carefully designed change log/delta mechanism.
9. Import final delta.
10. Run final reconciliation.
11. Activate destination as primary.
12. Put source in read-only/archive mode.
13. Retain backup and migration report.

Avoid dual-primary writes during cutover unless a formal conflict-safe replication design exists.

### 9.4 Reconciliation
At minimum compare:
- Products, variants and barcodes.
- Customers and suppliers.
- Sales and sale lines.
- Discounts, taxes, returns, refunds and reversals.
- Payment records and settlement references.
- Cash balances and expenses.
- Customer and supplier outstanding balances.
- Stock quantities and stock movement totals.
- Branch/register/user assignments.
- Attachments and documents where applicable.

A migration must not be declared successful solely because the row counts match. Business totals and relationships must also reconcile.

## 10. Payments Architecture

Create a provider-neutral payment interface, for example:

```python
class PaymentProvider:
    def initiate_payment(self, request): ...
    def verify_payment(self, reference): ...
    def process_webhook(self, payload, headers): ...
    def request_refund(self, request): ...
    def get_transaction(self, reference): ...
```

This is illustrative; adapt to the actual codebase and provider SDKs.

Requirements:
- Paystack first candidate; Hubtel second candidate for evaluation.
- Store provider references and normalised payment state.
- Verify webhook signatures and use idempotent event processing.
- Verify payment status server-to-server.
- Never store raw card numbers or CVV.
- Use merchant-owned credentials and settlement accounts where supported.
- Separate POS sale state from payment attempt state.
- Support partial/split tender where enabled.
- Record provider fee data when supplied or configured.
- Support manual payment recording independently of gateways.
- Maintain reconciliation reports.

The platform should not pool merchant funds or act as a payment aggregator by default. Confirm provider terms and regulatory requirements before introducing any funds-handling model.

## 11. Pricing Assistant Architecture

Inputs:
- Product cost and current selling price.
- Target gross profit or target margin.
- Payment channel fee schedules.
- Actual/configured payment mix.
- Fixed fees, caps, tax treatment and rounding.
- Optional business-defined operating-cost allocation.

Outputs:
- Estimated effective processing cost.
- Product-level recommended price.
- Margin/profit impact.
- Scenario comparison.

Price changes must be proposed, reviewed and approved according to RBAC/approval policies. Persist price versions and audit history. Do not implement an automatic customer-facing surcharge by default.

## 12. Label and Printing Architecture

- Label templates stored as versioned business configuration.
- Barcode generation through a tested library and supported symbologies.
- PDF generation for standard printers.
- Thermal printer output through browser/OS print support or Electron hardware bridge as appropriate.
- Store label size, DPI, margins and printer profile.
- Provide preview and test-label workflow.
- Track price version or generation time so outdated labels can be identified.
- Maintain a compatibility matrix for tested printers and devices.

Do not promise universal USB/Bluetooth printer access in browser or mobile environments.

## 13. RBAC, Approval and Audit Architecture

RBAC components:
- Role.
- Permission.
- RolePermission.
- UserMembership.
- ScopeAssignment.
- ApprovalPolicy.
- ApprovalRequest.
- ApprovalDecision.
- AuditEvent.

Enforcement:
- Backend policy checks on every protected operation.
- Scope filtering on all reads and writes.
- Deny by default.
- No frontend-only authorisation.
- Prevent privilege escalation through role-management endpoints.
- Require appropriate re-authentication or owner approval for highly sensitive changes where justified.

Audit events should capture actor, organisation, branch, device, action, target, timestamp, reason, before/after values where appropriate, correlation ID and approval reference. Protect audit records from ordinary modification/deletion.

## 14. Data Model Principles

- Use UUIDs for globally portable record identifiers.
- Use Decimal/fixed precision for monetary values; never floating point.
- Use explicit currency and tax fields.
- Use UTC timestamps in storage and business-local timezone for display/reporting.
- Use append-only or ledger-style records for stock and financial events.
- Use database transactions for sale completion, stock deduction and payment record updates.
- Use idempotency keys for retryable writes.
- Use soft deletion only where appropriate; never erase financial history as a substitute for reversal.
- Use schema migrations and compatibility tests for all deployment modes.
- Avoid relying on auto-increment IDs as globally unique migration identifiers.

## 15. VPS and Instance Management

### 15.1 Shared VPS pattern
Use Docker Compose for each customer stack, with a shared reverse proxy and monitoring layer.

Possible arrangement:
- Shared Traefik/Caddy.
- Customer-specific Next.js container.
- Customer-specific Django container.
- Shared PostgreSQL server with database-per-customer and separate least-privilege roles, or separate PostgreSQL containers for customers requiring stronger isolation.
- Separate volumes, secrets, backup jobs and environment files.
- Shared monitoring and deployment orchestration.

### 15.2 Provisioning
Automate:
- Customer installation registration.
- Domain and TLS configuration.
- Database and credentials creation.
- Environment configuration and secrets.
- Container deployment.
- Initial organisation setup.
- Backup schedule.
- Health checks and monitoring registration.

### 15.3 Capacity and isolation
- Set resource limits and monitor CPU, memory, disk, connections and response times.
- Establish VPS capacity through representative load tests.
- Do not advertise a fixed tenant/instance density before benchmarking.
- Maintain a documented process to move one customer to another VPS.
- Recognise that separate databases on one VPS are not physical isolation.

### 15.4 Central deployment/control centre
Build a small internal service or operational console for:
- Customer and installation registry.
- Plan/entitlement and licence status.
- Deployment/VPS assignment.
- Version inventory.
- Provisioning and deprovisioning workflow.
- Backup and restore status.
- Migration jobs.
- Health monitoring.
- Support notes.

Keep this control plane separate from customer transactional databases. Do not require it to be online for ordinary local POS transactions. Offline licences should support signed local validation/caching and a documented renewal/grace policy.

## 16. Security

- HTTPS for all cloud communication.
- Secure session/token handling.
- Strong password hashing and appropriate MFA options.
- Secrets stored outside source control.
- Least-privilege database users.
- Tenant and organisation isolation tests.
- Rate limiting and abuse protection.
- CSRF/CORS protections appropriate to the authentication model.
- Webhook signature validation.
- Input validation and output encoding.
- Secure file upload and storage.
- Audit trails.
- Backup encryption and access control.
- Dependency and container image scanning.
- Restore drills and incident response.
- Electron secure preload/IPC configuration.
- Local device lock/session expiry and data protection.
- No raw card data storage.

## 17. Observability, Backup and Recovery

- Structured logs with tenant/installation identifiers but no sensitive secrets.
- Application, database and sync health metrics.
- Alerting for failed backups, disk thresholds, database health and sync backlog.
- Automated encrypted backups with retention policies.
- Off-server backup copies.
- Regular restore tests.
- Customer-specific restore procedure.
- Documented RPO/RTO targets per plan.
- Local-only customers receive a backup/export workflow and clear responsibility statement.

## 18. Testing Strategy

Required test categories:
- Unit tests for pricing, stock and financial calculations.
- API and integration tests.
- Tenant isolation and RBAC tests.
- Branch/register scope tests.
- Payment callback and idempotency tests.
- Offline transaction and retry tests.
- Conflict-resolution tests.
- Migration round-trip and reconciliation tests.
- Database schema upgrade tests.
- PWA/browser compatibility tests.
- Capacitor device and SQLite upgrade tests.
- Electron security and hardware bridge tests.
- Printer/scanner compatibility tests.
- Load and capacity tests for multi-instance VPS hosting.
- Backup/restore drills.
- End-to-end checkout tests.

## 19. Architectural Decision Records

Create and maintain ADRs for:
- Modular monolith.
- Shared vs dedicated deployment.
- Database-per-customer hosting on shared VPS.
- Local storage adapters.
- Sync protocol and conflict policy.
- Migration format and cutover.
- Payment provider abstraction.
- RBAC and approval model.
- Hardware bridge.
- Mobile packaging.
- Backup and licensing model.

## 20. Implementation Guardrails

Claude Code must:
- Inspect the existing repository before proposing structural changes.
- Preserve JavaScript; do not introduce TypeScript.
- Avoid implementing all modules at once.
- Do not begin feature implementation before the planning deliverables are reviewed.
- Do not invent payment-provider fees, APIs or regulatory compliance claims.
- Validate current external provider documentation when implementation reaches that integration.
- Build offline and migration foundations early.
- Use migrations and tests for all database changes.
- Avoid customer-specific code branches.
