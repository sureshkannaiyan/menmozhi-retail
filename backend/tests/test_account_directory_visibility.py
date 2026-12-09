import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from sqlalchemy import select

from app.api.routes import account_in_retailer_scope, build_account_list_query
from app.models import User


def account(user_id, role, retailer_id=None, parent_user_id=None):
    return SimpleNamespace(
        id=user_id,
        role=SimpleNamespace(code=role),
        retailer_id=retailer_id,
        parent_user_id=parent_user_id,
    )


class AccountDirectoryVisibilityTests(unittest.TestCase):
    def test_super_admin_can_view_every_account_type(self):
        viewer = account("root", "super_admin")
        for target in (
            account("retailer-a", "admin", retailer_id="retailer-a"),
            account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a"),
            account("customer-a", "customer", retailer_id="retailer-a"),
        ):
            with self.subTest(role=target.role.code):
                self.assertTrue(account_in_retailer_scope(Mock(), viewer, target))

    def test_retailer_can_view_own_retailer_account_and_child_retailer(self):
        viewer = account("retailer-a", "admin", retailer_id="retailer-a")
        self.assertTrue(account_in_retailer_scope(Mock(), viewer, viewer))
        child = account("retailer-child", "admin", retailer_id="retailer-child", parent_user_id="retailer-a")
        self.assertTrue(account_in_retailer_scope(Mock(), viewer, child))

    def test_retailer_cannot_view_an_unrelated_retailer(self):
        viewer = account("retailer-a", "admin", retailer_id="retailer-a")
        other = account("retailer-b", "admin", retailer_id="retailer-b")
        self.assertFalse(account_in_retailer_scope(Mock(), viewer, other))

    def test_staff_can_view_parent_retailer_but_not_other_retailers(self):
        viewer = account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a")
        parent = account("retailer-a", "admin", retailer_id="retailer-a")
        other = account("retailer-b", "admin", retailer_id="retailer-b")
        self.assertTrue(account_in_retailer_scope(Mock(), viewer, parent))
        self.assertFalse(account_in_retailer_scope(Mock(), viewer, other))

    def test_retailer_account_directory_query_includes_retailers_staff_and_customers_in_tenant(self):
        db = Mock()
        db.scalars.return_value.all.return_value = []
        viewer = account("retailer-a", "admin", retailer_id="retailer-a")
        sql = str(build_account_list_query(db, viewer).compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("users.id = 'retailer-a'", sql)
        self.assertIn("users.parent_user_id = 'retailer-a'", sql)
        self.assertIn("users.retailer_id = 'retailer-a'", sql)
        self.assertIn("users.role_id", sql)
        self.assertNotIn("retailer-b", sql)

    def test_staff_account_directory_query_is_branch_scoped(self):
        db = Mock()
        db.scalars.return_value.all.return_value = ["branch-a"]
        viewer = account("staff-a", "end_user", retailer_id="retailer-a", parent_user_id="retailer-a")
        sql = str(build_account_list_query(db, viewer).compile(compile_kwargs={"literal_binds": True}))

        self.assertIn("users.id = 'retailer-a'", sql)
        self.assertIn("users.retailer_id = 'retailer-a'", sql)
        self.assertIn("branch-a", sql)
        self.assertNotIn("branch-b", sql)
        self.assertNotIn("retailer-b", sql)

    def test_super_admin_account_directory_query_is_unfiltered(self):
        db = Mock()
        viewer = account("root", "super_admin")
        query = build_account_list_query(db, viewer)
        self.assertEqual(str(query.whereclause), "None")


if __name__ == "__main__":
    unittest.main()
