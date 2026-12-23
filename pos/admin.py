from django.contrib import admin

from .models import Order, OrderItem, Payment, Return, ReturnItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("line_total", "discount_amount")


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0
    readonly_fields = ("paid_at",)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        "order_number",
        "receipt_number",
        "cashier",
        "status",
        "subtotal",
        "discount_amount",
        "tax_amount",
        "grand_total",
        "created_at",
    )
    list_filter = ("status", "created_at", "cashier")
    search_fields = ("order_number", "receipt_number", "customer_name", "customer_email")
    inlines = [OrderItemInline, PaymentInline]
    readonly_fields = ("created_at", "updated_at")


class ReturnItemInline(admin.TabularInline):
    model = ReturnItem
    extra = 0


@admin.register(Return)
class ReturnAdmin(admin.ModelAdmin):
    list_display = (
        "return_number",
        "order",
        "processed_by",
        "total_refund",
        "refund_method",
        "created_at",
    )
    list_filter = ("refund_method", "created_at")
    search_fields = ("return_number", "order__order_number", "order__receipt_number")
    inlines = [ReturnItemInline]
    readonly_fields = ("created_at",)
