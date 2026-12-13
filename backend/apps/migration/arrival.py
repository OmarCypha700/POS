"""A business arriving on this installation (step 9.2, doc 25 §5.2 and §5.7).

`import_package` brings the whole business, `delta.apply_delta` brings what changed since,
and `finish_move`, run once after the last delta, hands it over: the owner's first password,
the plan, this installation's mode, and the business open for changes. Nothing may be done
in the business here before that, or the source's next changes would collide with it, so
nobody can sign in until then (no password ever moves).
"""

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.access_control.models import ScopeAssignment
from apps.access_control.services import OWNER
from apps.accounts import services as accounts
from apps.accounts.models import DeviceToken, Membership, normalize_email, normalize_phone
from apps.audit import services as audit
from apps.audit.models import AuditChainHead
from apps.labels.models import LabelPrintJob
from apps.organisations.models import Tenant
from apps.payments.models import ProviderAccount
from apps.platform_core.context import tenant_context
from apps.platform_core.errors import ConflictError
from apps.reporting import services as reporting
from apps.subscriptions import licence
from apps.subscriptions import services as subscriptions
from apps.sync import services as sync

from . import report
from .models import Arrival, MoveReport
from .package import PackageError, database_totals


def chain_head(tenant_id, using="default"):
    """(last seq, last hash) of the business's audit trail here."""
    head = AuditChainHead.objects.using(using).filter(tenant_id=tenant_id).first()
    return (head.last_seq, head.last_hash) if head else (0, audit.GENESIS_HASH)


def record_package(manifest, using="default"):
    """Remember that this package was applied here. Call inside the transaction that applied
    it, with the business in scope."""
    tenant_id = manifest["tenant_id"]
    arrival = Arrival.objects.using(using).filter(tenant_id=tenant_id).first()
    if arrival is None:
        arrival = Arrival(tenant_id=tenant_id)
    arrival.packages = [
        *arrival.packages,
        {
            "migration_id": manifest["migration_id"],
            "kind": manifest.get("kind", "full"),
            "change_seq_to": manifest["change_seq_to"],
            "exported_at": manifest["exported_at"],
            "applied_at": timezone.now().isoformat(),
        },
    ]
    arrival.plan_code = manifest.get("plan_in_force") or arrival.plan_code
    arrival.audit_seq, arrival.audit_hash = chain_head(tenant_id, using)
    arrival.save(using=using)
    return arrival


def _owner(identifier):
    """The owner to hand the business to: the only active one, or the one named."""
    found = Membership.objects.select_related("user").filter(
        status=Membership.Status.ACTIVE,
        user__is_active=True,
        pk__in=ScopeAssignment.objects.filter(
            role__template_code=OWNER, role__is_system=True
        ).values("membership_id"),
    )
    owners = list(found.order_by("created_at"))
    if identifier:
        wanted = {normalize_email(identifier), normalize_phone(identifier)} - {None}
        owners = [m for m in owners if {m.user.email, m.user.phone} & wanted]
    if not owners:
        raise PackageError("No active owner was found to hand the business to.")
    if len(owners) > 1:
        names = ", ".join(m.user.email or m.user.phone for m in owners)
        raise PackageError(f"There are several owners; name one with --owner: {names}")
    return owners[0]


def _plan_gaps(plan):
    """What the business already uses that its plan here doesn't include (D9-4: not money,
    so each needs an explanation)."""
    values = subscriptions.entitlements()
    gaps = []
    for key, used in reporting.usage_counts().items():
        allowed = values.get(key, 0)
        if allowed is not None and used > allowed:
            gaps.append(
                report.difference(
                    "plan", key, f"the {plan} plan allows {allowed}", f"{used} in use"
                )
            )
    for feature, used in (
        ("features.labels", LabelPrintJob.objects.exists),
        ("features.payments_gateway", ProviderAccount.objects.exists),
    ):
        if not values.get(feature) and used():
            gaps.append(report.difference("plan", feature, f"not on the {plan} plan", "in use"))
    return gaps


def _record_handover(tenant_id, handover):
    """Add to the newest report what happened after its check."""
    row = (
        MoveReport.objects.filter(tenant_id=tenant_id, side="destination")
        .order_by("-created_at")
        .first()
    )
    if row is None:
        return None
    row.data["handover"] = handover
    row.save(update_fields=["data", "updated_at"])
    return row.data


def finish_move(tenant_id, *, owner=None, plan=None, dry_run=False, explanations=None):
    """Hand an imported business over. Returns a summary and the owner's first password,
    which is shown this once and kept nowhere. Running it again replaces the password only
    while the owner has not set their own."""
    with tenant_context(tenant_id), transaction.atomic():
        arrival = Arrival.objects.select_for_update().filter(tenant_id=tenant_id).first()
        if arrival is None:
            raise PackageError("This business was not imported here.")
        membership = _owner(owner)
        user = membership.user
        first_time = arrival.finished_at is None
        if not first_time and not user.must_change_password:
            raise PackageError(
                "The move is finished and the owner has set their own password. Nothing changed."
            )
        tenant = Tenant.objects.select_for_update().get(pk=tenant_id)
        if first_time and tenant.status != Tenant.Status.WRITE_FROZEN:
            # Changes made at the source after an unfrozen export would be lost.
            raise PackageError(
                "The last package was not taken from a frozen business: freeze it at the "
                "source, then export and apply a final delta."
            )
        tenant.deployment_mode = settings.DEPLOYMENT_MODE
        if tenant.status == Tenant.Status.WRITE_FROZEN:
            tenant.status = Tenant.Status.ACTIVE  # it was frozen for the move, at the source
        tenant.save(update_fields=["deployment_mode", "status", "updated_at"])
        # What the tills sent while the business was frozen (step 9.3).
        held, held_refused = sync.apply_held()
        # After the held events: they are applied as sent by these devices.
        retired = accounts.retire_browser_devices() if first_time else 0
        plan_set = _set_plan(plan or (arrival.plan_code if first_time else None), asked=bool(plan))
        unexplained, notes = [], []
        if first_time:
            unexplained, notes = report.judge(_plan_gaps(plan_set), explanations)
            if unexplained and not dry_run:
                raise PackageError(
                    "The plan here lacks something the business uses. Explain each with "
                    "--explanations, or choose another --plan.",
                    unexplained,
                )

        password = accounts.first_password()
        user.set_password(password)
        user.must_change_password = True
        user.failed_sign_ins, user.paused_until = 0, None
        user.save(
            update_fields=[
                "password",
                "must_change_password",
                "failed_sign_ins",
                "paused_until",
                "updated_at",
            ]
        )
        DeviceToken.objects.filter(membership__user=user, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
        data = None
        if first_time:
            data = _record_handover(
                tenant_id,
                {
                    "at": timezone.now().isoformat(),
                    "plan": plan_set,
                    "held": held,
                    "held_added": held.get("accepted", 0),
                    "held_refused": len(held_refused),
                    "browser_devices_retired": retired,
                    "sales_after": database_totals(tenant_id)["sales"],
                    "plan_notes": [
                        {
                            "what": f"Plan: {n['key']}",
                            "explanation": n.get("explanation"),
                        }
                        for n in notes
                    ],
                },
            )
        audit.record(
            action="business.arrived" if first_time else "business.first_password_replaced",
            target_type="membership",
            target_id=membership.id,
            after={
                "migration_id": arrival.packages[-1]["migration_id"],
                "plan": plan_set,
                "report": data["package"]["migration_id"] if data else None,
                "explained": [n["id"] for n in notes if "explanation" in n],
                "deployment_mode": tenant.deployment_mode,
                "held_events": held,
                "browser_devices_retired": retired,
            },
        )
        arrival.finished_at = arrival.finished_at or timezone.now()
        arrival.audit_seq, arrival.audit_hash = chain_head(tenant_id)
        arrival.save()
        summary = {
            "tenant_id": str(tenant_id),
            "business": tenant.name,
            "owner": user.email or user.phone,
            "plan": plan_set,
            "status": tenant.status,
            "held": held,
            "held_refused": held_refused,
            "browser_devices_retired": retired,
            "needs_explaining": unexplained,
            "report": data,
            "dry_run": dry_run,
        }
        if dry_run:
            transaction.set_rollback(True)
            return summary
    return {**summary, "password": password}


def _set_plan(code, *, asked):
    """Put the business on `code`, the plan it came with, unless a licence decides this
    installation's plan (only a plan someone asked for is then refused). Returns the plan it
    is on."""
    licensed = licence.current().plan
    if licensed is not None and not asked:
        return licensed
    if not code:
        return subscriptions.current_subscription().plan.code
    try:
        return subscriptions.set_plan(code)
    except ConflictError as exc:
        raise PackageError(exc.detail) from exc
