"""The supervisor's review on the phone calls the same API as Desk: a counter is refused every action, and the
phone gets the reasons a supervisor may not approve."""

import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.api import i18n
from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase

PHOTO = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


class TestSupervisorPhone(HasrTestCase, FrappeTestCase):
	def pending(self, rows, user=fx.COUNTER, scans=()):
		po = fx.make_po(rows)
		frappe.set_user(user)
		s = api.start_session(po.name)
		if scans:
			sync.push_scans([fx.scan(s["name"], *a) for a in scans])
		return po, s

	def test_boot_tells_the_phone_who_reviews(self):
		frappe.set_user(fx.COUNTER)
		boot = i18n.get_boot()
		self.assertEqual((boot["is_supervisor"], boot["can_approve"], boot["can_submit_receipt"]), (False, False, False))
		frappe.set_user(fx.SUPERVISOR)
		boot = i18n.get_boot()
		self.assertTrue(boot["is_supervisor"] and boot["can_approve"])
		self.assertEqual(boot["can_submit_receipt"], bool(frappe.has_permission("Purchase Receipt", "submit")))
		frappe.set_user("Guest")
		self.assertFalse(i18n.get_boot()["is_supervisor"])

	def test_a_counter_cannot_use_the_review(self):
		report = {"report_not_on_order": 1}
		po, s = self.pending([("HASR-CHEESE", 10)])
		name = s["name"]
		line = s["lines"][0]["po_item"]
		api.set_line(name, line, 12)
		unknown = api.report_unknown_barcode(name, "62870" + frappe.generate_hash(length=8), 1)
		sync.push_scans([{**fx.scan(name, fx.BUTTER_UNIT, qty=2), **report}])
		not_on_order = next(u for u in api.get_session(name)["unknown_barcodes"] if u["kind"] == "Not on order")
		api.report_mismatch(name, line, 1, PHOTO)
		mismatch = frappe.db.get_value("Hasr Item Mismatch", {"session": name}, "name")
		api.finish_session(name)

		frappe.set_user(fx.COUNTER_2)
		self.assertRaises(frappe.PermissionError, api.todays_shipments)
		self.assertRaises(frappe.PermissionError, api.get_review, name)  # someone else's shipment
		for call in (
			lambda: api.decide_line(name, line, "Accept"),
			lambda: api.approve(name, submit=1),
			lambda: api.send_back(name, "recount"),
			lambda: api.decide_mismatch(mismatch, "Wrong"),
			lambda: api.link_unknown_barcode(unknown["name"], "HASR-CHEESE"),
			lambda: api.dismiss_unknown_barcode(unknown["name"]),
			lambda: api.add_to_order(not_on_order["name"], 2),
		):
			self.assertRaises(frappe.PermissionError, call)
		# the counter who received it cannot decide on it either
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.decide_line, name, line, "Cap")
		self.assertRaises(frappe.PermissionError, api.approve, name)

		frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value("Hasr Receiving Session", name, "status"), "Pending Approval")
		self.assertEqual(frappe.db.get_value("Hasr Unknown Barcode", unknown["name"], "status"), "Open")
		self.assertEqual(frappe.db.get_value("Hasr Item Mismatch", mismatch, "status"), "Open")
		self.assertEqual(len(frappe.get_doc("Purchase Order", po.name).items), 1)

	def test_the_phone_gets_the_reason_a_supervisor_who_received_it_cannot_approve(self):
		_po, s = self.pending([("HASR-YOGURT", 4)], user=fx.SUPERVISOR, scans=[(fx.YOGURT_UNIT, None, 4)])
		api.finish_session(s["name"])
		review = api.get_review(s["name"])
		self.assertIn("You received this shipment", review["approval_block_reason"])
		self.assertIn("You received this shipment", review["approve_block_reason"])
		row = next(r for r in api.todays_shipments() if r["name"] == s["name"])
		self.assertIn("You received this shipment", row["approval_block_reason"])
		self.assertRaises(frappe.PermissionError, api.send_back, s["name"], "x")

		frappe.set_user(fx.SUPERVISOR_2)
		review = api.get_review(s["name"])
		self.assertIsNone(review["approval_block_reason"])
		self.assertIsNone(review["approve_block_reason"])
		self.assertEqual(review["received_by_name"], frappe.utils.get_fullname(fx.SUPERVISOR))
		row = next(r for r in api.todays_shipments() if r["name"] == s["name"])
		self.assertEqual((row["status"], row["problems"], row["approval_block_reason"]), ("Pending Approval", [], None))

	def test_waiting_time_is_counted_on_the_server_clock(self):
		"""The site's times are in its own time zone, which may not be the phone's: the server sends the minutes."""
		from frappe.utils import add_to_date, now_datetime

		_po, s = self.pending([("HASR-YOGURT", 4)], scans=[(fx.YOGURT_UNIT, None, 4)])
		api.finish_session(s["name"])
		frappe.db.set_value("Hasr Receiving Session", s["name"], "finished_at", add_to_date(now_datetime(), minutes=-42))
		frappe.set_user(fx.SUPERVISOR)
		row = next(r for r in api.todays_shipments() if r["name"] == s["name"])
		self.assertIn(row["waiting_minutes"], (42, 43))
		self.assertIn(api.get_review(s["name"])["waiting_minutes"], (42, 43))

	def test_adding_to_the_order_from_the_phone(self):
		report = {"report_not_on_order": 1}
		_po, s = self.pending([("HASR-YOGURT", 4)], scans=[(fx.YOGURT_UNIT,)])
		sync.push_scans([{**fx.scan(s["name"], fx.BUTTER_UNIT, qty=3), **report}])
		api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		butter = next(u for u in api.get_review(s["name"])["unknown_barcodes"] if u["kind"] == "Not on order")
		# the phone sends what was typed: unclear text is refused, Arabic digits are read
		self.assertRaisesRegex(frappe.ValidationError, "not clear", api.add_to_order, butter["name"], "2,5")
		self.assertRaisesRegex(frappe.ValidationError, "negative", api.add_to_order, butter["name"], "3", "-1")
		out = api.add_to_order(butter["name"], "٣", "٢٫٥")
		line = next(l for l in out["lines"] if l["item_code"] == "HASR-BUTTER")
		self.assertEqual(line["received_qty"], 3)
		self.assertEqual(frappe.db.get_value("Purchase Order Item", line["po_item"], "rate"), 2.5)

		# they may still decide and send back, but someone else approves
		review = api.get_review(s["name"])
		self.assertIsNone(review["approval_block_reason"])
		self.assertIn("added items", review["approve_block_reason"])
		row = next(r for r in api.todays_shipments() if r["name"] == s["name"])
		self.assertIn("added items", row["approval_block_reason"])
		self.assertRaisesRegex(frappe.PermissionError, "added items", api.approve, s["name"], None, 1)
		frappe.set_user(fx.SUPERVISOR_2)
		self.assertEqual(api.approve(s["name"])["status"], "Approved")
