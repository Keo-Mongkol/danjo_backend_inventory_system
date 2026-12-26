from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import uuid

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from inventory.models import InventoryTransaction, Product, StoreSettings

from .models import DiscountType, Order, OrderItem, Payment, PaymentMethod, Return, ReturnItem

TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def generate_code(prefix: str) -> str:
    date_part = timezone.localdate().strftime("%Y%m%d")
    suffix = uuid.uuid4().hex[:6].upper()
    return f"{prefix}-{date_part}-{suffix}"


def compute_discount(base: Decimal, discount_type: str, discount_value: Decimal, label: str) -> Decimal:
    if discount_type == DiscountType.NONE or discount_value == ZERO:
        return ZERO
    if discount_value < ZERO:
        raise ValidationError({label: "Discount cannot be negative."})
    if discount_type == DiscountType.PERCENT:
        if discount_value > Decimal("100.00"):
            raise ValidationError({label: "Percentage discount cannot exceed 100%."})
        return money(base * discount_value / Decimal("100"))
    if discount_type == DiscountType.FLAT:
        if discount_value > base:
            raise ValidationError({label: "Flat discount cannot exceed the subtotal."})
        return money(discount_value)
    raise ValidationError({label: f"Unsupported discount type: {discount_type}"})


def compute_cart(items_data, products_map, discount_type, discount_value, tax_rate):
    """Server-side calculation for line items, discounts, tax, and grand total."""
    computed_items = []
    subtotal = ZERO
    taxable_subtotal = ZERO

    for item in items_data:
        product = products_map[item["product_id"]]
        qty = int(item["quantity"])
        unit_price = product.selling_price
        gross = money(unit_price * qty)

        item_disc_type = item.get("discount_type", DiscountType.NONE)
        item_disc_val = Decimal(item.get("discount_value", ZERO))
        item_disc_amt = compute_discount(gross, item_disc_type, item_disc_val, "items")
        line_total = money(gross - item_disc_amt)

        subtotal += line_total
        if product.is_taxable:
            taxable_subtotal += line_total

        computed_items.append(
            {
                "product": product,
                "product_name": f"{product.name} ({product.volume})" if product.volume else product.name,
                "sku_snapshot": product.sku,
                "quantity": qty,
                "unit_price": unit_price,
                "discount_type": item_disc_type,
                "discount_value": item_disc_val,
                "discount_amount": item_disc_amt,
                "line_total": line_total,
            }
        )

    subtotal = money(subtotal)
    bill_discount = compute_discount(subtotal, discount_type, Decimal(discount_value), "discount_value")

    if subtotal > ZERO and taxable_subtotal > ZERO:
        taxable_share = taxable_subtotal / subtotal
        taxable_after_discount = max(ZERO, taxable_subtotal - (bill_discount * taxable_share))
    else:
        taxable_after_discount = ZERO

    tax_amount = money(taxable_after_discount * Decimal(tax_rate) / Decimal("100"))
    grand_total = money((subtotal - bill_discount) + tax_amount)

    return {
        "items": computed_items,
        "subtotal": subtotal,
        "discount_type": discount_type,
        "discount_value": Decimal(discount_value),
        "discount_amount": bill_discount,
        "tax_rate": Decimal(tax_rate),
        "tax_amount": tax_amount,
        "grand_total": grand_total,
    }


def _validate_and_normalize_payments(payments_data, grand_total: Decimal):
    """Validate single or split payments and calculate cash change due."""
    if grand_total == ZERO and not payments_data:
        return []
    if not payments_data:
        raise ValidationError({"payments": "At least one payment entry is required."})

    normalized = []
    remaining = grand_total

    # Process non-cash first so cash absorbs change cleanly if split
    ordered = sorted(
        payments_data,
        key=lambda p: 1 if p["method"] == PaymentMethod.CASH else 0,
    )

    for entry in ordered:
        method = entry["method"]
        amount = money(Decimal(entry["amount"]))
        raw_received = entry.get("amount_received")
        received = money(Decimal(raw_received)) if raw_received is not None else amount
        ref = entry.get("reference_code", "")

        if amount <= ZERO:
            raise ValidationError({"payments": "Payment amount must be greater than 0."})

        if method == PaymentMethod.CASH:
            if received < amount:
                raise ValidationError(
                    {"payments": "Cash amount_received cannot be less than payment amount."}
                )
            if remaining <= ZERO:
                raise ValidationError({"payments": "Order total is already fully covered."})
            applied = min(amount, remaining)
            change_due = money(received - applied)
            remaining = money(remaining - applied)
            normalized.append(
                {
                    "method": method,
                    "amount": applied,
                    "amount_received": received,
                    "change_due": change_due,
                    "reference_code": ref,
                }
            )
        else:
            if amount > remaining:
                raise ValidationError(
                    {
                        "payments": (
                            f"{method} payment ({amount}) exceeds remaining balance ({remaining}). "
                            "Only CASH payments may include change."
                        )
                    }
                )
            remaining = money(remaining - amount)
            normalized.append(
                {
                    "method": method,
                    "amount": amount,
                    "amount_received": amount,
                    "change_due": ZERO,
                    "reference_code": ref,
                }
            )

    if remaining > ZERO:
        raise ValidationError(
            {"payments": f"Insufficient payment. Remaining balance due: {remaining}."}
        )

    return normalized


def _load_products(items_data, lock: bool):
    product_ids = sorted({item["product_id"] for item in items_data})
    qs = Product.objects.filter(id__in=product_ids)
    if lock:
        qs = qs.select_for_update()
    products_map = {p.id: p for p in qs}

    missing = [pid for pid in product_ids if pid not in products_map]
    if missing:
        raise ValidationError({"items": f"Product ID(s) not found: {missing}."})

    inactive = [p.sku for p in products_map.values() if not p.is_active]
    if inactive:
        raise ValidationError({"items": f"Inactive product(s) cannot be sold: {inactive}."})

    return products_map


@transaction.atomic
def hold_order(cashier, data: dict) -> Order:
    items_data = data["items"]
    products_map = _load_products(items_data, lock=False)
    tax_rate = StoreSettings.get_solo().tax_rate

    totals = compute_cart(
        items_data=items_data,
        products_map=products_map,
        discount_type=data.get("discount_type", DiscountType.NONE),
        discount_value=data.get("discount_value", ZERO),
        tax_rate=tax_rate,
    )

    held_order_id = data.get("held_order_id")
    if held_order_id:
        order = Order.objects.select_for_update().filter(pk=held_order_id, status=Order.Status.HELD).first()
        if not order:
            raise ValidationError({"held_order_id": "Held order not found or no longer HELD."})
        order.items.all().delete()
    else:
        order = Order(
            order_number=generate_code("ORD"),
            cashier=cashier,
            status=Order.Status.HELD,
        )

    order.subtotal = totals["subtotal"]
    order.discount_type = totals["discount_type"]
    order.discount_value = totals["discount_value"]
    order.discount_amount = totals["discount_amount"]
    order.tax_rate = totals["tax_rate"]
    order.tax_amount = totals["tax_amount"]
    order.grand_total = totals["grand_total"]
    order.customer_name = data.get("customer_name") or "Walk-in Customer"
    order.customer_email = data.get("customer_email", "")
    order.customer_phone = data.get("customer_phone", "")
    order.notes = data.get("notes", "")
    order.save()

    OrderItem.objects.bulk_create([OrderItem(order=order, **item) for item in totals["items"]])
    return order


@transaction.atomic
def checkout_order(cashier, data: dict) -> Order:
    held_order_id = data.get("held_order_id")
    order = None
    items_data = data.get("items")

    if held_order_id:
        order = Order.objects.select_for_update().filter(pk=held_order_id).first()
        if not order or order.status != Order.Status.HELD:
            raise ValidationError({"held_order_id": "Held order not found or is not in HELD status."})
        if not items_data:
            items_data = [
                {
                    "product_id": it.product_id,
                    "quantity": it.quantity,
                    "discount_type": it.discount_type,
                    "discount_value": it.discount_value,
                }
                for it in order.items.all()
            ]
        discount_type = data.get("discount_type", order.discount_type)
        discount_value = data.get("discount_value", order.discount_value)
    else:
        discount_type = data.get("discount_type", DiscountType.NONE)
        discount_value = data.get("discount_value", ZERO)

    if not items_data:
        raise ValidationError({"items": "Cart cannot be empty."})

    # Lock product rows in deterministic ID order to prevent race conditions/overselling
    products_map = _load_products(items_data, lock=True)

    # Aggregate total requested quantity per product
    requested_qty = defaultdict(int)
    for item in items_data:
        requested_qty[item["product_id"]] += int(item["quantity"])

    shortages = []
    for pid, qty in requested_qty.items():
        product = products_map[pid]
        if product.stock_qty < qty:
            shortages.append(
                f"{product.name} ({product.sku}): requested {qty}, available {product.stock_qty}"
            )
    if shortages:
        raise ValidationError({"items": f"Insufficient stock — {'; '.join(shortages)}"})

    tax_rate = StoreSettings.get_solo().tax_rate
    totals = compute_cart(
        items_data=items_data,
        products_map=products_map,
        discount_type=discount_type,
        discount_value=discount_value,
        tax_rate=tax_rate,
    )
    payments = _validate_and_normalize_payments(data["payments"], totals["grand_total"])

    if order is None:
        order = Order(order_number=generate_code("ORD"), cashier=cashier)
    else:
        order.items.all().delete()
        order.cashier = cashier

    order.receipt_number = generate_code("RCP")
    order.status = Order.Status.COMPLETED
    order.subtotal = totals["subtotal"]
    order.discount_type = totals["discount_type"]
    order.discount_value = totals["discount_value"]
    order.discount_amount = totals["discount_amount"]
    order.tax_rate = totals["tax_rate"]
    order.tax_amount = totals["tax_amount"]
    order.grand_total = totals["grand_total"]
    if "customer_name" in data:
        order.customer_name = data["customer_name"] or "Walk-in Customer"
    if "customer_email" in data:
        order.customer_email = data["customer_email"]
    if "customer_phone" in data:
        order.customer_phone = data["customer_phone"]
    if "notes" in data:
        order.notes = data["notes"]
    order.completed_at = timezone.now()
    order.save()

    OrderItem.objects.bulk_create([OrderItem(order=order, **item) for item in totals["items"]])
    Payment.objects.bulk_create([Payment(order=order, **p) for p in payments])

    # Deduct stock and log SALE inventory transactions
    tx_rows = []
    for pid, qty in requested_qty.items():
        product = products_map[pid]
        product.stock_qty -= qty
        product.save(update_fields=["stock_qty", "updated_at"])
        tx_rows.append(
            InventoryTransaction(
                product=product,
                transaction_type=InventoryTransaction.TransactionType.SALE,
                quantity_change=-qty,
                stock_after=product.stock_qty,
                reason=InventoryTransaction.Reason.SALE,
                note=f"POS checkout {order.receipt_number}",
                reference_id=order.order_number,
                created_by=cashier,
            )
        )
    InventoryTransaction.objects.bulk_create(tx_rows)
    return order


@transaction.atomic
def cancel_order(user, order_id: int, reason: str = "") -> Order:
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    if not order:
        raise ValidationError({"detail": "Order not found."})

    if order.status == Order.Status.HELD:
        order.status = Order.Status.CANCELLED
        if reason:
            order.notes = f"{order.notes}\nCancelled: {reason}".strip()
        order.save(update_fields=["status", "notes", "updated_at"])
        return order

    if order.status == Order.Status.COMPLETED:
        if not user.is_manager:
            raise PermissionDenied("Only a Manager can void a completed order.")
        if order.returns.exists():
            raise ValidationError(
                {"detail": "Cannot void an order that already has returns recorded."}
            )

        items = list(order.items.all())
        product_ids = sorted({it.product_id for it in items})
        products_map = {
            p.id: p for p in Product.objects.select_for_update().filter(id__in=product_ids)
        }
        restock_qty = defaultdict(int)
        for it in items:
            restock_qty[it.product_id] += it.quantity

        tx_rows = []
        for pid, qty in restock_qty.items():
            product = products_map[pid]
            product.stock_qty += qty
            product.save(update_fields=["stock_qty", "updated_at"])
            tx_rows.append(
                InventoryTransaction(
                    product=product,
                    transaction_type=InventoryTransaction.TransactionType.ADJUSTMENT,
                    quantity_change=qty,
                    stock_after=product.stock_qty,
                    reason=InventoryTransaction.Reason.OTHER,
                    note=f"Voided order {order.order_number}" + (f": {reason}" if reason else ""),
                    reference_id=order.order_number,
                    created_by=user,
                )
            )
        InventoryTransaction.objects.bulk_create(tx_rows)

        order.status = Order.Status.CANCELLED
        if reason:
            order.notes = f"{order.notes}\nVoided by {user.username}: {reason}".strip()
        order.save(update_fields=["status", "notes", "updated_at"])
        return order

    raise ValidationError({"detail": f"Cannot cancel an order with status '{order.status}'."})


def _returned_qty_by_item(order: Order) -> dict[int, int]:
    rows = (
        ReturnItem.objects.filter(order_item__order=order)
        .values("order_item_id")
        .annotate(total_qty=Sum("quantity"))
    )
    return {row["order_item_id"]: row["total_qty"] or 0 for row in rows}


def _unit_refundable_amount(order: Order, item: OrderItem) -> Decimal:
    if item.quantity <= 0 or order.subtotal <= ZERO:
        return ZERO
    # Prorate bill discount and tax proportionally across line_total
    ratio = order.grand_total / order.subtotal
    return money((item.line_total / Decimal(item.quantity)) * ratio)


def get_returnable_order_items(order: Order) -> list[dict]:
    returned_map = _returned_qty_by_item(order)
    result = []
    for item in order.items.select_related("product").all():
        returned_qty = returned_map.get(item.id, 0)
        returnable_qty = max(0, item.quantity - returned_qty)
        result.append(
            {
                "order_item_id": item.id,
                "product_id": item.product_id,
                "product_name": item.product_name,
                "sku_snapshot": item.sku_snapshot,
                "purchased_quantity": item.quantity,
                "already_returned_quantity": returned_qty,
                "returnable_quantity": returnable_qty,
                "unit_price": item.unit_price,
                "refundable_unit_amount": _unit_refundable_amount(order, item),
            }
        )
    return result


@transaction.atomic
def process_return(staff, data: dict) -> Return:
    order_id = data.get("order_id")
    receipt_number = (data.get("receipt_number") or "").strip()

    order_qs = Order.objects.select_for_update()
    if order_id:
        order = order_qs.filter(pk=order_id).first()
    elif receipt_number:
        order = order_qs.filter(receipt_number__iexact=receipt_number).first()
    else:
        raise ValidationError({"receipt_number": "Provide either receipt_number or order_id."})

    if not order:
        raise ValidationError({"receipt_number": "Order / receipt not found."})

    if order.status not in (Order.Status.COMPLETED, Order.Status.PARTIALLY_REFUNDED):
        raise ValidationError(
            {"detail": f"Cannot process return for order with status '{order.status}'."}
        )

    items_input = data.get("items") or []
    if not items_input:
        raise ValidationError({"items": "At least one return item is required."})

    order_items = {it.id: it for it in order.items.all()}
    returned_map = _returned_qty_by_item(order)

    # Validate quantities (supports multiple entries for same item, e.g. 1 restock + 1 damaged)
    requested_per_item = defaultdict(int)
    for entry in items_input:
        oid = entry["order_item_id"]
        if oid not in order_items:
            raise ValidationError(
                {"items": f"Order item ID {oid} does not belong to order {order.order_number}."}
            )
        requested_per_item[oid] += int(entry["quantity"])

    for oid, req_qty in requested_per_item.items():
        oi = order_items[oid]
        available = oi.quantity - returned_map.get(oid, 0)
        if req_qty > available:
            raise ValidationError(
                {
                    "items": (
                        f"Cannot return {req_qty} of '{oi.product_name}'; "
                        f"only {available} unit(s) remaining returnable."
                    )
                }
            )

    # Check if this return completes 100% of all remaining items on the order
    fully_returned_after = all(
        returned_map.get(oid, 0) + requested_per_item.get(oid, 0) == oi.quantity
        for oid, oi in order_items.items()
    )

    already_refunded = (
        order.returns.aggregate(total=Sum("total_refund"))["total"] or ZERO
    )
    remaining_refundable = max(ZERO, money(order.grand_total - already_refunded))

    # Compute refund amounts per line
    line_records = []
    computed_total = ZERO
    for entry in items_input:
        oi = order_items[entry["order_item_id"]]
        qty = int(entry["quantity"])
        line_refund = money(_unit_refundable_amount(order, oi) * qty)
        computed_total += line_refund
        line_records.append(
            {
                "order_item": oi,
                "product_id": oi.product_id,
                "quantity": qty,
                "refund_amount": line_refund,
                "restock": bool(entry.get("restock", True)),
            }
        )

    # Snap final rounding penny on full return or clamp to remaining refundable balance
    if fully_returned_after or computed_total > remaining_refundable:
        diff = money(remaining_refundable - computed_total)
        if diff != ZERO and line_records:
            line_records[-1]["refund_amount"] = max(
                ZERO, money(line_records[-1]["refund_amount"] + diff)
            )
        total_refund = remaining_refundable
    else:
        total_refund = money(computed_total)

    # Lock involved products in deterministic order
    product_ids = sorted({rec["product_id"] for rec in line_records})
    products_map = {
        p.id: p for p in Product.objects.select_for_update().filter(id__in=product_ids)
    }

    ret = Return.objects.create(
        return_number=generate_code("RET"),
        order=order,
        processed_by=staff,
        total_refund=total_refund,
        refund_method=data.get("refund_method", Return.RefundMethod.CASH),
        reason=data.get("reason", ""),
    )

    return_item_objs = []
    tx_rows = []
    for rec in line_records:
        product = products_map[rec["product_id"]]
        return_item_objs.append(
            ReturnItem(
                return_record=ret,
                order_item=rec["order_item"],
                product=product,
                quantity=rec["quantity"],
                refund_amount=rec["refund_amount"],
                restock=rec["restock"],
            )
        )
        if rec["restock"]:
            product.stock_qty += rec["quantity"]
            product.save(update_fields=["stock_qty", "updated_at"])
            tx_rows.append(
                InventoryTransaction(
                    product=product,
                    transaction_type=InventoryTransaction.TransactionType.RETURN_RESTOCK,
                    quantity_change=rec["quantity"],
                    stock_after=product.stock_qty,
                    reason=InventoryTransaction.Reason.CUSTOMER_RETURN,
                    note=f"Returned & restocked ({ret.return_number})"
                    + (f": {ret.reason}" if ret.reason else ""),
                    reference_id=ret.return_number,
                    created_by=staff,
                )
            )
        else:
            tx_rows.append(
                InventoryTransaction(
                    product=product,
                    transaction_type=InventoryTransaction.TransactionType.RETURN_DAMAGED,
                    quantity_change=0,
                    stock_after=product.stock_qty,
                    reason=InventoryTransaction.Reason.DAMAGE,
                    note=f"Returned as damaged / not restocked ({ret.return_number}, qty {rec['quantity']})"
                    + (f": {ret.reason}" if ret.reason else ""),
                    reference_id=ret.return_number,
                    created_by=staff,
                )
            )

    ReturnItem.objects.bulk_create(return_item_objs)
    InventoryTransaction.objects.bulk_create(tx_rows)

    order.status = (
        Order.Status.REFUNDED if fully_returned_after else Order.Status.PARTIALLY_REFUNDED
    )
    order.save(update_fields=["status", "updated_at"])
    return ret
