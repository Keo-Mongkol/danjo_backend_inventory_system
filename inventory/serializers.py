from rest_framework import serializers

from .models import Category, InventoryTransaction, Product, StoreSettings


class StoreSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = StoreSettings
        fields = [
            "id",
            "store_name",
            "brand_name",
            "address",
            "phone",
            "email",
            "tax_rate",
            "currency",
            "logo",
            "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]


class SubCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "parent", "description"]


class CategorySerializer(serializers.ModelSerializer):
    subcategories = SubCategorySerializer(many=True, read_only=True)

    class Meta:
        model = Category
        fields = ["id", "name", "parent", "description", "subcategories", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_parent(self, parent):
        if parent and self.instance and parent.pk == self.instance.pk:
            raise serializers.ValidationError("A category cannot be its own parent.")
        if parent and parent.parent_id is not None:
            raise serializers.ValidationError("Only 2 levels (Category > Subcategory) are supported.")
        return parent


class InventoryTransactionSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.full_name", read_only=True, default=None)

    class Meta:
        model = InventoryTransaction
        fields = [
            "id",
            "transaction_type",
            "quantity_change",
            "stock_after",
            "reason",
            "note",
            "reference_id",
            "created_by",
            "created_by_name",
            "created_at",
        ]


class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    parent_category_id = serializers.IntegerField(source="category.parent_id", read_only=True)
    parent_category_name = serializers.CharField(
        source="category.parent.name", read_only=True, default=None
    )
    stock_status = serializers.CharField(read_only=True)
    brand_name = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "barcode",
            "name",
            "description",
            "image",
            "category",
            "category_name",
            "parent_category_id",
            "parent_category_name",
            "brand_name",
            "volume",
            "skin_type",
            "cost_price",
            "selling_price",
            "stock_qty",
            "low_stock_threshold",
            "stock_status",
            "is_taxable",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "stock_status", "created_at", "updated_at"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        # Hide cost_price from non-managers
        if request and request.user.is_authenticated and not request.user.is_manager:
            data.pop("cost_price", None)
        return data

    def create(self, validated_data):
        if not validated_data.get("brand_name"):
            validated_data["brand_name"] = StoreSettings.get_solo().brand_name
        return super().create(validated_data)


class ProductDetailSerializer(ProductSerializer):
    recent_transactions = serializers.SerializerMethodField()

    class Meta(ProductSerializer.Meta):
        fields = ProductSerializer.Meta.fields + ["recent_transactions"]

    def get_recent_transactions(self, obj) -> list[dict]:
        qs = obj.inventory_transactions.select_related("created_by")[:20]
        return InventoryTransactionSerializer(qs, many=True).data


class StockAdjustmentSerializer(serializers.Serializer):
    ALLOWED_TYPES = (
        InventoryTransaction.TransactionType.STOCK_IN,
        InventoryTransaction.TransactionType.STOCK_OUT,
        InventoryTransaction.TransactionType.ADJUSTMENT,
    )

    transaction_type = serializers.ChoiceField(choices=ALLOWED_TYPES)
    quantity = serializers.IntegerField(
        help_text="Positive for STOCK_IN/STOCK_OUT; non-zero signed delta for ADJUSTMENT."
    )
    reason = serializers.ChoiceField(
        choices=InventoryTransaction.Reason.choices,
        default=InventoryTransaction.Reason.RESTOCK,
    )
    note = serializers.CharField(required=False, allow_blank=True, default="")
    reference_id = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        tx_type = attrs["transaction_type"]
        qty = attrs["quantity"]
        if tx_type in (
            InventoryTransaction.TransactionType.STOCK_IN,
            InventoryTransaction.TransactionType.STOCK_OUT,
        ):
            if qty <= 0:
                raise serializers.ValidationError({"quantity": "Must be a positive integer."})
        elif qty == 0:
            raise serializers.ValidationError({"quantity": "Adjustment delta cannot be 0."})
        return attrs


class StockAdjustmentResponseSerializer(serializers.Serializer):
    product = ProductSerializer()
    transaction = InventoryTransactionSerializer()

