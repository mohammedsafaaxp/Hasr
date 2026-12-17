"""The activity log: one record for every change made through hasr.

Every write call of the phone and of the review screens, and every scheduled job, passes through `logged`. It
records who did it, when, from which device, on which record, and whether it was done, refused (a rule or a
permission said no) or failed with an error. A refused or failed call leaves no partial change behind, but its
log record is kept, so a supervisor can see what was tried.
"""

import functools
import json
import time

import frappe

AREAS = ("Receiving", "Count", "Returns", "Transfers", "Sync", "Scheduler")
SAVEPOINT = "hasr_activity"
MAX_VALUE = 140
# arguments that carry files or long lists: logged by size, never by content
BULKY = {"data_url", "photo", "scans", "batches", "decisions", "reasons"}
SKIP = {"cmd", "_lang", "_device", "csrf_token"}


def logged(area, action=None, doctype=None, arg="session", reference=None):
	"""Log every call of the decorated function in the activity log.

	`doctype` and `arg` name the record the call works on (the `session` argument of a Hasr Receiving Session
	call, say). `reference(result, kwargs)` returns `(doctype, name)` when the record is only known afterwards,
	such as the session a call started. Put it above `retry_on_conflict`, so only the final outcome is logged.
	"""
	if area not in AREAS:
		raise ValueError(f"unknown activity area {area}")

	def decorator(fn):
		name = action or fn.__name__

		@functools.wraps(fn)
		def wrapper(*args, **kwargs):
			if getattr(frappe.local, "hasr_activity_depth", 0):
				return fn(*args, **kwargs)  # a logged call inside another one: the outer call is the record
			frappe.local.hasr_activity_depth = 1
			try:
				return _run(fn, area, name, doctype, arg, reference, args, kwargs)
			finally:
				frappe.local.hasr_activity_depth = 0

		wrapper.hasr_activity = (area, name)
		return wrapper

	return decorator


def _run(fn, area, name, doctype, arg, reference, args, kwargs):
	call_args = _call_args(fn, args, kwargs)
	ref = (doctype, call_args.get(arg)) if doctype else (None, None)
	started = time.monotonic()
	frappe.db.savepoint(SAVEPOINT)
	try:
		result = fn(*args, **kwargs)
	except Exception as e:
		_undo_partial_changes()
		_write(area, name, status_of(e), ref, call_args, started, error=e)
		_keep_after_rollback()
		raise
	if reference:
		try:
			ref = reference(result, call_args) or ref
		except Exception:
			frappe.log_error(title="hasr: activity log reference")
	_write(area, name, "Done", ref, call_args, started, result=result)
	return result


def status_of(error) -> str:
	"""Refused: hasr's own rules or permissions said no (frappe.throw). Error: anything unexpected."""
	if isinstance(error, frappe.ValidationError | frappe.PermissionError | frappe.DoesNotExistError):
		return "Refused"
	return "Error"


def log(area, action, status="Done", reference_doctype=None, reference_name=None, message=None, details=None):
	"""Write one activity record by hand (scheduled jobs, hooks). Saved with the current transaction."""
	return _insert(
		{
			"area": area,
			"action": action,
			"status": status,
			"reference_doctype": reference_doctype if reference_name else None,
			"reference_name": reference_name,
			"message": message,
			"details": _dump(details) if details else None,
		}
	)


# ---------------------------------------------------------------- internals


def _call_args(fn, args, kwargs) -> dict:
	import inspect

	try:
		bound = inspect.signature(fn).bind_partial(*args, **kwargs)
		return dict(bound.arguments)
	except TypeError:
		return dict(kwargs)


def _undo_partial_changes():
	"""Undo what the failed call wrote before the log record goes in. A deadlock already ended the transaction
	(and the savepoint with it): then roll back all of it, which is what Frappe would do anyway."""
	try:
		frappe.db.rollback(save_point=SAVEPOINT)
	except Exception:
		frappe.db.rollback()


def _keep_after_rollback():
	"""Frappe rolls the request back when a call fails; commit first so the log record of a refused or failed
	call is kept. Tests run in one transaction that they roll back themselves, so nothing is committed there."""
	if frappe.flags.in_test:
		return
	frappe.db.commit()


def _write(area, action, status, ref, call_args, started, result=None, error=None):
	try:
		reference_doctype, reference_name = ref
		if not isinstance(reference_name, str):
			reference_name = None
		row = {
			"area": area,
			"action": action,
			"status": status,
			"reference_doctype": reference_doctype if reference_name else None,
			"reference_name": reference_name,
			"duration_ms": int((time.monotonic() - started) * 1000),
			"details": _dump(_details(call_args, result)),
		}
		row.update(_context(reference_doctype, reference_name))
		if error is not None:
			row["message"] = _error_message(error)
			row["error_type"] = type(error).__name__
		_insert(row)
	except Exception:
		# the log must never break the work it records
		frappe.log_error(title="hasr: activity log")


def _insert(row) -> str | None:
	request = getattr(frappe.local, "request", None)
	form = getattr(frappe.local, "form_dict", None) or {}
	device = form.get("_device") if hasattr(form, "get") else None
	doc = frappe.get_doc(
		{
			"doctype": "Hasr Activity Log",
			"user": frappe.session.user,
			"device_id": _short(device) if device else ("Desk" if request else None),
			"ip_address": getattr(frappe.local, "request_ip", None),
			**{k: v for k, v in row.items() if v is not None},
		}
	)
	doc.flags.ignore_permissions = True
	doc.flags.ignore_links = True
	doc.insert()
	return doc.name


def _context(doctype, name) -> dict:
	"""Purchase order and warehouse of the record, so the log can be filtered by them."""
	if not doctype or not name:
		return {}
	if doctype == "Hasr Transfer":
		# the warehouse of the stage: the sending one while it is loaded, the receiving one from then on
		values = frappe.db.get_value(doctype, name, ["status", "from_warehouse", "to_warehouse"], as_dict=True)
		if not values:
			return {}
		sending = values.status in ("Draft", "In Progress", "Pending Approval", "Cancelled")
		return {"warehouse": values.from_warehouse if sending else values.to_warehouse}
	fields = {
		"Hasr Receiving Session": ("purchase_order", None),
		"Hasr Count Session": (None, "warehouse"),
		"Hasr Return Session": (None, "warehouse"),
	}.get(doctype)
	if not fields:
		return {}
	po_field, wh_field = fields
	wanted = [f for f in fields if f]
	values = frappe.db.get_value(doctype, name, wanted, as_dict=True)
	if not values:
		return {}
	return {
		"purchase_order": values.get(po_field) if po_field else None,
		"warehouse": values.get(wh_field) if wh_field else None,
	}


def _details(call_args, result) -> dict:
	out = {}
	for key, value in call_args.items():
		if key in SKIP or value is None or value == "":
			continue
		out[key] = _summarise(key, value)
	if isinstance(result, dict):
		summary = {k: result[k] for k in ("status", "applied", "rejected", "duplicate") if k in result}
		if "results" in result and isinstance(result["results"], list):
			for r in result["results"]:
				s = r.get("status") if isinstance(r, dict) else None
				if s:
					summary[s] = summary.get(s, 0) + 1
		if summary:
			out["result"] = summary
	return out


def _summarise(key, value):
	if key in BULKY:
		if isinstance(value, str):
			try:
				parsed = json.loads(value)
			except ValueError:
				return f"<{len(value)} characters>"
			value = parsed
		if isinstance(value, list | dict):
			return f"<{len(value)} {'items' if isinstance(value, list) else 'entries'}>"
		return f"<{len(str(value))} characters>"
	if isinstance(value, bool | int | float):
		return value
	return _short(str(value))


def _short(text: str) -> str:
	text = str(text)
	return text if len(text) <= MAX_VALUE else text[: MAX_VALUE - 1] + "…"


def _error_message(error) -> str:
	import re

	text = str(error) or type(error).__name__
	return _short(re.sub(r"<[^>]+>", " ", text).strip())


def _dump(value) -> str:
	return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
