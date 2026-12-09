# Hallmark polish: copy changes (2026-12-08)

Middle-dot joins became commas. Printed receipts (receipt.jsx, receipt-paper.js, the refund slip in reverse-sale.jsx) and browser-tab page titles keep their dots.

| File:line (before) | Before | After |
|---|---|---|
| approvals/approvals.jsx:123 | `Asked by {request.requested_by_name} at {request.register_name ?? request.branch_name ?? "—"} · {when(request.created_at)}` | `Asked by {request.requested_by_name} at {request.register_name ?? request.branch_name ?? "—"}, {when(request.created_at)}` |
| approvals/approvals.jsx:124 | `{request.reason && ` · "${request.reason}"`}` | `{request.reason && `, "${request.reason}"`}` |
| approvals/approvals.jsx:163 | `<span className="font-medium">{STATUS_LABELS[r.status] ?? r.status}</span> · {r.action_label}: {r.summary}` | `<span className="font-medium">{STATUS_LABELS[r.status] ?? r.status}</span>, {r.action_label}: {r.summary}` |
| approvals/approvals.jsx:164 | `{r.amount != null && ` · ${formatMoney(r.amount, r.currency)}`}` | `{r.amount != null && `, ${formatMoney(r.amount, r.currency)}`}` |
| approvals/approvals.jsx:168 | `{decision && ` · ${decision.decision} by ${decision.approver_name} (${CHANNEL_LABELS[decision.channel] ?? decision.channel})`}` | `{decision && `, ${decision.decision} by ${decision.approver_name} (${CHANNEL_LABELS[decision.channel] ?? decision.channel})`}` |
| approvals/approvals.jsx:169 | `{decision?.reason && ` · "${decision.reason}"`}` | `{decision?.reason && `, "${decision.reason}"`}` |
| approvals/offline-keys-card.jsx:69 | `{what(key.actions)} · until {until(key.expires_at)}` | `{what(key.actions)}, until {until(key.expires_at)}` |
| approvals/offline-keys-card.jsx:70 | `{key.set_up_ms ? ` · set up in ${(key.set_up_ms / 1000).toFixed(1)} s on this device` : ""}` | `{key.set_up_ms ? `, set up in ${(key.set_up_ms / 1000).toFixed(1)} s on this device` : ""}` |
| approvals/offline-keys-card.jsx:132 | `{what(row.actions)} · until {until(row.expires_at)}` | `{what(row.actions)}, until {until(row.expires_at)}` |
| checkout/choose-register.jsx:73 | `: `${register.name} (${register.code}) · ${register.branchName}`}` | `: `${register.name} (${register.code}), ${register.branchName}`}` |
| checkout/held-sales.jsx:53 | `{" · "}{held.count} {held.count === 1 ? "item" : "items"} · held {time(held.held_at)}` | `{", "}{held.count} {held.count === 1 ? "item" : "items"}, held {time(held.held_at)}` |
| checkout/held-sales.jsx:54 | `{held.customer && ` · ${held.customer.name}`}` | `{held.customer && `, ${held.customer.name}`}` |
| checkout/held-sales.jsx:55 | `{held.held_by && ` · by ${held.held_by}`}` | `{held.held_by && `, by ${held.held_by}`}` |
| customers/customer-picker.jsx:119 | `{c.phone && <span className="text-muted-foreground"> · {c.phone}</span>}` | `{c.phone && <span className="text-muted-foreground">, {c.phone}</span>}` |
| customers/customers.jsx:69 | `{owingCount} owing · {formatMoney(totalOwed(all), currency)} in total` | `{owingCount} owing, {formatMoney(totalOwed(all), currency)} in total` |
| customers/customers.jsx:112 | `{c.phone && <span className="text-muted-foreground"> · {c.phone}</span>}` | `{c.phone && <span className="text-muted-foreground">, {c.phone}</span>}` |
| customers/customers.jsx:174 | `return `Payment · ${method}${entry.reference ? ` · Ref ${entry.reference}` : ""}`;` | `return `Payment, ${method}${entry.reference ? `, Ref ${entry.reference}` : ""}`;` |
| customers/customers.jsx:243 | `{customer.credit_limit != null && ` · Credit limit ${formatMoney(customer.credit_limit, currency)}`}` | `{customer.credit_limit != null && `, Credit limit ${formatMoney(customer.credit_limit, currency)}`}` |
| customers/customers.jsx:244 | `{customer.is_active === false && " · Archived"}` | `{customer.is_active === false && ", Archived"}` |
| customers/customers.jsx:245 | `{customer.local && " · Not sent to the server yet"}` | `{customer.local && ", Not sent to the server yet"}` |
| customers/customers.jsx:325 | `<span>{new Date(when).toLocaleString()}{note && ` · ${note}`}</span>` | `<span>{new Date(when).toLocaleString()}{note && `, ${note}`}</span>` |
| expenses/expenses.jsx:209 | `{expense.note && <span className="text-muted-foreground"> · {expense.note}</span>}` | `{expense.note && <span className="text-muted-foreground">, {expense.note}</span>}` |
| expenses/expenses.jsx:216 | `{" · "}{PAYMENT_LABELS[expense.method] ?? expense.method}` | `{", "}{PAYMENT_LABELS[expense.method] ?? expense.method}` |
| expenses/expenses.jsx:217 | `{expense.reference && ` · Ref ${expense.reference}`}` | `{expense.reference && `, Ref ${expense.reference}`}` |
| expenses/expenses.jsx:218 | `{expense.recorded_by && ` · ${expense.recorded_by}`}` | `{expense.recorded_by && `, ${expense.recorded_by}`}` |
| labels/label-templates.jsx:100 | `{sizeText(t.layout)} · version {t.version}` | `{sizeText(t.layout)}, version {t.version}` |
| labels/label-templates.jsx:101 | `{t.is_active ? "" : " · archived"}` | `{t.is_active ? "" : ", archived"}` |
| labels/labels.jsx:635 | `{labelsText(job.label_count)} · {job.template_name} · {branchName(job.branch)} · by {job.printed_by_name}` | `{labelsText(job.label_count)}, {job.template_name}, {branchName(job.branch)}, by {job.printed_by_name}` |
| payment-account/payment-account.jsx:195 | `{account.provider_name} · {MODE_LABELS[account.mode] ?? account.mode}` | `{account.provider_name}, {MODE_LABELS[account.mode] ?? account.mode}` |
| payment-account/payment-account.jsx:198 | `{STATUS_LABELS[account.status] ?? account.status} · key {account.credentials_hint}` | `{STATUS_LABELS[account.status] ?? account.status}, key {account.credentials_hint}` |
| pricing/pricing.jsx:98 | `by {r.ran_by_name} · {STRATEGIES.find((s) => s.value === r.strategy)?.label} ·{" "}` | `by {r.ran_by_name}, {STRATEGIES.find((s) => s.value === r.strategy)?.label},{" "}` |
| pricing/pricing.jsx:99 | `{r.counts.change} new prices · {RUN_STATUS[r.status] ?? r.status}` | `{r.counts.change} new prices, {RUN_STATUS[r.status] ?? r.status}` |
| pricing/pricing.jsx:399 | `{line.status !== "change" && <span className="text-muted-foreground"> · {LINE_STATUS[line.status]}</span>}` | `{line.status !== "change" && <span className="text-muted-foreground">, {LINE_STATUS[line.status]}</span>}` |
| pricing/pricing.jsx:400 | `{!picking && line.selected && <span className="text-muted-foreground"> · asked</span>}` | `{!picking && line.selected && <span className="text-muted-foreground">, asked</span>}` |
| reports/report-logic.js:106 | `.join(" · ") \|\| "—";` | `.join(", ") \|\| "—";` |
| reports/reports.jsx:240 | `{data.from && data.from !== data.to ? `, ${data.from} to ${data.to}` : `, ${data.from}`} · {rows.length}{" "}` | `{data.from && data.from !== data.to ? `, ${data.from} to ${data.to}` : `, ${data.from}`}, {rows.length}{" "}` |
| roles/roles.jsx:166 | `{peopleText(role.people)} · {limitText(role)}` | `{peopleText(role.people)}, {limitText(role)}` |
| roles/roles.jsx:233 | `{p.name} · {p.where}` | `{p.name}, {p.where}` |
| sales/reverse-sale.jsx:215 | `{sale.customer_name ? ` · ${sale.customer_name}` : ""}` | `{sale.customer_name ? `, ${sale.customer_name}` : ""}` |
| sales/reverse-sale.jsx:234 | `Sold {formatQuantity(line.quantity)} · {formatMoney(line.net_total, currency)}` | `Sold {formatQuantity(line.quantity)}, {formatMoney(line.net_total, currency)}` |
| sales/reverse-sale.jsx:235 | `{new Big(line.returned).gt(0) && ` · ${formatQuantity(line.returned)} already back`}` | `{new Big(line.returned).gt(0) && `, ${formatQuantity(line.returned)} already back`}` |
| sales/reverse-sale.jsx:349 | `{worth ? ` · refund ${formatMoney(worth.refund_total, currency)}` : ""}` | `{worth ? `, refund ${formatMoney(worth.refund_total, currency)}` : ""}` |
| sales/reverse-sale.jsx:491 | `{r.sync_status === "pending" && <span className="text-muted-foreground"> · not sent yet</span>}` | `{r.sync_status === "pending" && <span className="text-muted-foreground">, not sent yet</span>}` |
| sales/reverse-sale.jsx:492 | `{r.conflicts?.length > 0 && <span className="text-muted-foreground"> · flagged for manager</span>}` | `{r.conflicts?.length > 0 && <span className="text-muted-foreground">, flagged for manager</span>}` |
| sales/sales-history.jsx:325 | `{tender.reference && ` · ref ${tender.reference}`}` | `{tender.reference && `, ref ${tender.reference}`}` |
| sales/sales-history.jsx:327 | `<span className="text-warning"> · recorded, not verified</span>` | `<span className="text-warning">, recorded, not verified</span>` |
| sales/sales-history.jsx:340 | `{" · "}{r.reason}` | `{", "}{r.reason}` |
| setup/business-setup.jsx:68 | `{subscription && <> · {subscription.plan_name}</>}` | `{subscription && <>, {subscription.plan_name}</>}` |
| shifts/shifts.jsx:79 | `<span className="font-medium">{s.status === "open" ? "Open" : "Closed"} · opened {when(s.opened_at)}</span>` | `<span className="font-medium">{s.status === "open" ? "Open" : "Closed"}, opened {when(s.opened_at)}</span>` |
| shifts/shifts.jsx:87 | `Closed {when(s.closed_at)} · expected {formatMoney(s.server_expected_cash ?? s.expected_cash, currency)}, counted{" "}` | `Closed {when(s.closed_at)}, expected {formatMoney(s.server_expected_cash ?? s.expected_cash, currency)}, counted{" "}` |
| shifts/shifts.jsx:138 | `{s.register_name \|\| s.register_code} · {s.branch_name}` | `{s.register_name \|\| s.register_code}, {s.branch_name}` |
| shifts/shifts.jsx:144 | `{s.closed_at && ` · closed ${when(s.closed_at)} by ${s.closed_by_name ?? "—"}`}` | `{s.closed_at && `, closed ${when(s.closed_at)} by ${s.closed_by_name ?? "—"}`}` |
| shifts/shifts.jsx:188 | `{KIND_LABELS[m.kind]} · {when(m.occurred_at)}` | `{KIND_LABELS[m.kind]}, {when(m.occurred_at)}` |
| shifts/shifts.jsx:189 | `{m.reason && ` · ${m.reason}`}` | `{m.reason && `, ${m.reason}`}` |
| shifts/shifts.jsx:190 | `{m.recorded_by && ` · ${m.recorded_by}`}` | `{m.recorded_by && `, ${m.recorded_by}`}` |
| shifts/shifts.jsx:204 | `<span>· {o.reason === "no_sale" ? <strong>no sale</strong> : "cash sale"}</span>` | `(rewritten: the drawer-opening row is one sentence, "10:02, cash sale, Ama")` |
| shifts/shifts.jsx:205 | `{o.opened_by && <span>· {o.opened_by}</span>}` | `(rewritten: the drawer-opening row is one sentence, "10:02, cash sale, Ama")` |
| shifts/shifts.jsx:206 | `{o.note && <span className="text-muted-foreground">· {o.note}</span>}` | `{o.note && <span className="text-muted-foreground">· {o.note}</span>}` |
| staff/staff.jsx:130 | `.map((a) => `${a.role_name} · ${scopeText(a, ctx.branches, ctx.registers)}`)` | `.map((a) => `${a.role_name}, ${scopeText(a, ctx.branches, ctx.registers)}`)` |
| staff/staff.jsx:147 | `<span className="text-sm text-muted-foreground">{[user.phone, user.email].filter(Boolean).join(" · ")}</span>` | `<span className="text-sm text-muted-foreground">{[user.phone, user.email].filter(Boolean).join(", ")}</span>` |
| staff/staff.jsx:204 | `{a.role_name} · {scopeText(a, ctx.branches, ctx.registers)}` | `{a.role_name}, {scopeText(a, ctx.branches, ctx.registers)}` |
| stock/stock.jsx:433 | `{t.totals.lines_counted} of {t.totals.lines_total} counted · {t.totals.lines_different} differ` | `{t.totals.lines_counted} of {t.totals.lines_total} counted, {t.totals.lines_different} differ` |
| stock/stock.jsx:505 | `<h2 className="text-lg font-semibold">Stocktake {take.number} · {take.branch_name}</h2>` | `<h2 className="text-lg font-semibold">Stocktake {take.number}, {take.branch_name}</h2>` |
| stock/stock.jsx:509 | `{totals.lines_counted} of {totals.lines_total} counted · {totals.lines_different} differ` | `{totals.lines_counted} of {totals.lines_total} counted, {totals.lines_different} differ` |
| stock/stock.jsx:511 | `{totals.difference_value != null && ` · worth ${formatMoney(totals.difference_value, currency)} at cost`}` | `{totals.difference_value != null && `, worth ${formatMoney(totals.difference_value, currency)} at cost`}` |
| suppliers/suppliers.jsx:214 | `<p className="text-sm text-muted-foreground">{[supplier.phone, supplier.address].filter(Boolean).join(" · ")}</p>` | `<p className="text-sm text-muted-foreground">{[supplier.phone, supplier.address].filter(Boolean).join(", ")}</p>` |
| suppliers/suppliers.jsx:238 | `{e.method && ` · ${PAYMENT_METHODS.find((m) => m.value === e.method)?.label ?? e.method}`}` | `{e.method && `, ${PAYMENT_METHODS.find((m) => m.value === e.method)?.label ?? e.method}`}` |
| suppliers/suppliers.jsx:239 | `{e.reference && <span className="text-muted-foreground"> · {e.reference}</span>}` | `{e.reference && <span className="text-muted-foreground">, {e.reference}</span>}` |
| suppliers/suppliers.jsx:240 | `<div className="text-xs text-muted-foreground">by {e.recorded_by}{e.note ? ` · ${e.note}` : ""}</div>` | `<div className="text-xs text-muted-foreground">by {e.recorded_by}{e.note ? `, ${e.note}` : ""}</div>` |
| sync/needs-attention.jsx:129 | `{about.amount && ` · ${about.amount}`}` | `{about.amount && `, ${about.amount}`}` |

## Other wording

| Where | Before | After |
|---|---|---|
| checkout.jsx, phone total bar | `Total · 3 items` | `Total, 3 items` |
| checkout.jsx, discount line | `Discounts GHS 2.00 · your limit 10%` | `Discounts GHS 2.00, your limit 10%` |
| report-logic.js, chart labels | `P0 · Large` | `P0, Large` |
| shifts.jsx, difference not known yet | `—` | `not worked out yet` |
| roles.jsx, powerful permission | `⚠ text` | warning-triangle icon + text |
| getting-started.jsx, done step | `✓` | check icon |
| settings.jsx, device checks | `✓ ✗ ?` | check / cross / question icons |
