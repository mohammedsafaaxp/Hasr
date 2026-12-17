"""Stock freeze during a count: stock movements of frozen items in that warehouse are refused.

Runs on every Stock Ledger Entry, so the active freezes are cached and the common case (nothing frozen) costs
one cache read.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

CACHE_KEY = "hasr_active_freezes"


def active_freezes() -> dict:
	"""{(warehouse, item_code or ""): count_session}"""
	cached = frappe.cache.get_value(CACHE_KEY)
	if cached is None:
		if not frappe.db.table_exists("Hasr Stock Freeze"):
			return {}  # installing or upgrading: ERPNext patches can move stock before hasr's tables exist
		rows = frappe.get_all(
			"Hasr Stock Freeze", filters={"active": 1}, fields=["warehouse", "item_code", "count_session"]
		)
		cached = [[f.warehouse, f.item_code or "", f.count_session] for f in rows]
		frappe.cache.set_value(CACHE_KEY, cached)
	return {(w, i): s for w, i, s in cached}


def clear_cache():
	frappe.cache.delete_value(CACHE_KEY)


def frozen_by(warehouse, item_code) -> str | None:
	"""The stock count that freezes this item in this warehouse, if any."""
	freezes = active_freezes()
	return (freezes.get((warehouse, item_code)) or freezes.get((warehouse, ""))) if freezes else None


def check_not_frozen(warehouse, item_code):
	"""Refuse early (on the phone, at approval) what the Stock Ledger Entry check would refuse later."""
	session = frozen_by(warehouse, item_code)
	if session:
		frappe.throw(
			_("{0} is frozen in {1} for stock count {2}. Wait until the count is approved.").format(
				item_code, warehouse, session
			),
			title=_("Stock frozen for a count"),
		)


def validate_sle(doc, method=None):
	session = frozen_by(doc.warehouse, doc.item_code)
	if not session:
		return
	if doc.voucher_type == "Stock Reconciliation" and (
		frappe.db.get_value("Hasr Count Session", session, "stock_reconciliation") == doc.voucher_no
	):
		return  # the count's own reconciliation
	frappe.throw(
		_("{0} is frozen in {1} for stock count {2}. Wait until the count is approved.").format(
			doc.item_code, doc.warehouse, session
		),
		title=_("Stock frozen for a count"),
	)


def release_expired_freezes():
	"""Hourly: a forgotten count never blocks the warehouse longer than Hasr Settings allows."""
	from hasr import activity

	expired = frappe.get_all(
		"Hasr Stock Freeze",
		filters={"active": 1, "expires_at": ["<", now_datetime()]},
		fields=["name", "count_session", "warehouse"],
	)
	for row in expired:
		frappe.db.set_value("Hasr Stock Freeze", row.name, {"active": 0, "released_at": now_datetime(), "released_by": "Administrator"})
	if expired:
		clear_cache()
	for session in sorted({r.count_session for r in expired if r.count_session}):
		activity.log(
			"Scheduler",
			"release_expired_freeze",
			reference_doctype="Hasr Count Session",
			reference_name=session,
			message=_("The stock freeze reached its maximum time and was lifted."),
			details={"freezes": sum(1 for r in expired if r.count_session == session)},
		)
	return len(expired)
