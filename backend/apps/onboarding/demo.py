"""Demo data: one business with staff in several roles, created through the normal services
so it is audited and permission-checked exactly like real data."""

import secrets

from django.db import transaction

from apps.access_control import services as access
from apps.access_control.models import Role
from apps.accounts.models import Membership, User
from apps.organisations import services as orgs
from apps.organisations.models import Branch, Register
from apps.platform_core.context import tenant_context
from apps.platform_core.ids import uuid7
from apps.subscriptions.models import Plan, TenantSubscription

from . import services as onboarding

OWNER_EMAIL = "owner@demo.test"
BUSINESS_NAME = "Demo Provisions"

# (email, display name, role template, scope type, scope target key)
STAFF = [
    ("manager@demo.test", "Kofi Asante", "general_manager", "business", None),
    ("branch@demo.test", "Efua Boateng", "branch_manager", "branch", "kumasi_branch"),
    ("cashier@demo.test", "Yaw Owusu", "cashier", "register", "main_register"),
    # Step 4.6: receives transfers and counts stock in Kumasi; large stocktake differences
    # go to Efua, the Kumasi branch manager.
    ("stock@demo.test", "Akosua Darko", "stock_clerk", "branch", "kumasi_branch"),
]


DEMO_ADDRESSES = ["Shop 12, Market Road, Accra (demo)", "Stall 4, Central Market, Kumasi (demo)"]
DEMO_FOOTER = "Thank you for shopping with us!"

# A typical Ghanaian provisions shop. Prices and costs are illustrative only.
# (name, unit, price, cost, sku, barcode, stock at Accra, stock at Kumasi, tracks stock)
PRODUCTS = [
    ("Milo 400g", "each", "35.00", "28.50", "MILO-400", "6001001", "24", "18", True),
    ("Peak Milk 160g", "each", "12.50", "10.00", "PEAK-160", "6001002", "40", "30", True),
    ("Sugar 1kg", "each", "18.00", "15.20", "SUG-1KG", "6001003", "15", "20", True),
    ("Bread (sliced)", "each", "12.00", "9.50", "BRD-SL", "6001004", "20", "12", True),
    ("Gino Tomato Paste 70g", "each", "4.50", "3.40", "GINO-70", "6001005", "60", "45", True),
    ("Frytol Oil 1L", "each", "38.00", "31.00", "FRY-1L", "6001006", "12", "10", True),
    ("Indomie Noodles", "each", "4.00", "3.10", "INDO-70", "6001007", "100", "80", True),
    ("Voltic Water 500ml", "each", "3.00", "2.10", "VOL-500", "6001008", "48", "48", True),
    ("Coca-Cola 500ml", "each", "8.00", "6.20", "COKE-500", "6001009", "2", "24", True),
    ("Key Soap", "each", "6.50", "5.00", "KEY-SOAP", "6001010", "30", "25", True),
    ("Rice (loose)", "kg", "14.00", "11.00", "RICE-KG", "6001011", "50.000", "35.500", True),
    ("Phone charging", "each", "2.00", None, "SVC-CHG", None, None, None, False),
]

# Step 4.8: a product sold in sizes, each with its own price, SKU, barcode, cost and stock.
# (size, price, cost, sku, barcode, stock at Accra, stock at Kumasi); the first is the default.
SIZED_PRODUCT = (
    "Fanta",
    [
        ("330ml", "6.00", "4.50", "FANTA-330", "6001012", "24", "24"),
        ("500ml", "8.00", "6.20", "FANTA-500", "6001013", "12", "12"),
    ],
)


# Till buttons, in order (step 3.2). Products not listed here stay uncategorised.
CATEGORIES = {
    "Drinks": ["Milo 400g", "Peak Milk 160g", "Voltic Water 500ml", "Coca-Cola 500ml", "Fanta"],
    "Food": [
        "Sugar 1kg",
        "Bread (sliced)",
        "Gino Tomato Paste 70g",
        "Frytol Oil 1L",
        "Indomie Noodles",
        "Rice (loose)",
    ],
    "Household": ["Key Soap"],
    "Services": ["Phone charging"],
}


def _seed_products(owner, branches):
    from apps.catalogue import services as catalogue
    from apps.inventory import services as inventory

    category_of = {}
    for category_name, product_names in CATEGORIES.items():
        category = catalogue.create_category(actor=owner, name=category_name)
        category_of.update(dict.fromkeys(product_names, category.id))

    for name, unit, price, cost, sku, barcode, accra, kumasi, tracks in PRODUCTS:
        product = catalogue.create_product(
            actor=owner,
            name=name,
            unit=unit,
            price=price,
            cost_price=cost,
            sku=sku,
            barcodes=[barcode] if barcode else [],
            track_stock=tracks,
            category=category_of.get(name),
        )
        if not tracks:
            continue
        variant = catalogue.default_variant(product)
        for branch, quantity in zip(branches, (accra, kumasi), strict=True):
            inventory.set_opening_stock(
                actor=owner, variant=variant, branch=branch, quantity=quantity
            )

    name, sizes = SIZED_PRODUCT
    (first, price, cost, sku, barcode, *_), *others = sizes
    product = catalogue.create_product(
        actor=owner,
        name=name,
        price=price,
        cost_price=cost,
        sku=sku,
        barcodes=[barcode],
        category=category_of.get(name),
    )
    variants = [catalogue.default_variant(product)]
    for size, price, cost, sku, barcode, *_ in others:
        variants.append(
            catalogue.add_variant(
                product,
                actor=owner,
                name=size,
                default_name=first,
                price=price,
                cost_price=cost,
                sku=sku,
                barcodes=[barcode],
            )
        )
    for variant, (*_, accra, kumasi) in zip(variants, sizes, strict=True):
        variant.refresh_from_db()
        for branch, quantity in zip(branches, (accra, kumasi), strict=True):
            inventory.set_opening_stock(
                actor=owner, variant=variant, branch=branch, quantity=quantity
            )


def generate_password():
    return secrets.token_urlsafe(9)  # 12 characters; passes the password validators


def demo_exists():
    return User.objects.filter(email=OWNER_EMAIL).exists()


@transaction.atomic
def seed(password):
    """Create the demo business. Returns the list of (email, role) accounts created."""
    result = onboarding.signup(
        business_name=BUSINESS_NAME,
        owner_name="Ama Mensah",
        email=OWNER_EMAIL,
        password=password,
        device={"installation_id": uuid7(), "platform": "web", "label": "Demo seed"},
    )
    with tenant_context(result["tenant_id"]):
        sub = TenantSubscription.objects.get()
        sub.plan = Plan.objects.get(code="business")
        sub.save(update_fields=["plan", "updated_at"])

        owner = Membership.objects.get(pk=result["membership_id"])
        organisation = orgs.primary_organisation()
        kumasi = orgs.create_branch(
            actor=owner, organisation=organisation, code="KSI", name="Kumasi branch"
        )
        orgs.create_register(actor=owner, branch=kumasi, code="R1", name="Kumasi till")
        targets = {
            "kumasi_branch": kumasi.id,
            "main_register": Register.objects.get(pk=result["register_id"]).id,
        }
        main = Branch.objects.get(pk=result["branch_id"])
        orgs.update_branch(main, actor=owner, name="Accra branch", address=DEMO_ADDRESSES[0])
        orgs.update_branch(kumasi, actor=owner, address=DEMO_ADDRESSES[1])
        # Receipt details (step 3.6). Fictional; no TIN, so no real-looking tax number is shown.
        orgs.update_organisation(
            organisation, actor=owner, phone="030 000 0000", receipt_footer=DEMO_FOOTER
        )
        _seed_products(owner, [main, kumasi])

        accounts = [(OWNER_EMAIL, "Business Owner")]
        for email, name, template, scope_type, target in STAFF:
            role = Role.objects.get(template_code=template)
            access.add_member(
                actor=owner,
                organisation=organisation,
                display_name=name,
                email=email,
                password=password,
                role=role,
                scope_type=scope_type,
                scope_ids=[targets[target]] if target else [],
            )
            accounts.append((email, role.name))
    return accounts
