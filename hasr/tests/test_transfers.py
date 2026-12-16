"""Transfers between warehouses (owner decision): scanned when the truck is loaded and when it arrives, through the
company's in-transit warehouse, each end approved by its own supervisor."""

import base64

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, nowdate

from hasr import stock_freeze, transfers
from hasr.api import transfers as api
from hasr.erpnext_adapter.batches import create_batch
from hasr.erpnext_adapter.stock_count import get_batch_balance
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase

PNG = "data:image/png;base64," + base64.b64encode(
	bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")
).decode()
SESSION = "Hasr Transfer"


def bin_qty(item_code, warehouse):
	return flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))


def stock_in(item_code, qty, warehouse, batch_no=None):
	"""Goods on the shelf (a Material Receipt)."""
	frappe.set_user("Administrator")
	row = {"item_code": item_code, "qty": qty, "t_warehouse": warehouse, "basic_rate": 5}
	if batch_no:
		row.update(batch_no=batch_no, use_serial_batch_fields=1)
	se = frappe.get_doc(
		{"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": fx.company().name, "items": [row]}
	).insert()
	se.submit()


def put(session, item_code, qty, batch_no=None, kind="good", **extra):
	return api.set_line(session, item_code, batch_no, qty, kind, client_uuid=frappe.generate_hash(length=20), **extra)


def line(payload, item_code, batch_no=None):
	return next((l for l in payload["lines"] if l["item_code"] == item_code and (l["batch_no"] or None) == batch_no), None)


def freeze(warehouse, item_code):
	frappe.set_user("Administrator")
	doc = frappe.get_doc(
		{"doctype": "Hasr Stock Freeze", "warehouse": warehouse, "item_code": item_code, "count_session": "CNT-TEST", "active": 1}
	)
	doc.flags.ignore_links = True
	doc.insert(ignore_permissions=True)
	stock_freeze.clear_cache()
	return doc


class TestTransfers(HasrTestCase, FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		comp = fx.company()
		self.src = fx.warehouse(f"Hasr TrA {frappe.generate_hash(length=6)}")
		self.dst = fx.warehouse(f"Hasr TrB {frappe.generate_hash(length=6)}")
		self.rejected = fx.warehouse(f"Hasr TrQ {frappe.generate_hash(length=6)}")
		self.transit = f"Hasr Transit - {comp.abbr}"
		if not frappe.db.exists("Warehouse", self.transit):
			parent = frappe.db.get_value("Warehouse", {"company": comp.name, "is_group": 1}, "name")
			frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": "Hasr Transit", "company": comp.name, "parent_warehouse": parent, "warehouse_type": "Transit"}
			).insert(ignore_permissions=True)
		frappe.db.set_value("Company", comp.name, "default_in_transit_warehouse", self.transit)
		frappe.clear_document_cache("Company", comp.name)
		frappe.db.set_single_value("Hasr Settings", "rejected_warehouse", self.rejected)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")
		self.batch = create_batch("HASR-CREAM-B", add_days(nowdate(), 40))
		self.batch2 = create_batch("HASR-CREAM-B", add_days(nowdate(), 80))
		stock_in("HASR-YOGURT", 20, self.src)
		stock_in("HASR-CHEESE", 10, self.src)
		stock_in("HASR-CREAM-B", 6, self.src, self.batch)
		stock_in("HASR-CREAM-B", 5, self.src, self.batch2)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Hasr Settings", "rejected_warehouse", None)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")
		super().tearDown()

	def start(self, user=fx.COUNTER, **kw):
		frappe.set_user(user)
		return api.start_transfer(kw.pop("from_warehouse", self.src), kw.pop("to_warehouse", self.dst), **kw)

	def dispatch(self, rows, user=fx.COUNTER, approver=fx.SUPERVISOR, **kw):
		"""rows: [(item_code, qty, batch_no)]; loaded, handed to the driver and approved: on the way."""
		s = self.start(user, **kw)
		for item_code, qty, batch_no in rows:
			put(s["name"], item_code, qty, batch_no, scanned=1)
		api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345", "SEAL-77", PNG)
		frappe.set_user(approver)
		api.approve_dispatch(s["name"])
		return s["name"]

	def receive(self, name, rows, user=fx.COUNTER_2, seal="SEAL-77"):
		"""rows: [(item_code, qty, batch_no, kind)]"""
		frappe.set_user(user)
		api.start_receipt(name)
		for item_code, qty, batch_no, kind in rows:
			extra = {"reason": "Broken packaging", "photo": PNG} if kind == "damaged" else {}
			put(name, item_code, qty, batch_no, kind, scanned=1, **extra)
		return api.finish_receipt(name, seal)

	# ------------------------------------------------------------ the whole way

	def test_happy_path_with_batch_and_plain_items(self):
		s = self.start()
		self.assertEqual((s["status"], s["stage"], s["editable"]), ("Draft", "dispatch", True))
		found = api.identify(s["name"], fx.CREAM_UNIT)
		self.assertEqual(found["status"], "item")
		self.assertEqual({b["batch_no"]: b["max"] for b in found["item"]["batches"]}, {self.batch: 6, self.batch2: 5})
		self.assertEqual(api.identify(s["name"], fx.YOGURT_UNIT)["item"]["max"], 20)
		self.assertRaisesRegex(frappe.ValidationError, "per batch", put, s["name"], "HASR-CREAM-B", 1)
		self.assertRaisesRegex(frappe.ValidationError, "At most 6", put, s["name"], "HASR-CREAM-B", 7, self.batch)
		self.assertRaisesRegex(frappe.ValidationError, "when the transfer arrives", put, s["name"], "HASR-YOGURT", 1, kind="damaged")
		put(s["name"], "HASR-YOGURT", 3, scanned=1)
		out = put(s["name"], "HASR-YOGURT", 4, scanned=1)  # a new total replaces the old one
		put(s["name"], "HASR-CREAM-B", 3, self.batch, scanned=1)
		out = put(s["name"], "HASR-CREAM-B", 2, self.batch2, scanned=1)
		self.assertEqual(out["session"]["status"], "In Progress")
		self.assertEqual(line(out["session"], "HASR-YOGURT")["dispatched_qty"], 4)
		self.assertRaisesRegex(frappe.ValidationError, "driver", api.finish_dispatch, s["name"], None, "BGD 1")
		self.assertRaisesRegex(frappe.ValidationError, "plate", api.finish_dispatch, s["name"], "Ali Hassan", None)
		self.assertEqual(api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345", "SEAL-77", PNG)["status"], "Pending Approval")
		self.assertEqual(bin_qty("HASR-YOGURT", self.src), 20, "nothing moves before the dispatch is approved")

		frappe.set_user(fx.SUPERVISOR)
		review = api.approve_dispatch(s["name"])
		self.assertEqual(review["status"], "In Transit")
		out_se = frappe.get_doc("Stock Entry", review["outgoing_entry"])
		self.assertEqual((out_se.docstatus, out_se.purpose, out_se.add_to_transit), (1, "Material Transfer", 1))
		self.assertEqual({r.t_warehouse for r in out_se.items}, {self.transit})
		self.assertIn(s["name"], out_se.remarks)
		self.assertEqual(bin_qty("HASR-YOGURT", self.src), 16, "the goods left the shelf")
		self.assertEqual(bin_qty("HASR-YOGURT", self.transit) >= 4, True)
		self.assertEqual(get_batch_balance(self.batch, self.src), 3)
		self.assertEqual(get_batch_balance(self.batch, self.transit) >= 3, True)
		transit_before = {k: bin_qty(k, self.transit) for k in ("HASR-YOGURT", "HASR-CREAM-B")}

		# the receiving warehouse sees it on the way
		frappe.set_user(fx.COUNTER_2)
		incoming = api.my_transfers()["incoming"]
		self.assertIn(s["name"], [t.name for t in incoming])
		got = api.start_receipt(s["name"])
		self.assertEqual((got["status"], got["stage"], got["editable"], got["blind"]), ("Receiving", "receipt", True, True))
		put(s["name"], "HASR-YOGURT", 4, scanned=1)
		put(s["name"], "HASR-CREAM-B", 3, self.batch, scanned=1)
		put(s["name"], "HASR-CREAM-B", 2, self.batch2, scanned=1)
		self.assertEqual(api.finish_receipt(s["name"], "SEAL-77")["status"], "Pending Receipt Approval")

		frappe.set_user(fx.SUPERVISOR_2)
		review = api.get_review(s["name"])
		self.assertTrue(review["seal_matches"])
		self.assertEqual({l["difference"] for l in review["lines"]}, {0})
		review = api.approve_receipt(s["name"])
		self.assertEqual(review["status"], "Received")
		in_se = frappe.get_doc("Stock Entry", review["receipt_entry"])
		self.assertEqual((in_se.docstatus, in_se.outgoing_stock_entry), (1, out_se.name))
		self.assertTrue(all(r.against_stock_entry == out_se.name and r.ste_detail for r in in_se.items))
		self.assertEqual(frappe.db.get_value("Stock Entry", out_se.name, "per_transferred"), 100)
		self.assertEqual(bin_qty("HASR-YOGURT", self.dst), 4)
		self.assertEqual(get_batch_balance(self.batch, self.dst), 3)
		self.assertEqual(get_batch_balance(self.batch2, self.dst), 2)
		self.assertEqual(bin_qty("HASR-YOGURT", self.transit), transit_before["HASR-YOGURT"] - 4, "nothing left in transit")
		self.assertEqual(bin_qty("HASR-CREAM-B", self.transit), transit_before["HASR-CREAM-B"] - 5)
		self.assertFalse(frappe.db.get_value(SESSION, s["name"], "lost_in_transit"))

		frappe.set_user(fx.COUNTER_2)
		self.assertFalse(api.get_transfer(s["name"])["blind"], "once received, the quantities are no secret")

	def test_the_receiving_worker_counts_blind(self):
		name = self.dispatch([("HASR-YOGURT", 5, None), ("HASR-CREAM-B", 2, self.batch)])
		frappe.set_user(fx.COUNTER_2)
		on_the_way = api.get_transfer(name)
		self.assertTrue(on_the_way["blind"])
		self.assertTrue(on_the_way["can_start_receipt"])
		self.assertIsNone(on_the_way["seal_no"], "the seal number is checked, not read")
		self.assertEqual({l["dispatched_qty"] for l in on_the_way["lines"]}, {None})
		self.assertEqual({l["expected_qty"] for l in on_the_way["lines"]}, {None})
		api.start_receipt(name)
		found = api.identify(name, fx.CREAM_UNIT)
		self.assertNotIn("max", found["item"]["batches"][0])
		self.assertEqual(found["item"]["batches"][0]["batch_no"], self.batch, "the transfer's batch comes first")
		out = put(name, "HASR-YOGURT", 3)
		self.assertEqual(line(out["session"], "HASR-YOGURT")["dispatched_qty"], None)
		self.assertEqual(line(out["session"], "HASR-YOGURT")["received_qty"], 3)
		api.finish_receipt(name, "SEAL-77")
		review = api.get_review(name)
		self.assertEqual({(l["dispatched_qty"], l["difference"], l["short"]) for l in review["lines"]}, {(None, None, None)})
		self.assertEqual([l["item_code"] for l in review["lines"]], ["HASR-YOGURT"], "what was not counted is not listed")
		self.assertIsNone(review["seal_matches"])

		# not around hasr either: the form, /api/resource and the list
		frappe.set_user("Administrator")
		frappe.get_doc("User", fx.COUNTER_2).add_roles("Hasr Supervisor")
		try:
			doc = frappe.get_doc(SESSION, name)
			self.assertFalse(frappe.has_permission(SESSION, "read", doc=doc, user=fx.COUNTER_2))
			self.assertTrue(frappe.has_permission(SESSION, "read", doc=doc, user=fx.SUPERVISOR_2))
			frappe.set_user(fx.COUNTER_2)
			self.assertNotIn(name, frappe.get_list(SESSION, pluck="name"))
			self.assertIsNone(api.get_review(name)["lines"][0]["dispatched_qty"], "a supervisor who receives is blind too")
		finally:
			frappe.set_user("Administrator")
			frappe.get_doc("User", fx.COUNTER_2).remove_roles("Hasr Supervisor")

		frappe.set_user(fx.SUPERVISOR_2)
		self.assertEqual(line(api.get_review(name), "HASR-YOGURT")["dispatched_qty"], 5, "the approver sees both sides")

	# ------------------------------------------------------------ differences

	def test_shortage_extra_and_damaged_decisions(self):
		name = self.dispatch([("HASR-YOGURT", 10, None), ("HASR-CHEESE", 5, None), ("HASR-CREAM-B", 4, self.batch)])
		transit_yogurt = bin_qty("HASR-YOGURT", self.transit)
		self.receive(
			name,
			[
				("HASR-YOGURT", 7, None, "good"),
				("HASR-YOGURT", 1, None, "damaged"),
				("HASR-CHEESE", 7, None, "good"),  # 2 more than were sent
				("HASR-CREAM-B", 2, self.batch, "good"),
				("HASR-BUTTER", 1, None, "good"),  # never sent at all
			],
		)
		frappe.set_user(fx.SUPERVISOR_2)
		review = api.get_review(name)
		diff = {(l["item_code"], l["batch_no"]): (l["short"], l["extra"]) for l in review["lines"]}
		self.assertEqual(diff[("HASR-YOGURT", None)], (2, 0))
		self.assertEqual(diff[("HASR-CHEESE", None)], (0, 2))
		self.assertEqual(diff[("HASR-CREAM-B", self.batch)], (2, 0))
		self.assertEqual(diff[("HASR-BUTTER", None)], (0, 1))

		cream_key = f"HASR-CREAM-B|{self.batch}"
		decisions = [
			{"key": "HASR-YOGURT|", "shortage": "Lost in transit", "note": "fell off the truck"},
			{"key": cream_key, "shortage": "Back to source"},
			{"key": "HASR-CHEESE|", "over": "From source", "note": "loaded without scanning"},
		]
		self.assertRaisesRegex(frappe.ValidationError, "did not arrive", api.approve_receipt, name, frappe.as_json(decisions[1:]))
		no_reason = [dict(decisions[0], note=""), *decisions[1:]]
		self.assertRaisesRegex(frappe.ValidationError, "lost in transit", api.approve_receipt, name, frappe.as_json(no_reason))
		cheese_src = bin_qty("HASR-CHEESE", self.src)
		review = api.approve_receipt(name, frappe.as_json(decisions))
		self.assertEqual(review["status"], "Received")
		self.assertTrue(review["lost_in_transit"])

		self.assertEqual(bin_qty("HASR-YOGURT", self.dst), 7)
		self.assertEqual(bin_qty("HASR-YOGURT", self.rejected), 1, "damaged units go to the rejected goods warehouse")
		self.assertEqual(bin_qty("HASR-YOGURT", self.transit), transit_yogurt - 8, "the lost 2 stay in transit")
		self.assertEqual(get_batch_balance(self.batch, self.dst), 2)
		self.assertEqual(get_batch_balance(self.batch, self.src), 6 - 4 + 2, "the shortage went back to the source")
		self.assertEqual(bin_qty("HASR-CHEESE", self.dst), 7)
		self.assertEqual(bin_qty("HASR-CHEESE", self.src), cheese_src - 2, "the extra came from the source")
		self.assertEqual(bin_qty("HASR-BUTTER", self.dst), 0, "extra units are not booked unless decided")
		self.assertTrue(review["over_entry"])
		self.assertEqual(frappe.db.get_value("Stock Entry", review["over_entry"], "outgoing_stock_entry"), None)
		out_se = review["outgoing_entry"]
		self.assertLess(frappe.db.get_value("Stock Entry", out_se, "per_transferred"), 100, "the lost part is still in transit")
		self.assertTrue(
			frappe.db.exists("Comment", {"reference_doctype": "Stock Entry", "reference_name": out_se, "content": ["like", "%fell off the truck%"]})
		)
		lines = {(l.item_code, l.batch_no or None): l for l in frappe.get_doc(SESSION, name).lines}
		self.assertEqual(lines[("HASR-YOGURT", None)].shortage_decision, "Lost in transit")
		self.assertEqual(lines[("HASR-BUTTER", None)].over_decision, "Not booked")
		self.assertEqual(lines[("HASR-YOGURT", None)].damage_reason, "Broken packaging")
		self.assertTrue(lines[("HASR-YOGURT", None)].damage_photo)

	def test_a_receipt_sent_back_is_counted_again(self):
		name = self.dispatch([("HASR-YOGURT", 3, None)])
		self.receive(name, [("HASR-YOGURT", 2, None, "good")])
		frappe.set_user(fx.SUPERVISOR_2)
		review = api.send_back(name, "count the back of the truck")
		self.assertEqual(review["status"], "Receiving")
		frappe.set_user(fx.COUNTER_2)
		self.assertEqual(api.get_transfer(name)["review_note"], "count the back of the truck")
		self.assertRaisesRegex(frappe.ValidationError, "why", put, name, "HASR-YOGURT", 1, None, "damaged", photo=PNG)
		self.assertRaisesRegex(frappe.ValidationError, "photo", put, name, "HASR-YOGURT", 1, None, "damaged", reason="Other")
		put(name, "HASR-YOGURT", 3)
		api.finish_receipt(name)
		frappe.set_user(fx.SUPERVISOR_2)
		self.assertEqual(api.approve_receipt(name)["status"], "Received")
		self.assertEqual(bin_qty("HASR-YOGURT", self.dst), 3)

	# ------------------------------------------------------------ who may do what

	def test_separation_of_duties_at_both_ends(self):
		s = self.start(fx.SUPERVISOR)
		put(s["name"], "HASR-YOGURT", 2)
		api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345")
		self.assertRaisesRegex(frappe.PermissionError, "Another approver", api.approve_dispatch, s["name"])
		self.assertTrue(api.get_review(s["name"])["approval_block_reason"])
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.approve_dispatch, s["name"])
		frappe.set_user(fx.SUPERVISOR_2)
		api.approve_dispatch(s["name"])

		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.PermissionError, "Someone at", api.start_receipt, s["name"])
		frappe.set_user(fx.SUPERVISOR_2)
		api.start_receipt(s["name"])
		put(s["name"], "HASR-YOGURT", 2)
		frappe.set_user(fx.COUNTER_2)
		self.assertRaises(frappe.PermissionError, put, s["name"], "HASR-YOGURT", 1)
		self.assertRaisesRegex(frappe.ValidationError, "already receiving", api.start_receipt, s["name"])
		frappe.set_user(fx.SUPERVISOR_2)
		api.finish_receipt(s["name"])
		self.assertRaisesRegex(frappe.PermissionError, "Another approver", api.approve_receipt, s["name"])
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.PermissionError, "dispatched this transfer", api.approve_receipt, s["name"])
		frappe.set_user("Administrator")
		self.assertEqual(api.approve_receipt(s["name"])["status"], "Received")

		# never edited around the API
		doc = frappe.get_doc(SESSION, s["name"])
		doc.status = "In Transit"
		self.assertRaises(frappe.PermissionError, doc.save)

	def test_warehouse_permissions_at_both_ends(self):
		other = fx.warehouse("Hasr Second")
		perms = [fx.restrict(fx.COUNTER, self.src), fx.restrict(fx.COUNTER_2, other), fx.restrict(fx.SUPERVISOR_2, self.dst)]
		try:
			frappe.set_user(fx.COUNTER)
			self.assertIn(self.dst, [w.name for w in api.list_destinations(self.src)], "any branch, not only mine")
			self.assertNotIn(self.transit, [w.name for w in api.list_destinations(self.src)])
			self.assertRaises(frappe.PermissionError, api.start_transfer, self.dst, self.src)
			s = self.start()
			put(s["name"], "HASR-YOGURT", 2)
			api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345")

			# a supervisor of the receiving warehouse reads it, but does not approve the dispatch
			frappe.set_user(fx.SUPERVISOR_2)
			self.assertIn("access", api.get_review(s["name"])["approval_block_reason"])
			self.assertRaises(frappe.PermissionError, api.approve_dispatch, s["name"])
			frappe.set_user(fx.SUPERVISOR)
			api.approve_dispatch(s["name"])

			# a worker of another warehouse does not see it on the way, nor receives it
			frappe.set_user(fx.COUNTER_2)
			self.assertNotIn(s["name"], [t.name for t in api.my_transfers()["incoming"]])
			self.assertRaises(frappe.PermissionError, api.get_transfer, s["name"])
			self.assertRaises(frappe.PermissionError, api.start_receipt, s["name"])
			frappe.set_user(fx.COUNTER)
			self.assertRaises(frappe.PermissionError, api.start_receipt, s["name"])  # dispatcher, and not of the target
		finally:
			frappe.set_user("Administrator")
			for p in perms:
				p.delete(ignore_permissions=True)

	def test_stock_frozen_for_a_count_at_either_end(self):
		s = self.start()
		f = freeze(self.src, "HASR-YOGURT")
		try:
			frappe.set_user(fx.COUNTER)
			self.assertRaisesRegex(frappe.ValidationError, "frozen", put, s["name"], "HASR-YOGURT", 1)
		finally:
			frappe.set_user("Administrator")
			f.delete(ignore_permissions=True)
			stock_freeze.clear_cache()
		frappe.set_user(fx.COUNTER)
		put(s["name"], "HASR-YOGURT", 1)
		api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345")
		frappe.set_user(fx.SUPERVISOR)
		api.approve_dispatch(s["name"])
		frappe.set_user(fx.COUNTER_2)
		api.start_receipt(s["name"])
		put(s["name"], "HASR-YOGURT", 1)
		f = freeze(self.dst, "HASR-YOGURT")
		try:
			frappe.set_user(fx.COUNTER_2)
			self.assertRaisesRegex(frappe.ValidationError, "frozen", put, s["name"], "HASR-YOGURT", 2)
			api.finish_receipt(s["name"])
			frappe.set_user(fx.SUPERVISOR_2)
			self.assertRaisesRegex(frappe.ValidationError, "frozen", api.approve_receipt, s["name"])
		finally:
			frappe.set_user("Administrator")
			f.delete(ignore_permissions=True)
			stock_freeze.clear_cache()

	def test_stock_on_the_shelf_limits_the_load(self):
		s = self.start()
		put(s["name"], "HASR-YOGURT", 15)
		other = self.start(fx.COUNTER_2, to_warehouse=self.rejected)
		self.assertRaisesRegex(frappe.ValidationError, "At most 5", put, other["name"], "HASR-YOGURT", 6)
		put(other["name"], "HASR-YOGURT", 5)
		frappe.set_user(fx.COUNTER)
		self.assertEqual(self.start()["name"], s["name"], "one open load per route: the same person carries on")
		frappe.set_user(fx.COUNTER_2)
		self.assertRaisesRegex(frappe.ValidationError, "already loading", api.start_transfer, self.src, self.dst)
		# stock left the shelf after loading: the approval refuses
		frappe.set_user("Administrator")
		issue = frappe.get_doc(
			{"doctype": "Stock Entry", "stock_entry_type": "Material Issue", "company": fx.company().name,
			 "items": [{"item_code": "HASR-YOGURT", "qty": 3, "s_warehouse": self.src}]}
		).insert()
		issue.submit()
		frappe.set_user(fx.COUNTER)
		api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345")
		frappe.set_user(fx.SUPERVISOR)
		self.assertTrue(api.get_review(s["name"])["problems"])
		self.assertRaisesRegex(frappe.ValidationError, "left on the shelf", api.approve_dispatch, s["name"])
		self.assertEqual(api.send_back(s["name"], "only 12 left")["status"], "In Progress")
		frappe.set_user(fx.COUNTER)
		api.cancel_transfer(s["name"])
		self.assertEqual(frappe.db.get_value(SESSION, s["name"], "status"), "Cancelled")

	def test_on_the_way_is_not_cancelled(self):
		name = self.dispatch([("HASR-YOGURT", 1, None)])
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaisesRegex(frappe.ValidationError, "received at", api.cancel_transfer, name)

	# ------------------------------------------------------------ the phone's offline queue

	def test_a_queued_change_sent_twice_counts_once(self):
		s = self.start()
		uuid = frappe.generate_hash(length=20)
		first = api.set_line(s["name"], "HASR-YOGURT", None, 2, "good", None, None, None, 1, uuid)
		self.assertEqual(first["status"], "applied")
		again = api.set_line(s["name"], "HASR-YOGURT", None, 2, "good", None, None, None, 1, uuid)
		self.assertEqual(again["status"], "duplicate")
		self.assertEqual(frappe.db.get_value("Hasr Scan", {"client_uuid": uuid}, "session_type"), "Transfer")
		off = put(s["name"], "HASR-YOGURT", 0)
		self.assertEqual(off["session"]["lines"], [])
		self.assertRaisesRegex(frappe.ValidationError, "invalid scan id", api.set_line, s["name"], "HASR-YOGURT", None, 1, "good", None, None, None, 0, "x")
		log = frappe.get_all(
			"Hasr Activity Log", filters={"area": "Transfers", "action": "set_line", "reference_name": s["name"]}, fields=["status", "warehouse"]
		)
		self.assertEqual(len(log), 4)
		self.assertEqual({r.warehouse for r in log}, {self.src})

		name = self.dispatch([("HASR-YOGURT", 2, None)])
		frappe.set_user(fx.COUNTER_2)
		api.start_receipt(name)
		uuid = frappe.generate_hash(length=20)
		api.set_line(name, "HASR-YOGURT", None, 2, "good", None, None, None, 1, uuid)
		self.assertEqual(api.set_line(name, "HASR-YOGURT", None, 2, "good", None, None, None, 1, uuid)["status"], "duplicate")
		row = frappe.get_all("Hasr Activity Log", filters={"action": "set_line", "reference_name": name}, fields=["warehouse"], order_by="creation desc", limit=1)
		self.assertEqual(row[0].warehouse, self.dst, "the receipt is logged for the receiving warehouse")

	# ------------------------------------------------------------ material requests

	def test_started_from_a_material_request(self):
		frappe.set_user("Administrator")
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Material Transfer",
				"company": fx.company().name,
				"transaction_date": nowdate(),
				"schedule_date": add_days(nowdate(), 2),
				"set_from_warehouse": self.src,
				"set_warehouse": self.dst,
				"items": [
					{"item_code": i, "qty": q, "uom": "Nos", "conversion_factor": 1, "from_warehouse": self.src, "warehouse": self.dst, "schedule_date": add_days(nowdate(), 2)}
					for i, q in (("HASR-YOGURT", 5), ("HASR-CREAM-B", 3))
				],
			}
		).insert()
		mr.submit()
		frappe.set_user(fx.COUNTER)
		self.assertIn(mr.name, [r.name for r in api.list_material_requests()])
		s = api.start_transfer(material_request=mr.name)
		self.assertEqual((s["from_warehouse"], s["to_warehouse"], s["material_request"]), (self.src, self.dst, mr.name))
		self.assertEqual({(l["item_code"], l["batch_no"]): l["expected_qty"] for l in s["lines"]}, {("HASR-YOGURT", None): 5, ("HASR-CREAM-B", None): 3})
		put(s["name"], "HASR-YOGURT", 6)  # one more than asked for
		out = put(s["name"], "HASR-CREAM-B", 3, self.batch)
		self.assertEqual(line(out["session"], "HASR-CREAM-B")["expected_qty"], 3, "the request stays as the list to load")
		api.finish_dispatch(s["name"], "Ali Hassan", "BGD 12345")
		frappe.set_user(fx.SUPERVISOR)
		review = api.approve_dispatch(s["name"])
		self.assertEqual(review["lines"][0]["expected_qty"], 5)
		rows = frappe.get_all(
			"Stock Entry Detail", filters={"parent": review["outgoing_entry"]}, fields=["item_code", "qty", "material_request_item"]
		)
		yogurt = sorted((r.qty, bool(r.material_request_item)) for r in rows if r.item_code == "HASR-YOGURT")
		self.assertEqual(yogurt, [(1, False), (5, True)], "the request is followed up to what it asked for")
		mr.reload()
		self.assertEqual(mr.per_ordered, 100)
		self.assertEqual(mr.transfer_status, "In Transit")

		self.receive(s["name"], [("HASR-YOGURT", 6, None, "good"), ("HASR-CREAM-B", 3, self.batch, "good")])
		frappe.set_user(fx.SUPERVISOR_2)
		api.approve_receipt(s["name"])
		self.assertEqual(frappe.db.get_value("Material Request", mr.name, "transfer_status"), "Completed")
		self.assertEqual(bin_qty("HASR-YOGURT", self.dst), 6)
