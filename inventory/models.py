from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class StoreSettings(models.Model):
    store_name = models.CharField(max_length=150, default="Lumiere Skincare Flagship")
    brand_name = models.CharField(max_length=100, default="Lumiere Derm")
    address = models.TextField(blank=True, default="123 Skincare Ave, Suite 100")
    phone = models.CharField(max_length=40, blank=True, default="+1-555-0100")
    email = models.EmailField(blank=True, default="store@lumierederm.local")
    tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("7.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
        help_text="Default VAT / sales tax percentage (e.g., 7.00 for 7%).",
    )
    currency = models.CharField(max_length=10, default="USD")
    logo = models.ImageField(upload_to="store/", blank=True, null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Store Settings"
        verbose_name_plural = "Store Settings"

    def __str__(self) -> str:
        return f"{self.store_name} ({self.brand_name})"

    @classmethod
    def get_solo(cls) -> "StoreSettings":
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create()
        return obj


class Category(models.Model):
    name = models.CharField(max_length=100)
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="subcategories",
    )
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "Categories"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["name", "parent"],
                name="unique_category_name_per_parent",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=models.Q(parent__isnull=True),
                name="unique_root_category_name",
            ),
        ]

    def __str__(self) -> str:
        if self.parent_id:
            return f"{self.parent.name} > {self.name}"
        return self.name


class Product(models.Model):
    class StockStatus(models.TextChoices):
        IN_STOCK = "IN_STOCK", "In Stock"
        LOW_STOCK = "LOW_STOCK", "Low Stock"
        OUT_OF_STOCK = "OUT_OF_STOCK", "Out of Stock"

    sku = models.CharField(max_length=64, unique=True, db_index=True)
    barcode = models.CharField(max_length=64, unique=True, db_index=True)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="products/", blank=True, null=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
    )
    brand_name = models.CharField(max_length=100, default="Lumiere Derm")
    volume = models.CharField(
        max_length=50,
        blank=True,
        help_text="Package size / volume, e.g., 30ml, 236ml, 50g.",
    )
    skin_type = models.CharField(
        max_length=100,
        blank=True,
        help_text="Optional target skin type, e.g., All Skin, Oily, Dry, Sensitive.",
    )
    cost_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    selling_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    stock_qty = models.IntegerField(default=0, validators=[MinValueValidator(0)])
    low_stock_threshold = models.PositiveIntegerField(default=10)
    is_taxable = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    @property
    def stock_status(self) -> str:
        if self.stock_qty <= 0:
            return self.StockStatus.OUT_OF_STOCK
        if self.stock_qty <= self.low_stock_threshold:
            return self.StockStatus.LOW_STOCK
        return self.StockStatus.IN_STOCK

    def __str__(self) -> str:
        vol = f" ({self.volume})" if self.volume else ""
        return f"{self.name}{vol} [{self.sku}]"


class InventoryTransaction(models.Model):
    class TransactionType(models.TextChoices):
        STOCK_IN = "STOCK_IN", "Stock In"
        STOCK_OUT = "STOCK_OUT", "Stock Out"
        SALE = "SALE", "Sale"
        RETURN_RESTOCK = "RETURN_RESTOCK", "Return (Restocked)"
        RETURN_DAMAGED = "RETURN_DAMAGED", "Return (Damaged / Write-off)"
        ADJUSTMENT = "ADJUSTMENT", "Manual Adjustment"

    class Reason(models.TextChoices):
        INITIAL_STOCK = "INITIAL_STOCK", "Initial Stock"
        RESTOCK = "RESTOCK", "Restock"
        SALE = "SALE", "POS Sale"
        DAMAGE = "DAMAGE", "Damage"
        SHRINKAGE = "SHRINKAGE", "Shrinkage / Lost"
        EXPIRED = "EXPIRED", "Expired"
        COUNT_CORRECTION = "COUNT_CORRECTION", "Stock Count Correction"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Customer Return"
        OTHER = "OTHER", "Other"

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="inventory_transactions",
    )
    transaction_type = models.CharField(max_length=24, choices=TransactionType.choices)
    quantity_change = models.IntegerField(
        help_text="Positive for stock added, negative for stock deducted, 0 for non-restocked damaged returns."
    )
    stock_after = models.IntegerField(default=0)
    reason = models.CharField(
        max_length=32,
        choices=Reason.choices,
        default=Reason.OTHER,
    )
    note = models.TextField(blank=True)
    reference_id = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        help_text="Related Order Number, Return Number, or Supplier PO.",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inventory_transactions",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        sign = "+" if self.quantity_change > 0 else ""
        return f"{self.product.sku} {self.transaction_type} ({sign}{self.quantity_change})"
