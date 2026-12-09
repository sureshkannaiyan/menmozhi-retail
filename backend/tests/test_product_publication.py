import unittest
from types import SimpleNamespace

from app.api.catalog import initial_product_publication


class InitialProductPublicationTests(unittest.TestCase):
    def user_with_role(self, role_code):
        return SimpleNamespace(role=SimpleNamespace(code=role_code))

    def test_showroom_admin_products_are_published_immediately(self):
        for role_code in ("admin", "super_admin"):
            with self.subTest(role=role_code):
                self.assertEqual(
                    initial_product_publication(self.user_with_role(role_code)),
                    ("approved", True),
                )

    def test_staff_products_remain_in_the_approval_queue(self):
        for role_code in ("end_user", "customer", None):
            with self.subTest(role=role_code):
                user = (
                    self.user_with_role(role_code)
                    if role_code is not None
                    else SimpleNamespace(role=None)
                )
                self.assertEqual(
                    initial_product_publication(user),
                    ("pending_approval", False),
                )


if __name__ == "__main__":
    unittest.main()
