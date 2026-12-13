# Product Requirements Document (PRD)
## Alfa Calix Universal POS and Business Management Platform

**Document status:** Updated baseline for development planning  
**Product owner:** Alfa Calix Enterprise, trading as Alfa Calix Technologies  
**Version:** 2.0  
**Date:** 30 November 2026

---

## 1. Product Overview

The Alfa Calix Universal POS Platform is a configurable point-of-sale and business-management system for micro, small, medium and large businesses. It will support retail, wholesale, hospitality and selected service businesses through a shared product codebase, modular capabilities and multiple deployment options.

The platform must support:
- A lightweight, mobile-first POS for small businesses and individual shop owners.
- A full Business POS for established shops and multi-checkout operations.
- An Enterprise POS for chains, large retailers, malls and organisations with complex operational requirements.
- Cloud, offline-only and hybrid operating models.
- PWA, Android/iOS packaged mobile delivery where appropriate, and desktop delivery through browser/PWA or Electron.

The product must allow a business to start with a simple configuration and adopt more advanced capabilities as it grows. A customer must be able to migrate between deployment models and product tiers without losing valid business records or transaction history.

## 2. Product Vision

Make reliable, affordable and scalable business-management software accessible to businesses of different sizes, from a shop owner using one smartphone to an enterprise operating multiple branches and checkout stations.

## 3. Product Principles

1. **One product, configurable deployments:** Maintain one principal codebase. Avoid customer-specific forks and long-lived customer branches.
2. **Offline-first operations:** Core sales and business-record workflows must continue when connectivity is unavailable, within defined payment and synchronisation limitations.
3. **Data portability:** Customers must be able to migrate their data between mobile, shared cloud, dedicated cloud and local deployments.
4. **Progressive capability:** Provide a simple entry-level experience without limiting the long-term capability of the platform.
5. **Merchant-owned payments:** Where gateway integrations are used, merchants should connect their own merchant accounts and receive settlements directly.
6. **Secure isolation:** Business data must be isolated by tenant, organisation, branch, register and user permissions as applicable.
7. **Auditable operations:** Financial, inventory, pricing, permission and approval actions must be traceable.
8. **Configurable, not forked:** Use configuration, feature entitlements and supported extension points instead of customer-specific source-code branches.

## 4. Target Markets and Business Types

- Provision shops, kiosks and convenience stores.
- Mini-marts, supermarkets and general retailers.
- Pharmacies and health-product retailers, subject to relevant sector requirements.
- Boutiques, clothing and footwear retailers.
- Wholesalers and distributors.
- Restaurants, cafés and food outlets.
- Salons, repair shops and selected service businesses.
- Multi-branch retail chains.
- Malls and organisations managing multiple independent tenants or outlets.

Industry-specific functionality must be modular. Do not force every business to use modules irrelevant to its operations.

## 5. Product Tiers and Deployment Models

Product tier and deployment model are separate concepts. A tier determines the available functionality and service level; a deployment model determines where and how the software runs.

### 5.1 Product tiers

#### A. Free Mobile POS
Target: individual shop owners and micro-retail businesses using one smartphone.

Initial capabilities:
- Business profile and basic setup.
- Product and category registration.
- Basic stock quantity tracking.
- Sales recording and cash checkout.
- Manual recording of cash, MoMo, card and bank-transfer tenders.
- Customer records and simple customer credit/debt tracking, if enabled by plan.
- Basic expenses.
- Sales history and daily summaries.
- Basic estimated gross-profit reporting where cost data is available.
- Offline operation using local storage.
- Simple receipt generation or sharing, subject to device capabilities.
- Optional cloud account and synchronisation, according to the plan.

Free-tier limits (product count, user count, history, reports, branches, backup and other entitlements) must be configurable by plan. Avoid hard-coding limits in application logic.

#### B. Paid Mobile POS
Target: growing single-location businesses using a phone or tablet.

Potential capabilities:
- Expanded product and customer limits.
- More complete inventory and expense management.
- Cloud backup and cross-device synchronisation.
- Enhanced reports.
- Supplier records and basic purchasing.
- Customer statements and debt tracking.
- Optional gateway collection integration.
- Additional staff accounts and role controls.
- Price-label PDF generation, where included by plan.

#### C. Business POS
Target: established retail, wholesale and hospitality businesses.

Capabilities:
- Full sales and checkout workflows.
- Multiple cashiers and registers.
- Cashier shifts and register opening/closing.
- Product catalogue, variants, SKUs and barcodes.
- Inventory ledger, stock transfers, adjustments and stocktakes.
- Suppliers, purchase orders, goods received and supplier balances.
- Customers, loyalty and credit controls where enabled.
- Discounts, promotions, returns, refunds and void/reversal workflows.
- Payment integrations and reconciliation.
- Expenses, cash management and financial summaries.
- Advanced reporting.
- Price tags and barcode label printing.
- Custom roles, granular permissions and approval workflows.
- Branch support where licensed.
- Offline-capable desktop and local-server configurations.
- Dedicated application installation as the standard commercial offering, while allowing multiple customer installations to share a managed VPS where appropriate.
  - *Amended 9 Dec 2026 (ADR-060, D60-1): at launch, Business POS runs on the shared cloud with strict tenant isolation. A dedicated installation is an option a client can ask for.*

#### D. Enterprise POS
Target: chains, large supermarkets, malls and complex organisations.

Capabilities:
- Multi-branch and multi-location operations.
- Centralised product, pricing and inventory governance.
- Branch-level permissions and reporting.
- Consolidated sales, stock and financial reports.
- Advanced procurement and supplier management.
- Advanced approval workflows and audit reporting.
- High-volume checkout and inventory operations.
- Optional local branch server and cloud coordination.
- Optional dedicated VPS, dedicated infrastructure or customer-controlled deployment.
- Optional mall and tenant-management module.
- Integration and reporting APIs.
- Higher availability, support and service-level options.

### 5.2 Deployment models

| Deployment | Description | Typical use |
|---|---|---|
| Shared cloud | Multiple businesses use a centrally managed application and shared infrastructure with strict tenant data isolation | Free and paid Mobile POS |
| Dedicated managed instance | One customer has an isolated application installation and database; several customer instances may share one physical VPS | Business POS |
| Dedicated infrastructure | Customer has a dedicated VPS/server or customer-controlled infrastructure | Larger Enterprise customers |
| Local/offline-only | Software operates on local device or local server without depending on cloud access for normal supported operations | Businesses requiring local-only operation |
| Hybrid | Local operations continue during outages and synchronise with a cloud environment when connectivity is available | Business and Enterprise customers |

*Amended 9 Dec 2026 (ADR-060, D60-1): at launch, Business POS uses the shared cloud too. The dedicated managed instance becomes an option on request.*

A dedicated installation does not require a dedicated physical VPS in every case. Several isolated customer application instances and databases may be hosted on one adequately sized VPS. This provides logical and application-level separation, but not full physical infrastructure isolation.

### 5.3 Delivery channels

- Browser-based responsive web application.
- Installable PWA.
- Android/iOS packaging through Capacitor when native capabilities or app-store distribution are justified.
- Windows/macOS/Linux desktop application through Electron where desktop hardware access and local operations justify it.
- Local server accessed by browser-based checkout clients over a LAN.

The product must not assume that Electron is a mobile packaging solution. Electron is for desktop operating systems. Capacitor is the potential native mobile packaging route. PWA remains the simplest initial mobile delivery option.

## 6. User Types and Access Management

### 6.1 Default role templates

- Platform Super Administrator (Alfa Calix internal).
- Business Owner.
- General Manager.
- Branch Manager.
- Supervisor.
- Cashier.
- Inventory Manager.
- Stock Clerk.
- Accountant.
- Auditor / Read-only user.

These are templates, not a fixed list. A business owner or authorised administrator can create custom roles.

### 6.2 Role-based access control

The system must implement backend-enforced role-based access control (RBAC) with granular permissions.

Permission dimensions:
- **Action:** view, create, edit, approve, export, void/reverse, configure, manage.
- **Resource/module:** sales, products, inventory, purchasing, customers, expenses, reports, staff, settings, subscriptions and others.
- **Scope:** own records, assigned register, assigned branch, selected branches, all branches or business-wide.
- **Conditions/limits:** discount ceiling, refund threshold, stock adjustment threshold, transaction value and approval requirement.

Examples:
- A cashier can process sales at an assigned register but cannot view profit reports.
- A branch manager can manage operations in assigned branches but cannot access another business.
- An accountant can view financial reports across authorised branches but cannot edit stock.
- A general manager can oversee operations but may not change ownership or platform subscription settings unless granted.
- A business owner controls business-wide configuration and role assignment.

### 6.3 Approval workflows

Configurable approval workflows should cover:
- Discounts above an authorised threshold.
- Refunds and returns above a threshold.
- Voiding or reversing completed transactions.
- Stock adjustments above a quantity/value threshold.
- Price changes and bulk price updates.
- Cash withdrawals or register adjustments.
- Supplier payment approvals where enabled.
- Changes to staff roles and permissions.

Approval rules must be configurable by business and, where relevant, by branch. Actions must record initiator, approver, timestamp, reason, affected records and before/after values.

Completed financial transactions should not be permanently deleted through ordinary user actions. Use controlled reversal, void or adjustment entries with audit history.

## 7. Functional Requirements

Priority labels: **MUST** = required for a viable release; **SHOULD** = important; **COULD** = later enhancement.

### 7.1 Business onboarding and configuration
- MUST support business registration, business profile and locale/currency configuration.
- MUST support plan entitlements and enabled modules.
- MUST support organisation, branch, outlet and register structures.
- MUST support shared and dedicated deployment configuration.
- SHOULD support guided onboarding and data import.
- MUST allow a dedicated instance to be provisioned with one initial business organisation.

### 7.2 Products and catalogue
- MUST support product categories, products, SKU, barcode, unit of measure, cost price and selling price.
- SHOULD support product variants such as size, colour and pack size.
- SHOULD support multiple price lists, wholesale pricing and branch-specific pricing.
- SHOULD support tax categories and configurable tax treatment.
- SHOULD support batch, expiry and serial tracking where applicable.
- MUST preserve product identifiers during supported migrations.

### 7.3 Sales and checkout
- MUST support cart, quantity changes, line discounts and permitted transaction discounts.
- MUST support cash and manually recorded payment methods.
- MUST support split tender where enabled.
- MUST support held/suspended sales.
- MUST support returns, refunds, voids and reversals with appropriate permissions.
- MUST support transaction receipts and sales history.
- MUST use unique transaction identifiers and prevent duplicate submissions.
- MUST support offline cash sales where the deployment is configured for offline use.

### 7.4 Inventory
- MUST maintain a stock movement ledger.
- MUST support receipts, sales deductions, adjustments, transfers and stocktakes.
- MUST support opening stock and reconciliation during migration.
- SHOULD support reorder levels and low-stock alerts.
- SHOULD support batch/expiry/serial controls for relevant business types.
- MUST prevent silent overwriting of conflicting inventory movements during synchronisation.

### 7.5 Purchasing and suppliers
- SHOULD support suppliers, purchase orders, goods received, supplier invoices and balances.
- SHOULD support purchase returns and supplier payment records.
- MUST retain links between purchase records and stock movements.

### 7.6 Customers and loyalty
- SHOULD support customer profiles, contact details and purchase history.
- SHOULD support customer credit limits, balances and statements where enabled.
- COULD support loyalty points, rewards and promotions.
- MUST protect customer data through role and tenant controls.

### 7.7 Payments
Payment methods include:
- Cash.
- Manually recorded MoMo.
- Integrated mobile money.
- Cards.
- Bank transfer.
- QR payments.
- Vouchers/gift cards.
- Customer credit.
- Split tender.

Distinguish **payment recording** from **payment processing**:
- Recording means a cashier records that a customer paid through a channel.
- Processing means the POS initiates a payment request through a provider and verifies its outcome.

The platform must not mark an electronic payment successful solely because a customer returns to the POS or presents a screenshot. Verify through authenticated provider callbacks and/or server-side status queries.

Initial gateway strategy:
- Paystack is the first gateway candidate because of existing implementation familiarity.
- Hubtel is the next provider to evaluate.
- Provider selection and pricing must be configurable.
- Merchants should connect their own merchant accounts where supported, and settlements should go directly to the merchant.
- The platform should not pool merchant funds or act as a payment aggregator by default.
- Manual MoMo and QR payment recording should remain available for small shops without gateway integration.

The platform should use a provider abstraction so that new gateways can be added without rewriting checkout and sales logic.

### 7.8 Payment fee and pricing assistant
Provide an optional pricing-analysis feature to help managers understand and absorb payment processing costs.

Capabilities:
- Capture provider fee schedules, percentage fees, fixed fees, caps and payment-channel differences.
- Analyse actual or configured payment-method mix.
- Estimate effective payment cost as a proportion of sales.
- Calculate product-level price recommendations using cost price, current price, target gross profit or target margin, payment mix and relevant fees.
- Support strategies such as preserving profit amount, preserving gross margin percentage, or manager-defined adjustments.
- Allow exclusions, minimum margin rules and configurable rounding.
- Preview old and proposed prices.
- Require authorised manager approval before applying any bulk or individual price changes.
- Maintain a complete price-change history with initiator, approver, reason, date and previous/new values.

The feature is a pricing and operating-cost planning assistant. It must not automatically add a payment surcharge to a particular payment method. Any customer-facing surcharge or fee recovery must be separately configured only after confirming provider rules, payment scheme requirements and applicable law. Do not present general product price adjustments as a legal workaround for prohibited surcharges.

Calculations must distinguish fee on gross payment from the net amount received. For a percentage fee `r`, to preserve a target gross amount `T` after the fee, the grossed-up amount is `T / (1-r)` when no fixed fee or cap applies. More complex fee schedules require exact calculation.

### 7.9 Price tag and barcode label management
- MUST provide label generation from product records.
- MUST support selecting products and number of copies per product.
- MUST provide preview before printing.
- SHOULD provide templates for shelf labels, barcode stickers, hang tags and promotional labels.
- SHOULD include business name/logo, product name, price, SKU, barcode, unit, variant and optional promotional information.
- SHOULD support PDF output and standard A4 layouts.
- SHOULD support common thermal label sizes and printer configurations.
- SHOULD support barcode formats appropriate to the product and business.
- SHOULD identify labels that may be outdated after a product price change.
- MUST not claim universal direct printer support; device and printer compatibility must be tested.

### 7.10 Cash management and expenses
- MUST support register opening/closing and cash reconciliation for Business POS.
- SHOULD support cash in/out, deposits, withdrawals and expense categories.
- MUST maintain a record of who performed and approved financial adjustments.
- SHOULD support payment-method reconciliation.

### 7.11 Reporting
- MUST provide sales summaries and transaction search.
- MUST provide product and inventory reports.
- SHOULD provide gross-profit estimates where accurate cost data exists.
- SHOULD provide payment-method, cashier, register and branch reports.
- SHOULD provide expenses and cash reports.
- MUST support tenant/branch permission scopes.
- MUST label estimates clearly where costs, fees or stock valuation data are incomplete.

### 7.12 Industry modules
Potential modular extensions:
- Restaurant tables, orders, kitchen display and service charges.
- Salon appointments and service catalogue.
- Wholesale price lists and customer-specific pricing.
- Pharmacy/regulated inventory features subject to domain-specific requirements.
- Mall management: malls, units, tenants, leases, occupancy, tenant sales reporting and turnover-rent calculations.

Mall tenants must have strict data separation. Mall administrators should only see tenant-level information authorised by the lease, agreement and configured permissions.

### 7.13 Platform administration and deployment management
Internal Alfa Calix capabilities:
- Customer and installation registry.
- Product plans and feature entitlements.
- Subscription/licence status.
- Provisioning and deployment assignment.
- VPS/resource assignment.
- Application/database version tracking.
- Backup status and restore records.
- Migration jobs and reconciliation reports.
- Update notifications and support records.
- Installation health and monitoring.

The control centre must not require access to customers' transactional data for routine licence or deployment management.

## 8. Data Migration and Customer Growth

Migration is a core product capability, not an ad hoc support script.

Supported paths:
- Shared Mobile POS tenant to dedicated Business POS instance.
- Offline mobile device to shared cloud.
- Offline mobile device to dedicated Business POS.
- Local single-device installation to cloud.
- Local multi-checkout server to cloud/hybrid.
- Dedicated instance from one VPS to another.
- Dedicated instance to customer-controlled infrastructure, where supported.

Migration requirements:
1. Export data using a versioned, documented migration format.
2. Preserve stable identifiers and record relationships.
3. Validate schema and data compatibility.
4. Import using controlled, restartable jobs.
5. Reconcile record counts, sales totals, taxes, discounts, refunds, payment records, customer balances, supplier balances and stock quantities.
6. Provide an exception report for records that cannot be migrated automatically.
7. Support an initial bulk migration followed by a controlled final delta/cutover.
8. Prevent dual-primary writes during cutover unless a specifically designed sync protocol is active.
9. Keep the source installation read-only or safely archived after successful cutover.
10. Retain backups and migration audit evidence.

Migration must not silently discard records. If a field or feature is unsupported in the destination, report it and require an explicit resolution.

## 9. Offline and Synchronisation Requirements

### 9.1 Local storage by delivery channel
- Browser/PWA: IndexedDB, preferably through Dexie.js.
- Capacitor mobile: native SQLite plugin after compatibility and maintenance assessment.
- Electron desktop: SQLite or an appropriate local data service.
- Local multi-checkout server: PostgreSQL accessed over LAN.
- Central cloud: PostgreSQL.

Do not attempt to use browser JavaScript as if it had direct access to a normal SQLite file. Browser storage should use IndexedDB unless a supported native runtime is present.

### 9.2 Synchronisation
- Use stable UUIDs for records and transactions.
- Use idempotency keys for transaction submission.
- Maintain an outbox/queue for pending changes.
- Track states such as pending, processing, synced, failed and requires-review.
- Retry transient failures safely.
- Use acknowledgements before marking records synced.
- Use server versions or sequence values and explicit conflict policies; do not rely solely on device clocks.
- Preserve financial events as append-only records or controlled reversals.
- Resolve catalogue conflicts according to defined field-level policies.
- Never silently overwrite stock movements.
- Display sync status and actionable errors.
- Support schema versioning and migration of local databases.
- Support full initial sync and incremental sync.

### 9.3 Offline payment limitations
Cash sales and manual tender recording can work offline. Online payment initiation and verification require connectivity unless the provider explicitly supports a compliant offline terminal workflow. Never fabricate provider confirmation.

### 9.4 Multi-checkout offline operation
For multiple tills, use one local server/database to coordinate stock and transactions over a LAN. Do not let independent tills merge conflicting databases later as the default architecture.

## 10. Non-Functional Requirements

- Security: backend-enforced tenant, organisation, branch, register and role boundaries.
- Reliability: transaction integrity, idempotency and recovery.
- Performance: responsive checkout under realistic product and transaction loads.
- Scalability: horizontal application scaling and database capacity planning.
- Maintainability: modular monolith initially; avoid premature microservices.
- Portability: repeatable deployment and migration across VPS providers.
- Observability: structured logs, metrics, health checks and alerts.
- Backup: automated backups, retention policies and restore testing.
- Accessibility: usable interfaces on small screens and desktop.
- Compatibility: defined and tested browser, OS, printer and scanner matrix.
- Data protection: privacy, retention, access and incident processes appropriate to Ghanaian requirements and target markets.

## 11. Security and Compliance Considerations

The implementation must assess and accommodate:
- Ghana Data Protection Act, 2012 (Act 843).
- Ghana VAT and GRA E-VAT/electronic invoicing requirements, including the applicable current legislation and approved integration arrangements.
- Ghana payment and financial-services requirements where the platform's activities engage them.
- PCI DSS responsibilities when handling card data. Prefer hosted/tokenised provider flows and never store raw card details.
- Provider terms, merchant onboarding and settlement rules.
- Applicable consumer pricing and payment surcharge restrictions.

These requirements must be verified against current authoritative sources and professional advice before launch. Do not claim regulatory compliance merely because the software has an integration point.

## 12. Success Measures

- A small shop can register products and record a sale with minimal steps.
- Core mobile sales workflows operate offline.
- Offline transactions synchronise without duplication or loss.
- A business can migrate from shared to dedicated deployment with reconciliation evidence.
- Multiple isolated Business POS instances can be provisioned and managed on a shared VPS.
- Branch, register and role permissions are enforced on the backend.
- Price changes and sensitive operations have approval and audit records.
- Label printing works with a documented set of tested printers and layouts.
- Payment provider integrations verify transactions reliably.
- Backups can be restored and migrations can be rehearsed.

## 13. Out of Scope for Initial Release

Unless prioritised later:
- Building a payment aggregation or merchant-funds settlement business.
- Supporting every printer, scanner and payment terminal on the market.
- Microservices architecture from day one.
- Full ERP/accounting replacement.
- Complex mall turnover-rent and lease automation in the first release.
- Automatic customer-facing payment surcharges.
- Unverified claims of full GRA E-VAT compliance.

## 14. Open Implementation Decisions for Planning

Claude Code must identify and document decisions requiring technical validation, including:
- Specific Capacitor SQLite plugin and maintenance/compatibility assessment.
- PWA storage quota, backup and recovery strategy.
- Electron local data and packaging strategy.
- Exact sync protocol and conflict policies.
- Migration format and version compatibility.
- VPS sizing and density benchmarks.
- PostgreSQL database-per-customer versus container-per-customer operating model.
- Payment-provider commercial terms and integration details.
- Printer and barcode compatibility matrix.
- GRA E-VAT integration and certification requirements.
