from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.test import APITestCase

from .models import Category, InventoryTransaction, Product

User = get_user_model()


class InventoryAPITests(APITestCase):
    def setUp(self):
        self.manager = User.objects.create_user(
            username="inv_mgr",
            email="inv_mgr@test.local",
            full_name="Inv Manager",
            role=User.Role.MANAGER,
            password="ManagerPassword123!",
        )
        self.cashier = User.objects.create_user(
            username="inv_csh",
            email="inv_csh@test.local",
            full_name="Inv Cashier",
            role=User.Role.CASHIER,
            password="CashierPassword123!",
        )
        self.parent_cat = Category.objects.create(name="Cleansers")
        self.sub_cat = Category.objects.create(name="Foaming Cleanser", parent=self.parent_cat)
        self.product = Product.objects.create(
            sku="TST-001",
            barcode="8809990000011",
            name="Test Foaming Cleanser",
            category=self.sub_cat,
            brand_name="Lumiere Derm",
            volume="236ml",
            cost_price=Decimal("8.00"),
            selling_price=Decimal("16.00"),
            stock_qty=5,
            low_stock_threshold=10,
        )

    def _auth(self, user):
        self.client.force_authenticate(user=user)

    def test_category_tree_and_delete_protection(self):
        self._auth(self.manager)
        resp = self.client.get("/api/categories/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(resp.data), 1)
        self.assertEqual(resp.data[0]["subcategories"][0]["name"], "Foaming Cleanser")

        # Cannot delete category with assigned products
        del_resp = self.client.delete(f"/api/categories/{self.sub_cat.pk}/")
        self.assertEqual(del_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_product_filters_barcode_and_cashier_cost_price_hidden(self):
        self._auth(self.cashier)

        # Parent category filter includes subcategory products + hides cost_price
        resp = self.client.get(f"/api/products/?category={self.parent_cat.pk}&stock_status=low")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["count"], 1)
        item = resp.data["results"][0]
        self.assertNotIn("cost_price", item)
        self.assertEqual(item["stock_status"], "LOW_STOCK")

        # Barcode lookup works
        bc_resp = self.client.get("/api/products/barcode/8809990000011/")
        self.assertEqual(bc_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(bc_resp.data["sku"], "TST-001")

        # Unknown barcode returns 404
        missing = self.client.get("/api/products/barcode/0000000000000/")
        self.assertEqual(missing.status_code, status.HTTP_404_NOT_FOUND)

        # Cashier blocked from creating product or adjusting stock
        self.assertEqual(
            self.client.post("/api/products/", {"sku": "X"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                f"/api/products/{self.product.pk}/stock/",
                {"transaction_type": "STOCK_IN", "quantity": 5},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_manager_create_soft_delete_and_atomic_stock_adjustment(self):
        self._auth(self.manager)

        # Manager sees cost_price
        detail = self.client.get(f"/api/products/{self.product.pk}/")
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data["cost_price"], "8.00")

        # Create product with initial stock logs STOCK_IN
        created = self.client.post(
            "/api/products/",
            {
                "sku": "TST-002",
                "barcode": "8809990000028",
                "name": "Vitamin C Serum",
                "category": self.sub_cat.pk,
                "volume": "30ml",
                "cost_price": "12.00",
                "selling_price": "25.00",
                "stock_qty": 15,
            },
            format="json",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        new_id = created.data["id"]
        self.assertEqual(
            InventoryTransaction.objects.filter(product_id=new_id, transaction_type="STOCK_IN").count(),
            1,
        )

        # Stock Out exceeding available stock is blocked
        bad_out = self.client.post(
            f"/api/products/{self.product.pk}/stock/",
            {"transaction_type": "STOCK_OUT", "quantity": 99, "reason": "DAMAGE"},
            format="json",
        )
        self.assertEqual(bad_out.status_code, status.HTTP_400_BAD_REQUEST)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_qty, 5)

        # Valid Stock In + Stock Out (Damage)
        stock_in = self.client.post(
            f"/api/products/{self.product.pk}/stock/",
            {"transaction_type": "STOCK_IN", "quantity": 10, "reason": "RESTOCK"},
            format="json",
        )
        self.assertEqual(stock_in.status_code, status.HTTP_200_OK)
        self.assertEqual(stock_in.data["product"]["stock_qty"], 15)
        self.assertEqual(stock_in.data["transaction"]["stock_after"], 15)

        stock_out = self.client.post(
            f"/api/products/{self.product.pk}/stock/",
            {"transaction_type": "STOCK_OUT", "quantity": 2, "reason": "DAMAGE", "note": "Broken pump"},
            format="json",
        )
        self.assertEqual(stock_out.status_code, status.HTTP_200_OK)
        self.assertEqual(stock_out.data["product"]["stock_qty"], 13)
        self.assertEqual(stock_out.data["transaction"]["quantity_change"], -2)

        # Soft delete archives product
        archived = self.client.delete(f"/api/products/{new_id}/")
        self.assertEqual(archived.status_code, status.HTTP_200_OK)
        self.assertFalse(Product.objects.get(pk=new_id).is_active)
        self.assertEqual(self.client.get("/api/products/").data["count"], 1)

    def test_store_settings_permissions(self):
        self._auth(self.cashier)
        self.assertEqual(self.client.get("/api/settings/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.patch("/api/settings/", {"brand_name": "Hacked"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        self._auth(self.manager)
        upd = self.client.patch(
            "/api/settings/",
            {"brand_name": "CeraVe", "tax_rate": "10.00"},
            format="json",
        )
        self.assertEqual(upd.status_code, status.HTTP_200_OK)
        self.assertEqual(upd.data["brand_name"], "CeraVe")
        self.assertEqual(upd.data["tax_rate"], "10.00")
