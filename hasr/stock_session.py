"""What hasr's phone-to-Desk stock sessions share: returns to suppliers and transfers between warehouses.

A session is prepared on the phone by one person (`prepared_by`), sent for approval, and approved in Desk by
someone else, who creates the ERPNext documents. The status flow is

	Draft → In Progress → Pending Approval → Approved
	                 ↖ sent back ↙            (or Cancelled from any open state)

A session doctype subclasses `StockSession` and says which warehouses it touches (`session_warehouses`) and which
fields make its one-open-session lock (`lock_fields`). A session with more than one stage (a transfer is
dispatched by one person and received by another) also says who works on it now (`worker`) and who else may
read it (`worker_may_read`, `missing_warehouses`). The functions below load it with the ownership and
warehouse checks, apply the status changes, and make queued phone actions safe to send twice.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

from hasr.permissions import get_allowed_warehouses, is_supervisor, separation_block_reason

EDITABLE = ("Draft", "In Progress")
OPEN = (*EDITABLE, "Pending Approval")


class StockSession(Document):
	lock_fields: tuple[str, ...] = ()

	def validate(self):
		self.refuse_direct_changes()
		self.open_lock = (
			"|".join(str(self.get(f) or "") for f in self.lock_fields)
			if self.lock_fields and self.status in EDITABLE
			else None
		)

	def refuse_direct_changes(self):
		"""Sessions change only through hasr's API, which checks roles, warehouses and ownership, and saves with
		ignore_permissions. A save from the Desk form or /api/resource is refused."""
		if self.flags.ignore_permissions or frappe.flags.in_install or frappe.flags.in_migrate:
			return
		frappe.throw(
			_("This record is changed in the hasr app and the review screen, not edited directly."),
			frappe.PermissionError,
		)

	def session_warehouses(self) -> set[str]:
		return {self.get("warehouse")} - {None, ""}

	def is_editable(self):
		return self.status in EDITABLE

	def worker(self) -> str | None:
		"""The person who changes the session now."""
		return self.prepared_by

	def worker_may_read(self, user) -> bool:
		"""Read without being a supervisor: the person who prepares it."""
		return self.prepared_by == user

	def missing_warehouses(self, allowed: set[str]) -> list[str]:
		"""Warehouses a supervisor limited to `allowed` lacks to read the session (all of them are needed)."""
		return sorted(w for w in self.session_warehouses() if w not in allowed)


def load(doctype, name, for_update=False):
	"""The session, for the person who prepares it or a supervisor of all its warehouses."""
	if not name or not frappe.db.exists(doctype, name):
		frappe.throw(_("{0} {1} not found.").format(_(doctype), name), frappe.DoesNotExistError)
	if for_update:
		frappe.db.sql(f"select name from `tab{doctype}` where name = %s for update", name)
	doc = frappe.get_doc(doctype, name)
	if not doc.worker_may_read(frappe.session.user):
		if not is_supervisor():
			frappe.throw(_("{0} belongs to {1}.").format(doc.name, doc.worker() or doc.prepared_by), frappe.PermissionError)
		allowed = get_allowed_warehouses()
		missing = doc.missing_warehouses(allowed) if allowed is not None else []
		if missing:
			frappe.throw(
				_("You do not have access to these warehouses: {0}").format(", ".join(missing)), frappe.PermissionError
			)
	return doc


def load_editable(doctype, name):
	"""Only the person preparing a session changes it; a supervisor who could edit it could then approve it."""
	doc = load(doctype, name, for_update=True)
	if doc.worker() != frappe.session.user:
		frappe.throw(
			_("Only {0}, who is preparing {1}, can change it.").format(doc.worker(), doc.name), frappe.PermissionError
		)
	if not doc.is_editable():
		frappe.throw(_("{0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	return doc


def insert_new(doc, busy_message):
	"""Insert a new session; a second one for the same lock (another tap, another phone) is refused."""
	doc.prepared_by = frappe.session.user
	doc.started_at = now_datetime()
	doc.status = "Draft"
	try:
		doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		frappe.throw(busy_message, title=_("Already open"))
	return doc


def mark_started(doc):
	if doc.status == "Draft" and doc.get("lines"):
		doc.status = "In Progress"


def finish(doc):
	if not doc.get("lines"):
		frappe.throw(_("Add at least one item first."))
	doc.status = "Pending Approval"
	doc.finished_at = now_datetime()


def require_pending(doc, status="Pending Approval"):
	if doc.status != status:
		frappe.throw(_("{0} is {1}, not waiting for approval.").format(doc.name, _(doc.status)))


def block_reason(doc, own_work_message, user=None) -> str | None:
	"""Separation of duties: the approver role, not the person who prepared it, access to its warehouses."""
	return separation_block_reason(doc.prepared_by, doc.session_warehouses(), own_work_message, user)


def check_can_approve(doc, own_work_message):
	reason = block_reason(doc, own_work_message)
	if reason:
		frappe.throw(reason, frappe.PermissionError)


def mark_approved(doc, status="Approved"):
	doc.status = status
	doc.approved_by = frappe.session.user
	doc.approved_at = now_datetime()


def send_back(doc, note, own_work_message, busy_message=None):
	require_pending(doc)
	check_can_approve(doc, own_work_message)
	doc.status = "In Progress"
	doc.review_note = (note or "").strip()[:1000] or None
	try:
		doc.save(ignore_permissions=True)
	except frappe.UniqueValidationError:
		frappe.throw(busy_message or _("Another one for the same supplier and warehouse is open. Finish or cancel it first."))
	return doc


def cancel(doc):
	if doc.status not in OPEN:
		frappe.throw(_("{0} is {1} and cannot be cancelled.").format(doc.name, _(doc.status)))
	if doc.prepared_by != frappe.session.user and not is_supervisor():
		frappe.throw(_("{0} belongs to {1}.").format(doc.name, doc.prepared_by), frappe.PermissionError)
	if doc.status == "Pending Approval" and not is_supervisor():
		frappe.throw(_("Only a Hasr Supervisor can cancel what is waiting for approval."), frappe.PermissionError)
	doc.status = "Cancelled"
	doc.save(ignore_permissions=True)
	return doc


# ---------------------------------------------------------------- queued phone actions


def check_uuid(client_uuid) -> str:
	from hasr.receiving import UUID_RE

	uuid = (client_uuid or "").strip()
	if uuid and not UUID_RE.match(uuid):
		frappe.throw(_("Missing or invalid scan id."))
	return uuid


def already_done(uuid) -> bool:
	"""A queued action the phone sends again (no answer the first time) is applied once."""
	return bool(uuid) and bool(frappe.db.exists("Hasr Scan", {"client_uuid": uuid}))


def record_action(doc, uuid, session_type, **fields):
	"""Remember a queued action by its id (the Hasr Scan record), so a retry is answered as a duplicate."""
	frappe.get_doc(
		{
			"doctype": "Hasr Scan",
			"client_uuid": uuid or frappe.generate_hash(length=20),
			"status": "Applied",
			"session_type": session_type,
			"session_doctype": doc.doctype,
			"session": doc.name,
			"scanned_at": now_datetime(),
			"user": frappe.session.user,
			**fields,
		}
	).insert(ignore_permissions=True)
