import frappe
from frappe import _

from hasr import receiving
from hasr.activity import logged
from hasr.api import parse_json_arg
from hasr.permissions import require_counter

MAX_BATCH = 500


def scanned_session(result, args):
	"""The session the scans went to, when they all went to one (the phone sends one session at a time)."""
	scans = parse_json_arg(args.get("scans"), [])
	sessions = {s.get("session") for s in scans if isinstance(s, dict)} if isinstance(scans, list) else set()
	if len(sessions) != 1:
		return None
	types = {s.get("session_type") or "Receiving" for s in scans if isinstance(s, dict)}
	doctype = "Hasr Count Session" if types == {"Count"} else "Hasr Receiving Session"
	return (doctype, sessions.pop())


@frappe.whitelist(methods=["POST"])
@logged("Sync", reference=scanned_session)
def push_scans(scans):
	"""Apply scans from the phone. Idempotent on each scan's client_uuid.

	Returns {"results": [{client_uuid, status: applied|duplicate|rejected, message, ...}], "lines": [...]}.
	"""
	require_counter()
	scans = parse_json_arg(scans, [])
	if not isinstance(scans, list):
		frappe.throw(_("scans must be a list."))
	if len(scans) > MAX_BATCH:
		frappe.throw(_("Send at most {0} scans at a time.").format(MAX_BATCH))
	return receiving.push_scans(scans)
