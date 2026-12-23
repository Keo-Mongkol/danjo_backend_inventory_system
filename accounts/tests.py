from django.contrib.auth import get_user_model
from django.core import mail
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    MAILERS={"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}},
)
class AuthAndStaffAPITests(APITestCase):
    def setUp(self):
        self.manager = User.objects.create_user(
            username="mgr_test",
            email="mgr@test.local",
            full_name="Test Manager",
            phone="012345678",
            role=User.Role.MANAGER,
            password="ManagerPassword123!",
        )
        self.cashier = User.objects.create_user(
            username="csh_test",
            email="csh@test.local",
            full_name="Test Cashier",
            phone="098765432",
            role=User.Role.CASHIER,
            password="CashierPassword123!",
        )

    def _login(self, username: str, password: str):
        return self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )

    def _auth_as(self, username: str, password: str):
        resp = self._login(username, password)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
        return resp

    def test_login_returns_tokens_and_user_profile(self):
        resp = self._login("mgr_test", "ManagerPassword123!")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)
        self.assertIn("refresh", resp.data)
        self.assertEqual(resp.data["user"]["role"], User.Role.MANAGER)
        self.assertEqual(resp.data["user"]["staff_code"], self.manager.staff_code)

    def test_refresh_and_me_endpoint(self):
        login_resp = self._auth_as("csh_test", "CashierPassword123!")
        me_resp = self.client.get("/api/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.data["username"], "csh_test")
        self.assertEqual(me_resp.data["role"], User.Role.CASHIER)

        refresh_resp = self.client.post(
            "/api/auth/refresh/",
            {"refresh": login_resp.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)

    def test_cashier_blocked_from_staff_management(self):
        self._auth_as("csh_test", "CashierPassword123!")
        resp = self.client.get("/api/staff/")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

        create_resp = self.client.post(
            "/api/staff/",
            {
                "full_name": "Unauthorized New",
                "email": "unauth@test.local",
                "username": "unauth_new",
                "password": "StrongPassword123!",
                "confirm_password": "StrongPassword123!",
                "role": "CASHIER",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_manager_can_create_update_toggle_and_soft_delete_staff(self):
        self._auth_as("mgr_test", "ManagerPassword123!")

        # Mismatched password fails
        bad_resp = self.client.post(
            "/api/staff/",
            {
                "full_name": "Alice Skincare",
                "email": "alice@test.local",
                "phone": "555-1111",
                "username": "alice_pos",
                "password": "StrongPassword123!",
                "confirm_password": "WrongPassword123!",
                "role": "CASHIER",
            },
            format="json",
        )
        self.assertEqual(bad_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid create
        create_resp = self.client.post(
            "/api/staff/",
            {
                "full_name": "Alice Skincare",
                "email": "alice@test.local",
                "phone": "555-1111",
                "username": "alice_pos",
                "password": "StrongPassword123!",
                "confirm_password": "StrongPassword123!",
                "role": "CASHIER",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        staff_id = create_resp.data["id"]
        self.assertTrue(create_resp.data["staff_code"].startswith("STF-"))

        # New staff can log in
        alice_login = self._login("alice_pos", "StrongPassword123!")
        self.assertEqual(alice_login.status_code, status.HTTP_200_OK)

        # Manager soft-deletes (deactivates) Alice
        del_resp = self.client.delete(f"/api/staff/{staff_id}/")
        self.assertEqual(del_resp.status_code, status.HTTP_200_OK)
        alice = User.objects.get(pk=staff_id)
        self.assertFalse(alice.is_active)

        # Deactivated staff cannot log in
        blocked_login = self._login("alice_pos", "StrongPassword123!")
        self.assertEqual(blocked_login.status_code, status.HTTP_401_UNAUTHORIZED)

        # Manager reactivates via toggle-active
        toggle_resp = self.client.post(f"/api/staff/{staff_id}/toggle-active/")
        self.assertEqual(toggle_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(toggle_resp.data["is_active"])

        # Manager cannot deactivate self
        self_del = self.client.delete(f"/api/staff/{self.manager.pk}/")
        self.assertEqual(self_del.status_code, status.HTTP_400_BAD_REQUEST)

    def test_manager_reset_staff_password(self):
        self._auth_as("mgr_test", "ManagerPassword123!")
        resp = self.client.post(
            f"/api/staff/{self.cashier.pk}/reset-password/",
            {
                "new_password": "NewCashierPass999!",
                "confirm_password": "NewCashierPass999!",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        login_resp = self._login("csh_test", "NewCashierPass999!")
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)

    def test_forgot_and_reset_password_flow(self):
        resp = self.client.post(
            "/api/auth/forgot-password/",
            {"identifier": "csh@test.local"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)

        body = mail.outbox[0].body
        uid = [line.split(": ")[1] for line in body.splitlines() if line.startswith("uid: ")][0]
        token = [line.split(": ")[1] for line in body.splitlines() if line.startswith("token: ")][0]

        confirm_resp = self.client.post(
            "/api/auth/reset-password-confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "ResetPassword888!",
                "confirm_password": "ResetPassword888!",
            },
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)

        login_resp = self._login("csh_test", "ResetPassword888!")
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
