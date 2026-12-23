from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from inventory.models import Category, InventoryTransaction, Product, StoreSettings

User = get_user_model()

# ---------------------------------------------------------------------------
# Brand-agnostic seed defaults — edit these or pass --brand / --store-name
# once your team finalizes the single skincare brand.
# ---------------------------------------------------------------------------
DEFAULT_BRAND_NAME = "Lumiere Derm"
DEFAULT_STORE_NAME = "Lumiere Derm Flagship Store"

CATEGORY_TREE = {
    "Cleansers": [
        "Foaming Cleanser",
        "Hydrating Cleanser",
        "Cleansing Oil",
        "Micellar Water",
    ],
    "Toners & Essences": [
        "Hydrating Toner",
        "Exfoliating Toner",
    ],
    "Serums & Treatments": [
        "Vitamin C Serum",
        "Retinol Serum",
        "Hyaluronic Acid",
        "Acne & Blemish",
    ],
    "Moisturizers": [
        "Daily Lotion",
        "Gel Moisturizer",
        "Night Cream",
        "Eye Cream",
    ],
    "Sun Protection": [
        "Daily SPF Lotion",
        "Mineral Sunscreen",
    ],
    "Masks & Body Care": [
        "Clay Mask",
        "Sheet Mask",
        "Body Cream",
    ],
}

SAMPLE_PRODUCTS = [
    # Cleansers
    {
        "sku": "SKN-CLN-001",
        "barcode": "8801000000011",
        "name": "Gentle Foaming Facial Cleanser",
        "category": ("Cleansers", "Foaming Cleanser"),
        "volume": "236ml",
        "skin_type": "Normal to Oily",
        "cost_price": Decimal("8.50"),
        "selling_price": Decimal("16.00"),
        "stock_qty": 45,
        "low_stock_threshold": 10,
        "description": "Soap-free foaming gel that removes excess oil without disrupting the skin barrier.",
    },
    {
        "sku": "SKN-CLN-002",
        "barcode": "8801000000028",
        "name": "Gentle Foaming Facial Cleanser (Value Size)",
        "category": ("Cleansers", "Foaming Cleanser"),
        "volume": "473ml",
        "skin_type": "Normal to Oily",
        "cost_price": Decimal("13.00"),
        "selling_price": Decimal("24.50"),
        "stock_qty": 22,
        "low_stock_threshold": 8,
        "description": "Value pump bottle of our daily barrier-friendly foaming cleanser.",
    },
    {
        "sku": "SKN-CLN-003",
        "barcode": "8801000000035",
        "name": "Ceramide Hydrating Cream Cleanser",
        "category": ("Cleansers", "Hydrating Cleanser"),
        "volume": "236ml",
        "skin_type": "Normal to Dry",
        "cost_price": Decimal("8.20"),
        "selling_price": Decimal("15.50"),
        "stock_qty": 38,
        "low_stock_threshold": 10,
        "description": "Non-foaming hydrating lotion cleanser enriched with ceramides and hyaluronic acid.",
    },
    {
        "sku": "SKN-CLN-004",
        "barcode": "8801000000042",
        "name": "Squalane Melt Cleansing Oil",
        "category": ("Cleansers", "Cleansing Oil"),
        "volume": "200ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("10.50"),
        "selling_price": Decimal("21.00"),
        "stock_qty": 18,
        "low_stock_threshold": 8,
        "description": "Lightweight botanical oil that dissolves waterproof sunscreen and makeup.",
    },
    {
        "sku": "SKN-CLN-005",
        "barcode": "8801000000059",
        "name": "Soothing Micellar Cleansing Water",
        "category": ("Cleansers", "Micellar Water"),
        "volume": "295ml",
        "skin_type": "Sensitive",
        "cost_price": Decimal("6.50"),
        "selling_price": Decimal("13.00"),
        "stock_qty": 30,
        "low_stock_threshold": 10,
        "description": "No-rinse ultra-gentle micellar water with niacinamide.",
    },
    # Toners & Essences
    {
        "sku": "SKN-TON-001",
        "barcode": "8801000000066",
        "name": "Barrier Balance Hydrating Toner",
        "category": ("Toners & Essences", "Hydrating Toner"),
        "volume": "200ml",
        "skin_type": "Dry / Sensitive",
        "cost_price": Decimal("9.00"),
        "selling_price": Decimal("18.00"),
        "stock_qty": 26,
        "low_stock_threshold": 8,
        "description": "Alcohol-free pH-balanced toner that calms and preps skin for serums.",
    },
    {
        "sku": "SKN-TON-002",
        "barcode": "8801000000073",
        "name": "2% BHA Clarifying Exfoliating Toner",
        "category": ("Toners & Essences", "Exfoliating Toner"),
        "volume": "150ml",
        "skin_type": "Oily / Acne-Prone",
        "cost_price": Decimal("11.00"),
        "selling_price": Decimal("22.50"),
        "stock_qty": 6,  # Low stock sample
        "low_stock_threshold": 10,
        "description": "Salicylic acid leave-on exfoliant to unclog pores and smooth skin texture.",
    },
    # Serums & Treatments
    {
        "sku": "SKN-SRM-001",
        "barcode": "8801000000080",
        "name": "15% Pure Vitamin C Radiance Serum",
        "category": ("Serums & Treatments", "Vitamin C Serum"),
        "volume": "30ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("14.50"),
        "selling_price": Decimal("29.00"),
        "stock_qty": 34,
        "low_stock_threshold": 10,
        "description": "Antioxidant brightening serum with L-ascorbic acid and vitamin E.",
    },
    {
        "sku": "SKN-SRM-002",
        "barcode": "8801000000097",
        "name": "Encapsulated Retinol Resurfacing Serum",
        "category": ("Serums & Treatments", "Retinol Serum"),
        "volume": "30ml",
        "skin_type": "Normal / Combination",
        "cost_price": Decimal("13.50"),
        "selling_price": Decimal("27.00"),
        "stock_qty": 5,  # Low stock sample
        "low_stock_threshold": 8,
        "description": "Time-released retinol serum formulated to refine pores and fine lines.",
    },
    {
        "sku": "SKN-SRM-003",
        "barcode": "8801000000103",
        "name": "Multi-Weight Hyaluronic Acid B5 Serum",
        "category": ("Serums & Treatments", "Hyaluronic Acid"),
        "volume": "30ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("11.50"),
        "selling_price": Decimal("23.00"),
        "stock_qty": 40,
        "low_stock_threshold": 10,
        "description": "Deep plumping hydration serum with panthenol and 3 molecular weights of HA.",
    },
    {
        "sku": "SKN-SRM-004",
        "barcode": "8801000000110",
        "name": "Blemish Control Rapid Spot Gel",
        "category": ("Serums & Treatments", "Acne & Blemish"),
        "volume": "40ml",
        "skin_type": "Acne-Prone",
        "cost_price": Decimal("9.50"),
        "selling_price": Decimal("19.00"),
        "stock_qty": 0,  # Out of stock sample for POS testing
        "low_stock_threshold": 8,
        "description": "Targeted AHA/BHA gel treatment that visibly reduces blemishes overnight.",
    },
    # Moisturizers
    {
        "sku": "SKN-MST-001",
        "barcode": "8801000000127",
        "name": "Daily Ceramide Moisturizing Lotion",
        "category": ("Moisturizers", "Daily Lotion"),
        "volume": "236ml",
        "skin_type": "Normal to Dry",
        "cost_price": Decimal("9.00"),
        "selling_price": Decimal("17.50"),
        "stock_qty": 50,
        "low_stock_threshold": 12,
        "description": "Lightweight non-comedogenic lotion providing 24-hour barrier hydration.",
    },
    {
        "sku": "SKN-MST-002",
        "barcode": "8801000000134",
        "name": "Oil-Control Cloud Gel Moisturizer",
        "category": ("Moisturizers", "Gel Moisturizer"),
        "volume": "52ml",
        "skin_type": "Oily / Combination",
        "cost_price": Decimal("10.00"),
        "selling_price": Decimal("20.00"),
        "stock_qty": 28,
        "low_stock_threshold": 10,
        "description": "Breathable water-gel cream with niacinamide for a shine-free finish.",
    },
    {
        "sku": "SKN-MST-003",
        "barcode": "8801000000141",
        "name": "Peptide Barrier Repair Night Cream",
        "category": ("Moisturizers", "Night Cream"),
        "volume": "50ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("12.50"),
        "selling_price": Decimal("25.00"),
        "stock_qty": 19,
        "low_stock_threshold": 8,
        "description": "Rich overnight recovery cream with peptides and ceramide complex.",
    },
    {
        "sku": "SKN-MST-004",
        "barcode": "8801000000158",
        "name": "Caffeine & Ceramide Eye Repair Cream",
        "category": ("Moisturizers", "Eye Cream"),
        "volume": "15ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("9.50"),
        "selling_price": Decimal("18.50"),
        "stock_qty": 7,  # Low stock sample
        "low_stock_threshold": 10,
        "description": "Ophthalmologist-tested eye cream targeting puffiness and dark circles.",
    },
    # Sun Protection
    {
        "sku": "SKN-SPF-001",
        "barcode": "8801000000165",
        "name": "Invisible Fluid Daily Sunscreen SPF 50+",
        "category": ("Sun Protection", "Daily SPF Lotion"),
        "volume": "50ml",
        "skin_type": "All Skin Types",
        "cost_price": Decimal("11.00"),
        "selling_price": Decimal("22.00"),
        "stock_qty": 42,
        "low_stock_threshold": 12,
        "description": "Broad-spectrum UVA/UVB sunscreen with zero white cast.",
    },
    {
        "sku": "SKN-SPF-002",
        "barcode": "8801000000172",
        "name": "Sheer Zinc Mineral Sunscreen SPF 50",
        "category": ("Sun Protection", "Mineral Sunscreen"),
        "volume": "75ml",
        "skin_type": "Sensitive",
        "cost_price": Decimal("10.50"),
        "selling_price": Decimal("21.00"),
        "stock_qty": 24,
        "low_stock_threshold": 8,
        "description": "100% mineral zinc oxide filter gentle enough for reactive skin.",
    },
    # Masks & Body Care
    {
        "sku": "SKN-MSK-001",
        "barcode": "8801000000189",
        "name": "Kaolin Pore Purifying Clay Mask",
        "category": ("Masks & Body Care", "Clay Mask"),
        "volume": "100ml",
        "skin_type": "Oily / Combination",
        "cost_price": Decimal("8.80"),
        "selling_price": Decimal("17.50"),
        "stock_qty": 21,
        "low_stock_threshold": 8,
        "description": "Creamy non-drying kaolin clay mask that absorbs excess sebum.",
    },
    {
        "sku": "SKN-MSK-002",
        "barcode": "8801000000196",
        "name": "Intensive Ceramide Barrier Body Cream",
        "category": ("Masks & Body Care", "Body Cream"),
        "volume": "340g",
        "skin_type": "Dry / Very Dry",
        "cost_price": Decimal("10.00"),
        "selling_price": Decimal("19.50"),
        "stock_qty": 32,
        "low_stock_threshold": 10,
        "description": "Fragrance-free rich tub cream for lasting head-to-toe moisture.",
    },
]


class Command(BaseCommand):
    help = "Seed default staff accounts, store settings, skincare categories, and sample products."

    def add_arguments(self, parser):
        parser.add_argument(
            "--brand",
            type=str,
            default=DEFAULT_BRAND_NAME,
            help="Single skincare brand name to apply to StoreSettings and seeded products.",
        )
        parser.add_argument(
            "--store-name",
            type=str,
            default=DEFAULT_STORE_NAME,
            help="Store display name for StoreSettings and receipts.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        brand_name = options["brand"].strip() or DEFAULT_BRAND_NAME
        store_name = options["store_name"].strip() or DEFAULT_STORE_NAME

        # 1. Store Settings
        settings_obj = StoreSettings.objects.first()
        if settings_obj is None:
            settings_obj = StoreSettings.objects.create(
                store_name=store_name,
                brand_name=brand_name,
                address="123 Skincare Ave, Suite 100",
                phone="+1-555-0100",
                email="store@skincarepos.local",
                tax_rate=Decimal("7.00"),
                currency="USD",
            )
            self.stdout.write(self.style.SUCCESS(f"Created StoreSettings: {settings_obj}"))
        else:
            settings_obj.store_name = store_name
            settings_obj.brand_name = brand_name
            settings_obj.save(update_fields=["store_name", "brand_name", "updated_at"])
            self.stdout.write(f"Updated StoreSettings: {settings_obj}")

        # 2. Default Staff Accounts (Manager & Cashier)
        manager, created = User.objects.get_or_create(
            username="manager",
            defaults={
                "email": "manager@skincarepos.local",
                "full_name": "Store Manager",
                "phone": "+1-555-0101",
                "role": User.Role.MANAGER,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if created:
            manager.set_password("Manager123!")
            manager.save()
            self.stdout.write(self.style.SUCCESS("Created Manager user: manager / Manager123!"))

        cashier, created = User.objects.get_or_create(
            username="cashier",
            defaults={
                "email": "cashier@skincarepos.local",
                "full_name": "Front Desk Cashier",
                "phone": "+1-555-0102",
                "role": User.Role.CASHIER,
            },
        )
        if created:
            cashier.set_password("Cashier123!")
            cashier.save()
            self.stdout.write(self.style.SUCCESS("Created Cashier user: cashier / Cashier123!"))

        # 3. Categories & Subcategories
        subcategory_map = {}
        cat_created = 0
        for parent_name, children in CATEGORY_TREE.items():
            parent_obj, p_created = Category.objects.get_or_create(
                name=parent_name,
                parent=None,
            )
            if p_created:
                cat_created += 1
            for child_name in children:
                child_obj, c_created = Category.objects.get_or_create(
                    name=child_name,
                    parent=parent_obj,
                )
                if c_created:
                    cat_created += 1
                subcategory_map[(parent_name, child_name)] = child_obj

        self.stdout.write(
            self.style.SUCCESS(
                f"Categories ready: {Category.objects.count()} total ({cat_created} newly created)."
            )
        )

        # 4. Skincare Products + Initial Stock Audit Transactions
        prod_created = 0
        for item in SAMPLE_PRODUCTS:
            category = subcategory_map[item["category"]]
            product, p_created = Product.objects.get_or_create(
                sku=item["sku"],
                defaults={
                    "barcode": item["barcode"],
                    "name": item["name"],
                    "description": item["description"],
                    "category": category,
                    "brand_name": brand_name,
                    "volume": item["volume"],
                    "skin_type": item["skin_type"],
                    "cost_price": item["cost_price"],
                    "selling_price": item["selling_price"],
                    "stock_qty": item["stock_qty"],
                    "low_stock_threshold": item["low_stock_threshold"],
                    "is_active": True,
                },
            )
            if p_created:
                prod_created += 1
                if product.stock_qty > 0:
                    InventoryTransaction.objects.create(
                        product=product,
                        transaction_type=InventoryTransaction.TransactionType.STOCK_IN,
                        quantity_change=product.stock_qty,
                        stock_after=product.stock_qty,
                        reason=InventoryTransaction.Reason.INITIAL_STOCK,
                        note="Initial seeded inventory",
                        created_by=manager,
                    )
            elif product.brand_name != brand_name:
                product.brand_name = brand_name
                product.save(update_fields=["brand_name", "updated_at"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Products ready: {Product.objects.count()} total ({prod_created} newly created) under brand '{brand_name}'."
            )
        )
