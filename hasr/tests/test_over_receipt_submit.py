import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.api import receiving as api
from hasr.tests import fixtures as fx
from hasr.tests.utils import HasrTestCase


def line_of(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)


class TestOverReceiptSubmit(HasrTestCase, FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Stock Settings", "role_allowed_to_over_deliver_receive", None)
		super().tearDown()

	def shipment(self):
		po = fx.make_po([("HASR-YOGURT", 10)])  # no allowance
		frappe.set_user(fx.COUNTER)
		s = api.start_session(po.name)
		yogurt = line_of(s, "HASR-YOGURT")["po_item"]
		api.set_line(s["name"], yogurt, 12)
		api.finish_session(s["name"])
		frappe.set_user(fx.SUPERVISOR)
		return s["name"], yogurt

	def test_an_accepted_over_receipt_is_not_submitted_without_erpnexts_role(self):
		name, yogurt = self.shipment()
		self.assertRaisesRegex(
			frappe.ValidationError,
			"Role Allowed to Over Deliver",
			api.approve,
			name,
			decisions={yogurt: "Accept"},
			submit=1,
		)
		self.assertEqual(frappe.db.get_value("Hasr Receiving Session", name, "status"), "Pending Approval")
		out = api.approve(name, decisions={yogurt: "Accept"})
		self.assertEqual(frappe.db.get_value("Purchase Receipt", out["purchase_receipt"], "docstatus"), 0)

	def test_with_the_role_it_is_submitted(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value(
			"Stock Settings", "role_allowed_to_over_deliver_receive", "Hasr Supervisor"
		)
		name, yogurt = self.shipment()
		out = api.approve(name, decisions={yogurt: "Accept"}, submit=1)
		pr = frappe.get_doc("Purchase Receipt", out["purchase_receipt"])
		self.assertEqual((pr.docstatus, pr.items[0].qty), (1, 12))
