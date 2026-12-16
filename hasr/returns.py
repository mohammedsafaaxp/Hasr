"""Returns to suppliers: the phone prepares what goes back to one supplier from one warehouse, the supervisor
approves it in Desk and hasr creates ERPNext Purchase Receipt returns against the receipts the goods came on.

Four kinds of return, as the owner decided, "according to the type of the returned goods":

- Rejected at receipt: units in the Rejected Goods Warehouse (Hasr Settings) from that supplier's receipts.
- Expired: batches already expired in a normal warehouse.
- Near expiry: batches that expire within Hasr Settings → Near Expiry (days), default 30.
- Damaged: goods damaged after receipt; the worker picks the item (and batch), with a reason and a photo.

Every line is traced to the original Purchase Receipt row, and never more goes back than is on the shelf and
was bought from that supplier, less what other returns already hold.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from hasr import barcodes, stock_session
from hasr import erpnext_adapter as erp
from hasr.api import parse_qty
from hasr.permissions import check_warehouse_access
from hasr.stock_freeze import check_not_frozen

SESSION = "Hasr Return Session"
LINE = "Hasr Return Line"
RETURN_TYPES = ("Rejected at receipt", "Expired", "Near expiry", "Damaged")
DAMAGE_REASONS = ("Damaged", "Broken packaging", "Other")
EPSILON = 1e-6
DEFAULT_NEAR_EXPIRY_DAYS = 30


def own_work_message():
	return _("You prepared this return. Another approver has to approve it.")


def near_expiry_days() -> int:
	value = frappe.get_cached_doc("Hasr Settings").get("near_expiry_days")
	return DEFAULT_NEAR_EXPIRY_DAYS if value in (None, "") else cint(value)


def rejected_warehouse() -> str | None:
	return frappe.get_cached_doc("Hasr Settings").rejected_warehouse


def line_key(line) -> tuple:
	return (line.item_code, line.batch_no or "", line.return_type)


# ---------------------------------------------------------------- starting


def list_suppliers(search=None):
	filters = {"disabled": 0}
	or_filters = None
	if search:
		like = f"%{search}%"
		or_filters = {"name": ["like", like], "supplier_name": ["like", like]}
	return frappe.get_all(
		"Supplier",
		filters=filters,
		or_filters=or_filters,
		fields=["name", "supplier_name"],
		order_by="supplier_name asc",
		limit=30,
	)


def my_sessions():
	"""The worker's open returns, and the rejected goods warehouse to offer when starting one."""
	sessions = frappe.get_all(
		SESSION,
		filters={"prepared_by": frappe.session.user, "status": ["in", list(stock_session.OPEN)]},
		fields=["name", "supplier", "supplier_name", "warehouse", "status", "modified", "review_note"],
		order_by="modified desc",
	)
	counts = dict(
		frappe.db.sql(
			"select parent, count(distinct item_code, coalesce(batch_no, ''), return_type) from `tabHasr Return Line` where parent in %s group by parent",
			(tuple(s.name for s in sessions) or ("",),),
		)
	)
	for s in sessions:
		s.lines = counts.get(s.name, 0)
	return {"sessions": sessions, "rejected_warehouse": rejected_warehouse()}


def start_session(supplier, warehouse):
	sup = frappe.db.get_value("Supplier", supplier or "", ["name", "supplier_name", "disabled"], as_dict=True)
	if not sup:
		frappe.throw(_("Supplier {0} not found.").format(supplier), frappe.DoesNotExistError)
	if sup.disabled:
		frappe.throw(_("Supplier {0} is disabled.").format(sup.supplier_name))
	wh = frappe.db.get_value("Warehouse", warehouse or "", ["name", "company", "is_group", "disabled"], as_dict=True)
	if not wh or wh.is_group or wh.disabled:
		frappe.throw(_("Choose a warehouse to return from."))
	check_warehouse_access([wh.name])

	existing = frappe.db.get_value(SESSION, {"open_lock": f"{sup.name}|{wh.name}"}, ["name", "prepared_by"], as_dict=True)
	if existing:
		if existing.prepared_by == frappe.session.user:
			return frappe.get_doc(SESSION, existing.name)  # the same person tapped again: carry on with it
		frappe.throw(
			_("{0} is already preparing a return to {1} from {2} ({3}).").format(
				existing.prepared_by, sup.supplier_name, wh.name, existing.name
			),
			title=_("Already open"),
		)
	doc = frappe.get_doc(
		{
			"doctype": SESSION,
			"supplier": sup.name,
			"supplier_name": sup.supplier_name,
			"company": wh.company,
			"warehouse": wh.name,
			"from_rejected_warehouse": int(wh.name == rejected_warehouse()),
		}
	)
	return stock_session.insert_new(
		doc, _("Someone is already preparing a return to {0} from {1}.").format(sup.supplier_name, wh.name)
	)


# ---------------------------------------------------------------- what can go back


def allowed_types(doc, expiry_date) -> list[str]:
	"""Kinds of return for a batch (or an item without batches) in this session's warehouse."""
	if doc.from_rejected_warehouse:
		return ["Rejected at receipt"]
	types = []
	if expiry_date:
		expiry, today = getdate(expiry_date), getdate(nowdate())
		if expiry < today:
			types.append("Expired")
		elif expiry <= getdate(add_days(today, near_expiry_days())):
			types.append("Near expiry")
	types.append("Damaged")
	return types


def _held_by_other_returns(doc, item_codes) -> tuple[dict, dict]:
	"""What other returns from this warehouse already hold and has not left the stock yet: open ones, and
	approved ones whose return receipt is still a draft. Per (item, batch) and per (receipt row, batch)."""
	by_stock, by_row = {}, {}
	if not item_codes:
		return by_stock, by_row
	for r in frappe.db.sql(
		"""select l.item_code, l.batch_no, l.pr_item, l.qty
		from `tabHasr Return Line` l
		join `tabHasr Return Session` s on s.name = l.parent
		left join `tabPurchase Receipt` rr on rr.name = l.return_receipt
		where s.warehouse = %(warehouse)s and s.name != %(name)s and l.item_code in %(items)s
		and (s.status in ('Draft', 'In Progress', 'Pending Approval') or (s.status = 'Approved' and rr.docstatus = 0))""",
		{"warehouse": doc.warehouse, "name": doc.name or "", "items": tuple(item_codes)},
		as_dict=True,
	):
		k = (r.item_code, r.batch_no or "")
		by_stock[k] = by_stock.get(k, 0.0) + flt(r.qty)
		by_row[(r.pr_item, r.batch_no or "")] = by_row.get((r.pr_item, r.batch_no or ""), 0.0) + flt(r.qty)
	return by_stock, by_row


def availability(doc, item_codes=None, exclude_key=None, include_own=True) -> dict:
	"""What may go back to the supplier, per (item, batch):
	{"item_code", "batch_no", "stock" (on the shelf, less other returns), "supplier" (bought from the supplier
	and not returned or held yet), "max", "rows" (receipt rows, newest first, each with "left")}.

	`include_own`: this session's lines hold stock too, except those of `exclude_key` (the line being changed).
	"""
	rows = erp.supplier_receipt_balances(doc.supplier, doc.company, doc.warehouse, item_codes)
	codes = sorted({r.item_code for r in rows})
	held_stock, held_row = _held_by_other_returns(doc, codes)
	if include_own:
		for l in doc.lines:
			if line_key(l) == exclude_key or l.item_code not in codes:
				continue
			k = (l.item_code, l.batch_no or "")
			held_stock[k] = held_stock.get(k, 0.0) + flt(l.qty)
			held_row[(l.pr_item, l.batch_no or "")] = held_row.get((l.pr_item, l.batch_no or ""), 0.0) + flt(l.qty)

	shelf = {}
	for code in codes:
		if frappe.get_cached_value("Item", code, "has_batch_no"):
			for batch_no, qty in erp.batch_balances(code, doc.warehouse).items():
				shelf[(code, batch_no)] = qty
		else:
			shelf[(code, "")] = erp.stock_balance(code, doc.warehouse)

	out = {}
	for r in rows:
		k = (r.item_code, r.batch_no or "")
		entry = out.setdefault(
			k,
			{
				"item_code": r.item_code,
				"batch_no": r.batch_no or None,
				"stock": flt(shelf.get(k)) - held_stock.get(k, 0.0),
				"rows": [],
			},
		)
		left = flt(r.qty) - held_row.get((r.pr_item, r.batch_no or ""), 0.0)
		if left > EPSILON:
			entry["rows"].append(frappe._dict(r, left=left))
	for entry in out.values():
		entry["supplier"] = sum(r.left for r in entry["rows"])
		entry["max"] = max(min(entry["stock"], entry["supplier"]), 0.0)
	return out


def _batch_expiry(batch_nos) -> dict:
	batch_nos = [b for b in batch_nos if b]
	if not batch_nos:
		return {}
	return dict(frappe.get_all("Batch", filters={"name": ["in", batch_nos]}, fields=["name", "expiry_date"], as_list=True))


def _rejection_reasons(receipts) -> dict:
	"""Why goods were rejected at receipt, from the hasr shipments: {(purchase_receipt, item_code): line}."""
	if not receipts:
		return {}
	out = {}
	for r in frappe.db.sql(
		"""select s.purchase_receipt, l.item_code, l.rejected_reason, l.rejected_note, l.rejected_photo
		from `tabHasr Receiving Line` l join `tabHasr Receiving Session` s on s.name = l.parent
		where s.purchase_receipt in %s and l.rejected_qty > 0""",
		(tuple(receipts),),
		as_dict=True,
	):
		out.setdefault((r.purchase_receipt, r.item_code), r)
	return out


def candidates(doc) -> list[dict]:
	"""Suggestions for the phone: rejected goods (from the rejected goods warehouse), or expired and near-expiry
	batches. Damaged goods are not suggested: the worker scans what is damaged. Quantities leave this return's
	own lines in (the phone takes off what its lines hold, waiting ones too)."""
	avail = availability(doc, include_own=False)
	expiry = _batch_expiry([k[1] for k in avail])
	reasons = _rejection_reasons({r.purchase_receipt for e in avail.values() for r in e["rows"]})
	out = []
	for (item_code, batch_no), entry in avail.items():
		if entry["max"] <= EPSILON:
			continue
		types = allowed_types(doc, expiry.get(batch_no))
		kind = types[0]
		if kind == "Damaged":
			continue
		receipts = list(dict.fromkeys(r.purchase_receipt for r in entry["rows"]))
		rejected = next((reasons[(pr, item_code)] for pr in receipts if (pr, item_code) in reasons), None)
		out.append(
			{
				"return_type": kind,
				"item_code": item_code,
				"batch_no": batch_no or None,
				"expiry_date": expiry.get(batch_no),
				"qty": entry["max"],
				"purchase_receipts": receipts,
				"reason": rejected.rejected_reason if rejected else None,
				"note": rejected.rejected_note if rejected else None,
			}
		)
	order = {t: n for n, t in enumerate(RETURN_TYPES)}
	out.sort(key=lambda c: (order[c["return_type"]], str(c["expiry_date"] or ""), c["item_code"]))
	return out


# ---------------------------------------------------------------- the phone


def get_session_doc(name, for_update=False):
	return stock_session.load(SESSION, name, for_update=for_update)


def grouped_lines(doc) -> list[dict]:
	"""Lines as the worker sees them: one per item, batch and kind (the receipts it is split over are Desk's)."""
	out = {}
	for l in doc.lines:
		k = line_key(l)
		if k not in out:
			out[k] = {
				"key": "|".join(k),
				"item_code": l.item_code,
				"item_name": l.item_name,
				"batch_no": l.batch_no,
				"expiry_date": l.expiry_date,
				"return_type": l.return_type,
				"stock_uom": l.stock_uom,
				"qty": 0.0,
				"reason": l.reason,
				"note": l.note,
				"photo": l.photo,
				"scanned": l.scanned,
				"purchase_receipts": [],
			}
		out[k]["qty"] += flt(l.qty)
		if l.purchase_receipt not in out[k]["purchase_receipts"]:
			out[k]["purchase_receipts"].append(l.purchase_receipt)
	return list(out.values())


def session_payload(doc, with_candidates=True):
	from hasr.counting import phone_items

	editable = doc.is_editable() and doc.prepared_by == frappe.session.user
	suggestions = candidates(doc) if editable and with_candidates else []
	codes = [l.item_code for l in doc.lines] + [c["item_code"] for c in suggestions]
	return {
		"name": doc.name,
		"supplier": doc.supplier,
		"supplier_name": doc.supplier_name or doc.supplier,
		"warehouse": doc.warehouse,
		"warehouse_name": frappe.db.get_value("Warehouse", doc.warehouse, "warehouse_name") or doc.warehouse,
		"from_rejected_warehouse": doc.from_rejected_warehouse,
		"status": doc.status,
		"editable": editable,
		"prepared_by": doc.prepared_by,
		"review_note": doc.review_note,
		"driver_name": doc.driver_name,
		"vehicle_plate": doc.vehicle_plate,
		"has_handover_photo": bool(doc.handover_photo),
		"note": doc.note,
		"near_expiry_days": near_expiry_days(),
		"return_types": list(RETURN_TYPES),
		"damage_reasons": list(DAMAGE_REASONS),
		"lines": grouped_lines(doc),
		"candidates": suggestions,
		"items": phone_items(codes),
	}


def identify(session, code):
	"""Which item (and batch) a scanned code is, and how much of it may go back to this supplier."""
	from hasr.counting import phone_items
	from hasr.erpnext_adapter.stock_count import find_batch

	doc = get_session_doc(session)
	resolved = barcodes.resolve(code)
	if not resolved:
		return {"status": "unknown", "message": _("Barcode {0} is not linked to any item.").format(code)}
	if resolved.disabled:
		return {"status": "rejected", "message": _("Item {0} is disabled.").format(resolved.item_code)}
	if frappe.get_cached_value("Item", resolved.item_code, "has_serial_no"):
		return {
			"status": "rejected",
			"message": _("{0} has serial numbers. Return it in ERPNext, not in hasr.").format(resolved.item_name),
		}
	entries = list(availability(doc, [resolved.item_code], include_own=False).values())
	expiry = _batch_expiry([e["batch_no"] for e in entries])
	batches = [
		{
			"batch_no": e["batch_no"],
			"expiry_date": expiry.get(e["batch_no"]),
			"max": e["max"],
			"types": allowed_types(doc, expiry.get(e["batch_no"])),
		}
		for e in entries
		if e["batch_no"]
	]
	plain = next((e for e in entries if not e["batch_no"]), None)
	if not any(e["max"] > EPSILON for e in entries):
		return {
			"status": "not_returnable",
			"item_code": resolved.item_code,
			"message": _("Nothing of {0} in {1} can go back to {2}: it was not bought from them, or none of it is left.").format(
				resolved.item_name, doc.warehouse, doc.supplier_name or doc.supplier
			),
		}
	batch_no = None
	if resolved.get("gs1_batch"):
		batch_no = find_batch(resolved.item_code, resolved.gs1_batch)
	elif resolved.get("expiry_date"):
		# a GS1 code with an expiry date and no lot number: the batch with that date, when only one has it
		same = [b["batch_no"] for b in batches if str(b["expiry_date"] or "") == str(resolved.expiry_date)]
		batch_no = same[0] if len(same) == 1 else None
	last = erp.last_supplier(resolved.item_code, doc.company)
	item = (phone_items([resolved.item_code]) or [None])[0]
	if item:
		item["batches"] = batches
		item["max"] = plain["max"] if plain else 0.0
		item["types"] = allowed_types(doc, None) if plain else []
	return {
		"status": "item",
		"item_code": resolved.item_code,
		"item_name": resolved.item_name,
		"item": item,
		"uom": resolved.uom if resolved.barcode else None,
		"conversion_factor": flt(resolved.conversion_factor) or 1.0,
		"batch_no": batch_no,
		"last_bought_from": last if last and last != doc.supplier else None,
	}


def set_line(session, item_code, batch_no, return_type, qty, reason=None, note=None, photo=None, scanned=0, client_uuid=None):
	"""How much of an item (and batch) goes back as one kind of return, in stock units. Replaces what was set
	before for that item, batch and kind; 0 takes it off. Safe to send twice (client_uuid)."""
	uuid = stock_session.check_uuid(client_uuid)
	if stock_session.already_done(uuid):
		return {"status": "duplicate", "client_uuid": uuid}
	doc = stock_session.load_editable(SESSION, session)
	if stock_session.already_done(uuid):
		return {"status": "duplicate", "client_uuid": uuid}  # sent twice at once: the second waited for the lock

	item = frappe.db.get_value(
		"Item", item_code or "", ["name", "item_name", "stock_uom", "has_batch_no", "has_serial_no", "is_stock_item"], as_dict=True
	)
	if not item or not item.is_stock_item:
		frappe.throw(_("Item {0} not found.").format(item_code))
	if item.has_serial_no:
		frappe.throw(_("{0} has serial numbers. Return it in ERPNext, not in hasr.").format(item.item_name))
	batch_no = ((batch_no or "").strip() or None) if item.has_batch_no else None
	if item.has_batch_no and not batch_no:
		frappe.throw(_("{0} is returned per batch. Choose the batch.").format(item.item_name))
	expiry = None
	if batch_no:
		batch = frappe.db.get_value("Batch", batch_no, ["item", "expiry_date"], as_dict=True)
		if not batch or batch.item != item.name:
			frappe.throw(_("Batch {0} is not a batch of {1}.").format(batch_no, item.item_name))
		expiry = batch.expiry_date
	if return_type not in RETURN_TYPES:
		frappe.throw(_("Choose the kind of return."))
	qty = parse_qty(qty)
	key = (item.name, batch_no or "", return_type)
	old = [l for l in doc.lines if line_key(l) == key]

	new_lines = []
	if qty > EPSILON:
		check_not_frozen(doc.warehouse, item.name)
		if abs(qty - round(qty)) > EPSILON and erp.uom_must_be_whole(item.stock_uom):
			frappe.throw(_("{0} is returned in whole {1}. Type a whole number.").format(item.item_name, _(item.stock_uom)))
		if return_type not in allowed_types(doc, expiry):
			frappe.throw(_type_refusal(doc, return_type, item.item_name, batch_no))
		if return_type == "Damaged" and reason not in DAMAGE_REASONS:
			frappe.throw(_("Choose why the goods are damaged."))
		if return_type == "Damaged" and not photo and not any(l.photo for l in old):
			frappe.throw(_("Take a photo of the damaged goods."))
		entry = availability(doc, [item.name], exclude_key=key).get((item.name, batch_no or ""))
		limit = entry["max"] if entry else 0.0
		if qty > limit + EPSILON:
			frappe.throw(_limit_message(doc, item, batch_no, limit, entry))
		photo_url = old[0].photo if old else None
		if photo and return_type in ("Damaged", "Expired", "Near expiry"):
			from hasr.receiving import _save_image

			photo_url = _save_image(photo, doc, f"return-{frappe.scrub(item.name)}").file_url
		reasons = _rejection_reasons({r.purchase_receipt for r in entry["rows"]}) if return_type == "Rejected at receipt" else {}
		left = qty
		for row in entry["rows"]:
			if left <= EPSILON:
				break
			take = min(left, row.left)
			issue = erp.return_unit_issue(item.name, take, row.uom, row.stock_uom, row.conversion_factor)
			if issue:
				frappe.throw(issue, title=_("Not a whole number of {0}").format(row.uom))
			rejected = reasons.get((row.purchase_receipt, item.name))
			new_lines.append(
				{
					"item_code": item.name,
					"item_name": item.item_name,
					"batch_no": batch_no,
					"expiry_date": expiry,
					"return_type": return_type,
					"qty": take,
					"stock_uom": item.stock_uom,
					"reason": (reason if return_type == "Damaged" else rejected.rejected_reason if rejected else None),
					"note": ((note or "").strip()[:140] or None) if return_type != "Rejected at receipt" else (rejected.rejected_note if rejected else None),
					"photo": photo_url if return_type != "Rejected at receipt" else (rejected.rejected_photo if rejected else None),
					"scanned": cint(scanned) or cint(any(l.scanned for l in old)),
					"purchase_receipt": row.purchase_receipt,
					"pr_item": row.pr_item,
					"from_rejected": row.from_rejected,
					"uom": row.uom,
					"conversion_factor": row.conversion_factor,
					"rate": row.rate,
				}
			)
			left -= take

	doc.set("lines", [l for l in doc.lines if line_key(l) != key])
	for row in new_lines:
		doc.append("lines", row)
	stock_session.mark_started(doc)
	stock_session.record_action(
		doc, uuid, "Return", item_code=item.name, batch_no=batch_no, qty=qty, qty_stock_uom=qty, uom=item.stock_uom
	)
	doc.save(ignore_permissions=True)
	return {"status": "applied", "client_uuid": uuid, "session": session_payload(doc)}


def _type_refusal(doc, return_type, item_name, batch_no) -> str:
	if doc.from_rejected_warehouse:
		return _("Everything in the rejected goods warehouse goes back as rejected at receipt.")
	if return_type == "Rejected at receipt":
		return _("Rejected goods are returned from the rejected goods warehouse ({0}).").format(rejected_warehouse() or "-")
	if return_type == "Expired":
		return _("Batch {0} of {1} has not expired.").format(batch_no or "-", item_name)
	return _("Batch {0} of {1} does not expire within {2} days.").format(batch_no or "-", item_name, near_expiry_days())


def _limit_message(doc, item, batch_no, limit, entry) -> str:
	what = f"{item.item_name} ({batch_no})" if batch_no else item.item_name
	if not entry or entry["supplier"] <= EPSILON:
		return _("{0} in {1} was not bought from {2}, or it is already being returned.").format(
			what, doc.warehouse, doc.supplier_name or doc.supplier
		)
	return _("At most {0} {1} of {2} can go back to {3}: {4} on the shelf, {5} bought from them.").format(
		frappe.format(limit),
		_(item.stock_uom),
		what,
		doc.supplier_name or doc.supplier,
		frappe.format(max(entry["stock"], 0.0)),
		frappe.format(entry["supplier"]),
	)


def finish_session(session, driver_name=None, vehicle_plate=None, handover_photo=None, note=None):
	"""The goods are handed over: who took them, the vehicle, and a photo of the paper the driver signed."""
	from hasr.receiving import _save_image

	doc = stock_session.load_editable(SESSION, session)
	doc.driver_name = (driver_name or "").strip()[:140] or doc.driver_name
	if vehicle_plate is not None:
		doc.vehicle_plate = (vehicle_plate or "").strip()[:40] or None
	if note is not None:
		doc.note = (note or "").strip()[:1000] or None
	if not doc.driver_name:
		frappe.throw(_("Enter the name of the driver who takes the goods."))
	if handover_photo:
		doc.handover_photo = _save_image(handover_photo, doc, "handover").file_url
	if not doc.handover_photo:
		frappe.throw(_("Take a photo of the handover paper the driver signed."))
	stock_session.finish(doc)
	doc.save(ignore_permissions=True)
	return doc


def cancel_session(session):
	return stock_session.cancel(get_session_doc(session, for_update=True))


# ---------------------------------------------------------------- the supervisor


def line_problems(doc) -> list[str]:
	"""What no longer fits: stock that moved, or other returns, since the worker set the lines."""
	codes = sorted({l.item_code for l in doc.lines})
	avail = availability(doc, codes, include_own=False)
	problems = []
	by_key = {}
	for l in doc.lines:
		k = (l.item_code, l.batch_no or "")
		by_key.setdefault(k, []).append(l)
	for k, lines in by_key.items():
		entry = avail.get(k)
		total = sum(flt(l.qty) for l in lines)
		what = f"{lines[0].item_name} ({k[1]})" if k[1] else lines[0].item_name
		if not entry or total > entry["stock"] + EPSILON:
			problems.append(
				_("{0}: {1} to return, {2} on the shelf.").format(
					what, frappe.format(total), frappe.format(max(entry["stock"], 0.0) if entry else 0.0)
				)
			)
			continue
		left = {r.pr_item: r.left for r in entry["rows"]}
		for l in lines:
			if flt(l.qty) > left.get(l.pr_item, 0.0) + EPSILON:
				problems.append(
					_("{0}: {1} cannot take back {2} more; it was returned already.").format(
						what, l.purchase_receipt, frappe.format(flt(l.qty))
					)
				)
			left[l.pr_item] = left.get(l.pr_item, 0.0) - flt(l.qty)
	return problems


def _return_remarks(doc) -> str:
	parts = [_("Returned to the supplier with hasr, return {0}.").format(doc.name)]
	if doc.driver_name:
		parts.append(_("Handed to {0}.").format(doc.driver_name + (f" ({doc.vehicle_plate})" if doc.vehicle_plate else "")))
	for l in grouped_lines(doc):
		parts.append(
			_("{0}: {1} {2} of {3}{4}.").format(
				_(l["return_type"]),
				frappe.format(l["qty"]),
				_(l["stock_uom"]),
				l["item_name"] or l["item_code"],
				f" ({_(l['reason'])})" if l["reason"] else "",
			)
		)
	return " ".join(parts)


def session_files(doc):
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": SESSION, "attached_to_name": doc.name},
		fields=["name", "file_name", "file_url", "is_private"],
	)


def approve(session, submit=False):
	"""Create one Purchase Receipt return per original receipt (ERPNext returns each against one receipt), as
	drafts or submitted. What the supplier already invoiced gets a draft debit note once a return is submitted."""
	from hasr.receiving import attach_files

	doc = get_session_doc(session, for_update=True)
	stock_session.require_pending(doc)
	stock_session.check_can_approve(doc, own_work_message())
	if not frappe.has_permission("Purchase Receipt", "create"):
		frappe.throw(_("You need permission to create Purchase Receipts."), frappe.PermissionError)
	if submit and not frappe.has_permission("Purchase Receipt", "submit"):
		frappe.throw(_("You need permission to submit Purchase Receipts."), frappe.PermissionError)
	for code in sorted({l.item_code for l in doc.lines}):
		check_not_frozen(doc.warehouse, code)
	problems = line_problems(doc)
	if problems:
		frappe.throw("<br>".join(problems), title=_("Send it back to be corrected"))

	remarks = _return_remarks(doc)
	files = session_files(doc)
	by_receipt = {}
	for l in doc.lines:
		by_receipt.setdefault(l.purchase_receipt, []).append(l)
	created = []
	for receipt, lines in by_receipt.items():
		ret = erp.create_purchase_return(
			receipt,
			[{"pr_item": l.pr_item, "qty": flt(l.qty), "batch_no": l.batch_no, "from_rejected": l.from_rejected} for l in lines],
			remarks=remarks,
		)
		attach_files(files, ret.doctype, ret.name)
		for l in lines:
			l.return_receipt = ret.name
		created.append(ret.name)
	stock_session.mark_approved(doc)
	doc.save(ignore_permissions=True)

	if cint(submit):
		for name in created:
			erp.submit_purchase_receipt(name)  # the debit note follows from on_submit
	return doc


def send_back(session, note=None):
	return stock_session.send_back(get_session_doc(session, for_update=True), note, own_work_message())


def return_receipt_submitted(pr, method=None):
	"""Purchase Receipt on_submit: a return made by hasr whose goods were already invoiced gets its debit note."""
	if not pr.get("is_return"):
		return
	session = frappe.db.get_value(LINE, {"return_receipt": pr.name, "parenttype": SESSION}, "parent")
	if session:
		prepare_debit_note(pr.name, session)


def prepare_debit_note(return_receipt, session) -> dict:
	"""A draft debit note for the invoiced part of a submitted return, or a clear note that one is needed.

	Drafts only: the debit note changes what is owed to the supplier, so someone who makes Purchase Invoices
	checks and submits it. Without that permission hasr creates nothing and says so on the return.
	"""
	from hasr import activity

	if frappe.db.get_value("Purchase Receipt", return_receipt, "docstatus") != 1:
		return {"status": "not_submitted"}
	if not erp.needs_debit_note(return_receipt):
		return {"status": "not_invoiced"}
	if not frappe.has_permission("Purchase Invoice", "create"):
		message = _(
			"{0} gives back goods the supplier has already invoiced. A debit note is needed: someone who makes "
			"Purchase Invoices opens {0} and uses Create, Purchase Invoice."
		).format(return_receipt)
		frappe.get_doc("Purchase Receipt", return_receipt).add_comment("Comment", message)
		activity.log("Returns", "debit_note_needed", reference_doctype=SESSION, reference_name=session, message=message)
		return {"status": "needed", "message": message}
	frappe.db.savepoint("hasr_debit_note")
	try:
		pi = erp.create_debit_note(
			return_receipt, remarks=_("Debit note for return {0} (hasr {1}).").format(return_receipt, session)
		)
	except Exception as e:
		frappe.db.rollback(save_point="hasr_debit_note")
		frappe.clear_messages()
		message = _("The debit note for {0} could not be prepared: {1}").format(return_receipt, str(e)[:300])
		frappe.get_doc("Purchase Receipt", return_receipt).add_comment("Comment", message)
		activity.log("Returns", "prepare_debit_note", status="Error", reference_doctype=SESSION, reference_name=session, message=message)
		return {"status": "failed", "message": message}
	if not pi:
		return {"status": "not_invoiced"}
	for name in frappe.get_all(LINE, filters={"return_receipt": return_receipt, "parent": session}, pluck="name"):
		frappe.db.set_value(LINE, name, "debit_note", pi.name, update_modified=False)
	message = _("Draft debit note {0} prepared for {1}.").format(pi.name, return_receipt)
	activity.log("Returns", "prepare_debit_note", reference_doctype=SESSION, reference_name=session, message=message)
	return {"status": "prepared", "debit_note": pi.name, "message": message}


def prepare_debit_notes(session) -> list[dict]:
	"""Desk button: debit notes for the submitted returns of a session that do not have one yet."""
	doc = get_session_doc(session, for_update=True)
	if doc.status != "Approved":
		frappe.throw(_("{0} is {1}, not approved.").format(doc.name, _(doc.status)))
	if not frappe.has_permission("Purchase Invoice", "create"):
		frappe.throw(_("You need permission to create Purchase Invoices."), frappe.PermissionError)
	out = []
	for receipt in dict.fromkeys(l.return_receipt for l in doc.lines if l.return_receipt and not l.debit_note):
		out.append(dict(prepare_debit_note(receipt, doc.name), return_receipt=receipt))
	return out


def get_review(session):
	from hasr.counting import phone_items

	doc = get_session_doc(session)
	payload = session_payload(doc, with_candidates=False)
	images = {i["item_code"]: i["image"] for i in phone_items([l.item_code for l in doc.lines])}
	receipts = {}
	for l in doc.lines:
		receipts.setdefault(l.purchase_receipt, []).append(l)
	billed = erp.billed_qty([l.pr_item for l in doc.lines if not l.from_rejected])
	groups = []
	for receipt, lines in receipts.items():
		ret = lines[0].return_receipt
		ret_status = frappe.db.get_value("Purchase Receipt", ret, "docstatus") if ret else None
		invoiced = sorted({inv for l in lines for inv in (billed.get(l.pr_item) or {}).get("invoices", {}).values()})
		groups.append(
			{
				"purchase_receipt": receipt,
				"posting_date": frappe.db.get_value("Purchase Receipt", receipt, "posting_date"),
				"invoiced_by": invoiced,
				"return_receipt": ret,
				"return_docstatus": ret_status,
				"debit_note": next((l.debit_note for l in lines if l.debit_note), None),
				"debit_note_needed": bool(
					ret and ret_status == 1 and not any(l.debit_note for l in lines) and erp.needs_debit_note(ret)
				),
				"lines": [
					{
						"item_code": l.item_code,
						"item_name": l.item_name,
						"image": images.get(l.item_code),
						"batch_no": l.batch_no,
						"expiry_date": l.expiry_date,
						"return_type": l.return_type,
						"qty": flt(l.qty),
						"stock_uom": l.stock_uom,
						"uom": l.uom,
						"conversion_factor": flt(l.conversion_factor),
						"rate": flt(l.rate),
						"reason": l.reason,
						"note": l.note,
						"photo": l.photo,
						"scanned": l.scanned,
						"from_rejected": l.from_rejected,
					}
					for l in lines
				],
			}
		)
	payload.update(
		{
			"receipts": groups,
			"handover_photo": doc.handover_photo,
			"finished_at": doc.finished_at,
			"approved_by": doc.approved_by,
			"problems": line_problems(doc) if doc.status == "Pending Approval" else [],
			"approval_block_reason": stock_session.block_reason(doc, own_work_message()),
			"can_create_debit_notes": bool(frappe.has_permission("Purchase Invoice", "create")),
		}
	)
	return payload
