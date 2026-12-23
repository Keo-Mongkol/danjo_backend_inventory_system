from django.db import transaction
from django.db.models.deletion import ProtectedError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsManager, IsManagerOrReadOnly

from .filters import ProductFilter
from .models import Category, InventoryTransaction, Product, StoreSettings
from .serializers import (
    CategorySerializer,
    InventoryTransactionSerializer,
    ProductDetailSerializer,
    ProductSerializer,
    StockAdjustmentResponseSerializer,
    StockAdjustmentSerializer,
    StoreSettingsSerializer,
)


class StoreSettingsView(APIView):
    permission_classes = [IsManagerOrReadOnly]
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    @extend_schema(responses=StoreSettingsSerializer)
    def get(self, request):
        return Response(
            StoreSettingsSerializer(StoreSettings.get_solo(), context={"request": request}).data
        )

    @extend_schema(request=StoreSettingsSerializer, responses=StoreSettingsSerializer)
    def patch(self, request):
        settings_obj = StoreSettings.get_solo()
        serializer = StoreSettingsSerializer(
            settings_obj, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    permission_classes = [IsManagerOrReadOnly]
    search_fields = ["name"]
    pagination_class = None  # Small tree; return full list for POS tabs & dropdowns

    def get_queryset(self):
        qs = Category.objects.select_related("parent").prefetch_related("subcategories")
        if self.action == "list" and self.request.query_params.get("flat") != "true":
            return qs.filter(parent__isnull=True)
        return qs

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="flat",
                type=bool,
                description="Set true to return a flat list instead of a parent > subcategory tree.",
            )
        ]
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": "Cannot delete a category that still has products assigned."},
                status=status.HTTP_400_BAD_REQUEST,
            )


class ProductViewSet(viewsets.ModelViewSet):
    permission_classes = [IsManagerOrReadOnly]
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    filterset_class = ProductFilter
    search_fields = ["name", "sku", "barcode", "volume", "skin_type"]
    ordering_fields = ["name", "selling_price", "stock_qty", "created_at"]

    def get_queryset(self):
        qs = Product.objects.select_related("category", "category__parent")
        # Default to active products unless explicitly filtering by is_active or include_inactive=true
        if (
            self.action == "list"
            and "is_active" not in self.request.query_params
            and self.request.query_params.get("include_inactive") != "true"
        ):
            qs = qs.filter(is_active=True)
        return qs

    def get_serializer_class(self):
        if self.action == "retrieve":
            return ProductDetailSerializer
        if self.action == "adjust_stock":
            return StockAdjustmentSerializer
        return ProductSerializer

    @transaction.atomic
    def perform_create(self, serializer):
        product = serializer.save()
        if product.stock_qty > 0:
            InventoryTransaction.objects.create(
                product=product,
                transaction_type=InventoryTransaction.TransactionType.STOCK_IN,
                quantity_change=product.stock_qty,
                stock_after=product.stock_qty,
                reason=InventoryTransaction.Reason.INITIAL_STOCK,
                note="Initial stock on product creation",
                created_by=self.request.user,
            )

    def destroy(self, request, *args, **kwargs):
        """Soft-delete product so historical orders and receipts remain intact."""
        product = self.get_object()
        product.is_active = False
        product.save(update_fields=["is_active", "updated_at"])
        return Response(
            {
                "detail": f"Product '{product.name}' has been archived.",
                "product": ProductSerializer(product, context={"request": request}).data,
            },
            status=status.HTTP_200_OK,
        )

    @extend_schema(responses=ProductSerializer)
    @action(detail=False, methods=["get"], url_path=r"barcode/(?P<code>[^/.]+)")
    def by_barcode(self, request, code=None):
        product = (
            Product.objects.select_related("category", "category__parent")
            .filter(barcode=code, is_active=True)
            .first()
        )
        if product is None:
            return Response(
                {"detail": f"No active product found for barcode '{code}'."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ProductSerializer(product, context={"request": request}).data)

    @extend_schema(
        request=StockAdjustmentSerializer,
        responses={200: StockAdjustmentResponseSerializer},
    )
    @action(detail=True, methods=["post"], url_path="stock", permission_classes=[IsManager])
    def adjust_stock(self, request, pk=None):
        serializer = StockAdjustmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            product = (
                Product.objects.select_for_update()
                .select_related("category", "category__parent")
                .filter(pk=pk)
                .first()
            )
            if product is None:
                return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)

            tx_type = data["transaction_type"]
            qty = data["quantity"]
            if tx_type == InventoryTransaction.TransactionType.STOCK_IN:
                delta = qty
            elif tx_type == InventoryTransaction.TransactionType.STOCK_OUT:
                delta = -qty
            else:
                delta = qty

            new_stock = product.stock_qty + delta
            if new_stock < 0:
                return Response(
                    {
                        "detail": f"Insufficient stock. Current stock is {product.stock_qty}, cannot apply change of {delta}."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            product.stock_qty = new_stock
            product.save(update_fields=["stock_qty", "updated_at"])

            tx = InventoryTransaction.objects.create(
                product=product,
                transaction_type=tx_type,
                quantity_change=delta,
                stock_after=new_stock,
                reason=data["reason"],
                note=data["note"],
                reference_id=data["reference_id"],
                created_by=request.user,
            )

        return Response(
            {
                "product": ProductSerializer(product, context={"request": request}).data,
                "transaction": InventoryTransactionSerializer(tx).data,
            },
            status=status.HTTP_200_OK,
        )
