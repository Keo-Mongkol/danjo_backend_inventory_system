from django.conf import settings
from django.core.mail import send_mail
import django_filters
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.serializers import MessageResponseSerializer
from inventory.models import StoreSettings
from inventory.serializers import StoreSettingsSerializer

from .models import Order, Return
from .serializers import (
    CancelOrderInputSerializer,
    CheckoutInputSerializer,
    EmailReceiptInputSerializer,
    HoldOrderInputSerializer,
    OrderDetailSerializer,
    OrderListSerializer,
    ReceiptReturnLookupSerializer,
    ReceiptSerializer,
    ReturnCreateInputSerializer,
    ReturnSerializer,
)
from .services import (
    cancel_order,
    checkout_order,
    get_returnable_order_items,
    hold_order,
    process_return,
)


class OrderFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = django_filters.DateFilter(field_name="created_at", lookup_expr="date__lte")

    class Meta:
        model = Order
        fields = ["status", "cashier", "date_from", "date_to"]


def _build_receipt_payload(order: Order, request) -> dict:
    return {
        "store": StoreSettingsSerializer(StoreSettings.get_solo(), context={"request": request}).data,
        "order": OrderDetailSerializer(order, context={"request": request}).data,
    }


def _format_receipt_text(store: StoreSettings, order: Order) -> str:
    lines = [
        store.store_name,
        store.address,
        f"Phone: {store.phone}",
        "-" * 40,
        f"Receipt #: {order.receipt_number or order.order_number}",
        f"Order #:   {order.order_number}",
        f"Cashier:   {order.cashier.full_name}",
        f"Date:      {(order.completed_at or order.created_at).strftime('%Y-%m-%d %H:%M')}",
        "-" * 40,
    ]
    for it in order.items.all():
        lines.append(f"{it.product_name} x{it.quantity} @ {it.unit_price} = {it.line_total}")
    lines += [
        "-" * 40,
        f"Subtotal:    {order.subtotal}",
        f"Discount:   -{order.discount_amount}",
        f"Tax ({order.tax_rate}%): {order.tax_amount}",
        f"GRAND TOTAL: {order.grand_total} {store.currency}",
        "-" * 40,
    ]
    for p in order.payments.all():
        lines.append(
            f"Paid ({p.method}): {p.amount_received} (applied {p.amount}, change {p.change_due})"
        )
    lines.append("\nThank you for shopping with us!")
    return "\n".join(lines)


class OrderViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [IsAuthenticated]
    filterset_class = OrderFilter
    search_fields = ["order_number", "receipt_number", "customer_name", "customer_email"]
    ordering_fields = ["created_at", "grand_total", "status"]

    def get_queryset(self):
        return (
            Order.objects.select_related("cashier")
            .prefetch_related("items", "payments")
            .order_by("-created_at", "-id")
        )

    def get_serializer_class(self):
        if self.action == "retrieve":
            return OrderDetailSerializer
        return OrderListSerializer

    @extend_schema(request=HoldOrderInputSerializer, responses={201: OrderDetailSerializer})
    @action(detail=False, methods=["post"], url_path="hold")
    def hold(self, request):
        serializer = HoldOrderInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = hold_order(request.user, serializer.validated_data)
        order = self.get_queryset().get(pk=order.pk)
        return Response(OrderDetailSerializer(order).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=CheckoutInputSerializer, responses={201: ReceiptSerializer})
    @action(detail=False, methods=["post"], url_path="checkout")
    def checkout(self, request):
        serializer = CheckoutInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = checkout_order(request.user, serializer.validated_data)
        order = self.get_queryset().get(pk=order.pk)
        return Response(_build_receipt_payload(order, request), status=status.HTTP_201_CREATED)

    @extend_schema(request=CancelOrderInputSerializer, responses={200: OrderDetailSerializer})
    @action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        serializer = CancelOrderInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = cancel_order(request.user, pk, serializer.validated_data.get("reason", ""))
        order = self.get_queryset().get(pk=order.pk)
        return Response(OrderDetailSerializer(order).data)

    @extend_schema(responses={200: ReceiptSerializer})
    @action(detail=True, methods=["get"], url_path="receipt")
    def receipt(self, request, pk=None):
        order = self.get_object()
        if not order.receipt_number:
            return Response(
                {"detail": "Receipt is only available for completed orders."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(_build_receipt_payload(order, request))

    @extend_schema(
        request=EmailReceiptInputSerializer,
        responses={200: MessageResponseSerializer},
    )
    @action(detail=True, methods=["post"], url_path="receipt/email")
    def email_receipt(self, request, pk=None):
        order = self.get_object()
        if not order.receipt_number:
            return Response(
                {"detail": "Receipt is only available for completed orders."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = EmailReceiptInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        recipient = serializer.validated_data.get("email") or order.customer_email
        if not recipient:
            return Response(
                {"email": "Provide an email address (order has no customer_email)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        store = StoreSettings.get_solo()
        send_mail(
            subject=f"Receipt {order.receipt_number} — {store.store_name}",
            message=_format_receipt_text(store, order),
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@skincarepos.local"),
            recipient_list=[recipient],
            fail_silently=False,
        )
        return Response({"detail": f"Receipt sent to {recipient}."})

    @extend_schema(
        parameters=[OpenApiParameter("receipt_no", str, OpenApiParameter.PATH)],
        responses={200: ReceiptReturnLookupSerializer},
    )
    @action(detail=False, methods=["get"], url_path=r"by-receipt/(?P<receipt_no>[^/.]+)")
    def by_receipt(self, request, receipt_no=None):
        order = self.get_queryset().filter(receipt_number__iexact=receipt_no).first()
        if order is None:
            return Response(
                {"detail": f"No order found for receipt '{receipt_no}'."},
                status=status.HTTP_404_NOT_FOUND,
            )
        items = get_returnable_order_items(order)
        can_return = order.status in (
            Order.Status.COMPLETED,
            Order.Status.PARTIALLY_REFUNDED,
        ) and any(it["returnable_quantity"] > 0 for it in items)
        return Response(
            {
                "order": OrderListSerializer(order).data,
                "can_return": can_return,
                "items": items,
            }
        )


class ReturnFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name="created_at", lookup_expr="date__gte")
    date_to = django_filters.DateFilter(field_name="created_at", lookup_expr="date__lte")

    class Meta:
        model = Return
        fields = ["order", "refund_method", "date_from", "date_to"]


class ReturnViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    permission_classes = [IsAuthenticated]
    serializer_class = ReturnSerializer
    filterset_class = ReturnFilter
    search_fields = ["return_number", "order__receipt_number", "order__order_number", "reason"]
    ordering_fields = ["created_at", "total_refund"]

    def get_queryset(self):
        return (
            Return.objects.select_related("order", "processed_by")
            .prefetch_related("items", "items__product", "items__order_item")
            .order_by("-created_at", "-id")
        )

    @extend_schema(request=ReturnCreateInputSerializer, responses={201: ReturnSerializer})
    def create(self, request):
        serializer = ReturnCreateInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ret = process_return(request.user, serializer.validated_data)
        ret = self.get_queryset().get(pk=ret.pk)
        return Response(ReturnSerializer(ret).data, status=status.HTTP_201_CREATED)
