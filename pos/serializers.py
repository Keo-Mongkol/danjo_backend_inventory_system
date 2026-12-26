from decimal import Decimal

from rest_framework import serializers

from inventory.serializers import StoreSettingsSerializer

from .models import DiscountType, Order, OrderItem, Payment, PaymentMethod, Return, ReturnItem


class CartItemInputSerializer(serializers.Serializer):
    product_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1)
    discount_type = serializers.ChoiceField(
        choices=DiscountType.choices, default=DiscountType.NONE
    )
    discount_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), min_value=Decimal("0.00")
    )


class PaymentInputSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=PaymentMethod.choices)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))
    amount_received = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.00"),
    )
    reference_code = serializers.CharField(required=False, allow_blank=True, default="")


class HoldOrderInputSerializer(serializers.Serializer):
    held_order_id = serializers.IntegerField(required=False, allow_null=True)
    items = CartItemInputSerializer(many=True, allow_empty=False)
    discount_type = serializers.ChoiceField(
        choices=DiscountType.choices, default=DiscountType.NONE
    )
    discount_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00"), min_value=Decimal("0.00")
    )
    customer_name = serializers.CharField(required=False, allow_blank=True, default="Walk-in Customer")
    customer_email = serializers.EmailField(required=False, allow_blank=True, default="")
    customer_phone = serializers.CharField(required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class CheckoutInputSerializer(serializers.Serializer):
    held_order_id = serializers.IntegerField(required=False, allow_null=True)
    items = CartItemInputSerializer(many=True, required=False)
    discount_type = serializers.ChoiceField(choices=DiscountType.choices, required=False)
    discount_value = serializers.DecimalField(
        max_digits=12, decimal_places=2, required=False, min_value=Decimal("0.00")
    )
    payments = PaymentInputSerializer(many=True, default=list)
    customer_name = serializers.CharField(required=False, allow_blank=True)
    customer_email = serializers.EmailField(required=False, allow_blank=True)
    customer_phone = serializers.CharField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class CancelOrderInputSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class EmailReceiptInputSerializer(serializers.Serializer):
    email = serializers.EmailField(required=False, allow_blank=True)


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = [
            "id",
            "product",
            "product_name",
            "sku_snapshot",
            "quantity",
            "unit_price",
            "discount_type",
            "discount_value",
            "discount_amount",
            "line_total",
        ]


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            "id",
            "method",
            "amount",
            "amount_received",
            "change_due",
            "reference_code",
            "paid_at",
        ]


class OrderListSerializer(serializers.ModelSerializer):
    cashier_name = serializers.CharField(source="cashier.full_name", read_only=True)
    item_count = serializers.SerializerMethodField()
    payment_methods = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "receipt_number",
            "cashier",
            "cashier_name",
            "status",
            "item_count",
            "payment_methods",
            "subtotal",
            "discount_amount",
            "tax_amount",
            "grand_total",
            "customer_name",
            "created_at",
            "completed_at",
        ]

    def get_item_count(self, obj) -> int:
        return sum(it.quantity for it in obj.items.all())

    def get_payment_methods(self, obj) -> list[str]:
        return [p.method for p in obj.payments.all()]


class OrderDetailSerializer(OrderListSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    total_received = serializers.SerializerMethodField()
    total_change = serializers.SerializerMethodField()

    class Meta(OrderListSerializer.Meta):
        fields = OrderListSerializer.Meta.fields + [
            "discount_type",
            "discount_value",
            "tax_rate",
            "customer_email",
            "customer_phone",
            "notes",
            "items",
            "payments",
            "total_received",
            "total_change",
        ]

    def get_total_received(self, obj) -> str:
        return f"{sum((p.amount_received for p in obj.payments.all()), Decimal('0.00')):.2f}"

    def get_total_change(self, obj) -> str:
        return f"{sum((p.change_due for p in obj.payments.all()), Decimal('0.00')):.2f}"


class ReceiptSerializer(serializers.Serializer):
    store = StoreSettingsSerializer()
    order = OrderDetailSerializer()


class ReturnableItemSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField()
    product_id = serializers.IntegerField()
    product_name = serializers.CharField()
    sku_snapshot = serializers.CharField()
    purchased_quantity = serializers.IntegerField()
    already_returned_quantity = serializers.IntegerField()
    returnable_quantity = serializers.IntegerField()
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    refundable_unit_amount = serializers.DecimalField(max_digits=12, decimal_places=2)


class ReceiptReturnLookupSerializer(serializers.Serializer):
    order = OrderListSerializer()
    can_return = serializers.BooleanField()
    items = ReturnableItemSerializer(many=True)


class ReturnItemInputSerializer(serializers.Serializer):
    order_item_id = serializers.IntegerField(min_value=1)
    quantity = serializers.IntegerField(min_value=1)
    restock = serializers.BooleanField(default=True)


class ReturnCreateInputSerializer(serializers.Serializer):
    receipt_number = serializers.CharField(required=False, allow_blank=True)
    order_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    refund_method = serializers.ChoiceField(
        choices=Return.RefundMethod.choices, default=Return.RefundMethod.CASH
    )
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    items = ReturnItemInputSerializer(many=True, allow_empty=False)


class ReturnItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="order_item.product_name", read_only=True)
    sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = ReturnItem
        fields = [
            "id",
            "order_item",
            "product",
            "product_name",
            "sku",
            "quantity",
            "refund_amount",
            "restock",
        ]


class ReturnSerializer(serializers.ModelSerializer):
    order_number = serializers.CharField(source="order.order_number", read_only=True)
    receipt_number = serializers.CharField(source="order.receipt_number", read_only=True)
    order_status = serializers.CharField(source="order.status", read_only=True)
    processed_by_name = serializers.CharField(source="processed_by.full_name", read_only=True)
    items = ReturnItemSerializer(many=True, read_only=True)

    class Meta:
        model = Return
        fields = [
            "id",
            "return_number",
            "order",
            "order_number",
            "receipt_number",
            "order_status",
            "processed_by",
            "processed_by_name",
            "total_refund",
            "refund_method",
            "reason",
            "items",
            "created_at",
        ]
