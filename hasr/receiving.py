"""Receiving business logic. API modules check roles and parse input, then call into here."""

import base64
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime, strip_html_tags

from hasr import barcodes
from hasr import erpnext_adapter as erp
from hasr.api import MAX_QTY, parse_qty
from hasr.hasr.doctype.hasr_receiving_session.hasr_receiving_session import EDITABLE_STATUSES, EPSILON
from hasr.locations import locations_by_warehouse
from hasr.permissions import (
	approval_block_reason,
	check_approver,
	check_warehouse_access,
	get_allowed_warehouses,
	is_supervisor,
)

SESSION = "Hasr Receiving Session"
MAX_PHOTO_BYTES = 8 * 1024 * 1024
UUID_RE = re.compile(r"^[A-Za-z0-9:_\-]{8,64}$")
# what an upload's first bytes must look like for the type the phone claims
FILE_SIGNATURES = {
	"image/jpeg": (b"\xff\xd8\xff",),
	"image/png": (b"\x89PNG\r\n\x1a\n",),
	"image/webp": (b"RIFF",),
	"application/pdf": (b"%PDF-",),
}


def check_file_content(content: bytes, mime: str):
	"""Refuse a file whose content is not what its declared type says (an HTML or script file renamed .jpg)."""
	ok = any(content.startswith(sig) for sig in FILE_SIGNATURES.get(mime, ()))
	if ok and mime == "image/webp":
		ok = content[8:12] == b"WEBP"
	if not ok:
		frappe.throw(_("The file is not a valid {0}.").format(mime.split("/")[-1].upper()))


# ---------------------------------------------------------------- orders


def list_open_orders(warehouse=None, search=None):
	allowed = get_allowed_warehouses()
	if warehouse and allowed is not None and warehouse not in allowed:
		frappe.throw(_("You do not have access to this warehouse."), frappe.PermissionError)

	orders = erp.get_open_purchase_orders(
		warehouses=sorted(allowed) if allowed is not None else None, warehouse=warehouse, search=search
	)
	if not orders:
		return []

	sessions = frappe.get_all(
		SESSION,
		filters={"purchase_order": ["in", [o.name for o in orders]], "status": ["!=", "Cancelled"]},
		fields=["name", "purchase_order", "status", "received_by", "shipment_no"],
	)
	by_po = {}
	for s in sessions:
		by_po.setdefault(s.purchase_order, []).append(s)

	in_flight, waiting = _in_flight_by_order([o.name for o in orders])
	for order in orders:
		mine = by_po.get(order.name, [])
		order.shipments = len(mine)
		active = next((s for s in mine if s.status in EDITABLE_STATUSES), None)
		order.open_session = active.name if active else None
		order.open_session_by = active.received_by if active else None
		order.open_session_status = active.status if active else None
		order.pending_sessions = len([s for s in mine if s.status == "Pending Approval"])
		# shipments sent for review, or approved with a draft receipt: not in ERPNext's received quantity yet
		order.waiting_shipments = waiting.get(order.name, 0)
		flight = in_flight.get(order.name, {})
		done = [l for l in order.lines if l.received_qty + flight.get(l.po_item, 0.0) >= l.ordered_qty - EPSILON]
		order.items_done = len(done)
		order.items_left = len(
			[l for l in order.lines if l not in done and (allowed is None or l.warehouse in allowed)]
		)
		del order["lines"]
	return orders


def _in_flight_by_order(purchase_orders):
	"""in_flight_qty for many orders at once, and how many shipments each has waiting."""
	rows = frappe.db.sql(
		"""
		select s.purchase_order, s.name as session, l.po_item, l.received_qty - l.free_qty as qty
		from `tabHasr Receiving Line` l
		join `tabHasr Receiving Session` s on s.name = l.parent
		left join `tabPurchase Receipt` pr on pr.name = s.purchase_receipt
		where s.purchase_order in %(pos)s
		and (s.status = 'Pending Approval' or (s.status = 'Approved' and pr.docstatus = 0))
		""",
		{"pos": tuple(purchase_orders) or ("",)},
		as_dict=True,
	)
	qty, sessions = {}, {}
	for r in rows:
		lines = qty.setdefault(r.purchase_order, {})
		lines[r.po_item] = lines.get(r.po_item, 0.0) + flt(r.qty)
		sessions.setdefault(r.purchase_order, set()).add(r.session)
	return qty, {po: len(names) for po, names in sessions.items()}


def in_flight_qty(purchase_order, exclude_session=None) -> dict[str, float]:
	"""Stock-UOM qty per PO line that other sessions will still add to ERPNext.

	Pending Approval sessions, and Approved sessions whose Purchase Receipt is still a draft, are not yet
	in Purchase Order Item.received_qty.
	"""
	rows = frappe.db.sql(
		"""
		select l.po_item, sum(l.received_qty - l.free_qty) as qty
		from `tabHasr Receiving Line` l
		join `tabHasr Receiving Session` s on s.name = l.parent
		left join `tabPurchase Receipt` pr on pr.name = s.purchase_receipt
		where s.purchase_order = %(po)s and s.name != %(exclude)s
		and (s.status = 'Pending Approval' or (s.status = 'Approved' and pr.docstatus = 0))
		group by l.po_item
		""",
		{"po": purchase_order, "exclude": exclude_session or ""},
		as_dict=True,
	)
	return {r.po_item: flt(r.qty) for r in rows}


# ---------------------------------------------------------------- sessions


def start_session(purchase_order):
	po = erp.get_purchase_order(purchase_order)
	if not po:
		frappe.throw(_("Purchase order {0} not found.").format(purchase_order), frappe.DoesNotExistError)
	if not erp.is_receivable(purchase_order):
		frappe.throw(_("Purchase order {0} is not open for receiving.").format(purchase_order))
	check_warehouse_access(erp.get_purchase_order_warehouses(purchase_order))

	existing = frappe.db.get_value(
		SESSION, {"open_lock": purchase_order}, ["name", "received_by"], as_dict=True
	)
	if existing:
		frappe.throw(
			_("Purchase order {0} already has an open receiving session {1} by {2}. Finish it first.").format(
				purchase_order, existing.name, existing.received_by
			),
			title=_("Session already open"),
		)

	in_flight = in_flight_qty(purchase_order)
	allowed = get_allowed_warehouses()
	lines = []
	for row in erp.get_po_lines_with_remaining(purchase_order):
		if allowed is not None and row.warehouse not in allowed:
			continue  # a line for another warehouse is received by someone who works there
		already = flt(row.received_qty) + in_flight.get(row.po_item, 0.0)
		pending = max(flt(row.ordered_qty) - already, 0.0)
		if pending <= EPSILON:
			continue
		lines.append(
			{
				"po_item": row.po_item,
				"item_code": row.item_code,
				"item_name": row.item_name,
				"stock_uom": row.stock_uom,
				"uom": row.uom,
				"conversion_factor": row.conversion_factor,
				"warehouse": row.warehouse,
				"ordered_qty": row.ordered_qty,
				"already_received_qty": already,
				"pending_qty": pending,
				"allowed_qty": row.allowed_qty,
			}
		)
	if not lines:
		frappe.throw(_("Everything on purchase order {0} has been received or is waiting for approval.").format(purchase_order))

	shipment_no = (
		frappe.db.count(SESSION, {"purchase_order": purchase_order, "status": ["!=", "Cancelled"]}) + 1
	)
	doc = frappe.get_doc(
		{
			"doctype": SESSION,
			"purchase_order": purchase_order,
			"supplier": po.supplier,
			"company": po.company,
			"warehouse": po.set_warehouse or lines[0]["warehouse"],
			"status": "Open",
			"shipment_no": shipment_no,
			"received_by": frappe.session.user,
			"started_at": now_datetime(),
			# fixed for the whole shipment: changing the setting later does not flip a shipment being received
			"blind": blind_for_supplier(po.supplier),
			"lines": lines,
		}
	)
	try:
		doc.insert(ignore_permissions=True)
	except frappe.UniqueValidationError:
		# another phone opened the same order a moment ago; the open_lock unique index caught it
		frappe.throw(
			_("Purchase order {0} already has an open receiving session. Finish it first.").format(purchase_order),
			title=_("Session already open"),
		)
	return doc


# ---------------------------------------------------------------- blind receiving

SUPPLIER_BLIND_FIELD = "hasr_blind_receiving"
# what the worker must not see on a blind shipment: what was ordered, and so whether it is over or short
BLIND_LINE_FIELDS = ("ordered_qty", "already_received_qty", "pending_qty", "allowed_qty", "over_allowance_state")
# a blind shipment stays blind to its worker until it is approved or cancelled
BLIND_STATUSES = ("Open", "Sent Back", "Pending Approval")


def blind_for_supplier(supplier) -> int:
	"""Blind receiving for a new shipment: the supplier's choice, else Hasr Settings (off by default)."""
	choice = frappe.db.get_value("Supplier", supplier, SUPPLIER_BLIND_FIELD) if supplier else None
	if choice == "Blind":
		return 1
	if choice == "Not blind":
		return 0
	return cint(frappe.get_cached_doc("Hasr Settings").get("blind_receiving"))


def is_blind_to(doc, user=None) -> bool:
	"""The worker who receives a blind shipment does not see the ordered quantities while it is open or waiting
	for approval, even a supervisor receiving it themselves (they cannot approve it). Everyone else sees them."""
	user = user or frappe.session.user
	return bool(cint(doc.get("blind")) and doc.received_by == user and doc.status in BLIND_STATUSES)


def mask_line(line: dict) -> dict:
	for field in BLIND_LINE_FIELDS:
		line[field] = None
	return line


def receiving_query_conditions(user=None):
	"""Desk lists and reports (child-table columns included) leave out the blind shipments the user is receiving,
	so the ordered quantities cannot be read there; the shipment's form and review are masked for them instead."""
	user = frappe.db.escape(user or frappe.session.user)
	statuses = ", ".join(frappe.db.escape(s) for s in BLIND_STATUSES)
	return f"""not (`tabHasr Receiving Session`.blind = 1 and `tabHasr Receiving Session`.received_by = {user}
		and `tabHasr Receiving Session`.status in ({statuses}))"""


def get_session_doc(name, for_update=False):
	if not frappe.db.exists(SESSION, name):
		frappe.throw(_("Receiving session {0} not found.").format(name), frappe.DoesNotExistError)
	if for_update:
		# serialize writers on the same session (two phones, or retries)
		frappe.db.sql("select name from `tabHasr Receiving Session` where name = %s for update", name)
	doc = frappe.get_doc(SESSION, name)
	if doc.received_by != frappe.session.user:
		if not is_supervisor():
			frappe.throw(_("This receiving session belongs to {0}.").format(doc.received_by), frappe.PermissionError)
		# a supervisor limited to some warehouses only sees shipments for those warehouses
		allowed = get_allowed_warehouses()
		missing = sorted({l.warehouse for l in doc.lines if l.warehouse and allowed is not None and l.warehouse not in allowed})
		if missing:
			frappe.throw(_("You do not have access to these warehouses: {0}").format(", ".join(missing)), frappe.PermissionError)
	return doc


def get_editable_session(name):
	"""Only the person who received a shipment changes its quantities, invoice and reports. A supervisor who
	could edit someone else's shipment could then approve it, since it is not "theirs"."""
	doc = get_session_doc(name, for_update=True)
	if doc.received_by != frappe.session.user:
		frappe.throw(
			_("Only {0}, who is receiving this shipment, can change it. Send it back to them instead.").format(doc.received_by),
			frappe.PermissionError,
		)
	if not doc.is_editable():
		frappe.throw(_("Session {0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	return doc


def short_description(html, item_name):
	"""Plain text the worker can read on the phone; nothing when it only repeats the name."""
	text = " ".join(strip_html_tags(html or "").split())
	if not text or text.lower() == (item_name or "").strip().lower():
		return ""
	return text if len(text) <= 300 else text[:297] + "…"


def session_payload(doc):
	items = {
		r.name: r
		for r in frappe.get_all(
			"Item",
			filters={"name": ["in", list({l.item_code for l in doc.lines}) or [""]]},
			fields=["name", "image", "description", "brand", "has_batch_no", "has_expiry_date", "shelf_life_in_days"],
		)
	}
	item_barcodes = {}
	for b in frappe.get_all(
		"Item Barcode",
		filters={"parent": ["in", list(items) or [""]], "parenttype": "Item"},
		fields=["parent", "barcode", "uom"],
		order_by="idx asc",
	):
		item_barcodes.setdefault(b.parent, []).append({"barcode": b.barcode, "uom": b.uom})

	mismatch_lines = open_mismatch_lines(doc.name)
	shelves = locations_by_warehouse((l.item_code, l.warehouse or doc.warehouse) for l in doc.lines)
	lines = []
	for l in doc.lines:
		item = items.get(l.item_code) or frappe._dict()
		lines.append(
			{
				"po_item": l.po_item,
				"idx": l.idx,
				"item_code": l.item_code,
				"item_name": l.item_name,
				"stock_uom": l.stock_uom,
				"image": item.image,
				"description": short_description(item.description, l.item_name),
				"brand": item.brand,
				"location": shelves.get((l.item_code, l.warehouse or doc.warehouse)),
				"has_batch_no": item.has_batch_no,
				"has_expiry_date": item.has_expiry_date,
				"shelf_life_in_days": item.shelf_life_in_days,
				"uom": l.uom or l.stock_uom,
				"conversion_factor": flt(l.conversion_factor) or 1.0,
				"batches": get_batches(l),
				"needs_expiry": needs_expiry(l, item),
				"uom_must_be_whole": (flt(l.conversion_factor) or 1.0) != 1 and erp.uom_must_be_whole(l.uom),
				"whole_unit_issue": bool(whole_unit_issue(l)),
				"mismatch_open": l.po_item in mismatch_lines,
				"barcodes": item_barcodes.get(l.item_code, []),
				"uoms": _line_uoms(l.item_code, l.stock_uom),
				"ordered_qty": flt(l.ordered_qty),
				"already_received_qty": flt(l.already_received_qty),
				"pending_qty": flt(l.pending_qty),
				"allowed_qty": flt(l.allowed_qty),
				"received_qty": flt(l.received_qty),
				"free_qty": flt(l.free_qty),
				"rejected_qty": flt(l.rejected_qty),
				"rejected_reason": l.rejected_reason,
				"rejected_note": l.rejected_note,
				"rejected_photo": l.rejected_photo,
				"is_serial": is_serial_item(l.item_code),
				"over_allowance_state": l.over_allowance_state,
			}
		)
	unknown = frappe.get_all(
		"Hasr Unknown Barcode",
		filters={"session_doctype": SESSION, "session": doc.name},
		fields=["name", "kind", "barcode", "item_code", "qty", "note", "status", "photo", "linked_item"],
		order_by="creation asc",
	)
	for u in unknown:
		if u.kind == "Not on order" and u.status == "Open" and u.item_code:
			# what the supervisor needs to add it to the purchase order
			item = frappe.db.get_value("Item", u.item_code, ["item_name", "stock_uom", "has_batch_no", "image"], as_dict=True) or {}
			u.update(
				item_name=item.get("item_name"),
				stock_uom=item.get("stock_uom"),
				has_batch_no=item.get("has_batch_no"),
				image=item.get("image"),
			)
			if is_supervisor():  # purchase prices are not for the phone
				u.suggested_rate = erp.suggested_purchase_rate(doc.purchase_order, u.item_code)
	blind = is_blind_to(doc)
	if blind:
		lines = [mask_line(l) for l in lines]
	po = erp.get_purchase_order(doc.purchase_order) or {}
	return {
		"name": doc.name,
		"blind": blind,
		"purchase_order": doc.purchase_order,
		"supplier": doc.supplier,
		"supplier_name": po.get("supplier_name") or doc.supplier,
		"company": doc.company,
		"warehouse": doc.warehouse,
		"status": doc.status,
		"shipment_no": doc.shipment_no,
		"received_by": doc.received_by,
		"started_at": doc.started_at,
		"finished_at": doc.finished_at,
		"supplier_delivery_note": doc.supplier_delivery_note,
		"supplier_invoice_no": doc.supplier_invoice_no,
		"require_supplier_invoice_no": cint(frappe.get_cached_doc("Hasr Settings").require_supplier_invoice_no),
		"remaining_expected": doc.remaining_expected,
		"review_note": doc.review_note,
		"purchase_receipt": doc.purchase_receipt,
		"editable": doc.is_editable() and doc.received_by == frappe.session.user,
		"lines": lines,
		"unknown_barcodes": unknown,
		"invoices": get_invoices(doc.name),
		"approval_block_reason": approval_block_reason(doc),
		"approve_block_reason": approve_block_reason(doc),
		"mismatches": get_mismatches(doc.name),
		"expiry_warning_pct": flt(frappe.get_cached_doc("Hasr Settings").expiry_warning_pct),
		"free_qty_enabled": free_qty_enabled(),
		"rejected_enabled": rejected_enabled(),
		"rejection_reasons": list(REJECTION_REASONS),
		"close_rest_of_order": doc.close_rest_of_order,
	}


def _line_uoms(item_code, stock_uom):
	uoms = [{"uom": stock_uom, "conversion_factor": 1.0}]
	for row in frappe.get_all(
		"UOM Conversion Detail",
		filters={"parent": item_code, "parenttype": "Item", "uom": ["!=", stock_uom]},
		fields=["uom", "conversion_factor"],
		order_by="idx asc",
	):
		uoms.append({"uom": row.uom, "conversion_factor": flt(row.conversion_factor)})
	return uoms


def free_qty_enabled() -> bool:
	return bool(cint(frappe.get_cached_doc("Hasr Settings").enable_free_qty))


REJECTION_REASONS = ("Damaged", "Expired or short shelf life", "Wrong temperature", "Other")


def rejected_enabled() -> bool:
	"""Rejected goods are recorded once Hasr Settings names the warehouse they go to."""
	return bool(frappe.get_cached_doc("Hasr Settings").rejected_warehouse)


def set_rejected(session, po_item, qty, reason=None, note=None, photo=None):
	"""Of what arrived on a line, how much is damaged or refused (stock unit), why, and a photo. It stays part of
	what was received from the supplier, and goes to the rejected goods warehouse instead of good stock."""
	doc = get_editable_session(session)
	line = doc.get_line(po_item)
	if not rejected_enabled():
		frappe.throw(_("Set the Rejected Goods Warehouse in Hasr Settings to record rejected goods."))
	qty = parse_qty(qty)
	doc.recompute_line(line)
	if qty > paid_qty(line) + EPSILON:
		frappe.throw(_("The rejected quantity cannot be more than what was received."))
	if qty and reason not in REJECTION_REASONS:
		frappe.throw(_("Choose why the goods are rejected."))
	issue = whole_unit_issue(frappe._dict(line.as_dict(), received_qty=qty, free_qty=0)) if qty else None
	if issue:
		frappe.throw(issue)
	line.rejected_qty = qty
	line.rejected_reason = reason if qty else None
	line.rejected_note = ((note or "").strip()[:140] or None) if qty else None
	if qty and photo:
		line.rejected_photo = _save_image(photo, doc, f"rejected-{line.idx}").file_url
	elif not qty:
		line.rejected_photo = None
	doc.recompute_line(line)
	doc.save(ignore_permissions=True)
	return doc


def accepted_qty(line) -> float:
	"""What goes into good stock: paid for, and not rejected."""
	return max(paid_qty(line) - flt(line.rejected_qty), 0.0)


def split_rejected(batches, rejected_qty) -> list[dict]:
	"""Take the rejected part out of the expiry dates, from the first one on: each row gets "qty" (accepted)
	and "rejected_qty"."""
	rows = [dict(b, rejected_qty=0.0) for b in batches]
	left = flt(rejected_qty)
	for row in rows:
		take = min(flt(row["qty"]), left)
		row["qty"] = flt(row["qty"]) - take
		row["rejected_qty"] = take
		left -= take
	return rows


def paid_qty(line) -> float:
	"""What the supplier is paid for: the received quantity without the free part of an offer."""
	return flt(line.received_qty) - flt(line.free_qty)


def split_free(batches, free_qty) -> list[dict]:
	"""Spread the free part over the expiry dates, from the last one back: each row gets "qty" (paid) and
	"free_qty"."""
	rows = [dict(b, qty=flt(b["qty"]), free_qty=0.0) for b in batches]
	left = flt(free_qty)
	for row in reversed(rows):
		take = min(row["qty"], left)
		row["qty"] -= take
		row["free_qty"] = take
		left -= take
	return rows


def is_serial_item(item_code) -> bool:
	return bool(frappe.get_cached_value("Item", item_code, "has_serial_no"))


def serial_refusal(item_code, item_name=None) -> str:
	"""hasr does not take serial numbers yet (owner decision): say so before anything is counted, instead of the
	Purchase Receipt failing in ERPNext later."""
	return _("{0} has serial numbers. Receive it in ERPNext, not in hasr.").format(item_name or item_code)


def set_line(session, po_item, received_qty, batches=None, free_qty=None):
	doc = get_editable_session(session)
	line = doc.get_line(po_item)
	if is_serial_item(line.item_code) and parse_qty(received_qty):
		frappe.throw(serial_refusal(line.item_code, line.item_name))
	received_qty = parse_qty(received_qty)
	if free_qty is not None:
		free_qty = parse_qty(free_qty)
		if free_qty and not free_qty_enabled():
			frappe.throw(_("Free quantity is turned off in Hasr Settings."))
		if free_qty < 0 or free_qty > received_qty + EPSILON:
			frappe.throw(_("The free quantity must be between 0 and the received quantity."))
	if batches is not None:
		batches = clean_batches(line, batches, received_qty)
	doc.recompute_line(line)
	line.manual_adjust_qty = received_qty - flt(line.scanned_qty)
	if free_qty is not None:
		line.free_qty = free_qty
	if batches is not None:
		line.batches_json = frappe.as_json(batches) if batches else None
	doc.recompute_line(line)
	doc.save(ignore_permissions=True)
	return doc


def is_line_over(line) -> bool:
	return line.over_allowance_state in ("Over", "Accepted")


def check_whole_units(doc):
	issues = [msg for msg in (whole_unit_issue(l) for l in doc.lines) if msg]
	if issues:
		frappe.throw("<br>".join(issues), title=_("Quantity is not a whole unit"))


def get_batches(line) -> list[dict]:
	return frappe.parse_json(line.batches_json) if line.batches_json else []


def needs_expiry(line, item=None) -> bool:
	"""A batch-tracked line whose expiry rows do not cover what was received yet."""
	has_batch = (item or {}).get("has_batch_no") if item else erp.get_batch_settings(line.item_code).has_batch_no
	if not has_batch:
		return False
	if not flt(line.received_qty):
		return False
	batches = get_batches(line)
	return not batches or abs(sum(flt(b["qty"]) for b in batches) - flt(line.received_qty)) > EPSILON


def _is_whole(value: float) -> bool:
	return abs(value - round(value)) < 1e-6


def whole_unit_issue(line) -> str | None:
	"""Message when a quantity is not a whole number of the PO line's unit (e.g. 5 units of a 12-unit box).

	ERPNext keeps the Purchase Receipt row in the PO unit and refuses fractions of whole-number units, so this
	must be fixed before the shipment goes to the supervisor. Each expiry date becomes its own row, so each
	batch quantity has to be whole too.
	"""
	cf = flt(line.conversion_factor) or 1.0
	if cf == 1 or not erp.uom_must_be_whole(line.uom):
		return None
	batches = get_batches(line)
	if len(batches) > 1:
		accepted = [b["qty"] for b in split_free(batches, line.free_qty)]
	else:
		accepted = [paid_qty(line)]
	if all(_is_whole(q / cf) for q in accepted):
		return None
	return _("{0}: the quantity must be a whole number of {1} (1 {1} = {2} {3}).").format(
		line.item_name or line.item_code, _(line.uom), frappe.format(cf), _(line.stock_uom)
	)


def clean_batches(line, batches, received_qty) -> list[dict]:
	"""Validate expiry rows from the phone: [{"expiry_date", "qty"}], one batch per expiry date."""
	if not batches:
		return []
	if not erp.get_batch_settings(line.item_code).has_batch_no:
		frappe.throw(_("{0} is not batch tracked.").format(line.item_name or line.item_code))
	today = frappe.utils.getdate()
	merged = {}
	for entry in batches:
		entry = frappe._dict(entry)
		if not entry.get("expiry_date"):
			frappe.throw(_("Enter an expiry date for every row."))
		try:
			expiry = frappe.utils.getdate(entry.expiry_date)
		except Exception:
			frappe.throw(_("{0} is not a valid date.").format(entry.expiry_date))
		if expiry < today:
			frappe.throw(
				_("{0} expired on {1}. Do not receive expired goods.").format(
					line.item_name or line.item_code, frappe.format(expiry, "Date")
				)
			)
		qty = flt(entry.get("qty"))
		if qty < 0:
			frappe.throw(_("Quantities cannot be negative."))
		merged[str(expiry)] = merged.get(str(expiry), 0.0) + qty
	rows = [{"expiry_date": d, "qty": q} for d, q in sorted(merged.items())]
	if len(rows) > 1:
		rows = [r for r in rows if r["qty"]]
	if abs(sum(r["qty"] for r in rows) - received_qty) > EPSILON:
		frappe.throw(
			_("The expiry quantities add up to {0}, but the received quantity is {1}.").format(
				frappe.format(sum(r["qty"] for r in rows)), frappe.format(received_qty)
			)
		)
	return rows


def finish_session(session, supplier_delivery_note=None, remaining_expected=None, supplier_invoice_no=None):
	doc = get_editable_session(session)
	if supplier_invoice_no is not None:
		doc.supplier_invoice_no = (supplier_invoice_no or "").strip()[:140] or None
	if frappe.get_cached_doc("Hasr Settings").require_supplier_invoice_no and not doc.supplier_invoice_no:
		frappe.throw(_("Enter the supplier's invoice number."), title=_("Invoice number needed"))
	has_qty = any(flt(l.received_qty) for l in doc.lines)
	has_unknown = frappe.db.exists(
		"Hasr Unknown Barcode", {"session_doctype": SESSION, "session": doc.name, "status": "Open"}
	)
	if not has_qty and not has_unknown:
		frappe.throw(_("Scan at least one item before sending the shipment for review."))
	missing_expiry = [l.item_name or l.item_code for l in doc.lines if needs_expiry(l)]
	if missing_expiry:
		frappe.throw(
			_("Enter the expiry date for: {0}").format(", ".join(missing_expiry)), title=_("Expiry date needed")
		)
	check_whole_units(doc)
	if remaining_expected and remaining_expected not in ("Still coming", "Supplier will not send"):
		frappe.throw(_("Invalid value for remaining quantity."))
	if supplier_delivery_note is not None:
		doc.supplier_delivery_note = (supplier_delivery_note or "").strip()[:140] or None
	if remaining_expected:
		doc.remaining_expected = remaining_expected
	doc.status = "Pending Approval"
	doc.finished_at = now_datetime()
	doc.save(ignore_permissions=True)
	return doc


def cancel_session(session):
	doc = get_session_doc(session, for_update=True)
	if doc.status not in ("Open", "Sent Back", "Pending Approval"):
		frappe.throw(_("Session {0} is {1} and cannot be cancelled.").format(doc.name, _(doc.status)))
	if doc.status == "Pending Approval" and not is_supervisor():
		frappe.throw(_("Only a Hasr Supervisor can cancel a session waiting for approval."), frappe.PermissionError)
	doc.status = "Cancelled"
	doc.save(ignore_permissions=True)
	return doc


# ---------------------------------------------------------------- scans


def push_scans(scans):
	"""Apply a list of scans; idempotent on client_uuid. Returns per-scan results and touched lines."""
	results, touched = [], {}
	for scan in scans or []:
		scan = frappe._dict(scan)
		savepoint = "hasr_scan"
		frappe.db.savepoint(savepoint)
		# the database goes back to the savepoint on a failure; the sessions held here must go back with it
		kept = {name: [(l.batches_json, l.manual_adjust_qty) for l in d.lines] for name, d in touched.items()}
		try:
			result = _apply_scan(scan, touched)
		except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
			# a concurrent request logged the same client_uuid first
			_restore(touched, kept)
			frappe.db.rollback(save_point=savepoint)
			frappe.clear_messages()
			result = _duplicate_result(scan.client_uuid)
		except frappe.ValidationError as e:
			_restore(touched, kept)
			frappe.db.rollback(save_point=savepoint)
			frappe.clear_messages()
			result = {"client_uuid": scan.client_uuid, "status": "rejected", "code": "invalid", "message": str(e)}
		results.append(result)

	lines = []
	for doc in touched.values():
		doc.save(ignore_permissions=True)
		lines.extend(session_payload(doc)["lines"])
	return {"results": results, "lines": lines}


def _restore(touched, kept):
	for name in list(touched):
		if name not in kept:
			touched.pop(name)  # loaded by the scan that failed: load it again next time
			continue
		for line, (batches_json, manual) in zip(touched[name].lines, kept[name], strict=False):
			line.batches_json, line.manual_adjust_qty = batches_json, manual
		for line in touched[name].lines:
			touched[name].recompute_line(line)


def _duplicate_result(client_uuid):
	prev = frappe.db.get_value(
		"Hasr Scan", {"client_uuid": client_uuid}, ["status", "message", "po_item", "item_code", "user"], as_dict=True
	) or {}
	if prev and prev.get("user") != frappe.session.user:
		prev = {}  # someone else's scan: tell nothing about it
	return {
		"client_uuid": client_uuid,
		"status": "duplicate",
		"original_status": (prev.get("status") or "").lower(),
		"message": prev.get("message") or _("Already received."),
		"po_item": prev.get("po_item"),
		"item_code": prev.get("item_code"),
	}


def _apply_scan(scan, touched):
	uuid = (scan.client_uuid or "").strip()
	if not UUID_RE.match(uuid):
		return {"client_uuid": uuid, "status": "rejected", "code": "invalid", "message": _("Missing or invalid scan id.")}
	if frappe.db.exists("Hasr Scan", {"client_uuid": uuid}):
		return _duplicate_result(uuid)
	if (scan.session_type or "Receiving") != "Receiving":
		return {"client_uuid": uuid, "status": "rejected", "code": "invalid", "message": _("Counts are sent from the count screen.")}

	doc = touched.get(scan.session)
	if not doc:
		doc = get_editable_session(scan.session)
		touched[doc.name] = doc

	if scan.undo_of:
		return _apply_undo(doc, scan, uuid)

	if scan.item_code:
		resolved = _resolve_typed_item(scan)
		if isinstance(resolved, dict) and resolved.get("status") == "rejected":
			resolved["client_uuid"] = uuid
			return resolved
		return apply_item_qty(doc, scan, uuid, resolved, qty=flt(scan.qty) or 1.0)

	resolved = barcodes.resolve(scan.barcode)
	if resolved and not resolved.barcode:
		# an item code typed into the barcode field: the unit would be guessed, so ask for it
		return {
			"client_uuid": uuid,
			"status": "rejected",
			"code": "use_item_entry",
			"item_code": resolved.item_code,
			"message": _('{0} is an item code, not a barcode. Use "Type item code" and choose the unit.').format(
				scan.barcode
			),
		}
	if not resolved:
		msg = _("Barcode {0} is not linked to any item.").format(scan.barcode)
		_log_scan(doc, scan, uuid, "Rejected", msg)
		return {"client_uuid": uuid, "status": "rejected", "code": "unknown_barcode", "barcode": scan.barcode, "message": msg}

	if resolved.disabled:
		msg = _("Item {0} is disabled.").format(resolved.item_code)
		_log_scan(doc, scan, uuid, "Rejected", msg, resolved)
		return {"client_uuid": uuid, "status": "rejected", "code": "disabled", "message": msg, "item_code": resolved.item_code}

	return apply_item_qty(doc, scan, uuid, resolved, qty=flt(scan.qty) or 1.0)


def _resolve_typed_item(scan):
	"""Item code typed by the worker, with the unit they chose (no barcode to tell the unit)."""
	item_code = (scan.item_code or "").strip()
	item = frappe.db.get_value("Item", item_code, ["item_name", "stock_uom", "disabled"], as_dict=True)
	if not item:
		return {"status": "rejected", "code": "unknown_item", "message": _("Item {0} not found.").format(item_code)}
	if item.disabled:
		return {"status": "rejected", "code": "disabled", "message": _("Item {0} is disabled.").format(item_code)}
	uom = scan.uom or item.stock_uom
	if uom not in {u["uom"] for u in _line_uoms(item_code, item.stock_uom)}:
		# ERPNext would fall back to a factor of 1 for a unit the item does not have; refuse instead
		return {
			"status": "rejected",
			"code": "no_conversion",
			"message": _("{0} has no unit {1}. Choose one of its units.").format(item_code, uom),
		}
	cf = erp.get_conversion_factor(item_code, uom)
	if cf <= 0:
		return {
			"status": "rejected",
			"code": "no_conversion",
			"message": _("No conversion factor from {0} to {1} for {2}.").format(uom, item.stock_uom, item_code),
		}
	return frappe._dict(
		item_code=item_code,
		item_name=item.item_name,
		barcode=None,
		uom=uom,
		stock_uom=item.stock_uom,
		conversion_factor=cf,
		disabled=0,
	)


def apply_item_qty(doc, scan, uuid, resolved, qty):
	if is_serial_item(resolved.item_code):
		msg = serial_refusal(resolved.item_code, resolved.item_name)
		_log_scan(doc, scan, uuid, "Rejected", msg, resolved, qty=qty)
		return {"client_uuid": uuid, "status": "rejected", "code": "serial_item", "message": msg, "item_code": resolved.item_code}
	line = _match_line(doc, resolved.item_code, scan.po_item)
	if not line:
		code, note = not_on_order_reason(doc, resolved.item_code)
		name = resolved.item_name or resolved.item_code
		qty_stock = qty * (flt(resolved.conversion_factor) or 1.0)
		if not cint(scan.report_not_on_order):
			# refused, not counted: the worker sees it is not on this order and may report it
			msg = _("{0} is not on this purchase order. {1}").format(name, note)
			_log_scan(doc, scan, uuid, "Rejected", msg, resolved, qty=qty, qty_stock=qty_stock)
			return {
				"client_uuid": uuid,
				"status": "rejected",
				"code": "not_on_order",
				"reason": code,
				"message": msg,
				"barcode": resolved.barcode,
				"item_code": resolved.item_code,
				"item_name": name,
				"image": frappe.db.get_value("Item", resolved.item_code, "image"),
				"uom": resolved.uom,
				"conversion_factor": flt(resolved.conversion_factor) or 1.0,
			}
		# reported by the worker: kept as an exception the supervisor must decide on
		exception = _record_not_on_order(doc, resolved, qty_stock, note)
		msg = _("{0}: {1} Recorded for the supervisor, not counted.").format(name, note)
		_log_scan(doc, scan, uuid, "Rejected", msg, resolved, qty=qty, qty_stock=qty_stock)
		return {
			"client_uuid": uuid,
			"status": "exception",
			"code": code,
			"message": msg,
			"item_code": resolved.item_code,
			"item_name": name,
			"exception": exception.name,
			"exception_qty": flt(exception.qty),
		}

	cf = flt(resolved.conversion_factor)
	if cf <= 0:
		msg = _("No conversion factor from {0} to {1} for {2}.").format(resolved.uom, resolved.stock_uom, resolved.item_code)
		_log_scan(doc, scan, uuid, "Rejected", msg, resolved)
		return {"client_uuid": uuid, "status": "rejected", "code": "no_conversion", "message": msg}
	if not (0 < qty <= MAX_QTY):  # also refuses nan and inf
		return {"client_uuid": uuid, "status": "rejected", "code": "invalid", "message": _("Quantity must be greater than zero.")}

	qty_stock = qty * cf
	if resolved.get("expiry_date") and erp.get_batch_settings(resolved.item_code).has_batch_no:
		# a GS1 code carries the expiry date: it goes on the line like a date typed on the keypad
		if frappe.utils.getdate(resolved.expiry_date) < frappe.utils.getdate():
			msg = _("{0} expired on {1}. Do not receive expired goods.").format(
				resolved.item_name, frappe.format(frappe.utils.getdate(resolved.expiry_date), "Date")
			)
			_log_scan(doc, scan, uuid, "Rejected", msg, resolved, qty=qty, qty_stock=qty_stock)
			return {"client_uuid": uuid, "status": "rejected", "code": "expired", "message": msg, "item_code": resolved.item_code}
	# the scan is logged first: a duplicate scan id fails there, before anything changes on the line
	_log_scan(doc, scan, uuid, "Applied", None, resolved, po_item=line.po_item, qty=qty, qty_stock=qty_stock)
	if resolved.get("expiry_date") and erp.get_batch_settings(resolved.item_code).has_batch_no:
		add_to_batch(line, resolved.expiry_date, qty_stock)
	doc.recompute_line(line)
	return {
		"client_uuid": uuid,
		"status": "applied",
		"po_item": line.po_item,
		"item_code": resolved.item_code,
		"item_name": resolved.item_name,
		"uom": resolved.uom,
		"qty": qty,
		"conversion_factor": cf,
		"qty_stock_uom": qty_stock,
		"received_qty": flt(line.received_qty),
		"over_allowance_state": None if is_blind_to(doc) else line.over_allowance_state,
		"message": _("Added {0} {1} of {2}").format(f"{qty:g}", _(resolved.uom), resolved.item_name),
	}


def trim_batches(line, before: float) -> None:
	"""A line lost quantity by a decision (cap, wrong item): take it off its expiry dates too, the nearest
	expiry first, so the warehouse keeps the longest shelf life. Dates that did not cover the line are left
	for the worker to fix."""
	batches = get_batches(line)
	total = sum(flt(b["qty"]) for b in batches)
	if not batches or abs(total - before) > EPSILON:
		return
	excess = total - flt(line.received_qty)
	for b in sorted(batches, key=lambda b: b["expiry_date"]):
		if excess <= EPSILON:
			break
		take = min(flt(b["qty"]), excess)
		b["qty"] = flt(b["qty"]) - take
		excess -= take
	kept = [b for b in batches if flt(b["qty"]) > EPSILON]
	line.batches_json = frappe.as_json(sorted(kept, key=lambda b: b["expiry_date"])) if kept else None


def add_to_batch(line, expiry_date, qty):
	batches = get_batches(line)
	expiry_date = str(frappe.utils.getdate(expiry_date))
	row = next((b for b in batches if b["expiry_date"] == expiry_date), None)
	if row:
		row["qty"] = flt(row["qty"]) + qty
	else:
		batches.append({"expiry_date": expiry_date, "qty": qty})
	line.batches_json = frappe.as_json(sorted(batches, key=lambda b: b["expiry_date"]))


def not_on_order_reason(doc, item_code):
	"""Why an item has no line in this session: (code, sentence for the worker and the supervisor)."""
	other_wh = _line_in_other_warehouse(doc, item_code)
	if other_wh:
		return "other_warehouse", _("On purchase order {0} for warehouse {1}, which you do not receive into.").format(
			doc.purchase_order, other_wh
		)
	if frappe.db.exists("Purchase Order Item", {"parent": doc.purchase_order, "item_code": item_code}):
		return "fully_received", _("Already fully received on purchase order {0}.").format(doc.purchase_order)
	return "not_on_po", _("Not on purchase order {0}.").format(doc.purchase_order)


def identify(session, code):
	"""Which line of the session a scanned code belongs to, without counting anything."""
	doc = get_session_doc(session)
	code = (code or "").strip()
	resolved = barcodes.resolve(code)
	if not resolved:
		return {"status": "unknown", "barcode": code, "message": _("Barcode {0} is not linked to any item.").format(code)}
	if resolved.disabled:
		return {"status": "disabled", "message": _("Item {0} is disabled.").format(resolved.item_code)}
	if is_serial_item(resolved.item_code):
		return {"status": "serial_item", "message": serial_refusal(resolved.item_code, resolved.item_name)}
	line = _match_line(doc, resolved.item_code)
	if line:
		# a typed item code says nothing about the unit; a barcode does
		return {
			"status": "line",
			"po_item": line.po_item,
			"uom": resolved.uom if resolved.barcode else None,
			"expiry_date": resolved.get("expiry_date"),
		}
	reason, note = not_on_order_reason(doc, resolved.item_code)
	name = resolved.item_name or resolved.item_code
	return {
		"status": "not_on_order",
		"reason": reason,
		"message": _("{0} is not on this purchase order. {1}").format(name, note),
		"barcode": resolved.barcode,
		"item_code": resolved.item_code,
		"item_name": name,
		"image": frappe.db.get_value("Item", resolved.item_code, "image"),
		"uom": resolved.uom,
		"conversion_factor": flt(resolved.conversion_factor) or 1.0,
	}


def _line_in_other_warehouse(doc, item_code):
	allowed = get_allowed_warehouses()
	if allowed is None:
		return None
	for wh in frappe.get_all(
		"Purchase Order Item", filters={"parent": doc.purchase_order, "item_code": item_code}, pluck="warehouse"
	):
		if wh not in allowed:
			return wh
	return None


def _record_not_on_order(doc, resolved, qty_stock, note):
	"""One open exception per item and session; repeated scans add to its quantity."""
	name = frappe.db.get_value(
		"Hasr Unknown Barcode",
		{
			"session_doctype": SESSION,
			"session": doc.name,
			"kind": "Not on order",
			"item_code": resolved.item_code,
			"status": "Open",
		},
	)
	if name:
		exception = frappe.get_doc("Hasr Unknown Barcode", name)
		exception.qty = flt(exception.qty) + qty_stock
		exception.save(ignore_permissions=True)
		return exception
	return frappe.get_doc(
		{
			"doctype": "Hasr Unknown Barcode",
			"kind": "Not on order",
			"barcode": resolved.barcode or resolved.item_code,
			"item_code": resolved.item_code,
			"session_doctype": SESSION,
			"session": doc.name,
			"qty": qty_stock,
			"note": note,
			"status": "Open",
			"reported_by": frappe.session.user,
		}
	).insert(ignore_permissions=True)


def _match_line(doc, item_code, po_item=None):
	candidates = [l for l in doc.lines if l.item_code == item_code and (not po_item or l.po_item == po_item)]
	if not candidates:
		return None
	for line in candidates:
		if paid_qty(line) < flt(line.pending_qty) - EPSILON:
			return line
	return candidates[-1]


def _apply_undo(doc, scan, uuid):
	original = frappe.db.get_value(
		"Hasr Scan",
		{"client_uuid": scan.undo_of, "session": doc.name, "session_doctype": SESSION},
		["name", "status", "undone", "po_item", "expiry_date", "qty_stock_uom"],
		as_dict=True,
	)
	if not original or original.status != "Applied" or original.undone:
		return {"client_uuid": uuid, "status": "rejected", "code": "nothing_to_undo", "message": _("Nothing to undo.")}
	frappe.db.set_value("Hasr Scan", original.name, "undone", 1)
	_log_scan(doc, scan, uuid, "Undo", None, po_item=original.po_item)
	line = doc.get_line(original.po_item)
	if original.expiry_date:
		add_to_batch(line, original.expiry_date, -flt(original.qty_stock_uom))
		rows = [b for b in get_batches(line) if flt(b["qty"]) > EPSILON]
		line.batches_json = frappe.as_json(rows) if rows else None
	doc.recompute_line(line)
	return {
		"client_uuid": uuid,
		"status": "applied",
		"undo_of": scan.undo_of,
		"po_item": line.po_item,
		"received_qty": flt(line.received_qty),
		"over_allowance_state": line.over_allowance_state,
		"message": _("Scan undone."),
	}


def _log_scan(doc, scan, uuid, status, message, resolved=None, po_item=None, qty=None, qty_stock=None):
	resolved = resolved or frappe._dict()
	frappe.get_doc(
		{
			"doctype": "Hasr Scan",
			"client_uuid": uuid,
			"status": status,
			"message": message,
			"session_type": "Receiving",
			"session_doctype": SESSION,
			"session": doc.name,
			"po_item": po_item,
			"barcode": (scan.barcode or "")[:140] or None,
			"item_code": resolved.get("item_code"),
			"uom": resolved.get("uom"),
			"qty": qty,
			"conversion_factor": resolved.get("conversion_factor"),
			"qty_stock_uom": qty_stock,
			"batch_no": resolved.get("gs1_batch"),
			"expiry_date": resolved.get("expiry_date"),
			"scanned_at": _device_time(scan.scanned_at),
			"device_id": (scan.device_id or "")[:140] or None,
			"user": frappe.session.user,
			"undo_of": scan.undo_of,
		}
	).insert(ignore_permissions=True)


def _device_time(value):
	if not value:
		return now_datetime()
	try:
		return frappe.utils.get_datetime(str(value).replace("T", " ").replace("Z", "")[:26])
	except Exception:
		return now_datetime()


# ---------------------------------------------------------------- unknown barcodes


def report_unknown_barcode(session, barcode, qty=1, note=None, photo=None, client_uuid=None):
	doc = get_editable_session(session)
	barcode = (barcode or "").strip()
	if not barcode:
		frappe.throw(_("Barcode is required."))
	if barcodes.resolve(barcode):
		frappe.throw(_("Barcode {0} is linked to an item now. Scan it again.").format(barcode))
	if client_uuid:
		existing = frappe.db.get_value("Hasr Unknown Barcode", {"client_uuid": client_uuid}, ["name", "session", "reported_by"], as_dict=True)
		if existing:
			if existing.session != doc.name or existing.reported_by != frappe.session.user:
				frappe.throw(_("This report was already sent from another shipment."))
			return frappe.get_doc("Hasr Unknown Barcode", existing.name)

	unknown = frappe.get_doc(
		{
			"doctype": "Hasr Unknown Barcode",
			"barcode": barcode[:140],
			"session_doctype": SESSION,
			"session": doc.name,
			"qty": max(flt(qty), 0) or 1,
			"note": (note or "").strip()[:1000] or None,
			"status": "Open",
			"reported_by": frappe.session.user,
			"client_uuid": client_uuid or None,
		}
	).insert(ignore_permissions=True)

	if photo:
		file_doc = _save_photo(photo, unknown)
		unknown.db_set("photo", file_doc.file_url)
	return unknown


INVOICE_PREFIX = "supplier-invoice-"
INVOICE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}
MAX_INVOICE_BYTES = 10 * 1024 * 1024
MAX_INVOICE_FILES = 10


def get_invoices(session):
	return frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": SESSION,
			"attached_to_name": session,
			"file_name": ["like", INVOICE_PREFIX + "%"],
		},
		fields=["name", "file_name", "file_url", "is_private"],
		order_by="creation asc",
	)


def attach_invoice(session, data_url):
	"""Store a photo or PDF of the supplier's invoice on the session; it moves to the Purchase Receipt on approval."""
	doc = get_editable_session(session)
	if len(get_invoices(doc.name)) >= MAX_INVOICE_FILES:
		frappe.throw(_("A shipment can have at most {0} invoice files.").format(MAX_INVOICE_FILES))
	match = re.match(r"^data:([\w/+.-]+);base64,(.+)$", data_url or "", re.S)
	if not match or match.group(1) not in INVOICE_TYPES:
		frappe.throw(_("The invoice must be a photo (JPEG, PNG, WebP) or a PDF."))
	content = base64.b64decode(match.group(2))
	if len(content) > MAX_INVOICE_BYTES:
		frappe.throw(_("The invoice file is too large."))
	check_file_content(content, match.group(1))
	count = len(get_invoices(doc.name)) + 1
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{INVOICE_PREFIX}{frappe.scrub(doc.name)}-{count}.{INVOICE_TYPES[match.group(1)]}",
			"content": content,
			"attached_to_doctype": SESSION,
			"attached_to_name": doc.name,
			"is_private": 1,
		}
	).insert(ignore_permissions=True)
	return file_doc


def remove_invoice(session, file_name):
	doc = get_editable_session(session)
	name = frappe.db.get_value(
		"File",
		{"name": file_name, "attached_to_doctype": SESSION, "attached_to_name": doc.name, "file_name": ["like", INVOICE_PREFIX + "%"]},
	)
	if not name:
		frappe.throw(_("Invoice file not found."), frappe.DoesNotExistError)
	frappe.delete_doc("File", name, ignore_permissions=True)


def receipt_evidence(session):
	"""Files that travel with the receipt: the supplier invoice, photos of reported item mismatches and of
	rejected goods."""
	files = list(get_invoices(session))
	files += frappe.get_all(
		"File",
		filters={"attached_to_doctype": SESSION, "attached_to_name": session, "file_name": ["like", "rejected-%"]},
		fields=["name", "file_name", "file_url", "is_private"],
	)
	for m in frappe.get_all(MISMATCH, filters={"session_doctype": SESSION, "session": session}, pluck="name"):
		files += frappe.get_all(
			"File",
			filters={"attached_to_doctype": MISMATCH, "attached_to_name": m, "attached_to_field": "photo"},
			fields=["name", "file_name", "file_url", "is_private"],
		)
	return files


def copy_invoices(session, doctype, name):
	"""Attach the invoice and evidence photos to the Purchase Receipt (same stored file, new attachment)."""
	attach_files(receipt_evidence(session), doctype, name)


def attach_files(files, doctype, name):
	existing = set(
		frappe.get_all("File", filters={"attached_to_doctype": doctype, "attached_to_name": name}, pluck="file_name")
	)
	for f in files:
		if f.file_name in existing:
			continue
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": f.file_name,
				"file_url": f.file_url,
				"is_private": f.is_private,
				"attached_to_doctype": doctype,
				"attached_to_name": name,
			}
		).insert(ignore_permissions=True)
		existing.add(f.file_name)


def set_supplier_invoice_no(doc, method=None):
	"""doc_event (validate) on Purchase Invoice: fill Supplier Invoice No from the hasr receipts it bills."""
	if doc.get("bill_no"):
		return
	receipts = {row.purchase_receipt for row in doc.get("items") or [] if row.get("purchase_receipt")}
	if not receipts:
		return
	numbers = set(
		frappe.get_all(
			SESSION,
			filters={"purchase_receipt": ["in", list(receipts)], "supplier_invoice_no": ["is", "set"]},
			pluck="supplier_invoice_no",
		)
	)
	if len(numbers) == 1:  # several different invoices: leave it to the accountant
		doc.bill_no = numbers.pop()


def copy_receipt_files_to_invoice(doc, method=None):
	"""doc_event on Purchase Invoice: bring the supplier invoice and evidence from the hasr receipts it bills."""
	receipts = {row.purchase_receipt for row in doc.get("items") or [] if row.get("purchase_receipt")}
	if not receipts:
		return
	sessions = frappe.get_all(SESSION, filters={"purchase_receipt": ["in", list(receipts)]}, pluck="name")
	files = [f for session in sessions for f in receipt_evidence(session)]
	if files:
		attach_files(files, doc.doctype, doc.name)


# ---------------------------------------------------------------- item mismatch

MISMATCH = "Hasr Item Mismatch"


def get_mismatches(session):
	return frappe.get_all(
		MISMATCH,
		filters={"session_doctype": SESSION, "session": session},
		fields=["name", "po_item", "item_code", "item_name", "barcode", "qty", "note", "photo", "status"],
		order_by="creation asc",
	)


def open_mismatch_lines(session) -> set[str]:
	return set(
		frappe.get_all(
			MISMATCH, filters={"session_doctype": SESSION, "session": session, "status": "Open"}, pluck="po_item"
		)
	)


def report_mismatch(session, po_item, qty, photo, note=None, barcode=None, client_uuid=None):
	"""The scanned product does not look like the item in ERPNext: photo + note for the supervisor."""
	doc = get_editable_session(session)
	line = doc.get_line(po_item)
	if client_uuid:
		existing = frappe.db.get_value(MISMATCH, {"client_uuid": client_uuid})
		if existing:
			return frappe.get_doc(MISMATCH, existing)
	if not photo:
		frappe.throw(_("Take a photo of the product so the supervisor can compare it."))
	qty = flt(qty)
	if qty <= 0:
		frappe.throw(_("Quantity must be greater than zero."))
	mismatch = frappe.get_doc(
		{
			"doctype": MISMATCH,
			"session_doctype": SESSION,
			"session": doc.name,
			"po_item": po_item,
			"item_code": line.item_code,
			"item_name": line.item_name,
			"barcode": (barcode or "").strip()[:140] or None,
			"qty": qty,
			"note": (note or "").strip()[:1000] or None,
			"status": "Open",
			"reported_by": frappe.session.user,
			"client_uuid": client_uuid or None,
		}
	).insert(ignore_permissions=True)
	file_doc = _save_image(photo, mismatch, f"mismatch-{frappe.scrub(line.item_code)}")
	mismatch.db_set("photo", file_doc.file_url)
	return mismatch


def decide_mismatch(name, decision):
	"""Supervisor: "Correct" keeps the quantity; "Wrong" takes the reported quantity out of the receipt."""
	if decision not in ("Correct", "Wrong"):
		frappe.throw(_("Decision must be Correct or Wrong."))
	mismatch = frappe.get_doc(MISMATCH, name)
	if mismatch.status != "Open":
		frappe.throw(_("This report was already decided."))
	doc = get_session_doc(mismatch.session, for_update=True)
	check_approver(doc)
	if doc.status not in (*EDITABLE_STATUSES, "Pending Approval"):
		frappe.throw(_("Session {0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	if decision == "Wrong":
		line = doc.get_line(mismatch.po_item)
		doc.recompute_line(line)
		before = flt(line.received_qty)
		removed = min(flt(mismatch.qty), before)
		line.manual_adjust_qty = flt(line.manual_adjust_qty) - removed
		doc.recompute_line(line)
		trim_batches(line, before)
		doc.add_comment(
			"Comment",
			_("{0} {1} of {2} removed from the receipt: not the ordered item ({3}).").format(
				frappe.format(removed), _(line.stock_uom), line.item_name, mismatch.name
			),
		)
		doc.save(ignore_permissions=True)
	mismatch.status = "Correct item" if decision == "Correct" else "Wrong item"
	mismatch.decided_by = frappe.session.user
	mismatch.save(ignore_permissions=True)
	return doc


def _save_image(data_url, doc, stem):
	match = re.match(r"^data:(image/(?:jpeg|png|webp));base64,(.+)$", data_url or "", re.S)
	if not match:
		frappe.throw(_("The photo must be a JPEG, PNG or WebP image."))
	content = base64.b64decode(match.group(2))
	if len(content) > MAX_PHOTO_BYTES:
		frappe.throw(_("The photo is too large."))
	check_file_content(content, match.group(1))
	ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[match.group(1)]
	return frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"{stem}.{ext}",
			"content": content,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"attached_to_field": "photo",
			"is_private": 1,
		}
	).insert(ignore_permissions=True)


def _save_photo(data_url, unknown):
	match = re.match(r"^data:(image/(?:jpeg|png|webp));base64,(.+)$", data_url or "", re.S)
	if not match:
		frappe.throw(_("The photo must be a JPEG, PNG or WebP image."))
	content = base64.b64decode(match.group(2))
	if len(content) > MAX_PHOTO_BYTES:
		frappe.throw(_("The photo is too large."))
	check_file_content(content, match.group(1))
	ext = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}[match.group(1)]
	return frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"unknown-{frappe.scrub(unknown.barcode)}.{ext}",
			"content": content,
			"attached_to_doctype": unknown.doctype,
			"attached_to_name": unknown.name,
			"attached_to_field": "photo",
			"is_private": 1,
		}
	).insert(ignore_permissions=True)


def link_unknown_barcode(name, item_code, uom=None):
	unknown = frappe.get_doc("Hasr Unknown Barcode", name)
	if unknown.status != "Open":
		frappe.throw(_("Unknown barcode {0} is already {1}.").format(unknown.barcode, _(unknown.status)))
	if unknown.kind == "Not on order":
		frappe.throw(_("This item is known but not on the order. Return it to the supplier instead."))
	doc = get_session_doc(unknown.session, for_update=True)
	check_approver(doc)
	if doc.status not in (*EDITABLE_STATUSES, "Pending Approval"):
		frappe.throw(_("Session {0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	if not any(l.item_code == item_code for l in doc.lines):
		frappe.throw(
			_("{0} is not an open line on purchase order {1}. Dismiss the barcode instead.").format(
				item_code, doc.purchase_order
			)
		)

	erp.add_item_barcode(item_code, unknown.barcode, uom)
	resolved = erp.resolve_barcode(unknown.barcode)
	scan = frappe._dict(barcode=unknown.barcode, scanned_at=unknown.creation, device_id="supervisor")
	result = apply_item_qty(doc, scan, f"unknown:{unknown.name}", resolved, qty=flt(unknown.qty) or 1)
	if result["status"] != "applied":
		frappe.throw(result["message"])
	doc.save(ignore_permissions=True)

	unknown.status = "Linked"
	unknown.linked_item = item_code
	unknown.linked_uom = resolved.uom
	unknown.save(ignore_permissions=True)
	return unknown


def add_to_order(name, qty, rate=None, expiry_date=None):
	"""An item that came with the shipment but is not on the order: the supervisor adds it to the purchase
	order (a new row, in the stock unit) and it is received on a new line of this session."""
	unknown = frappe.get_doc("Hasr Unknown Barcode", name)
	if unknown.kind != "Not on order" or not unknown.item_code:
		frappe.throw(_("Only an item that is not on the order can be added to it."))
	if unknown.status != "Open":
		frappe.throw(_("{0} is already {1}.").format(unknown.item_code, _(unknown.status)))
	doc = get_session_doc(unknown.session, for_update=True)
	_require_pending(doc)
	check_approver(doc)
	# typed on the phone or in Desk: Arabic digits are read, "2,5" is refused rather than guessed
	qty = parse_qty(qty)
	if qty <= 0:
		frappe.throw(_("Quantity must be greater than zero."))
	if rate in (None, ""):
		rate = erp.suggested_purchase_rate(doc.purchase_order, unknown.item_code)
	elif isinstance(rate, str) and rate.strip().startswith("-") or not isinstance(rate, str) and flt(rate) < 0:
		frappe.throw(_("The rate cannot be negative."))
	else:
		rate = parse_qty(rate)
	batches = None
	if erp.get_batch_settings(unknown.item_code).has_batch_no:
		if not expiry_date:
			frappe.throw(_("{0} is tracked by batch. Enter its expiry date.").format(unknown.item_code))
		batches = [{"expiry_date": str(frappe.utils.getdate(expiry_date)), "qty": qty}]

	warehouse = doc.warehouse or doc.lines[0].warehouse
	po_item = erp.add_item_to_purchase_order(doc.purchase_order, unknown.item_code, qty, rate, warehouse)
	row = next(r for r in erp.get_po_lines_with_remaining(doc.purchase_order) if r.po_item == po_item)
	doc.append(
		"lines",
		{
			"po_item": row.po_item,
			"item_code": row.item_code,
			"item_name": row.item_name,
			"stock_uom": row.stock_uom,
			"uom": row.uom,
			"conversion_factor": row.conversion_factor,
			"warehouse": row.warehouse,
			"ordered_qty": row.ordered_qty,
			"already_received_qty": row.received_qty,
			"pending_qty": row.remaining_qty,
			"allowed_qty": row.allowed_qty,
			"manual_adjust_qty": qty,
		},
	)
	line = doc.lines[-1]
	if batches:
		line.batches_json = frappe.as_json(clean_batches(line, batches, qty))
	doc.recompute_line(line)
	doc.save(ignore_permissions=True)

	unknown.status = "Added to order"
	unknown.po_item = po_item
	unknown.save(ignore_permissions=True)
	# the quantity and rate are the approver's own numbers: someone else approves this shipment
	adders = set(filter(None, (doc.added_to_order_by or "").split("\n"))) | {frappe.session.user}
	doc.db_set("added_to_order_by", "\n".join(sorted(adders)), update_modified=False)
	return doc


def dismiss_unknown_barcode(name):
	unknown = frappe.get_doc("Hasr Unknown Barcode", name)
	if unknown.status != "Open":
		frappe.throw(_("Unknown barcode {0} is already {1}.").format(unknown.barcode, _(unknown.status)))
	check_approver(get_session_doc(unknown.session))
	unknown.status = "Dismissed"
	unknown.save(ignore_permissions=True)
	return unknown


# ---------------------------------------------------------------- supervisor


def decide_line(session, po_item, decision):
	doc = get_session_doc(session, for_update=True)
	_require_pending(doc)
	check_approver(doc)
	_apply_decision(doc, doc.get_line(po_item), decision)
	doc.save(ignore_permissions=True)
	return doc


OVER_DECISIONS = ("Accept", "Cap")


def _apply_decision(doc, line, decision):
	"""Over-receipt decision:
	Accept: keep everything. Cap: the excess goes back to the supplier (not received).
	"""
	if decision not in OVER_DECISIONS:
		frappe.throw(_("Decision must be Accept or Cap."))
	doc.recompute_line(line)
	if line.over_allowance_state not in ("Over", "Accepted", "Capped"):
		frappe.throw(_("{0} is within the allowance; nothing to decide.").format(line.item_name or line.item_code))
	if decision == "Accept":
		line.over_allowance_state = "Accepted"
		return
	before = flt(line.received_qty)
	target = max(flt(line.pending_qty), 0.0)
	line.manual_adjust_qty = target + flt(line.free_qty) - flt(line.scanned_qty)
	line.over_allowance_state = "Capped"
	doc.recompute_line(line)
	trim_batches(line, before)


def approve_block_reason(doc, user=None) -> str | None:
	"""Why `user` may not approve this shipment: the decision rules, and nobody approves quantities they set
	themselves by adding an item to the purchase order."""
	user = user or frappe.session.user
	reason = approval_block_reason(doc, user)
	if reason:
		return reason
	if user in (doc.added_to_order_by or "").split("\n"):
		return _("You added items to the purchase order on this shipment. Another approver has to approve it.")
	return None


def _require_pending(doc):
	if doc.status != "Pending Approval":
		frappe.throw(_("Session {0} is {1}, not waiting for approval.").format(doc.name, _(doc.status)))


def approve(session, decisions=None, submit=False, close_rest=False):
	doc = get_session_doc(session, for_update=True)
	_require_pending(doc)
	reason = approve_block_reason(doc)
	if reason:
		frappe.throw(reason, frappe.PermissionError)

	if not frappe.has_permission("Purchase Receipt", "create"):
		frappe.throw(_("You need permission to create Purchase Receipts."), frappe.PermissionError)
	if submit and not frappe.has_permission("Purchase Receipt", "submit"):
		frappe.throw(_("You need permission to submit Purchase Receipts."), frappe.PermissionError)

	for po_item, decision in (decisions or {}).items():
		_apply_decision(doc, doc.get_line(po_item), decision)
	for line in doc.lines:
		doc.recompute_line(line)

	undecided = [l.item_name or l.item_code for l in doc.lines if l.over_allowance_state == "Over"]
	if undecided:
		frappe.throw(
			_("Decide on the over-receipt first: {0}").format(", ".join(undecided)), title=_("Needs your decision")
		)
	if cint(submit) and any(l.over_allowance_state == "Accepted" for l in doc.lines) and not erp.can_receive_over_allowance():
		frappe.throw(
			_(
				"ERPNext submits a receipt above the over-receipt allowance only for the role in Stock Settings "
				"(Role Allowed to Over Deliver/Receive). Approve it without submitting, and someone with that role "
				"submits the Purchase Receipt in Desk."
			),
			title=_("Over the allowance"),
		)
	if frappe.db.exists("Hasr Unknown Barcode", {"session_doctype": SESSION, "session": doc.name, "status": "Open"}):
		frappe.throw(
			_("Decide on the unknown barcodes and the items that are not on the order first."),
			title=_("Needs your decision"),
		)
	missing_expiry = [l.item_name or l.item_code for l in doc.lines if needs_expiry(l)]
	if missing_expiry:
		frappe.throw(_("Enter the expiry date for: {0}").format(", ".join(missing_expiry)), title=_("Expiry date needed"))
	check_whole_units(doc)
	serial = [l.item_name or l.item_code for l in doc.lines if flt(l.received_qty) and is_serial_item(l.item_code)]
	if serial:
		frappe.throw(serial_refusal(", ".join(serial)))
	if frappe.db.exists(MISMATCH, {"session_doctype": SESSION, "session": doc.name, "status": "Open"}):
		frappe.throw(_("Decide on the reported item mismatches first."), title=_("Needs your decision"))

	pr = erp.create_draft_purchase_receipt(
		doc.purchase_order,
		[
			{
				"po_item": l.po_item,
				"qty": accepted_qty(l),
				"rejected_qty": flt(l.rejected_qty),
				"free_qty": flt(l.free_qty),
				"batches": split_rejected(split_free(get_batches(l), l.free_qty), l.rejected_qty),
			}
			for l in doc.lines
		],
		supplier_delivery_note=doc.supplier_delivery_note,
		default_rejected_warehouse=frappe.get_cached_doc("Hasr Settings").rejected_warehouse,
		remarks=" ".join(
			filter(
				None,
				[
					_("Received with hasr, session {0}.").format(doc.name),
					doc.supplier_invoice_no and _("Supplier invoice {0}.").format(doc.supplier_invoice_no),
					*(
						_("Rejected: {0} {1} of {2} ({3}).").format(
							frappe.format(flt(l.rejected_qty)), _(l.stock_uom), l.item_name or l.item_code, _(l.rejected_reason)
						)
						for l in doc.lines
						if flt(l.rejected_qty)
					),
				],
			)
		),
	)
	copy_invoices(doc.name, pr.doctype, pr.name)
	doc.purchase_receipt = pr.name
	doc.status = "Approved"
	if cint(close_rest):
		if doc.remaining_expected != "Supplier will not send":
			frappe.throw(_("Close the rest of the order only when the supplier will not send it."))
		doc.close_rest_of_order = 1  # done when the Purchase Receipt is submitted (an open order is needed until then)
	doc.save(ignore_permissions=True)

	if cint(submit):
		erp.submit_purchase_receipt(pr.name)
	return doc


def close_rest_of_order(pr, method=None):
	"""Purchase Receipt on_submit: the approver said the supplier will not send the rest of the order."""
	name = frappe.db.get_value(SESSION, {"purchase_receipt": pr.name, "close_rest_of_order": 1}, "name")
	if not name:
		return
	doc = frappe.get_doc(SESSION, name)
	if erp.close_purchase_order(doc.purchase_order):
		from hasr import activity

		message = _("The supplier will not send the rest of purchase order {0}: it was closed when {1} was submitted.").format(
			doc.purchase_order, pr.name
		)
		activity.log("Receiving", "close_rest_of_order", reference_doctype=SESSION, reference_name=name, message=message)
		frappe.get_doc("Purchase Order", doc.purchase_order).add_comment("Comment", message)


def send_back(session, note=None):
	doc = get_session_doc(session, for_update=True)
	_require_pending(doc)
	check_approver(doc)
	doc.status = "Sent Back"
	doc.review_note = (note or "").strip() or None
	for line in doc.lines:
		if line.over_allowance_state == "Accepted":
			line.over_allowance_state = "Over"
	try:
		doc.save(ignore_permissions=True)
	except frappe.UniqueValidationError:
		frappe.throw(_("Another shipment of this purchase order is open. Finish or cancel it first."))
	return doc


def match_problems(doc) -> list[str]:
	"""Why a shipment does not match its order exactly; empty when it can be approved with one click."""
	problems = []
	for l in doc.lines:
		name = l.item_name or l.item_code
		if is_line_over(l):
			problems.append(_("{0}: more than ordered").format(name))
		elif abs(paid_qty(l) - flt(l.pending_qty)) > EPSILON:
			problems.append(
				_("{0}: received {1} of {2}").format(
					name, frappe.format(paid_qty(l)), frappe.format(flt(l.pending_qty))
				)
			)
		if flt(l.free_qty):
			# an offer is checked against the supplier's invoice before it is approved
			problems.append(_("{0}: {1} free (supplier offer)").format(name, frappe.format(flt(l.free_qty))))
		if flt(l.rejected_qty):
			problems.append(_("{0}: {1} rejected").format(name, frappe.format(flt(l.rejected_qty))))
		if needs_expiry(l):
			problems.append(_("{0}: expiry date needed").format(name))
		if whole_unit_issue(l):
			problems.append(_("{0}: not a whole unit").format(name))
	open_unknown = frappe.db.count("Hasr Unknown Barcode", {"session_doctype": SESSION, "session": doc.name, "status": "Open"})
	if open_unknown:
		problems.append(_("{0} unknown or unexpected items").format(open_unknown))
	open_mismatch = frappe.db.count(MISMATCH, {"session_doctype": SESSION, "session": doc.name, "status": "Open"})
	if open_mismatch:
		problems.append(_("{0} items reported as not matching").format(open_mismatch))
	return problems


def todays_shipments():
	"""Shipments received today, and every shipment still waiting for approval (oldest first)."""
	today = frappe.utils.getdate()
	names = frappe.get_all(
		SESSION,
		or_filters=[["status", "=", "Pending Approval"], ["started_at", ">=", today], ["finished_at", ">=", today]],
		filters={"status": ["!=", "Cancelled"]},
		pluck="name",
		order_by="finished_at asc, started_at asc",
	)
	out = []
	for name in names:
		doc = frappe.get_doc(SESSION, name)
		allowed = get_allowed_warehouses()
		if allowed is not None and not {l.warehouse for l in doc.lines} <= allowed:
			continue
		problems = match_problems(doc) if doc.status == "Pending Approval" else []
		out.append(
			{
				"name": doc.name,
				"purchase_order": doc.purchase_order,
				"supplier": doc.supplier,
				"status": doc.status,
				"received_by": doc.received_by,
				"received_by_name": frappe.utils.get_fullname(doc.received_by),
				"finished_at": doc.finished_at,
				"waiting_minutes": waiting_minutes(doc.finished_at),
				"shipment_no": doc.shipment_no,
				"lines": len(doc.lines),
				"supplier_invoice_no": doc.supplier_invoice_no,
				"invoice_files": len(get_invoices(doc.name)),
				"purchase_receipt": doc.purchase_receipt,
				"matches": doc.status == "Pending Approval" and not problems,
				"problems": problems,
				"approval_block_reason": approve_block_reason(doc) if doc.status == "Pending Approval" else None,
			}
		)
	return out


def quick_approve(session):
	"""One click for a shipment that matches its order exactly; anything else goes through the review."""
	doc = get_session_doc(session)
	_require_pending(doc)
	problems = match_problems(doc)
	if problems:
		frappe.throw(
			_("This shipment does not match the order. Open it to review: {0}").format("; ".join(problems)),
			title=_("Needs review"),
		)
	submit = cint(frappe.get_cached_doc("Hasr Settings").quick_approve_submits)
	return approve(session, submit=submit)


def waiting_minutes(finished_at) -> int | None:
	"""Minutes since a shipment was sent for review, on the server's clock: the phone may be in another time zone
	than the site, so it must not compare the site's local times with its own."""
	if not finished_at:
		return None
	return max(0, int(frappe.utils.time_diff_in_seconds(frappe.utils.now_datetime(), finished_at) // 60))


def get_review(session):
	doc = get_session_doc(session)
	payload = session_payload(doc)
	scans = frappe.db.sql(
		"""select status, count(*) as n from `tabHasr Scan`
		where session_doctype = %s and session = %s group by status""",
		(SESSION, doc.name),
		as_dict=True,
	)
	payload["scan_counts"] = {s.status: s.n for s in scans}
	payload["waiting_minutes"] = waiting_minutes(doc.finished_at)
	if payload["blind"]:
		# the problems name ordered quantities; the supervisor's review has them
		payload["allowance"], payload["match_problems"] = {}, []
		return payload
	payload["allowance"] = {l.po_item: erp.get_over_receipt_allowance(l.item_code) for l in doc.lines}
	payload["match_problems"] = match_problems(doc)
	payload["received_by_name"] = frappe.utils.get_fullname(doc.received_by)
	return payload
