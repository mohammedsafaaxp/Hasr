"""Returns to suppliers (owner decision): rejected at receipt, expired, near expiry and damaged goods, prepared on
the phone, approved in Desk, posted as ERPNext Purchase Receipt returns against the receipts they came on."""

import base64

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, nowdate

from hasr import stock_freeze
from hasr.api import receiving as rapi
from hasr.api import returns as api
from hasr.erpnext_adapter.testing import invoice_receipt
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase

PNG = "data:image/png;base64," + base64.b64encode(
	bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")
).decode()
SUPPLIER = "Hasr Returns Dairy"
OTHER = "Hasr Other Dairy"
SESSION = "Hasr Return Session"


def bin_qty(item_code, warehouse):
	return flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))


def batch_qty(batch_no, warehouse):
	from hasr.erpnext_adapter.stock_count import get_batch_balance

	return get_batch_balance(batch_no, warehouse)


def receive(wh, supplier=SUPPLIER, yogurt=0, cream=(), rejected=None):
	"""Goods received with hasr and submitted. cream: [(expiry_date, qty)]; rejected: {item_code: qty}."""
	rows = ([("HASR-YOGURT", yogurt)] if yogurt else []) + ([("HASR-CREAM-B", sum(q for _d, q in cream))] if cream else [])
	po = fx.make_po(rows, wh=wh, supplier_name=supplier)
	frappe.set_user(fx.COUNTER)
	s = rapi.start_session(po.name)
	lines = {l["item_code"]: l["po_item"] for l in s["lines"]}
	if yogurt:
		rapi.set_line(s["name"], lines["HASR-YOGURT"], yogurt)
	if cream:
		rapi.set_line(
			s["name"], lines["HASR-CREAM-B"], sum(q for _d, q in cream), [{"expiry_date": d, "qty": q} for d, q in cream]
		)
	for code, qty in (rejected or {}).items():
		rapi.set_rejected(s["name"], lines[code], qty, "Damaged", "crushed", PNG)
	rapi.finish_session(s["name"])
	frappe.set_user(fx.SUPERVISOR)
	pr = rapi.approve(s["name"], submit=1)["purchase_receipt"]
	frappe.set_user("Administrator")
	return frappe.get_doc("Purchase Receipt", pr)


def cream_batches(pr):
	return {str(frappe.db.get_value("Batch", r.batch_no, "expiry_date")): r.batch_no for r in pr.items if r.batch_no}


def line_qty(payload, item_code, batch_no=None, return_type=None):
	return sum(
		l["qty"]
		for l in payload["lines"]
		if l["item_code"] == item_code
		and (batch_no is None or l["batch_no"] == batch_no)
		and (return_type is None or l["return_type"] == return_type)
	)


def put(session, item_code, qty, return_type, batch_no=None, **extra):
	return api.set_line(
		session, item_code, batch_no, return_type, qty, client_uuid=frappe.generate_hash(length=20), **extra
	)


def hand_over(session):
	return api.finish_session(session, "Ali Hassan", "BGD 12345", PNG)


def material_issue(item_code, qty, warehouse):
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Issue",
			"company": fx.company().name,
			"items": [{"item_code": item_code, "qty": qty, "s_warehouse": warehouse}],
		}
	).insert()
	doc.submit()
	return doc


def returns_of(session):
	names = sorted({l.return_receipt for l in frappe.get_doc(SESSION, session).lines})
	return [frappe.get_doc("Purchase Receipt", n) for n in names]


class TestReturns(HasrTestCase, FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		fx.supplier(SUPPLIER)
		fx.supplier(OTHER)
		self.wh = fx.warehouse(f"Hasr Ret {frappe.generate_hash(length=6)}")
		self.quarantine = fx.warehouse(f"Hasr RetQ {frappe.generate_hash(length=6)}")
		frappe.db.set_single_value("Hasr Settings", "rejected_warehouse", self.quarantine)
		frappe.db.set_single_value("Hasr Settings", "near_expiry_days", 30)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Hasr Settings", "rejected_warehouse", None)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")
		super().tearDown()

	def start(self, wh=None, supplier=SUPPLIER, user=fx.COUNTER):
		frappe.set_user(user)
		return api.start_session(supplier, wh or self.wh)

	# ------------------------------------------------------------ each kind of return

	def test_rejected_at_receipt_goes_back_from_the_rejected_warehouse(self):
		d = add_days(nowdate(), 60)
		pr = receive(self.wh, yogurt=10, cream=[(d, 6)], rejected={"HASR-YOGURT": 2, "HASR-CREAM-B": 3})
		batch = cream_batches(pr)[d]
		self.assertEqual(bin_qty("HASR-YOGURT", self.quarantine), 2)

		s = self.start(self.quarantine)
		self.assertTrue(s["from_rejected_warehouse"])
		found = {(c["item_code"], c["batch_no"]): c for c in s["candidates"]}
		self.assertEqual(found[("HASR-YOGURT", None)]["qty"], 2)
		self.assertEqual(found[("HASR-YOGURT", None)]["return_type"], "Rejected at receipt")
		self.assertEqual(found[("HASR-YOGURT", None)]["reason"], "Damaged", "the reason recorded at receipt")
		self.assertEqual(found[("HASR-CREAM-B", batch)]["qty"], 3)
		self.assertEqual(found[("HASR-CREAM-B", batch)]["purchase_receipts"], [pr.name])
		self.assertRaisesRegex(frappe.ValidationError, "rejected at receipt", put, s["name"], "HASR-YOGURT", 1, "Damaged", reason="Other", photo=PNG)
		self.assertRaisesRegex(frappe.ValidationError, "At most 2", put, s["name"], "HASR-YOGURT", 3, "Rejected at receipt")
		put(s["name"], "HASR-YOGURT", 2, "Rejected at receipt")
		out = put(s["name"], "HASR-CREAM-B", 3, "Rejected at receipt", batch_no=batch)
		self.assertEqual(out["session"]["status"], "In Progress")
		self.assertEqual(
			sorted(c["qty"] for c in out["session"]["candidates"]), [2, 3], "the phone takes off what its own lines hold"
		)
		self.assertRaisesRegex(frappe.ValidationError, "driver", api.finish_session, s["name"])
		self.assertEqual(hand_over(s["name"])["status"], "Pending Approval")

		frappe.set_user(fx.SUPERVISOR)
		review = api.approve(s["name"], submit=1)
		self.assertEqual(review["status"], "Approved")
		(ret,) = returns_of(s["name"])
		self.assertEqual((ret.docstatus, ret.is_return, ret.return_against, ret.supplier), (1, 1, pr.name, SUPPLIER))
		rows = {r.item_code: r for r in ret.items}
		self.assertEqual((rows["HASR-YOGURT"].qty, rows["HASR-YOGURT"].warehouse), (-2, self.quarantine))
		self.assertEqual(rows["HASR-YOGURT"].return_qty_from_rejected_warehouse, 1)
		self.assertEqual(rows["HASR-YOGURT"].rate, 10, "the rate of the original row")
		self.assertTrue(rows["HASR-YOGURT"].purchase_receipt_item)
		self.assertEqual(rows["HASR-CREAM-B"].qty, -3)
		self.assertEqual(bin_qty("HASR-YOGURT", self.quarantine), 0)
		self.assertEqual(batch_qty(batch, self.quarantine), 0, "the same batch left the rejected warehouse")
		self.assertEqual(batch_qty(batch, self.wh), 3, "good stock of the batch did not move")
		self.assertTrue(frappe.db.exists("File", {"attached_to_doctype": "Purchase Receipt", "attached_to_name": ret.name}))
		self.assertIn(s["name"], ret.remarks)

	def test_expired_and_near_expiry_batches(self):
		d1, d2, d3 = add_days(nowdate(), 60), add_days(nowdate(), 90), add_days(nowdate(), 120)
		pr = receive(self.wh, cream=[(d1, 5), (d2, 4), (d3, 2)])
		b = cream_batches(pr)
		frappe.db.set_value("Batch", b[d1], "expiry_date", add_days(nowdate(), -3))  # expired on the shelf
		frappe.db.set_value("Batch", b[d2], "expiry_date", add_days(nowdate(), 10))  # expires soon

		s = self.start()
		kinds = {c["batch_no"]: (c["return_type"], c["qty"]) for c in s["candidates"]}
		self.assertEqual(kinds, {b[d1]: ("Expired", 5), b[d2]: ("Near expiry", 4)}, "good batches are not suggested")
		self.assertRaisesRegex(frappe.ValidationError, "has not expired", put, s["name"], "HASR-CREAM-B", 1, "Expired", batch_no=b[d2])
		self.assertRaisesRegex(frappe.ValidationError, "30 days", put, s["name"], "HASR-CREAM-B", 1, "Near expiry", batch_no=b[d3])
		self.assertRaisesRegex(frappe.ValidationError, "per batch", put, s["name"], "HASR-CREAM-B", 1, "Expired")
		put(s["name"], "HASR-CREAM-B", 5, "Expired", batch_no=b[d1])
		out = put(s["name"], "HASR-CREAM-B", 2, "Near expiry", batch_no=b[d2])
		self.assertEqual(line_qty(out["session"], "HASR-CREAM-B", b[d2]), 2)
		hand_over(s["name"])

		frappe.set_user(fx.SUPERVISOR)
		api.approve(s["name"], submit=0)
		(ret,) = returns_of(s["name"])
		self.assertEqual((ret.docstatus, ret.is_return, ret.return_against), (0, 1, pr.name), "a draft by default")
		self.assertEqual(sorted((r.batch_no, r.qty) for r in ret.items), sorted([(b[d1], -5), (b[d2], -2)]))
		self.assertEqual(batch_qty(b[d1], self.wh), 5, "nothing moves before the return is submitted")
		frappe.set_user("Administrator")
		ret.submit()
		self.assertEqual(batch_qty(b[d1], self.wh), 0, "an expired batch can go back")
		self.assertEqual(batch_qty(b[d2], self.wh), 2)
		self.assertEqual(batch_qty(b[d3], self.wh), 2)

	def test_damaged_goods_need_a_reason_and_a_photo(self):
		d = add_days(nowdate(), 90)
		pr = receive(self.wh, yogurt=5, cream=[(d, 4)])
		batch = cream_batches(pr)[d]
		s = self.start()
		self.assertEqual(s["candidates"], [], "damaged goods are scanned, not suggested")
		found = api.identify(s["name"], fx.CREAM_UNIT)
		self.assertEqual(found["status"], "item")
		self.assertEqual([(x["batch_no"], x["max"], x["types"]) for x in found["item"]["batches"]], [(batch, 4, ["Damaged"])])
		self.assertRaisesRegex(frappe.ValidationError, "why", put, s["name"], "HASR-YOGURT", 1, "Damaged", photo=PNG)
		self.assertRaisesRegex(frappe.ValidationError, "photo", put, s["name"], "HASR-YOGURT", 1, "Damaged", reason="Damaged")
		put(s["name"], "HASR-YOGURT", 1, "Damaged", reason="Broken packaging", note="torn lid", photo=PNG, scanned=1)
		out = put(s["name"], "HASR-YOGURT", 2, "Damaged", reason="Broken packaging")  # changing it keeps the photo
		yogurt = next(l for l in out["session"]["lines"] if l["item_code"] == "HASR-YOGURT")
		self.assertEqual((yogurt["qty"], yogurt["reason"], bool(yogurt["photo"]), yogurt["scanned"]), (2, "Broken packaging", True, 1))
		put(s["name"], "HASR-CREAM-B", 1, "Damaged", batch_no=batch, reason="Damaged", photo=PNG)
		hand_over(s["name"])

		frappe.set_user(fx.SUPERVISOR)
		api.approve(s["name"], submit=1)
		(ret,) = returns_of(s["name"])
		self.assertEqual(sorted((r.item_code, r.qty, r.warehouse) for r in ret.items), [("HASR-CREAM-B", -1, self.wh), ("HASR-YOGURT", -2, self.wh)])
		self.assertEqual(bin_qty("HASR-YOGURT", self.wh), 3)
		self.assertEqual(batch_qty(batch, self.wh), 3)
		self.assertEqual(frappe.db.get_value("Purchase Order", pr.items[0].purchase_order, "per_received") < 100, True, "ERPNext counts the return on the order")

	# ------------------------------------------------------------ limits and tracing

	def test_quantity_is_limited_by_stock_and_by_what_the_supplier_sold(self):
		receive(self.wh, supplier=SUPPLIER, yogurt=5)
		receive(self.wh, supplier=OTHER, yogurt=3)
		s = self.start()
		self.assertRaisesRegex(frappe.ValidationError, "At most 5", put, s["name"], "HASR-YOGURT", 6, "Damaged", reason="Other", photo=PNG)
		put(s["name"], "HASR-YOGURT", 4, "Damaged", reason="Other", photo=PNG)

		# another return holds stock too, and stock left the shelf: of the 5 on the shelf the other return holds 3
		other = self.start(supplier=OTHER, user=fx.COUNTER_2)
		put(other["name"], "HASR-YOGURT", 3, "Damaged", reason="Other", photo=PNG)
		frappe.set_user("Administrator")
		material_issue("HASR-YOGURT", 3, self.wh)
		frappe.set_user(fx.COUNTER)
		self.assertRaisesRegex(frappe.ValidationError, "At most 2", put, s["name"], "HASR-YOGURT", 4, "Damaged", reason="Other")

		# goods of another supplier only: nothing can go back
		self.assertEqual(api.identify(other["name"], fx.CREAM_UNIT)["status"], "not_returnable")
		frappe.set_user(fx.COUNTER_2)
		self.assertRaisesRegex(frappe.ValidationError, "not bought", put, other["name"], "HASR-BUTTER", 1, "Damaged", reason="Other", photo=PNG)

	def test_lines_are_traced_to_the_newest_receipts_one_return_per_receipt(self):
		older = receive(self.wh, yogurt=3)
		newer = receive(self.wh, yogurt=4)
		s = self.start()
		put(s["name"], "HASR-YOGURT", 6, "Damaged", reason="Other", photo=PNG)
		doc = frappe.get_doc(SESSION, s["name"])
		self.assertEqual(sorted((l.purchase_receipt, l.qty) for l in doc.lines), sorted([(newer.name, 4), (older.name, 2)]))
		hand_over(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		review = api.get_review(s["name"])
		self.assertEqual(len(review["receipts"]), 2)
		api.approve(s["name"], submit=1)
		returned = {r.return_against: (r.items[0].qty, r.items[0].purchase_receipt_item) for r in returns_of(s["name"])}
		self.assertEqual(returned[newer.name], (-4, newer.items[0].name))
		self.assertEqual(returned[older.name], (-2, older.items[0].name))
		self.assertEqual(bin_qty("HASR-YOGURT", self.wh), 1)

		# what went back is not offered again
		again = self.start()
		self.assertRaisesRegex(frappe.ValidationError, "At most 1", put, again["name"], "HASR-YOGURT", 2, "Damaged", reason="Other", photo=PNG)

	def test_approval_refuses_lines_the_stock_no_longer_covers(self):
		receive(self.wh, yogurt=4)
		s = self.start()
		put(s["name"], "HASR-YOGURT", 3, "Damaged", reason="Other", photo=PNG)
		hand_over(s["name"])
		frappe.set_user("Administrator")
		material_issue("HASR-YOGURT", 2, self.wh)
		frappe.set_user(fx.SUPERVISOR)
		self.assertTrue(api.get_review(s["name"])["problems"])
		self.assertRaisesRegex(frappe.ValidationError, "on the shelf", api.approve, s["name"])
		review = api.send_back(s["name"], "only 2 left")
		self.assertEqual((review["status"], review["review_note"]), ("In Progress", "only 2 left"))
		frappe.set_user(fx.COUNTER)
		put(s["name"], "HASR-YOGURT", 2, "Damaged", reason="Other")
		hand_over(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		self.assertEqual(api.approve(s["name"], submit=1)["status"], "Approved")

	# ------------------------------------------------------------ invoiced receipts

	def test_invoiced_goods_get_a_draft_debit_note(self):
		pr = receive(self.wh, yogurt=5)
		pi = invoice_receipt(pr.name)
		s = self.start()
		put(s["name"], "HASR-YOGURT", 2, "Damaged", reason="Damaged", photo=PNG)
		hand_over(s["name"])

		# an approver who cannot make invoices: the return is posted, and the debit note is asked for
		frappe.set_user(fx.SUPERVISOR)
		review = api.approve(s["name"], submit=1)
		self.assertEqual(review["receipts"][0]["invoiced_by"], [pi.name])
		self.assertTrue(review["receipts"][0]["debit_note_needed"])
		(ret,) = returns_of(s["name"])
		self.assertTrue(frappe.db.exists("Comment", {"reference_doctype": "Purchase Receipt", "reference_name": ret.name, "content": ["like", "%debit note%"]}))
		self.assertRaises(frappe.PermissionError, api.prepare_debit_notes, s["name"])

		frappe.set_user("Administrator")
		frappe.get_doc("User", fx.SUPERVISOR_2).add_roles("Accounts User")
		try:
			frappe.set_user(fx.SUPERVISOR_2)
			(result,) = api.prepare_debit_notes(s["name"])
			self.assertEqual(result["status"], "prepared")
			note = frappe.get_doc("Purchase Invoice", result["debit_note"])
			self.assertEqual((note.docstatus, note.is_return, note.return_against), (0, 1, pi.name))
			self.assertEqual([(r.qty, r.purchase_receipt, r.purchase_invoice_item) for r in note.items], [(-2, ret.name, pi.items[0].name)])
			self.assertEqual(api.prepare_debit_notes(s["name"]), [], "not twice")
			frappe.set_user("Administrator")
			note.submit()
			self.assertEqual(flt(frappe.db.get_value("Purchase Invoice", pi.name, "outstanding_amount")), 30)
		finally:
			frappe.set_user("Administrator")
			frappe.get_doc("User", fx.SUPERVISOR_2).remove_roles("Accounts User")

	def test_an_approver_who_makes_invoices_gets_the_debit_note_on_submit(self):
		pr = receive(self.wh, yogurt=5, rejected={"HASR-YOGURT": 1})
		invoice_receipt(pr.name)
		s = self.start(self.quarantine)
		put(s["name"], "HASR-YOGURT", 1, "Rejected at receipt")
		hand_over(s["name"])
		frappe.set_user("Administrator")
		frappe.get_doc("User", fx.SUPERVISOR_2).add_roles("Accounts User")
		try:
			frappe.set_user(fx.SUPERVISOR_2)
			review = api.approve(s["name"], submit=1)
			self.assertIsNone(review["receipts"][0]["debit_note"], "rejected goods were never invoiced")
			self.assertFalse(review["receipts"][0]["debit_note_needed"])

			b = self.start(self.wh)
			put(b["name"], "HASR-YOGURT", 1, "Damaged", reason="Other", photo=PNG)
			hand_over(b["name"])
			frappe.set_user(fx.SUPERVISOR_2)
			review = api.approve(b["name"], submit=1)
			self.assertTrue(review["receipts"][0]["debit_note"])
			self.assertEqual(frappe.db.get_value("Purchase Invoice", review["receipts"][0]["debit_note"], "docstatus"), 0)
		finally:
			frappe.set_user("Administrator")
			frappe.get_doc("User", fx.SUPERVISOR_2).remove_roles("Accounts User")

	# ------------------------------------------------------------ who may do what

	def test_separation_of_duties_and_ownership(self):
		receive(self.wh, yogurt=5)
		s = self.start()
		put(s["name"], "HASR-YOGURT", 1, "Damaged", reason="Other", photo=PNG)

		frappe.set_user(fx.COUNTER_2)
		self.assertRaises(frappe.PermissionError, api.get_session, s["name"])
		self.assertRaises(frappe.PermissionError, put, s["name"], "HASR-YOGURT", 2, "Damaged", reason="Other")
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaises(frappe.PermissionError, put, s["name"], "HASR-YOGURT", 2, "Damaged", reason="Other")
		self.assertRaisesRegex(frappe.ValidationError, "not waiting", api.approve, s["name"])
		frappe.set_user(fx.COUNTER)
		hand_over(s["name"])
		self.assertRaises(frappe.PermissionError, api.approve, s["name"])
		self.assertRaises(frappe.PermissionError, api.cancel_session, s["name"])

		# a supervisor who prepared a return does not approve it
		frappe.set_user(fx.SUPERVISOR)
		own = api.start_session(SUPPLIER, self.wh)
		put(own["name"], "HASR-YOGURT", 1, "Damaged", reason="Other", photo=PNG)
		hand_over(own["name"])
		self.assertRaisesRegex(frappe.PermissionError, "Another approver", api.approve, own["name"])
		self.assertTrue(api.get_review(own["name"])["approval_block_reason"])

		# warehouses: a supervisor of another warehouse neither sees nor approves it
		perm = fx.restrict(fx.SUPERVISOR_2, fx.warehouse("Hasr Second"))
		try:
			frappe.set_user(fx.SUPERVISOR_2)
			self.assertRaises(frappe.PermissionError, api.get_review, s["name"])
			self.assertRaises(frappe.PermissionError, api.start_session, SUPPLIER, self.wh)
		finally:
			frappe.set_user("Administrator")
			perm.delete(ignore_permissions=True)

		# never edited around the API
		doc = frappe.get_doc(SESSION, s["name"])
		doc.status = "Approved"
		self.assertRaises(frappe.PermissionError, doc.save)
		self.assertFalse(frappe.has_permission(SESSION, "write", user=fx.SUPERVISOR))

	def test_one_open_return_per_supplier_and_warehouse(self):
		s = self.start()
		self.assertEqual(self.start()["name"], s["name"], "the same person carries on with it")
		frappe.set_user(fx.COUNTER_2)
		self.assertRaisesRegex(frappe.ValidationError, "already preparing", api.start_session, SUPPLIER, self.wh)
		frappe.set_user(fx.COUNTER)
		api.cancel_session(s["name"])
		self.assertNotEqual(self.start()["name"], s["name"])

	def test_frozen_stock_is_not_returned(self):
		receive(self.wh, yogurt=5)
		s = self.start()
		frappe.set_user("Administrator")
		freeze = frappe.get_doc(
			{"doctype": "Hasr Stock Freeze", "warehouse": self.wh, "item_code": "HASR-YOGURT", "count_session": "CNT-TEST", "active": 1}
		)
		freeze.flags.ignore_links = True
		freeze.insert(ignore_permissions=True)
		stock_freeze.clear_cache()
		try:
			frappe.set_user(fx.COUNTER)
			self.assertRaisesRegex(frappe.ValidationError, "frozen", put, s["name"], "HASR-YOGURT", 1, "Damaged", reason="Other", photo=PNG)
		finally:
			frappe.set_user("Administrator")
			freeze.delete(ignore_permissions=True)
			stock_freeze.clear_cache()

	# ------------------------------------------------------------ the phone's offline queue

	def test_a_queued_change_sent_twice_counts_once(self):
		receive(self.wh, yogurt=5)
		s = self.start()
		uuid = frappe.generate_hash(length=20)
		first = api.set_line(s["name"], "HASR-YOGURT", None, "Damaged", 2, "Other", None, PNG, 1, uuid)
		self.assertEqual(first["status"], "applied")
		again = api.set_line(s["name"], "HASR-YOGURT", None, "Damaged", 2, "Other", None, PNG, 1, uuid)
		self.assertEqual(again["status"], "duplicate")
		later = api.set_line(s["name"], "HASR-YOGURT", None, "Damaged", 3, "Other", None, None, 1, frappe.generate_hash(length=20))
		self.assertEqual(line_qty(later["session"], "HASR-YOGURT"), 3, "a new value replaces the old one, never adds")
		off = api.set_line(s["name"], "HASR-YOGURT", None, "Damaged", 0, None, None, None, 0, frappe.generate_hash(length=20))
		self.assertEqual(off["session"]["lines"], [])
		self.assertRaisesRegex(frappe.ValidationError, "invalid scan id", api.set_line, s["name"], "HASR-YOGURT", None, "Damaged", 1, "Other", None, PNG, 0, "x")
		log = frappe.get_all(
			"Hasr Activity Log", filters={"area": "Returns", "action": "set_line", "reference_name": s["name"]}, fields=["status", "warehouse"]
		)
		self.assertEqual(len(log), 5)
		self.assertEqual({r.warehouse for r in log}, {self.wh})
