import frappe
from frappe.tests.utils import FrappeTestCase

from hasr import receiving
from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase

ORDER_FIELDS = ("ordered_qty", "already_received_qty", "pending_qty", "allowed_qty", "over_allowance_state")


def line_of(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)


def set_blind_setting(value):
	frappe.db.set_single_value("Hasr Settings", "blind_receiving", value)
	frappe.clear_document_cache("Hasr Settings", "Hasr Settings")


def set_supplier_choice(supplier, value):
	frappe.db.set_value("Supplier", supplier, receiving.SUPPLIER_BLIND_FIELD, value)


class TestBlindReceiving(HasrTestCase, FrappeTestCase):
	"""Optional blind receiving (owner decision): the worker counts what arrived without seeing what was ordered."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.supplier = fx.supplier()
		self.other = fx.supplier("Blind Test Foods")
		set_supplier_choice(self.supplier, "Use Hasr Settings")
		set_supplier_choice(self.other, "Use Hasr Settings")
		set_blind_setting(0)

	def tearDown(self):
		frappe.set_user("Administrator")
		set_blind_setting(0)
		set_supplier_choice(self.supplier, "Use Hasr Settings")
		set_supplier_choice(self.other, "Use Hasr Settings")
		super().tearDown()

	def start(self, po):
		frappe.set_user(fx.COUNTER)
		return api.start_session(po.name)

	def test_off_by_default(self):
		self.assertEqual(frappe.get_meta("Hasr Settings").get_field("blind_receiving").default, "0")
		self.assertTrue(frappe.get_meta("Supplier").has_field(receiving.SUPPLIER_BLIND_FIELD))
		s = self.start(fx.make_po([("HASR-YOGURT", 10)]))
		self.assertFalse(s["blind"])
		self.assertEqual(line_of(s, "HASR-YOGURT")["pending_qty"], 10)

	def test_supplier_choice_comes_before_the_setting(self):
		self.assertEqual(receiving.blind_for_supplier(self.supplier), 0)
		set_blind_setting(1)
		self.assertEqual(receiving.blind_for_supplier(self.supplier), 1, "Use Hasr Settings follows the setting")
		set_supplier_choice(self.supplier, "Not blind")
		self.assertEqual(receiving.blind_for_supplier(self.supplier), 0)
		set_blind_setting(0)
		set_supplier_choice(self.supplier, "Blind")
		self.assertEqual(receiving.blind_for_supplier(self.supplier), 1)
		self.assertEqual(receiving.blind_for_supplier(self.other), 0, "only that supplier")
		set_supplier_choice(self.supplier, None)
		self.assertEqual(receiving.blind_for_supplier(self.supplier), 0, "empty is the setting")

	def test_worker_does_not_see_the_order_supervisor_does(self):
		set_supplier_choice(self.supplier, "Blind")
		po = fx.make_po([("HASR-YOGURT", 10), ("HASR-CHEESE", 5)])
		s = self.start(po)
		self.assertTrue(s["blind"])
		for line in s["lines"]:
			for field in ORDER_FIELDS:
				self.assertIsNone(line[field], field)
		yogurt = line_of(s, "HASR-YOGURT")["po_item"]

		# every answer the worker's phone gets is masked: scans, typed lines, the session, the review
		out = sync.push_scans([fx.scan(s["name"], fx.YOGURT_UNIT, qty=12)])  # two more than ordered
		self.assertEqual(out["results"][0]["status"], "applied")
		self.assertIsNone(out["results"][0]["over_allowance_state"])
		self.assertEqual(out["lines"][0]["received_qty"], 12, "the counted quantity is shown")
		self.assertIsNone(out["lines"][0]["pending_qty"])
		out = api.set_line(s["name"], yogurt, 12)
		self.assertIsNone(line_of(out, "HASR-YOGURT")["over_allowance_state"])
		self.assertIsNone(line_of(api.get_session(s["name"]), "HASR-YOGURT")["ordered_qty"])
		review = api.get_review(s["name"])
		self.assertTrue(review["blind"])
		self.assertEqual((review["match_problems"], review["allowance"]), ([], {}))
		self.assertIsNone(line_of(review, "HASR-YOGURT")["pending_qty"])

		# Desk and /api/resource: the form is masked, the list leaves it out
		doc = frappe.get_doc("Hasr Receiving Session", s["name"])
		doc.apply_fieldlevel_read_permissions()
		self.assertTrue(all(l.pending_qty is None and l.ordered_qty is None for l in doc.lines))
		self.assertNotIn(s["name"], frappe.get_list("Hasr Receiving Session", pluck="name"))

		# the supervisor sees everything, and the over-receipt decision works as before
		api.finish_session(s["name"])
		self.assertIsNone(line_of(api.get_session(s["name"]), "HASR-YOGURT")["pending_qty"], "still blind while waiting")
		frappe.set_user(fx.SUPERVISOR)
		review = api.get_review(s["name"])
		self.assertFalse(review["blind"])
		line = line_of(review, "HASR-YOGURT")
		self.assertEqual((line["pending_qty"], line["ordered_qty"], line["over_allowance_state"]), (10, 10, "Over"))
		self.assertTrue(review["match_problems"])
		self.assertIn(s["name"], frappe.get_list("Hasr Receiving Session", pluck="name"))
		doc = frappe.get_doc("Hasr Receiving Session", s["name"])
		doc.apply_fieldlevel_read_permissions()
		self.assertEqual(doc.lines[0].pending_qty, 10)
		self.assertRaisesRegex(frappe.ValidationError, "Decide on the over-receipt", api.approve, s["name"])
		out = api.approve(s["name"], decisions={yogurt: "Cap"})
		self.assertEqual(line_of(out, "HASR-YOGURT")["received_qty"], 10)
		pr = frappe.get_doc("Purchase Receipt", out["purchase_receipt"])
		self.assertEqual({r.item_code: r.qty for r in pr.items}, {"HASR-YOGURT": 10})

		# approved: nothing left to hide
		frappe.set_user(fx.COUNTER)
		self.assertFalse(api.get_session(s["name"])["blind"])

	def test_fixed_when_the_shipment_starts(self):
		set_blind_setting(1)
		s = self.start(fx.make_po([("HASR-YOGURT", 10)]))
		self.assertTrue(s["blind"])
		frappe.set_user("Administrator")
		set_blind_setting(0)
		frappe.set_user(fx.COUNTER)
		self.assertTrue(api.get_session(s["name"])["blind"], "turning it off does not reveal an open shipment")

		frappe.set_user("Administrator")
		s2 = self.start(fx.make_po([("HASR-CHEESE", 5)]))
		self.assertFalse(s2["blind"])
		frappe.set_user("Administrator")
		set_blind_setting(1)
		frappe.set_user(fx.COUNTER)
		self.assertFalse(api.get_session(s2["name"])["blind"], "turning it on does not hide a shipment already started")

	def test_sent_back_stays_blind_and_shows_the_note(self):
		set_supplier_choice(self.supplier, "Blind")
		po = fx.make_po([("HASR-YOGURT", 10)])
		s = self.start(po)
		api.set_line(s["name"], s["lines"][0]["po_item"], 8)
		api.finish_session(s["name"], None, "Still coming")
		frappe.set_user(fx.SUPERVISOR)
		api.send_back(s["name"], "Count the yogurt again")
		frappe.set_user(fx.COUNTER)
		out = api.get_session(s["name"])
		self.assertEqual((out["status"], out["review_note"], out["blind"]), ("Sent Back", "Count the yogurt again", True))
		self.assertIsNone(out["lines"][0]["pending_qty"])
		o = next(o for o in api.list_open_orders() if o["name"] == po.name)
		self.assertEqual((o["open_session"], o["open_session_status"]), (s["name"], "Sent Back"))
