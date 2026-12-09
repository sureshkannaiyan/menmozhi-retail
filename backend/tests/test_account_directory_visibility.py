import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.api.routes import account_in_retailer_scope, build_account_list_query, user_out


def account(user_id, role, retailer_id=None, parent_user_id=None):
    return SimpleNamespace(
        id=user_id,
        role=SimpleNamespace(code=role),
        retailer_id=retailer_id,
        parent_user_id=parent_user_id,
    )


class AccountDirectoryVisibilityTests(unittest.TestCase):
    def test_super_admin_can_view_all_account_types(self):
        viewer = account("root", "super_admin")
        for target in (
            account("retailer-a", "admin", retailer_id="retailer-a"),
            account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a"),
            account("customer-a", "customer", retailer_id="retailer-a"),
            account("super-admin-b", "super_admin"),
        ):
            with self.subTest(role=target.role.code):
                self.assertTrue(account_in_retailer_scope(Mock(), viewer, target))

    def test_super_admin_account_directory_is_global_and_unfiltered(self):
        viewer = account("root", "super_admin")
        query = build_account_list_query(Mock(), viewer)
        self.assertIsNone(query.whereclause)

    def test_retailer_can_view_accounts_across_all_tenants_except_super_admin(self):
        viewer = account("retailer-a", "admin", retailer_id="retailer-a")
        targets = (
            account("retailer-b", "admin", retailer_id="retailer-b"),
            account("staff-b", "end_user", retailer_id="retailer-b", parent_user_id="retailer-b"),
            account("customer-b", "customer", retailer_id="retailer-b"),
        )
        for target in targets:
            with self.subTest(role=target.role.code):
                self.assertTrue(account_in_retailer_scope(Mock(), viewer, target))
        self.assertFalse(account_in_retailer_scope(Mock(), viewer, account("root", "super_admin")))

    def test_staff_can_view_accounts_across_all_tenants_except_super_admin(self):
        viewer = account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a")
        targets = (
            account("retailer-b", "admin", retailer_id="retailer-b"),
            account("staff-b", "end_user", retailer_id="retailer-b", parent_user_id="retailer-b"),
            account("customer-b", "customer", retailer_id="retailer-b"),
        )
        for target in targets:
            with self.subTest(role=target.role.code):
                self.assertTrue(account_in_retailer_scope(Mock(), viewer, target))
        self.assertFalse(account_in_retailer_scope(Mock(), viewer, account("root", "super_admin")))

    def test_retailer_account_list_is_global_but_excludes_super_admin(self):
        viewer = account("retailer-a", "admin", retailer_id="retailer-a")
        sql = str(build_account_list_query(Mock(), viewer).compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("super_admin", sql)
        self.assertIn("users.role_id", sql)
        self.assertNotIn("retailer-a", sql)
        self.assertNotIn("retailer-b", sql)

    def test_staff_account_list_is_global_but_excludes_super_admin_and_branch_filters(self):
        viewer = account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a")
        sql = str(build_account_list_query(Mock(), viewer).compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("super_admin", sql)
        self.assertIn("users.role_id", sql)
        self.assertNotIn("retailer-a", sql)
        self.assertNotIn("branch-a", sql)
        self.assertNotIn("branch-b", sql)

    def test_user_out_accepts_generated_kiosk_guest_email(self):
        guest = SimpleNamespace(
            id="guest-user",
            email="kiosk-93d2cfd9cbc142a8a0@guest.menmozhi.invalid",
            full_name="Kiosk Guest",
            role=SimpleNamespace(code="customer"),
            is_active=True,
        )

        result = user_out(guest)

        self.assertEqual(result.email, guest.email)
        self.assertEqual(result.role, "customer")


if __name__ == "__main__":
    unittest.main()
