"""Whitelisted API for transfers between warehouses: the phone at both ends (Hasr Counter) and the review in Desk
(approvers of each end)."""

import frappe

from hasr import transfers
from hasr.activity import logged
from hasr.api import retry_on_conflict
from hasr.permissions import require_approver, require_counter

SESSION = transfers.SESSION


def started_session(result, args):
	return (SESSION, result.get("name")) if isinstance(result, dict) else None


# ---------------------------------------------------------------- phone


@frappe.whitelist()
def my_transfers():
	require_counter()
	return transfers.my_transfers()


@frappe.whitelist()
def list_destinations(from_warehouse):
	require_counter()
	return transfers.destinations(from_warehouse)


@frappe.whitelist()
def list_material_requests():
	require_counter()
	return transfers.material_requests()


@frappe.whitelist(methods=["POST"])
@logged("Transfers", reference=started_session)
def start_transfer(from_warehouse=None, to_warehouse=None, material_request=None):
	require_counter()
	return transfers.transfer_payload(transfers.start_transfer(from_warehouse, to_warehouse, material_request))


@frappe.whitelist()
def get_transfer(name):
	require_counter()
	return transfers.transfer_payload(transfers.get_doc(name))


@frappe.whitelist()
def identify(session, code):
	require_counter()
	return transfers.identify(session, (code or "").strip())


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
@retry_on_conflict(SESSION)
def set_line(session, item_code, batch_no=None, qty=None, kind="good", reason=None, note=None, photo=None, scanned=0, client_uuid=None):
	"""What goes on the truck, or what arrived (kind good or damaged), of an item and batch in stock units."""
	require_counter()
	return transfers.set_line(session, item_code, batch_no, qty, kind, reason, note, photo, scanned, client_uuid)


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def finish_dispatch(session, driver_name=None, vehicle_plate=None, seal_no=None, seal_photo=None, note=None):
	require_counter()
	return transfers.transfer_payload(transfers.finish_dispatch(session, driver_name, vehicle_plate, seal_no, seal_photo, note))


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def cancel_transfer(session):
	require_counter()
	return transfers.transfer_payload(transfers.cancel_transfer(session))


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def start_receipt(session):
	require_counter()
	return transfers.transfer_payload(transfers.start_receipt(session))


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def finish_receipt(session, arrival_seal_no=None, note=None):
	require_counter()
	return transfers.transfer_payload(transfers.finish_receipt(session, arrival_seal_no, note))


# ---------------------------------------------------------------- supervisors (Desk)


@frappe.whitelist()
def get_review(session):
	require_counter()  # the workers see their own (masked while blind); approve buttons follow approval_block_reason
	return transfers.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def approve_dispatch(session):
	require_approver()
	transfers.approve_dispatch(session)
	return transfers.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def approve_receipt(session, decisions=None):
	require_approver()
	transfers.approve_receipt(session, decisions)
	return transfers.get_review(session)


@frappe.whitelist(methods=["POST"])
@logged("Transfers", doctype=SESSION)
def send_back(session, note=None):
	require_approver()
	transfers.send_back(session, note)
	return transfers.get_review(session)
