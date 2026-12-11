import unittest

from cart import total


class CartTests(unittest.TestCase):
    def test_small_order_pays_shipping(self):
        self.assertEqual(total({"bread": 2}), 1190)

    def test_ten_items_get_bulk_discount(self):
        self.assertEqual(total({"apple": 10}), 1065)

    def test_member_discount(self):
        self.assertEqual(total({"coffee": 5}, is_member=True), 5400)

    def test_discount_can_remove_free_shipping(self):
        self.assertEqual(total({"coffee": 3, "cheese": 2}, is_member=True), 5270)


if __name__ == "__main__":
    unittest.main()
