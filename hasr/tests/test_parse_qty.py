import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.api import parse_qty


class TestParseQty(FrappeTestCase):
	def test_plain_and_grouped_numbers(self):
		self.assertEqual(parse_qty("12"), 12)
		self.assertEqual(parse_qty(" 2.5 "), 2.5)
		self.assertEqual(parse_qty(".5"), 0.5)
		self.assertEqual(parse_qty("1,000"), 1000)
		self.assertEqual(parse_qty("12,345.5"), 12345.5)
		self.assertEqual(parse_qty(7), 7)

	def test_arabic_indic_digits(self):
		self.assertEqual(parse_qty("١٢"), 12)
		self.assertEqual(parse_qty("٢٫٥"), 2.5)
		self.assertEqual(parse_qty("۱۲"), 12)
		self.assertEqual(parse_qty("١٬٠٠٠"), 1000)

	def test_an_ambiguous_comma_is_refused_not_guessed(self):
		for value in ("2,5", "1,00", "12,3456", "٢,٥"):
			with self.assertRaises(frappe.ValidationError, msg=value):
				parse_qty(value)

	def test_garbage_is_refused(self):
		for value in ("", "abc", "1e5", "inf", "nan", "1_000", "--1", "1.2.3", True, None):
			with self.assertRaises(frappe.ValidationError, msg=repr(value)):
				parse_qty(value)

	def test_negative_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			parse_qty("-3")
