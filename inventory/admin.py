from django.contrib import admin

from .models import Category, InventoryTransaction, Product, StoreSettings


@admin.register(StoreSettings)
class StoreSettingsAdmin(admin.ModelAdmin):
    list_display = ("store_name", "brand_name", "tax_rate", "currency", "phone", "updated_at")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "created_at")
    list_filter = ("parent",)
    search_fields = ("name",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "sku",
        "barcode",
        "name",
        "volume",
        "category",
        "brand_name",
        "selling_price",
        "stock_qty",
        "stock_status",
        "is_active",
    )
    list_filter = ("is_active", "category", "brand_name")
    search_fields = ("sku", "barcode", "name")


@admin.register(InventoryTransaction)
class InventoryTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "product",
        "transaction_type",
        "quantity_change",
        "stock_after",
        "reason",
        "reference_id",
        "created_by",
    )
    list_filter = ("transaction_type", "reason", "created_at")
    search_fields = ("product__sku", "product__name", "reference_id", "note")
    readonly_fields = ("created_at",)
