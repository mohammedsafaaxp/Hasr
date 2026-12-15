import base64

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, nowdate

from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase

PNG = "data:image/png;base64," + base64.b64encode(
	bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")
).decode()


def line_of(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)


def set_rejected_warehouse(name):
	frappe.db.set_single_value("Hasr Settings", "rejected_warehouse", name)
	frappe.clear_document_cache("Hasr Settings", "Hasr Settings")


class TestRejectedGoods(HasrTestCase, FrappeTestCase):
	"""Damaged or refused goods (owner decision): recorded on the phone, received into a quarantine warehouse."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.quarantine = fx.warehouse("Hasr Quarantine")
		set_rejected_warehouse(self.quarantine)
		self.po = fx.make_po([("HASR-YOGURT", 10), ("HASR-CREAM-B", 6)])
		frappe.set_user(fx.COUNTER)
		self.s = api.start_session(self.po.name)
		self.yogurt = line_of(self.s, "HASR-YOGURT")["po_item"]
		self.cream = line_of(self.s, "HASR-CREAM-B")["po_item"]

	def tearDown(self):
		frappe.set_user("Administrator")
		set_rejected_warehouse(None)

	def test_rejected_goods_go_to_the_quarantine_warehouse(self):
		self.assertTrue(self.s["rejected_enabled"])
		sync.push_scans([fx.scan(self.s["name"], fx.YOGURT_UNIT, qty=10)])
		out = api.set_rejected(self.s["name"], self.yogurt, 2, "Damaged", "crushed carton", PNG)
		line = line_of(out, "HASR-YOGURT")
		self.assertEqual((line["received_qty"], line["rejected_qty"], line["rejected_reason"]), (10, 2, "Damaged"))
		self.assertTrue(line["rejected_photo"])
		d1, d2 = add_days(nowdate(), 30), add_days(nowdate(), 60)
		api.set_line(self.s["name"], self.cream, 6, [{"expiry_date": d1, "qty": 2}, {"expiry_date": d2, "qty": 4}])
		api.set_rejected(self.s["name"], self.cream, 3, "Wrong temperature")
		api.finish_session(self.s["name"])

		frappe.set_user(fx.SUPERVISOR)
		self.assertTrue(any("rejected" in p for p in api.get_review(self.s["name"])["match_problems"]))
		self.assertRaises(frappe.ValidationError, api.quick_approve, self.s["name"])
		pr = frappe.get_doc("Purchase Receipt", api.approve(self.s["name"], submit=1)["purchase_receipt"])
		self.assertEqual(pr.docstatus, 1)
		yogurt = [r for r in pr.items if r.item_code == "HASR-YOGURT"]
		self.assertEqual([(r.qty, r.rejected_qty, r.rejected_warehouse) for r in yogurt], [(8, 2, self.quarantine)])
		cream = sorted(
			(str(frappe.db.get_value("Batch", r.batch_no, "expiry_date")), r.qty, r.rejected_qty)
			for r in pr.items
			if r.item_code == "HASR-CREAM-B"
		)
		self.assertEqual(cream, [(d1, 0, 2), (d2, 3, 1)], "rejected from the first expiry date on")
		self.assertIn("Rejected", pr.remarks)
		self.assertEqual(
			flt(frappe.db.get_value("Bin", {"item_code": "HASR-YOGURT", "warehouse": self.quarantine}, "actual_qty")), 2
		)
		# rejected goods still came from the supplier: the order counts them as received
		self.assertEqual(frappe.db.get_value("Purchase Order", self.po.name, "per_received"), 100)
		self.assertTrue(
			frappe.db.exists("File", {"attached_to_doctype": "Purchase Receipt", "attached_to_name": pr.name, "file_name": ["like", "rejected-%"]})
		)

	def test_rejected_goods_need_a_reason_and_cannot_exceed_what_arrived(self):
		api.set_line(self.s["name"], self.yogurt, 4)
		self.assertRaisesRegex(frappe.ValidationError, "more than", api.set_rejected, self.s["name"], self.yogurt, 5, "Damaged")
		self.assertRaisesRegex(frappe.ValidationError, "why", api.set_rejected, self.s["name"], self.yogurt, 1, None)
		api.set_rejected(self.s["name"], self.yogurt, 1, "Other")
		out = api.set_line(self.s["name"], self.yogurt, 0)  # nothing left: nothing rejected either
		self.assertEqual(line_of(out, "HASR-YOGURT")["rejected_qty"], 0)

	def test_off_until_a_rejected_goods_warehouse_is_set(self):
		frappe.set_user("Administrator")
		set_rejected_warehouse(None)
		frappe.set_user(fx.COUNTER)
		self.assertFalse(api.get_session(self.s["name"])["rejected_enabled"])
		api.set_line(self.s["name"], self.yogurt, 4)
		self.assertRaisesRegex(frappe.ValidationError, "Rejected Goods Warehouse", api.set_rejected, self.s["name"], self.yogurt, 1, "Damaged")


class TestCloseRestOfOrder(HasrTestCase, FrappeTestCase):
	"""The supplier will not send the rest (owner decision): the approver closes it with the receipt."""

	def setUp(self):
		self.po = fx.make_po([("HASR-YOGURT", 10)])
		frappe.set_user(fx.COUNTER)
		self.s = api.start_session(self.po.name)
		api.set_line(self.s["name"], self.s["lines"][0]["po_item"], 6)

	def test_the_order_closes_when_the_receipt_is_submitted(self):
		api.finish_session(self.s["name"], remaining_expected="Supplier will not send")
		frappe.set_user(fx.SUPERVISOR)
		pr = api.approve(self.s["name"], submit=0, close_rest=1)["purchase_receipt"]
		self.assertNotEqual(frappe.db.get_value("Purchase Order", self.po.name, "status"), "Closed", "not before the receipt")
		frappe.set_user("Administrator")
		frappe.get_doc("Purchase Receipt", pr).submit()
		self.assertEqual(frappe.db.get_value("Purchase Order", self.po.name, "status"), "Closed")
		self.assertTrue(
			frappe.db.exists("Hasr Activity Log", {"action": "close_rest_of_order", "reference_name": self.s["name"]})
		)

	def test_only_when_the_supplier_will_not_send(self):
		api.finish_session(self.s["name"], remaining_expected="Still coming")
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.ValidationError, "will not send", api.approve, self.s["name"], None, 1, 1)
		api.approve(self.s["name"], submit=1)
		self.assertNotEqual(frappe.db.get_value("Purchase Order", self.po.name, "status"), "Closed")
