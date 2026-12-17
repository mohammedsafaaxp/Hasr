"""Missing item reports: a worker cannot find an item on its shelf and says so from the phone.

A report is one item in one warehouse. Reports of the same item while one is open add up on it instead of
making a new one. The supervisor settles it with a quick count of that item only (a cycle count of one item,
given to one counter) instead of a full count, or dismisses it. The count's approval resolves every open report
of the items it counted in that warehouse, with what the count found. Open reports also put the item in a
"Problem Items" count.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from hasr import counting, locations
from hasr.permissions import check_warehouse_access, get_allowed_warehouses

REPORT = "Hasr Missing Report"
OPEN = ("Open", "Counting")
MAX_NOTE = 500


def report(item_code, warehouse, note=None):
	"""Report an item missing from its shelf. Returns the report as the phone shows it."""
	if not warehouse or not frappe.db.exists("Warehouse", warehouse):
		frappe.throw(_("Choose the warehouse where the item is missing."))
	if cint(frappe.get_cached_value("Warehouse", warehouse, "is_group")):
		frappe.throw(_("Choose a warehouse, not a group of warehouses."))
	check_warehouse_access([warehouse])
	item = frappe.db.get_value(
		"Item", item_code, ["name", "item_name", "is_stock_item", "disabled"], as_dict=True
	)
	if not item:
		frappe.throw(_("Item {0} not found.").format(item_code), frappe.DoesNotExistError)
	if not item.is_stock_item:
		frappe.throw(_("{0} is not a stock item.").format(item.item_name))
	note = (note or "").strip()[:MAX_NOTE]
	user = frappe.session.user
	now = now_datetime()
	stamp = f"{frappe.utils.format_datetime(now, 'yyyy-MM-dd HH:mm')} {user}"

	name = frappe.db.get_value(
		REPORT, {"item_code": item.name, "warehouse": warehouse, "status": ["in", OPEN]}
	)
	if name:
		doc = frappe.get_doc(REPORT, name, for_update=True)
		doc.times_reported = cint(doc.times_reported) + 1
		doc.last_reported_at = now
		doc.reporters = _add_reporter(doc.reporters, user)
		if note:
			doc.note = "\n".join(filter(None, [doc.note, f"{stamp}: {note}"]))
		doc.flags.ignore_permissions = True
		doc.save()
	else:
		doc = frappe.get_doc(
			{
				"doctype": REPORT,
				"item_code": item.name,
				"warehouse": warehouse,
				"location": locations.locations_for([item.name], warehouse).get(item.name),
				"status": "Open",
				"times_reported": 1,
				"reported_by": user,
				"reporters": user,
				"reported_at": now,
				"last_reported_at": now,
				"note": f"{stamp}: {note}" if note else None,
			}
		)
		doc.insert(ignore_permissions=True)
	return report_payload(doc)


def report_payload(doc) -> dict:
	return {
		"name": doc.name,
		"item_code": doc.item_code,
		"item_name": doc.item_name or frappe.get_cached_value("Item", doc.item_code, "item_name"),
		"image": frappe.get_cached_value("Item", doc.item_code, "image"),
		"warehouse": doc.warehouse,
		"warehouse_name": frappe.get_cached_value("Warehouse", doc.warehouse, "warehouse_name"),
		"location": doc.location,
		"status": doc.status,
		"times_reported": cint(doc.times_reported),
		"reported_at": doc.reported_at,
		"last_reported_at": doc.last_reported_at,
		"resolution": doc.resolution,
	}


def my_reports(limit=30) -> list[dict]:
	"""What this person reported lately (or reported again), newest first, as the phone shows it."""
	names = frappe.db.sql(
		"""
		select name from `tabHasr Missing Report`
		where reported_by = %(user)s or concat('\n', reporters, '\n') like %(mention)s
		order by last_reported_at desc limit %(limit)s
		""",
		{
			"user": frappe.session.user,
			"mention": f"%\n{_escape_like(frappe.session.user)}\n%",
			"limit": cint(limit),
		},
		pluck=True,
	)
	allowed = get_allowed_warehouses()
	out = []
	for name in names:
		doc = frappe.get_doc(REPORT, name)
		if allowed is None or doc.warehouse in allowed:
			out.append(report_payload(doc))
	return out


def _add_reporter(reporters, user) -> str:
	users = [u for u in (reporters or "").split("\n") if u]
	return "\n".join(users if user in users else [*users, user])


def _escape_like(text: str) -> str:
	return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def get_report(name, for_update=False):
	doc = frappe.get_doc(REPORT, name, for_update=for_update)
	check_warehouse_access([doc.warehouse])
	return doc


def quick_count(name, counter):
	"""A cycle count of this one item in this warehouse, started at once and given to `counter`."""
	doc = get_report(name, for_update=True)
	if doc.status != "Open":
		frappe.throw(
			_("Report {0} is {1}; only an open report gets a quick count.").format(doc.name, _(doc.status))
		)
	if not counter or not frappe.db.exists("User", counter):
		frappe.throw(_("Choose who counts it."))
	location = doc.location or locations.locations_for([doc.item_code], doc.warehouse).get(doc.item_code)
	count = frappe.get_doc(
		{
			"doctype": counting.COUNT,
			"warehouse": doc.warehouse,
			"count_type": "Cycle",
			"entry_method": "Scan",
			"scope_type": "Items",
			"scope_items": [{"item_code": doc.item_code}],
			"zones": [{"zone_name": location or _("Shelf"), "counter": counter}],
			"missing_report": doc.name,
			"note": _(
				"Missing item report {0}: look for {1} on its shelf and around it, and count what you find."
			).format(doc.name, doc.item_name or doc.item_code),
		}
	)
	count.flags.ignore_permissions = True
	count.insert()
	counting.start(count.name)
	doc.status = "Counting"
	doc.count_session = count.name
	doc.flags.ignore_permissions = True
	doc.save()
	return count.name


def dismiss(name, reason):
	doc = get_report(name, for_update=True)
	if doc.status not in OPEN:
		frappe.throw(_("Report {0} is already {1}.").format(doc.name, _(doc.status)))
	reason = (reason or "").strip()
	if not reason:
		frappe.throw(_("Say why the report is dismissed."))
	if doc.status == "Counting" and doc.count_session:
		status = frappe.db.get_value(counting.COUNT, doc.count_session, "status")
		if status not in ("Approved", "Cancelled"):
			frappe.throw(
				_("Count {0} is still open. Cancel it first, or approve it.").format(doc.count_session)
			)
	doc.status = "Dismissed"
	doc.resolution = _("Dismissed by {0}: {1}").format(frappe.session.user, reason[:MAX_NOTE])
	doc.flags.ignore_permissions = True
	doc.save()
	return doc


def count_approved(count):
	"""Resolve the open reports of the items this approved count counted in its warehouse."""
	found = {}
	for line in count.lines:
		found[line.item_code] = found.get(line.item_code, 0.0) + flt(line.final_qty)
	if not found:
		return
	names = frappe.get_all(
		REPORT,
		filters={"warehouse": count.warehouse, "status": ["in", OPEN], "item_code": ["in", list(found)]},
		pluck="name",
	)
	for name in names:
		doc = frappe.get_doc(REPORT, name, for_update=True)
		qty = found.get(doc.item_code, 0.0)
		uom = frappe.get_cached_value("Item", doc.item_code, "stock_uom")
		doc.status = "Resolved"
		doc.count_session = doc.count_session or count.name
		doc.resolution = (
			_("Count {0} found {1} {2}.").format(count.name, frappe.format(qty, "Float"), _(uom))
			if qty
			else _("Count {0} found none: the stock is corrected to zero.").format(count.name)
		)
		doc.flags.ignore_permissions = True
		doc.save()


def count_cancelled(count):
	"""A cancelled quick count puts its report back to open."""
	for name in frappe.get_all(
		REPORT, filters={"count_session": count.name, "status": "Counting"}, pluck="name"
	):
		doc = frappe.get_doc(REPORT, name, for_update=True)
		doc.status = "Open"
		doc.count_session = None
		doc.flags.ignore_permissions = True
		doc.save()


def open_report_items(warehouse) -> list[str]:
	return frappe.get_all(
		REPORT, filters={"warehouse": warehouse, "status": "Open"}, pluck="item_code", distinct=True
	)
