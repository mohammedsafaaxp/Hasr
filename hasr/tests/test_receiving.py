import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase


def line_of(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)


class TestReceiving(HasrTestCase, FrappeTestCase):
	def start(self, po, user=fx.COUNTER):
		frappe.set_user(user)
		return api.start_session(po.name)

	def test_counter_sees_only_permitted_open_orders(self):
		main = fx.make_po([("HASR-MILK", 5)])
		second = fx.make_po([("HASR-MILK", 5)], wh=fx.warehouse("Hasr Second"))
		draft = fx.make_po([("HASR-MILK", 5)], submit=False)
		closed = fx.make_po([("HASR-MILK", 5)])
		closed.update_status("Closed")

		frappe.set_user("Administrator")
		perm = frappe.get_doc(
			{"doctype": "User Permission", "user": fx.COUNTER_2, "allow": "Warehouse", "for_value": fx.warehouse("Hasr Main")}
		).insert(ignore_permissions=True)
		try:
			frappe.set_user(fx.COUNTER_2)
			names = {o.name for o in api.list_open_orders()}
			self.assertIn(main.name, names)
			self.assertNotIn(second.name, names)
			self.assertNotIn(draft.name, names)
			self.assertNotIn(closed.name, names)
			self.assertRaises(frappe.PermissionError, api.start_session, second.name)
			self.assertRaises(frappe.PermissionError, api.list_open_orders, fx.warehouse("Hasr Second"))
			self.assertEqual([w.name for w in api.list_warehouses()], [fx.warehouse("Hasr Main")])

			frappe.set_user(fx.COUNTER)  # no user permissions: every warehouse
			names = {o.name for o in api.list_open_orders()}
			self.assertTrue({main.name, second.name} <= names)
		finally:
			frappe.set_user("Administrator")
			perm.delete(ignore_permissions=True)

	def test_users_without_hasr_role_are_refused(self):
		fx.user("hasr.nobody@example.com", ["Stock User"])
		frappe.set_user("hasr.nobody@example.com")
		self.assertRaises(frappe.PermissionError, api.list_open_orders)

	def test_start_session_snapshots_lines(self):
		po = fx.make_po([("HASR-MILK", 2, "Box", 12), ("HASR-YOGURT", 36)])
		s = self.start(po)
		self.assertEqual(s["status"], "Open")
		self.assertEqual(s["shipment_no"], 1)
		self.assertEqual(s["received_by"], fx.COUNTER)
		milk = line_of(s, "HASR-MILK")
		self.assertEqual((milk["ordered_qty"], milk["pending_qty"], milk["stock_uom"]), (24, 24, "Nos"))
		self.assertEqual(s["supplier_name"], "Northfield Dairy Co.")

	def test_second_open_session_fails(self):
		po = fx.make_po([("HASR-MILK", 5)])
		first = self.start(po)
		frappe.set_user(fx.COUNTER_2)
		with self.assertRaisesRegex(frappe.ValidationError, f"already has an open receiving session {first['name']}"):
			api.start_session(po.name)

		# the unique index catches the race even if validate is bypassed
		frappe.set_user("Administrator")
		doc = frappe.get_doc(
			{"doctype": "Hasr Receiving Session", "purchase_order": po.name, "status": "Open", "open_lock": po.name}
		)
		doc.flags.ignore_validate = True
		self.assertRaises(frappe.UniqueValidationError, doc.insert, ignore_permissions=True)

	def test_second_session_allowed_after_finish(self):
		po = fx.make_po([("HASR-MILK", 10)])
		s = self.start(po)
		sync.push_scans([fx.scan(s["name"], fx.MILK_UNIT, qty=4)])
		api.finish_session(s["name"], "DN-1", "Still coming")
		s2 = self.start(po, fx.COUNTER_2)
		self.assertEqual(s2["shipment_no"], 2)
		# remaining excludes the shipment still pending approval
		self.assertEqual(line_of(s2, "HASR-MILK")["pending_qty"], 6)

	def test_counter_cannot_touch_others_session(self):
		po = fx.make_po([("HASR-MILK", 5)])
		s = self.start(po)
		frappe.set_user(fx.COUNTER_2)
		self.assertRaises(frappe.PermissionError, api.get_session, s["name"])
		self.assertRaises(frappe.PermissionError, api.set_line, s["name"], s["lines"][0]["po_item"], 1)

	def test_set_line_combines_with_scans(self):
		po = fx.make_po([("HASR-MILK", 30)])
		s = self.start(po)
		po_item = s["lines"][0]["po_item"]
		sync.push_scans([fx.scan(s["name"], fx.MILK_UNIT), fx.scan(s["name"], fx.MILK_UNIT)])
		out = api.set_line(s["name"], po_item, 10)
		self.assertEqual(out["lines"][0]["received_qty"], 10)
		self.assertEqual(out["lines"][0]["rejected_qty"], 0, "nothing rejected unless the worker says so")
		out = sync.push_scans([fx.scan(s["name"], fx.MILK_UNIT)])  # a later scan adds on top
		self.assertEqual(out["lines"][0]["received_qty"], 11)
		self.assertRaises(frappe.ValidationError, api.set_line, s["name"], po_item, -1)

	def test_over_allowance_accept_and_cap(self):
		po = fx.make_po([("HASR-CHEESE", 48), ("HASR-YOGURT", 10)])  # cheese allowance 5% → 50.4
		s = self.start(po)
		cheese = line_of(s, "HASR-CHEESE")["po_item"]
		yogurt = line_of(s, "HASR-YOGURT")["po_item"]
		out = api.set_line(s["name"], cheese, 50)
		self.assertEqual(line_of(out, "HASR-CHEESE")["over_allowance_state"], "OK")
		out = api.set_line(s["name"], cheese, 54)
		self.assertEqual(line_of(out, "HASR-CHEESE")["over_allowance_state"], "Over")
		api.set_line(s["name"], yogurt, 12)  # no allowance: over
		api.finish_session(s["name"])

		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.decide_line, s["name"], cheese, "Accept")

		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.ValidationError, "Decide on the over-receipt", api.approve, s["name"])
		out = api.decide_line(s["name"], cheese, "Accept")
		self.assertEqual(line_of(out, "HASR-CHEESE")["over_allowance_state"], "Accepted")
		self.assertEqual(line_of(out, "HASR-CHEESE")["received_qty"], 54)
		out = api.approve(s["name"], decisions={yogurt: "Cap"})
		self.assertEqual(line_of(out, "HASR-YOGURT")["over_allowance_state"], "Capped")
		self.assertEqual(line_of(out, "HASR-YOGURT")["received_qty"], 10)
		pr = frappe.get_doc("Purchase Receipt", out["purchase_receipt"])
		self.assertEqual({r.item_code: r.qty for r in pr.items}, {"HASR-CHEESE": 54, "HASR-YOGURT": 10})

	def test_approve_creates_draft_pr(self):
		po = fx.make_po([("HASR-MILK", 4, "Box", 12), ("HASR-YOGURT", 36), ("HASR-CHEESE", 5)])
		s = self.start(po)
		sync.push_scans([fx.scan(s["name"], fx.MILK_CASE), fx.scan(s["name"], fx.MILK_CASE)])
		api.set_line(s["name"], line_of(s, "HASR-YOGURT")["po_item"], 34)
		api.finish_session(s["name"], "DN-4411", "Still coming")

		frappe.set_user(fx.SUPERVISOR)
		out = api.approve(s["name"])
		self.assertEqual(out["status"], "Approved")
		pr = frappe.get_doc("Purchase Receipt", out["purchase_receipt"])
		self.assertEqual(pr.docstatus, 0, "approve must not submit unless asked")
		self.assertEqual(pr.supplier_delivery_note, "DN-4411")
		self.assertEqual(len(pr.items), 2, "cheese was not received and is left out")
		rows = {r.item_code: r for r in pr.items}
		self.assertEqual(rows["HASR-MILK"].purchase_order, po.name)
		self.assertEqual((rows["HASR-MILK"].qty, rows["HASR-MILK"].uom, rows["HASR-MILK"].stock_qty), (2, "Box", 24))
		self.assertEqual((rows["HASR-YOGURT"].qty, rows["HASR-YOGURT"].rejected_qty), (34, 0))
		self.assertEqual(frappe.db.get_value("Purchase Order", po.name, "per_received"), 0)

		self.assertRaises(frappe.ValidationError, api.approve, s["name"])  # not pending any more

	def test_approve_with_submit(self):
		po = fx.make_po([("HASR-YOGURT", 6)])
		s = self.start(po)
		sync.push_scans([fx.scan(s["name"], fx.YOGURT_UNIT, qty=6)])
		api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		out = api.approve(s["name"], submit=1)
		self.assertEqual(frappe.db.get_value("Purchase Receipt", out["purchase_receipt"], "docstatus"), 1)
		self.assertEqual(frappe.db.get_value("Purchase Order", po.name, "per_received"), 100)

	def test_counter_cannot_approve(self):
		po = fx.make_po([("HASR-YOGURT", 6)])
		s = self.start(po)
		sync.push_scans([fx.scan(s["name"], fx.YOGURT_UNIT)])
		api.finish_session(s["name"])
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.approve, s["name"])
		self.assertRaises(frappe.PermissionError, api.send_back, s["name"])
		self.assertEqual(frappe.db.get_value("Hasr Receiving Session", s["name"], "status"), "Pending Approval")

	def test_send_back_reopens_for_counter(self):
		po = fx.make_po([("HASR-CHEESE", 10)])
		s = self.start(po)
		api.set_line(s["name"], s["lines"][0]["po_item"], 12)
		api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		api.decide_line(s["name"], s["lines"][0]["po_item"], "Accept")
		out = api.send_back(s["name"], "Recount the cheese")
		self.assertEqual(out["status"], "Sent Back")
		self.assertEqual(out["lines"][0]["over_allowance_state"], "Over", "decisions reset on send back")
		frappe.set_user(fx.COUNTER)
		out = api.set_line(s["name"], s["lines"][0]["po_item"], 10)
		self.assertEqual(out["review_note"], "Recount the cheese")
		self.assertEqual(out["lines"][0]["over_allowance_state"], "OK")
		self.assertEqual(api.finish_session(s["name"])["status"], "Pending Approval")

	def test_finish_requires_something(self):
		po = fx.make_po([("HASR-YOGURT", 6)])
		s = self.start(po)
		self.assertRaises(frappe.ValidationError, api.finish_session, s["name"])

	def test_unknown_barcode_link_and_dismiss(self):
		po = fx.make_po([("HASR-YOGURT", 20)])
		s = self.start(po)
		barcode = "62870" + frappe.generate_hash(length=8)
		photo = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
		unk = api.report_unknown_barcode(s["name"], barcode, 6, "Label says Greek Yogurt", photo, "unk-uuid-" + barcode)
		again = api.report_unknown_barcode(s["name"], barcode, 6, "dup", None, "unk-uuid-" + barcode)
		self.assertEqual(unk["name"], again["name"], "reporting is idempotent")
		self.assertTrue(frappe.db.get_value("Hasr Unknown Barcode", unk["name"], "photo"))
		other = api.report_unknown_barcode(s["name"], "62870" + frappe.generate_hash(length=8), 1)
		api.finish_session(s["name"])

		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.ValidationError, "unknown barcodes", api.approve, s["name"])
		self.assertRaises(frappe.ValidationError, api.link_unknown_barcode, unk["name"], "HASR-BUTTER")  # not on PO
		api.link_unknown_barcode(unk["name"], "HASR-YOGURT")
		self.assertEqual(frappe.db.get_value("Item Barcode", {"barcode": barcode}, "parent"), "HASR-YOGURT")
		self.assertEqual(api.get_session(s["name"])["lines"][0]["received_qty"], 6)
		api.dismiss_unknown_barcode(other["name"])
		self.assertEqual(api.approve(s["name"])["status"], "Approved")

	def test_cancel_frees_the_order(self):
		po = fx.make_po([("HASR-YOGURT", 6)])
		s = self.start(po)
		api.cancel_session(s["name"])
		self.assertEqual(self.start(po, fx.COUNTER_2)["shipment_no"], 1)

	def test_over_receipt_choices(self):
		po = fx.make_po([("HASR-CHEESE", 48), ("HASR-YOGURT", 10)])  # cheese allowance 5% -> 50.4
		s = self.start(po)
		cheese = line_of(s, "HASR-CHEESE")["po_item"]
		yogurt = line_of(s, "HASR-YOGURT")["po_item"]
		api.set_line(s["name"], cheese, 54)
		api.set_line(s["name"], yogurt, 12)
		api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaises(frappe.ValidationError, api.decide_line, s["name"], cheese, "Keep")
		self.assertRaises(frappe.ValidationError, api.decide_line, s["name"], cheese, "Reject excess")

		out = api.decide_line(s["name"], cheese, "Cap")  # accept 48, return 6
		line = line_of(out, "HASR-CHEESE")
		self.assertEqual((line["received_qty"], line["over_allowance_state"]), (48, "Capped"))

		out = api.decide_line(s["name"], yogurt, "Accept")
		self.assertEqual(line_of(out, "HASR-YOGURT")["over_allowance_state"], "Accepted")

		pr = frappe.get_doc("Purchase Receipt", api.approve(s["name"])["purchase_receipt"])
		rows = {r.item_code: (r.qty, r.rejected_qty) for r in pr.items}
		self.assertEqual(rows, {"HASR-CHEESE": (48, 0), "HASR-YOGURT": (12, 0)})

	def test_invoice_number_required_and_carried(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Hasr Settings", "require_supplier_invoice_no", 1)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")
		try:
			po = fx.make_po([("HASR-YOGURT", 3)])
			s = self.start(po)
			self.assertEqual(s["require_supplier_invoice_no"], 1)
			api.set_line(s["name"], s["lines"][0]["po_item"], 3)
			self.assertRaisesRegex(frappe.ValidationError, "invoice number", api.finish_session, s["name"])
			self.assertRaises(frappe.ValidationError, api.finish_session, s["name"], None, None, "   ")
			out = api.finish_session(s["name"], None, None, " INV-88412 ")
			self.assertEqual(out["supplier_invoice_no"], "INV-88412")

			frappe.set_user(fx.SUPERVISOR)
			pr = frappe.get_doc("Purchase Receipt", api.approve(s["name"], submit=1)["purchase_receipt"])
			self.assertIn("INV-88412", pr.remarks)

			frappe.set_user("Administrator")
			from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice  # setup only

			pi = make_purchase_invoice(pr.name)
			pi.insert()
			self.assertEqual(pi.bill_no, "INV-88412")
		finally:
			frappe.set_user("Administrator")
			frappe.db.set_single_value("Hasr Settings", "require_supplier_invoice_no", 0)
			frappe.clear_document_cache("Hasr Settings", "Hasr Settings")

	def test_todays_shipments_and_one_click_approval(self):
		matching = fx.make_po([("HASR-YOGURT", 4)])
		short = fx.make_po([("HASR-YOGURT", 4), ("HASR-BUTTER", 2)])
		for po, qtys in ((matching, {"HASR-YOGURT": 4}), (short, {"HASR-YOGURT": 3, "HASR-BUTTER": 2})):
			s = self.start(po)
			for line in s["lines"]:
				api.set_line(s["name"], line["po_item"], qtys[line["item_code"]])
			api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		rows = {r["purchase_order"]: r for r in api.todays_shipments()}
		self.assertTrue(rows[matching.name]["matches"])
		self.assertFalse(rows[short.name]["matches"])
		self.assertIn("received 3 of 4", " ".join(rows[short.name]["problems"]))

		self.assertRaisesRegex(frappe.ValidationError, "does not match", api.quick_approve, rows[short.name]["name"])
		out = api.quick_approve(rows[matching.name]["name"])
		self.assertEqual(out["status"], "Approved")
		self.assertEqual(frappe.db.get_value("Purchase Receipt", out["purchase_receipt"], "docstatus"), 0)

		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.todays_shipments)


class TestSerialItems(HasrTestCase, FrappeTestCase):
	"""hasr does not take serial numbers yet (owner decision): refused clearly before anything is counted."""

	def setUp(self):
		frappe.set_user("Administrator")
		fx.item("HASR-SCALE-S", "Kitchen Scale (serial)", barcodes=[("6281000000999", "Nos")], has_serial_no=1,
			serial_no_series="HASR-SC-.#####")

	def test_serial_items_are_refused_on_the_phone_and_left_out_of_counts(self):
		po = fx.make_po([("HASR-SCALE-S", 2), ("HASR-YOGURT", 1)])
		frappe.set_user(fx.COUNTER)
		s = api.start_session(po.name)
		self.assertEqual(api.identify(s["name"], "6281000000999")["status"], "serial_item")
		r = sync.push_scans([fx.scan(s["name"], "6281000000999")])["results"][0]
		self.assertEqual((r["status"], r["code"]), ("rejected", "serial_item"))
		po_item = line_of(api.get_session(s["name"]), "HASR-SCALE-S")["po_item"]
		self.assertRaisesRegex(frappe.ValidationError, "serial numbers", api.set_line, s["name"], po_item, 2)
		self.assertEqual(line_of(api.get_session(s["name"]), "HASR-SCALE-S")["received_qty"], 0)

		from hasr import counting

		frappe.set_user("Administrator")
		draft = frappe.get_doc(
			{"doctype": "Hasr Count Session", "warehouse": fx.warehouse("Hasr Main"), "scope_type": "Items",
			 "scope_items": [{"item_code": "HASR-SCALE-S"}, {"item_code": "HASR-YOGURT"}]}
		)
		self.assertEqual(counting.scope_items(draft), ["HASR-YOGURT"])
