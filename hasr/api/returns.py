"""Whitelisted API for returns to suppliers: the phone (Hasr Counter) and the review in Desk (approvers)."""

import frappe
from frappe.utils import cint

from hasr import returns
from hasr.activity import logged
from hasr.api import retry_on_conflict
from hasr.permissions import require_approver, require_counter, require_supervisor

SESSION = returns.SESSION


def started_session(result, args):
	return (SESSION, result.get("name")) if isinstance(result, dict) else None


# ---------------------------------------------------------------- phone


@frappe.whitelist()
def list_suppliers(search=None):
	require_counter()
	return returns.list_suppliers((search or "").strip() or None)


@frappe.whitelist()
def my_sessions():
	require_counter()
	return returns.my_sessions()


@frappe.whitelist(methods=["POST"])
@logged("Returns", reference=started_session)
def start_session(supplier, warehouse):
	require_counter()
	return returns.session_payload(returns.start_session(supplier, warehouse))


@frappe.whitelist()
def get_session(name):
	require_counter()
	return returns.session_payload(returns.get_session_doc(name))


@frappe.whitelist()
def identify(session, code):
	require_counter()
	return returns.identify(session, (code or "").strip())


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
@retry_on_conflict(SESSION)
def set_line(session, item_code, batch_no=None, return_type=None, qty=None, reason=None, note=None, photo=None, scanned=0, client_uuid=None):
	"""What goes back of an item (and batch) as one kind of return, in stock units; 0 takes it off."""
	require_counter()
	return returns.set_line(session, item_code, batch_no, return_type, qty, reason, note, photo, scanned, client_uuid)


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
def finish_session(session, driver_name=None, vehicle_plate=None, handover_photo=None, note=None):
	require_counter()
	return returns.session_payload(returns.finish_session(session, driver_name, vehicle_plate, handover_photo, note))


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
def cancel_session(session):
	require_counter()
	return returns.session_payload(returns.cancel_session(session), with_candidates=False)


# ---------------------------------------------------------------- supervisor (Desk)


@frappe.whitelist()
def get_review(session):
	require_counter()  # the worker sees their own; approve buttons follow approval_block_reason
	return returns.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
def approve(session, submit=0):
	require_approver()
	returns.approve(session, cint(submit))
	return returns.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
def send_back(session, note=None):
	require_approver()
	returns.send_back(session, note)
	return returns.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Returns", doctype=SESSION)
def prepare_debit_notes(session):
	require_supervisor()
	return returns.prepare_debit_notes(session)
