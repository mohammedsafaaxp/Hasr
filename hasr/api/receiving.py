"""Whitelisted receiving API for the phone (Hasr Counter) and the review screen (Hasr Supervisor)."""

import frappe

from hasr import erpnext_adapter as erp
from hasr import receiving
from hasr.activity import logged
from hasr.api import parse_json_arg
from hasr.permissions import get_allowed_warehouses, require_approver, require_counter, require_supervisor


def started_session(result, args):
	return ("Hasr Receiving Session", result.get("name")) if isinstance(result, dict) else None


@frappe.whitelist()
def list_open_orders(warehouse=None, search=None):
	require_counter()
	return receiving.list_open_orders(warehouse=warehouse or None, search=(search or "").strip() or None)


@frappe.whitelist()
def list_warehouses():
	require_counter()
	return erp.get_warehouses(get_allowed_warehouses())


@frappe.whitelist(methods=["POST"])
@logged("Receiving", reference=started_session)
def start_session(purchase_order):
	require_counter()
	return receiving.session_payload(receiving.start_session(purchase_order))


@frappe.whitelist()
def get_session(name):
	require_counter()
	return receiving.session_payload(receiving.get_session_doc(name))


@frappe.whitelist()
def identify(session, code):
	require_counter()
	return receiving.identify(session, code)


@frappe.whitelist()
def my_sessions():
	require_counter()
	return frappe.get_all(
		"Hasr Receiving Session",
		filters={"received_by": frappe.session.user, "status": ["in", ["Open", "Sent Back"]]},
		fields=["name", "purchase_order", "supplier", "status", "shipment_no", "modified"],
		order_by="modified desc",
	)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def set_line(session, po_item, received_qty, batches=None, free_qty=None):
	require_counter()
	doc = receiving.set_line(session, po_item, received_qty, parse_json_arg(batches), free_qty)
	return receiving.session_payload(doc)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def set_rejected(session, po_item, qty, reason=None, note=None, photo=None):
	"""Of what arrived on a line, how much is damaged or refused, why, and a photo."""
	require_counter()
	return receiving.session_payload(receiving.set_rejected(session, po_item, qty, reason, note, photo))


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def finish_session(session, supplier_delivery_note=None, remaining_expected=None, supplier_invoice_no=None):
	require_counter()
	doc = receiving.finish_session(session, supplier_delivery_note, remaining_expected, supplier_invoice_no)
	return receiving.session_payload(doc)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def cancel_session(session):
	require_counter()
	return receiving.session_payload(receiving.cancel_session(session))


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def report_unknown_barcode(session, barcode, qty=1, note=None, photo=None, client_uuid=None):
	require_counter()
	doc = receiving.report_unknown_barcode(session, barcode, qty, note, photo, client_uuid)
	return {"name": doc.name, "barcode": doc.barcode, "qty": doc.qty, "status": doc.status}


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def attach_invoice(session, data_url):
	"""Photo or PDF of the supplier's invoice; moves to the Purchase Receipt when the session is approved."""
	require_counter()
	receiving.attach_invoice(session, data_url)
	return receiving.get_invoices(session)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def remove_invoice(session, file_name):
	require_counter()
	receiving.remove_invoice(session, file_name)
	return receiving.get_invoices(session)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def report_mismatch(session, po_item, qty, photo, note=None, barcode=None, client_uuid=None):
	"""The product in hand does not match the item's photo or description."""
	require_counter()
	doc = receiving.report_mismatch(session, po_item, qty, photo, note, barcode, client_uuid)
	return receiving.session_payload(receiving.get_session_doc(doc.session))


# ---------------------------------------------------------------- supervisor


@frappe.whitelist()
def todays_shipments():
	require_supervisor()
	return receiving.todays_shipments()


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def quick_approve(session):
	require_approver()
	return receiving.session_payload(receiving.quick_approve(session))


@frappe.whitelist()
def get_review(session):
	# counters see their own sessions (get_session_doc checks); approve buttons follow approval_block_reason
	require_counter()
	return receiving.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def decide_line(session, po_item, decision):
	require_approver()
	return receiving.session_payload(receiving.decide_line(session, po_item, decision))


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def approve(session, decisions=None, submit=0, close_rest=0):
	require_approver()
	doc = receiving.approve(
		session, parse_json_arg(decisions, {}), frappe.utils.cint(submit), frappe.utils.cint(close_rest)
	)
	return receiving.session_payload(doc)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Receiving Session")
def send_back(session, note=None):
	require_approver()
	return receiving.session_payload(receiving.send_back(session, note))


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Unknown Barcode", arg="name")
def link_unknown_barcode(name, item_code, uom=None):
	require_approver()
	doc = receiving.link_unknown_barcode(name, item_code, uom or None)
	return {"name": doc.name, "status": doc.status, "linked_item": doc.linked_item}


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Item Mismatch", arg="name")
def decide_mismatch(name, decision):
	require_approver()
	return receiving.session_payload(receiving.decide_mismatch(name, decision))


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Unknown Barcode", arg="name")
def add_to_order(name, qty, rate=None, expiry_date=None):
	"""Add an item that is not on the order to the purchase order, and receive it on this shipment."""
	require_approver()
	return receiving.get_review(receiving.add_to_order(name, qty, rate, expiry_date).name)


@frappe.whitelist(methods=["POST"])
@logged("Receiving", doctype="Hasr Unknown Barcode", arg="name")
def dismiss_unknown_barcode(name):
	require_approver()
	doc = receiving.dismiss_unknown_barcode(name)
	return {"name": doc.name, "status": doc.status}
