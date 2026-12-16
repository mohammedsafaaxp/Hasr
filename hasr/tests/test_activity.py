import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime

from hasr import abc, activity, stock_freeze
from hasr.api import counting as count_api
from hasr.api import receiving as api
from hasr.api import returns as returns_api
from hasr.api import sync
from hasr.api import transfers as transfers_api
from hasr.tests import fixtures as fx
from hasr.tests.test_counting import new_count
from hasr.tests.utils import HasrTestCase

LOG = "Hasr Activity Log"
SESSION = "Hasr Receiving Session"


def entries(**filters):
	return frappe.get_all(LOG, filters=filters, fields=["*"], order_by="creation asc, name asc")


def last(**filters):
	rows = frappe.get_all(LOG, filters=filters, fields=["*"], order_by="creation desc", limit=1)
	return rows[0] if rows else None


class TestActivityLog(HasrTestCase, FrappeTestCase):
	"""Every change made through hasr leaves one record: who, what, on which record, and how it ended."""

	def setUp(self):
		self.po = fx.make_po([("HASR-YOGURT", 10)])
		frappe.set_user(fx.COUNTER)
		self.s = api.start_session(self.po.name)
		self.po_item = self.s["lines"][0]["po_item"]

	def test_every_write_call_is_logged(self):
		checked = 0
		for module in (api, sync, count_api, returns_api, transfers_api):
			for name in dir(module):
				fn = getattr(module, name)
				if not callable(fn) or getattr(fn, "__module__", None) != module.__name__:
					continue
				methods = frappe.allowed_http_methods_for_whitelisted_func.get(fn)
				if fn in frappe.whitelisted and methods == ["POST"]:
					self.assertTrue(hasattr(fn, "hasr_activity"), f"{module.__name__}.{name} is not logged")
					checked += 1
		self.assertEqual(checked, 45)  # 17 receiving, 1 sync, 11 counting, 7 returns, 9 transfers

	def test_starting_a_shipment_is_logged_with_its_order(self):
		row = last(action="start_session")
		self.assertEqual((row.area, row.status, row.user), ("Receiving", "Done", fx.COUNTER))
		self.assertEqual((row.reference_doctype, row.reference_name), (SESSION, self.s["name"]))
		self.assertEqual(row.purchase_order, self.po.name)
		self.assertIn(self.po.name, row.details)

	def test_a_change_records_its_arguments_and_result(self):
		api.set_line(self.s["name"], self.po_item, 4)
		row = last(action="set_line", reference_name=self.s["name"])
		self.assertEqual(row.status, "Done")
		details = frappe.parse_json(row.details)
		self.assertEqual((details["po_item"], details["received_qty"]), (self.po_item, 4))
		self.assertGreaterEqual(row.duration_ms, 0)

	def test_a_refused_call_is_logged_and_leaves_no_change(self):
		frappe.set_user(fx.COUNTER_2)  # not their shipment
		self.assertRaises(frappe.PermissionError, api.set_line, self.s["name"], self.po_item, 99)
		row = last(action="set_line", reference_name=self.s["name"])
		self.assertEqual((row.status, row.user, row.error_type), ("Refused", fx.COUNTER_2, "PermissionError"))
		self.assertIn(fx.COUNTER, row.message)
		frappe.set_user(fx.COUNTER)
		self.assertEqual(api.get_session(self.s["name"])["lines"][0]["received_qty"], 0)

	def test_a_rule_refusal_undoes_what_the_call_wrote_first(self):
		self.assertRaises(frappe.ValidationError, api.set_line, self.s["name"], self.po_item, -1)
		self.assertEqual(last(action="set_line").status, "Refused")
		self.assertRaises(frappe.ValidationError, api.finish_session, self.s["name"])  # nothing scanned yet
		row = last(action="finish_session")
		self.assertEqual(row.status, "Refused")
		self.assertEqual(frappe.db.get_value(SESSION, self.s["name"], "status"), "Open")

	def test_an_unexpected_error_is_logged_as_error(self):
		@activity.logged("Receiving", action="hasr_test_boom")
		def boom():
			frappe.db.set_value(SESSION, self.s["name"], "supplier_delivery_note", "SHOULD-BE-UNDONE")
			raise KeyError("boom")

		self.assertRaises(KeyError, boom)
		row = last(action="hasr_test_boom")
		self.assertEqual((row.status, row.error_type), ("Error", "KeyError"))
		self.assertNotEqual(
			frappe.db.get_value(SESSION, self.s["name"], "supplier_delivery_note"), "SHOULD-BE-UNDONE"
		)

	def test_scans_are_logged_per_call_with_a_summary(self):
		sync.push_scans([fx.scan(self.s["name"], fx.YOGURT_UNIT), fx.scan(self.s["name"], "6287001234569")])
		row = last(action="push_scans")
		self.assertEqual(
			(row.area, row.reference_doctype, row.reference_name), ("Sync", SESSION, self.s["name"])
		)
		details = frappe.parse_json(row.details)
		self.assertEqual(details["scans"], "<2 items>")
		self.assertEqual(details["result"], {"applied": 1, "rejected": 1})

	def test_photos_are_never_copied_into_the_log(self):
		photo = "data:image/png;base64," + "A" * 5000
		self.assertRaises(frappe.ValidationError, api.attach_invoice, self.s["name"], photo)
		row = last(action="attach_invoice")
		self.assertNotIn("AAAA", row.details)
		self.assertIn("characters", frappe.parse_json(row.details)["data_url"])

	def test_the_device_comes_from_the_phone(self):
		frappe.local.form_dict["_device"] = "phone-1234"
		try:
			api.set_line(self.s["name"], self.po_item, 1)
		finally:
			frappe.local.form_dict.pop("_device", None)
		self.assertEqual(last(action="set_line").device_id, "phone-1234")

	def test_a_logged_call_inside_another_is_one_record(self):
		@activity.logged("Receiving", action="hasr_test_outer")
		def outer():
			return api.set_line(self.s["name"], self.po_item, 2)

		before = frappe.db.count(LOG, {"action": "set_line"})
		outer()
		self.assertEqual(frappe.db.count(LOG, {"action": "set_line"}), before)
		self.assertEqual(last(action="hasr_test_outer").status, "Done")

	def test_approval_is_logged_for_the_approver(self):
		sync.push_scans([fx.scan(self.s["name"], fx.YOGURT_UNIT, qty=10)])
		api.finish_session(self.s["name"])
		frappe.set_user(fx.SUPERVISOR)
		api.approve(self.s["name"])
		row = last(action="approve", area="Receiving")
		self.assertEqual((row.status, row.user, row.reference_name), ("Done", fx.SUPERVISOR, self.s["name"]))

	def test_counts_are_logged_from_creation_to_start(self):
		name = new_count(["HASR-CHEESE"])
		self.assertEqual([r.action for r in entries(reference_name=name)], ["create", "start"])
		row = last(reference_name=name, action="start")
		self.assertEqual(
			(row.area, row.user, row.warehouse), ("Count", fx.SUPERVISOR, fx.warehouse("Hasr Count"))
		)
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, count_api.start, name)
		self.assertEqual(last(reference_name=name, action="start").status, "Refused")

	def test_scheduled_jobs_are_logged(self):
		name = new_count(["HASR-CHEESE"], freeze=1)
		frappe.set_user("Administrator")
		frappe.db.set_value(
			"Hasr Stock Freeze", {"count_session": name}, "expires_at", add_to_date(now_datetime(), hours=-1)
		)
		stock_freeze.release_expired_freezes()
		row = last(reference_name=name, action="release_expired_freeze")
		self.assertEqual((row.area, row.status), ("Scheduler", "Done"))
		abc.recompute_abc_classes()
		self.assertIn("warehouses", last(action="recompute_abc_classes").details)

	def test_nobody_edits_or_writes_the_log(self):
		row = frappe.get_doc(LOG, last(action="start_session").name)
		frappe.set_user(fx.SUPERVISOR)
		self.assertTrue(frappe.has_permission(LOG, "read", user=fx.SUPERVISOR))
		for ptype in ("write", "create", "delete"):
			self.assertFalse(frappe.has_permission(LOG, ptype, user=fx.SUPERVISOR), ptype)
		self.assertFalse(frappe.has_permission(LOG, "read", user=fx.COUNTER))
		frappe.set_user("Administrator")
		row.status = "Refused"
		self.assertRaises(frappe.PermissionError, row.save)
		forged = frappe.get_doc({"doctype": LOG, "area": "Receiving", "action": "approve", "status": "Done"})
		self.assertRaises(frappe.PermissionError, forged.insert)

	def test_the_supervisor_can_open_the_log_in_desk(self):
		# a read-only DocType ("User Cannot Search") is left out of can_read, and Desk then refuses its list
		from frappe.utils.user import UserPermissions

		frappe.set_user(fx.SUPERVISOR)
		perms = UserPermissions(fx.SUPERVISOR)
		perms.build_permissions()
		self.assertIn(LOG, perms.can_read)

	def test_old_records_are_cleared_by_log_settings(self):
		old = last(action="start_session").name
		frappe.db.set_value(
			LOG, old, "creation", add_to_date(now_datetime(), days=-400), update_modified=False
		)
		frappe.get_doc(LOG, old).clear_old_logs(days=365)
		self.assertFalse(frappe.db.exists(LOG, old))
		self.assertIn(LOG, frappe.get_hooks("default_log_clearing_doctypes"))
