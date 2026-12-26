from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from inventory.models import Category, InventoryTransaction, Product, StoreSettings

from .models import Order

User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    MAILERS={"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}},
)
class POSCheckoutAPITests(APITestCase):
    def setUp(self):
        StoreSettings.objects.create(
            store_name="Test Skincare Store",
            brand_name="Lumiere Derm",
            tax_rate=Decimal("10.00"),
            currency="USD",
        )
        self.manager = User.objects.create_user(
            username="pos_mgr",
            email="pos_mgr@test.local",
            full_name="POS Manager",
            role=User.Role.MANAGER,
            password="ManagerPassword123!",
        )
        self.cashier = User.objects.create_user(
            username="pos_csh",
            email="pos_csh@test.local",
            full_name="POS Cashier",
            role=User.Role.CASHIER,
            password="CashierPassword123!",
        )
        cat = Category.objects.create(name="Serums")
        self.serum = Product.objects.create(
            sku="POS-001",
            barcode="8801110000011",
            name="Vitamin C Serum",
            category=cat,
            volume="30ml",
            cost_price=Decimal("10.00"),
            selling_price=Decimal("20.00"),
            stock_qty=10,
        )
        self.cleanser = Product.objects.create(
            sku="POS-002",
            barcode="8801110000028",
            name="Foaming Cleanser",
            category=cat,
            volume="236ml",
            cost_price=Decimal("5.00"),
            selling_price=Decimal("10.00"),
            stock_qty=2,
        )

    def _auth(self, user):
        self.client.force_authenticate(user=user)

    def test_checkout_discounts_tax_split_payment_and_stock_deduction(self):
        """
        2x Serum ($20) with 10% item discount => $40 - $4 = $36.00
        1x Cleanser ($10) no item discount    => $10.00
        Subtotal = $46.00; Bill flat discount = $6.00 => $40.00
        Tax (10%) = $4.00; Grand Total = $44.00
        Split payment: QR $24.00 + Cash $20.00 (received $30.00 => change $10.00)
        """
        self._auth(self.cashier)
        resp = self.client.post(
            "/api/orders/checkout/",
            {
                "items": [
                    {
                        "product_id": self.serum.pk,
                        "quantity": 2,
                        "discount_type": "PERCENT",
                        "discount_value": "10.00",
                    },
                    {"product_id": self.cleanser.pk, "quantity": 1},
                ],
                "discount_type": "FLAT",
                "discount_value": "6.00",
                "payments": [
                    {"method": "QR", "amount": "24.00", "reference_code": "QR-9988"},
                    {"method": "CASH", "amount": "20.00", "amount_received": "30.00"},
                ],
                "customer_email": "buyer@example.com",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        order_data = resp.data["order"]
        self.assertEqual(order_data["subtotal"], "46.00")
        self.assertEqual(order_data["discount_amount"], "6.00")
        self.assertEqual(order_data["tax_amount"], "4.00")
        self.assertEqual(order_data["grand_total"], "44.00")
        self.assertEqual(order_data["total_received"], "54.00")
        self.assertEqual(order_data["total_change"], "10.00")
        self.assertEqual(order_data["status"], Order.Status.COMPLETED)
        self.assertTrue(order_data["receipt_number"].startswith("RCP-"))

        # Verify stock deducted & SALE audit rows created
        self.serum.refresh_from_db()
        self.cleanser.refresh_from_db()
        self.assertEqual(self.serum.stock_qty, 8)
        self.assertEqual(self.cleanser.stock_qty, 1)
        self.assertEqual(
            InventoryTransaction.objects.filter(
                reference_id=order_data["order_number"],
                transaction_type=InventoryTransaction.TransactionType.SALE,
            ).count(),
            2,
        )

        # Receipt view + email receipt work
        order_id = order_data["id"]
        rcp = self.client.get(f"/api/orders/{order_id}/receipt/")
        self.assertEqual(rcp.status_code, status.HTTP_200_OK)
        self.assertEqual(rcp.data["store"]["store_name"], "Test Skincare Store")

        email_resp = self.client.post(f"/api/orders/{order_id}/receipt/email/", {}, format="json")
        self.assertEqual(email_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(order_data["receipt_number"], mail.outbox[0].body)

    def test_checkout_rejects_out_of_stock_and_rolls_back(self):
        self._auth(self.cashier)
        resp = self.client.post(
            "/api/orders/checkout/",
            {
                "items": [
                    {"product_id": self.serum.pk, "quantity": 1},
                    {"product_id": self.cleanser.pk, "quantity": 5},  # only 2 in stock
                ],
                "payments": [{"method": "CASH", "amount": "100.00"}],
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.serum.refresh_from_db()
        self.assertEqual(self.serum.stock_qty, 10)  # untouched
        self.assertEqual(Order.objects.count(), 0)

    def test_payment_validation_underpay_and_non_cash_overpay(self):
        self._auth(self.cashier)
        # 1x Cleanser = $10 + 10% tax = $11.00
        under = self.client.post(
            "/api/orders/checkout/",
            {
                "items": [{"product_id": self.cleanser.pk, "quantity": 1}],
                "payments": [{"method": "CASH", "amount": "5.00"}],
            },
            format="json",
        )
        self.assertEqual(under.status_code, status.HTTP_400_BAD_REQUEST)

        non_cash_over = self.client.post(
            "/api/orders/checkout/",
            {
                "items": [{"product_id": self.cleanser.pk, "quantity": 1}],
                "payments": [{"method": "QR", "amount": "20.00"}],
            },
            format="json",
        )
        self.assertEqual(non_cash_over.status_code, status.HTTP_400_BAD_REQUEST)

    def test_hold_resume_checkout_and_cancel_void_permissions(self):
        self._auth(self.cashier)

        # Hold order does NOT deduct stock
        hold_resp = self.client.post(
            "/api/orders/hold/",
            {"items": [{"product_id": self.cleanser.pk, "quantity": 1}]},
            format="json",
        )
        self.assertEqual(hold_resp.status_code, status.HTTP_201_CREATED)
        held_id = hold_resp.data["id"]
        self.cleanser.refresh_from_db()
        self.assertEqual(self.cleanser.stock_qty, 2)

        # List HELD orders
        held_list = self.client.get("/api/orders/?status=HELD")
        self.assertEqual(held_list.data["count"], 1)

        # Resume held order and checkout ($10 + 10% tax = $11.00; cash $20 => change $9.00)
        paid = self.client.post(
            "/api/orders/checkout/",
            {
                "held_order_id": held_id,
                "payments": [{"method": "CASH", "amount": "20.00"}],
            },
            format="json",
        )
        self.assertEqual(paid.status_code, status.HTTP_201_CREATED)
        self.assertEqual(paid.data["order"]["total_change"], "9.00")
        self.cleanser.refresh_from_db()
        self.assertEqual(self.cleanser.stock_qty, 1)

        # Cashier cannot void a COMPLETED order
        void_denied = self.client.post(
            f"/api/orders/{held_id}/cancel/", {"reason": "mistake"}, format="json"
        )
        self.assertEqual(void_denied.status_code, status.HTTP_403_FORBIDDEN)

        # Manager voids COMPLETED order => stock restored
        self._auth(self.manager)
        void_ok = self.client.post(
            f"/api/orders/{held_id}/cancel/", {"reason": "duplicate entry"}, format="json"
        )
        self.assertEqual(void_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(void_ok.data["status"], Order.Status.CANCELLED)
        self.cleanser.refresh_from_db()
        self.assertEqual(self.cleanser.stock_qty, 2)

    def test_returns_restock_damaged_partial_full_and_double_return_guard(self):
        self._auth(self.cashier)
        # Checkout 2x Serum ($20 each) + 1x Cleanser ($10) = $50 subtotal + 10% tax = $55.00
        sale = self.client.post(
            "/api/orders/checkout/",
            {
                "items": [
                    {"product_id": self.serum.pk, "quantity": 2},
                    {"product_id": self.cleanser.pk, "quantity": 1},
                ],
                "payments": [{"method": "CASH", "amount": "60.00"}],
            },
            format="json",
        )
        self.assertEqual(sale.status_code, status.HTTP_201_CREATED)
        order_data = sale.data["order"]
        receipt_no = order_data["receipt_number"]
        serum_item_id = [i["id"] for i in order_data["items"] if i["product"] == self.serum.pk][0]
        cleanser_item_id = [i["id"] for i in order_data["items"] if i["product"] == self.cleanser.pk][0]

        # Lookup by receipt
        lookup = self.client.get(f"/api/orders/by-receipt/{receipt_no}/")
        self.assertEqual(lookup.status_code, status.HTTP_200_OK)
        self.assertTrue(lookup.data["can_return"])
        self.assertEqual(len(lookup.data["items"]), 2)

        # Partial return: 1x Serum (restock=True) + 1x Cleanser (restock=False / damaged)
        ret1 = self.client.post(
            "/api/returns/",
            {
                "receipt_number": receipt_no,
                "refund_method": "CASH",
                "reason": "1 unopened, 1 leaking",
                "items": [
                    {"order_item_id": serum_item_id, "quantity": 1, "restock": True},
                    {"order_item_id": cleanser_item_id, "quantity": 1, "restock": False},
                ],
            },
            format="json",
        )
        self.assertEqual(ret1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(ret1.data["order_status"], Order.Status.PARTIALLY_REFUNDED)
        self.assertEqual(ret1.data["total_refund"], "33.00")  # ($20 + $10) * 1.10

        # Serum restocked (10 -> 8 -> 9); Cleanser NOT restocked (2 -> 1 -> 1)
        self.serum.refresh_from_db()
        self.cleanser.refresh_from_db()
        self.assertEqual(self.serum.stock_qty, 9)
        self.assertEqual(self.cleanser.stock_qty, 1)
        self.assertEqual(
            InventoryTransaction.objects.filter(
                reference_id=ret1.data["return_number"],
                transaction_type=InventoryTransaction.TransactionType.RETURN_RESTOCK,
            ).count(),
            1,
        )
        self.assertEqual(
            InventoryTransaction.objects.filter(
                reference_id=ret1.data["return_number"],
                transaction_type=InventoryTransaction.TransactionType.RETURN_DAMAGED,
                quantity_change=0,
            ).count(),
            1,
        )

        # Double-return / over-return rejected
        over = self.client.post(
            "/api/returns/",
            {
                "receipt_number": receipt_no,
                "items": [{"order_item_id": serum_item_id, "quantity": 2, "restock": True}],
            },
            format="json",
        )
        self.assertEqual(over.status_code, status.HTTP_400_BAD_REQUEST)

        # Return final 1x Serum -> order becomes REFUNDED, total matches $55.00 exactly
        ret2 = self.client.post(
            "/api/returns/",
            {
                "receipt_number": receipt_no,
                "refund_method": "ORIGINAL_METHOD",
                "items": [{"order_item_id": serum_item_id, "quantity": 1, "restock": True}],
            },
            format="json",
        )
        self.assertEqual(ret2.status_code, status.HTTP_201_CREATED)
        self.assertEqual(ret2.data["order_status"], Order.Status.REFUNDED)
        self.assertEqual(Decimal(ret1.data["total_refund"]) + Decimal(ret2.data["total_refund"]), Decimal("55.00"))

        # Receipt lookup now says can_return=False
        lookup_after = self.client.get(f"/api/orders/by-receipt/{receipt_no}/")
        self.assertFalse(lookup_after.data["can_return"])

        # List returns endpoint
        ret_list = self.client.get("/api/returns/")
        self.assertEqual(ret_list.status_code, status.HTTP_200_OK)
        self.assertEqual(ret_list.data["count"], 2)

