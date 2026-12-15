import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase


class TestSync(HasrTestCase, FrappeTestCase):
	def setUp(self):
		self.po = fx.make_po([("HASR-MILK", 4, "Box", 12), ("HASR-YOGURT", 36)])
		frappe.set_user(fx.COUNTER)
		self.session = api.start_session(self.po.name)["name"]

	def received(self, item_code):
		lines = api.get_session(self.session)["lines"]
		return next(l["received_qty"] for l in lines if l["item_code"] == item_code)

	def test_unit_and_case_scan(self):
		out = sync.push_scans([fx.scan(self.session, fx.MILK_UNIT)])
		self.assertEqual(out["results"][0]["status"], "applied")
		self.assertEqual(self.received("HASR-MILK"), 1)
		out = sync.push_scans([fx.scan(self.session, fx.MILK_CASE)])
		r = out["results"][0]
		self.assertEqual((r["status"], r["uom"], r["conversion_factor"], r["qty_stock_uom"]), ("applied", "Box", 12, 12))
		self.assertEqual(self.received("HASR-MILK"), 13)
		sync.push_scans([fx.scan(self.session, fx.MILK_CASE, qty=2)])
		self.assertEqual(self.received("HASR-MILK"), 37)

	def test_idempotent_push(self):
		scan = fx.scan(self.session, fx.MILK_CASE, uuid="7f1c2a9e-0b7d-4c55-9d1e-3f2b6a8c9d10")
		first = sync.push_scans([scan])
		second = sync.push_scans([scan, scan])
		self.assertEqual(first["results"][0]["status"], "applied")
		self.assertEqual([r["status"] for r in second["results"]], ["duplicate", "duplicate"])
		self.assertEqual(self.received("HASR-MILK"), 12)
		self.assertEqual(frappe.db.count("Hasr Scan", {"client_uuid": scan["client_uuid"]}), 1)

	def test_same_uuid_in_one_batch(self):
		scan = fx.scan(self.session, fx.YOGURT_UNIT)
		out = sync.push_scans([scan, scan])
		self.assertEqual([r["status"] for r in out["results"]], ["applied", "duplicate"])
		self.assertEqual(self.received("HASR-YOGURT"), 1)

	def test_unknown_barcode_rejected_and_logged(self):
		out = sync.push_scans([fx.scan(self.session, "6287001234569", uuid="unknown-scan-0001")])
		r = out["results"][0]
		self.assertEqual((r["status"], r["code"]), ("rejected", "unknown_barcode"))
		self.assertFalse(frappe.db.exists("Item Barcode", {"barcode": "6287001234569"}))
		self.assertEqual(frappe.db.get_value("Hasr Scan", {"client_uuid": "unknown-scan-0001"}, "status"), "Rejected")
		replay = sync.push_scans([fx.scan(self.session, "6287001234569", uuid="unknown-scan-0001")])
		self.assertEqual(replay["results"][0]["status"], "duplicate")

	def test_counter_cannot_create_item(self):
		self.assertFalse(frappe.has_permission("Item", "create", user=fx.COUNTER))
		self.assertRaises(
			frappe.PermissionError,
			frappe.get_doc({"doctype": "Item", "item_code": "HASR-PHONE-MADE", "item_group": "All Item Groups", "stock_uom": "Nos"}).insert,
		)

	def test_item_not_on_po_is_refused_until_reported(self):
		out = sync.push_scans([fx.scan(self.session, fx.BUTTER_UNIT)])
		r = out["results"][0]
		self.assertEqual((r["status"], r["code"], r["reason"]), ("rejected", "not_on_order", "not_on_po"))
		self.assertIn("not on this purchase order", r["message"])
		self.assertEqual(r["item_code"], "HASR-BUTTER")
		self.assertFalse(
			[u for u in api.get_session(self.session)["unknown_barcodes"] if u["kind"] == "Not on order"],
			"nothing recorded before the worker reports it",
		)

	def test_item_not_on_po_reported_becomes_exception(self):
		report = {"report_not_on_order": 1}
		out = sync.push_scans([fx.scan(self.session, fx.BUTTER_UNIT, **report), fx.scan(self.session, fx.BUTTER_UNIT, qty=2, **report)])
		r = out["results"][0]
		self.assertEqual((r["status"], r["code"]), ("exception", "not_on_po"))
		self.assertIn("Not on purchase order", r["message"])
		self.assertEqual(sum(l["received_qty"] for l in out["lines"]), 0, "not counted on any line")
		exceptions = [u for u in api.get_session(self.session)["unknown_barcodes"] if u["kind"] == "Not on order"]
		self.assertEqual(len(exceptions), 1, "repeated reports add to one exception")
		self.assertEqual((exceptions[0]["item_code"], exceptions[0]["qty"]), ("HASR-BUTTER", 3))

	def test_supervisor_adds_the_item_to_the_order(self):
		report = {"report_not_on_order": 1}
		sync.push_scans(
			[
				fx.scan(self.session, fx.YOGURT_UNIT),
				fx.scan(self.session, fx.BUTTER_UNIT, qty=3, **report),
				fx.scan(self.session, fx.CREAM_UNIT, qty=2, **report),
			]
		)
		api.finish_session(self.session)
		rows_before = {r.name: (r.item_code, r.qty, r.rate) for r in frappe.get_doc("Purchase Order", self.po.name).items}
		exceptions = {u["item_code"]: u for u in api.get_session(self.session)["unknown_barcodes"]}
		self.assertNotIn("suggested_rate", exceptions["HASR-BUTTER"], "purchase prices are not for the phone")
		self.assertRaises(frappe.PermissionError, api.add_to_order, exceptions["HASR-BUTTER"]["name"], 3)

		frappe.set_user(fx.SUPERVISOR)
		butter = next(u for u in api.get_review(self.session)["unknown_barcodes"] if u["item_code"] == "HASR-BUTTER")
		self.assertIn("suggested_rate", butter)
		out = api.add_to_order(butter["name"], 3, 2.5)
		line = next(l for l in out["lines"] if l["item_code"] == "HASR-BUTTER")
		self.assertEqual(line["received_qty"], 3)

		po = frappe.get_doc("Purchase Order", self.po.name)
		self.assertEqual(po.docstatus, 1)
		new_row = next(r for r in po.items if r.name == line["po_item"])
		self.assertEqual((new_row.item_code, new_row.qty, new_row.rate), ("HASR-BUTTER", 3, 2.5))
		for name, before in rows_before.items():
			row = next(r for r in po.items if r.name == name)
			self.assertEqual((row.item_code, row.qty, row.rate), before, "existing rows are kept as they were")
		self.assertEqual(frappe.db.get_value("Hasr Unknown Barcode", butter["name"], "status"), "Added to order")
		self.assertRaises(frappe.ValidationError, api.add_to_order, butter["name"], 3)

		# a batch item needs its expiry date
		cream = exceptions["HASR-CREAM-B"]["name"]
		self.assertRaisesRegex(frappe.ValidationError, "Enter its expiry date", api.add_to_order, cream, 2)
		expiry = frappe.utils.add_days(frappe.utils.nowdate(), 90)
		out = api.add_to_order(cream, 2, None, expiry)
		cream_line = next(l for l in out["lines"] if l["item_code"] == "HASR-CREAM-B")
		self.assertEqual([(b["expiry_date"], b["qty"]) for b in cream_line["batches"]], [(expiry, 2)])

		# the quantities and rates were the supervisor's own: someone else approves
		self.assertIn("added items", api.get_review(self.session)["approve_block_reason"])
		self.assertRaisesRegex(frappe.PermissionError, "added items", api.approve, self.session)
		frappe.set_user(fx.SUPERVISOR_2)
		self.assertIsNone(api.get_review(self.session)["approve_block_reason"])
		pr = frappe.get_doc("Purchase Receipt", api.approve(self.session)["purchase_receipt"])
		row = next(r for r in pr.items if r.item_code == "HASR-BUTTER")
		self.assertEqual((row.purchase_order, row.purchase_order_item, row.qty), (self.po.name, line["po_item"], 3))
		self.assertTrue(next(r for r in pr.items if r.item_code == "HASR-CREAM-B").batch_no)

	def test_a_scan_id_tells_nothing_about_someone_elses_scan(self):
		scan = fx.scan(self.session, fx.YOGURT_UNIT, uuid="shared-uuid-0001")
		sync.push_scans([scan])
		other = fx.make_po([("HASR-YOGURT", 5)])
		frappe.set_user(fx.COUNTER_2)
		theirs = api.start_session(other.name)["name"]
		r = sync.push_scans([fx.scan(theirs, fx.YOGURT_UNIT, uuid="shared-uuid-0001")])["results"][0]
		self.assertEqual((r["status"], r["po_item"], r["item_code"]), ("duplicate", None, None))

	def test_identify(self):
		case = api.identify(self.session, fx.MILK_CASE)
		self.assertEqual((case["status"], case["uom"]), ("line", "Box"))
		self.assertEqual(api.identify(self.session, "HASR-MILK")["uom"], None, "an item code does not say the unit")
		butter = api.identify(self.session, fx.BUTTER_UNIT)
		self.assertEqual((butter["status"], butter["reason"]), ("not_on_order", "not_on_po"))
		self.assertEqual(api.identify(self.session, "0000000000000")["status"], "unknown")
		self.assertEqual(frappe.db.count("Hasr Scan", {"session": self.session}), 0, "identify counts nothing")

	def test_not_on_order_blocks_approval_until_returned(self):
		sync.push_scans([fx.scan(self.session, fx.YOGURT_UNIT), fx.scan(self.session, fx.BUTTER_UNIT, report_not_on_order=1)])
		api.finish_session(self.session)
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.ValidationError, "not on the order", api.approve, self.session)
		exception = next(u for u in api.get_session(self.session)["unknown_barcodes"] if u["kind"] == "Not on order")
		self.assertRaisesRegex(frappe.ValidationError, "Return it to the supplier", api.link_unknown_barcode, exception["name"], "HASR-YOGURT")
		api.dismiss_unknown_barcode(exception["name"])
		self.assertEqual(api.approve(self.session)["status"], "Approved")

	def test_undo(self):
		scan = fx.scan(self.session, fx.MILK_CASE)
		sync.push_scans([scan])
		undo = fx.scan(self.session, None, undo_of=scan["client_uuid"])
		out = sync.push_scans([undo, undo])
		self.assertEqual([r["status"] for r in out["results"]], ["applied", "duplicate"])
		self.assertEqual(self.received("HASR-MILK"), 0)
		self.assertEqual(frappe.db.get_value("Hasr Scan", {"client_uuid": scan["client_uuid"]}, "undone"), 1)
		again = sync.push_scans([fx.scan(self.session, None, undo_of=scan["client_uuid"])])
		self.assertEqual(again["results"][0]["code"], "nothing_to_undo")

	def test_scans_refused_once_pending(self):
		sync.push_scans([fx.scan(self.session, fx.YOGURT_UNIT)])
		api.finish_session(self.session)
		out = sync.push_scans([fx.scan(self.session, fx.YOGURT_UNIT)])
		self.assertEqual(out["results"][0]["status"], "rejected")
		self.assertEqual(self.received("HASR-YOGURT"), 1)

	def test_invalid_uuid(self):
		out = sync.push_scans([fx.scan(self.session, fx.YOGURT_UNIT, uuid="x")])
		self.assertEqual(out["results"][0]["code"], "invalid")

	def test_scans_accepts_json_string(self):
		out = sync.push_scans(frappe.as_json([fx.scan(self.session, fx.YOGURT_UNIT)]))
		self.assertEqual(out["results"][0]["status"], "applied")


class TestTypedItems(HasrTestCase, FrappeTestCase):
	def setUp(self):
		self.po = fx.make_po([("HASR-MILK", 4, "Box", 12), ("HASR-YOGURT", 10)])
		frappe.set_user(fx.COUNTER)
		self.session = api.start_session(self.po.name)["name"]

	def received(self, item_code):
		return next(l["received_qty"] for l in api.get_session(self.session)["lines"] if l["item_code"] == item_code)

	def test_typed_item_code_with_unit(self):
		out = sync.push_scans([fx.scan(self.session, None, item_code="HASR-MILK", uom="Box", qty=2)])
		r = out["results"][0]
		self.assertEqual((r["status"], r["uom"], r["qty_stock_uom"]), ("applied", "Box", 24))
		sync.push_scans([fx.scan(self.session, None, item_code="HASR-MILK", qty=3)])  # no unit: stock unit
		self.assertEqual(self.received("HASR-MILK"), 27)

	def test_scan_with_quantity(self):
		sync.push_scans([fx.scan(self.session, fx.MILK_CASE, qty=3)])  # scanned once, 3 boxes typed
		self.assertEqual(self.received("HASR-MILK"), 36)

	def test_item_code_in_barcode_field_asks_for_unit(self):
		r = sync.push_scans([fx.scan(self.session, "HASR-YOGURT")])["results"][0]
		self.assertEqual((r["status"], r["code"]), ("rejected", "use_item_entry"))
		self.assertEqual(self.received("HASR-YOGURT"), 0)

	def test_typed_unknown_item_and_bad_unit(self):
		r = sync.push_scans([fx.scan(self.session, None, item_code="NO-SUCH-ITEM")])["results"][0]
		self.assertEqual(r["code"], "unknown_item")
		r = sync.push_scans([fx.scan(self.session, None, item_code="HASR-YOGURT", uom="Box")])["results"][0]
		self.assertEqual(r["status"], "rejected")
