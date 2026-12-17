"""Transfers between warehouses (owner decision): scanned when the truck is loaded and again when it arrives.

Two stages, each prepared on a phone and approved in Desk by a supervisor of that end:

	Dispatch (sending warehouse)   Draft → In Progress → Pending Approval → In Transit
	Receipt (receiving warehouse)  In Transit → Receiving → Pending Receipt Approval → Received
	                               (sent back to In Progress / Receiving with a note; Cancelled before dispatch)

ERPNext side, kept to ERPNext's own transit flow:
- Approving the dispatch submits a Material Transfer Stock Entry with "Add to Transit" from the sending warehouse
  into the company's in-transit warehouse: the goods leave the shelf and are on the way.
- Approving the receipt submits one Material Transfer out of transit, linked to the first entry
  (outgoing_stock_entry, ste_detail per row): what arrived in good condition goes to the receiving warehouse,
  damaged units to the Rejected Goods Warehouse (Hasr Settings; the receiving warehouse when none is set) and a
  shortage the supervisor sends back to the source goes back to the sending warehouse.
- A shortage "lost in transit" stays in the in-transit warehouse: nothing is created for it. The transfer is
  marked Lost in Transit, the outgoing entry gets a comment, and the in-transit balance shows it until someone
  writes it off in ERPNext (the value question belongs to accounts, not to the warehouse phone).
- Extra units (more arrived than was dispatched) were never in transit. By default they are not booked (the
  review says so; a stock count settles them). The supervisor may instead decide they were sent without being
  scanned: a second, plain Material Transfer moves them from the sending warehouse to the receiving one.

The receiving worker counts blind: no dispatched quantity (nor the seal number) reaches them until it is received.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

from hasr import barcodes, stock_session
from hasr import erpnext_adapter as erp
from hasr.api import parse_json_arg, parse_qty
from hasr.permissions import (
	check_warehouse_access,
	get_allowed_warehouses,
	is_supervisor,
	separation_block_reason,
)
from hasr.stock_freeze import check_not_frozen

SESSION = "Hasr Transfer"
LINE = "Hasr Transfer Line"
DISPATCH_OPEN = stock_session.OPEN  # Draft, In Progress, Pending Approval
RECEIPT_OPEN = ("In Transit", "Receiving", "Pending Receipt Approval")
DAMAGE_REASONS = ("Damaged", "Broken packaging", "Wrong temperature", "Other")
SHORTAGE_DECISIONS = ("Lost in transit", "Back to source")
OVER_DECISIONS = ("Not booked", "From source")
KINDS = ("good", "damaged")
EPSILON = 1e-6


def dispatch_own_work():
	return _("You dispatched this transfer. Another approver has to approve it.")


def receipt_own_work():
	return _("You received this transfer. Another approver has to approve it.")


def line_key(line) -> tuple:
	return (line.item_code, line.batch_no or "")


def stage(doc) -> str:
	if doc.status in DISPATCH_OPEN:
		return "dispatch"
	if doc.status in RECEIPT_OPEN:
		return "receipt"
	return "done"


def is_blind_to(doc, user=None) -> bool:
	"""Until it is received, the receiving side does not see what was dispatched: the receiver, and every worker of
	the receiving warehouse who sees it on the way. The dispatcher and the supervisors who approve it do."""
	user = user or frappe.session.user
	if doc.status not in RECEIPT_OPEN or user == doc.prepared_by:
		return False
	return user == doc.received_by or not is_supervisor(user)


def has_permission(doc, ptype=None, user=None, debug=False):
	"""Desk (the form, /api/resource): the receiver reads the transfer only through hasr, which masks it.

	A has_permission hook can only take a permission away. Frappe v15 reads None as "no opinion", but v16 reads it
	as a denial, so the hook answers True when it has nothing against the user and their roles decide."""
	if doc.get("received_by") and is_blind_to(doc, user):
		return False
	return True


def transfer_query_conditions(user=None):
	"""Desk lists and reports leave out the transfers the user is receiving, so the quantities stay hidden."""
	user = frappe.db.escape(user or frappe.session.user)
	statuses = ", ".join(frappe.db.escape(s) for s in RECEIPT_OPEN)
	return f"""not (coalesce(`tabHasr Transfer`.received_by, '') = {user} and `tabHasr Transfer`.status in ({statuses}))"""


# ---------------------------------------------------------------- lists and starting


def _warehouse(name):
	return frappe.db.get_value(
		"Warehouse", name or "", ["name", "warehouse_name", "company", "is_group", "disabled", "warehouse_type"], as_dict=True
	)


def destinations(from_warehouse):
	"""Where goods can go from a warehouse: the other warehouses of its company (any branch, not only the ones the
	worker may use), never a group or an in-transit warehouse."""
	src = _warehouse(from_warehouse)
	if not src:
		return []
	return frappe.get_all(
		"Warehouse",
		filters={
			"company": src.company,
			"is_group": 0,
			"disabled": 0,
			"name": ["!=", src.name],
			"warehouse_type": ["!=", "Transit"],
		},
		fields=["name", "warehouse_name"],
		order_by="warehouse_name asc",
	)


def material_requests():
	"""Requests to send goods from the worker's warehouses."""
	allowed = get_allowed_warehouses()
	return erp.open_transfer_requests(sorted(allowed) if allowed is not None else None)


def _line_counts(names) -> dict:
	if not names:
		return {}
	return dict(
		frappe.db.sql(
			"""select parent, count(*) from `tabHasr Transfer Line`
			where parent in %s and (dispatched_qty > 0 or received_qty > 0 or damaged_qty > 0 or expected_qty > 0)
			group by parent""",
			(tuple(names),),
		)
	)


def my_transfers():
	"""The phone's two lists: what the worker is sending, and what is on the way to their warehouses."""
	user = frappe.session.user
	fields = [
		"name", "from_warehouse", "to_warehouse", "material_request", "status", "modified", "review_note",
		"prepared_by", "received_by", "driver_name", "vehicle_plate", "approved_at",
	]
	to_send = frappe.get_all(
		SESSION,
		filters={"prepared_by": user, "status": ["in", [*DISPATCH_OPEN, "In Transit"]]},
		fields=fields,
		order_by="modified desc",
	)
	allowed = get_allowed_warehouses()
	filters = {"status": ["in", list(RECEIPT_OPEN)], "prepared_by": ["!=", user]}
	if allowed is not None:
		filters["to_warehouse"] = ["in", sorted(allowed) or [""]]
	# being received by someone else is listed too (not opened), so nobody waits for a truck already unloaded
	incoming = frappe.get_all(SESSION, filters=filters, fields=fields, order_by="approved_at asc")
	counts = _line_counts([t.name for t in to_send])
	names = {}
	for t in to_send:
		t.lines = counts.get(t.name, 0)
	for t in to_send + incoming:
		for w in (t.from_warehouse, t.to_warehouse):
			if w not in names:
				names[w] = frappe.db.get_value("Warehouse", w, "warehouse_name") or w
		t.from_warehouse_name = names[t.from_warehouse]
		t.to_warehouse_name = names[t.to_warehouse]
	for t in incoming:
		t.review_note = t.review_note if t.received_by == user else None
		t.received_by_name = frappe.utils.get_fullname(t.received_by) if t.received_by else None
	return {"to_send": to_send, "incoming": incoming}


def start_transfer(from_warehouse=None, to_warehouse=None, material_request=None):
	mr = None
	if material_request:
		mr = erp.transfer_material_request(material_request)
		if not mr:
			frappe.throw(_("{0} is not a submitted material request to transfer goods.").format(material_request))
		if mr.status in ("Stopped", "Cancelled"):
			frappe.throw(_("Material request {0} is {1}.").format(mr.name, _(mr.status)))
		first = mr["items"][0] if mr["items"] else frappe._dict()
		from_warehouse = from_warehouse or mr.set_from_warehouse or first.get("from_warehouse")
		to_warehouse = to_warehouse or mr.set_warehouse or first.get("warehouse")
	src, dst = _warehouse(from_warehouse), _warehouse(to_warehouse)
	if not src or src.is_group or src.disabled or src.warehouse_type == "Transit":
		frappe.throw(_("Choose the warehouse the goods leave from."))
	if not dst or dst.is_group or dst.disabled or dst.warehouse_type == "Transit" or dst.name == src.name:
		frappe.throw(_("Choose the warehouse the goods go to."))
	if dst.company != src.company:
		frappe.throw(_("{0} and {1} belong to different companies.").format(src.name, dst.name))
	check_warehouse_access([src.name])
	transit = erp.transit_warehouse(src.company)
	if not transit:
		frappe.throw(
			_("Set a Default In-Transit Warehouse on company {0} (a warehouse of type Transit).").format(src.company),
			title=_("No in-transit warehouse"),
		)

	lock = f"{src.name}|{dst.name}|{mr.name if mr else ''}"
	existing = frappe.db.get_value(SESSION, {"open_lock": lock}, ["name", "prepared_by"], as_dict=True)
	if existing:
		if existing.prepared_by == frappe.session.user:
			return frappe.get_doc(SESSION, existing.name)  # tapped again: carry on with it
		frappe.throw(
			_("{0} is already loading a transfer from {1} to {2} ({3}).").format(existing.prepared_by, src.name, dst.name, existing.name),
			title=_("Already open"),
		)
	doc = frappe.get_doc(
		{
			"doctype": SESSION,
			"company": src.company,
			"from_warehouse": src.name,
			"to_warehouse": dst.name,
			"transit_warehouse": transit,
			"material_request": mr.name if mr else None,
		}
	)
	for row in (mr["items"] if mr else []):
		row_from = mr.set_from_warehouse or row.from_warehouse
		row_to = mr.set_warehouse or row.warehouse
		if row_from != src.name or row_to != dst.name or row.left <= EPSILON:
			continue
		if not frappe.get_cached_value("Item", row.item_code, "is_stock_item"):
			continue
		doc.append(
			"lines",
			{
				"item_code": row.item_code,
				"item_name": row.item_name,
				"stock_uom": row.stock_uom,
				"expected_qty": row.left,
				"material_request_item": row.name,
			},
		)
	return stock_session.insert_new(doc, _("Someone is already loading a transfer from {0} to {1}.").format(src.name, dst.name))


# ---------------------------------------------------------------- what may be sent


def _shelf(item_code, warehouse) -> dict:
	"""On the shelf now, per batch ("" for an item without batches)."""
	if frappe.get_cached_value("Item", item_code, "has_batch_no"):
		return {b: q for b, q in erp.batch_balances(item_code, warehouse).items() if q > EPSILON}
	return {"": erp.stock_balance(item_code, warehouse)}


def _held_elsewhere(doc, item_code) -> dict:
	"""What other open transfers and returns from the same warehouse hold and has not left the shelf yet."""
	from hasr.returns import _held_by_other_returns

	held = {}
	for r in frappe.db.sql(
		"""select l.batch_no, l.dispatched_qty from `tabHasr Transfer Line` l join `tabHasr Transfer` t on t.name = l.parent
		where t.from_warehouse = %(wh)s and t.name != %(name)s and l.item_code = %(item)s and l.dispatched_qty > 0
		and t.status in ('Draft', 'In Progress', 'Pending Approval')""",
		{"wh": doc.from_warehouse, "name": doc.name or "", "item": item_code},
		as_dict=True,
	):
		held[r.batch_no or ""] = held.get(r.batch_no or "", 0.0) + flt(r.dispatched_qty)
	by_stock, _by_row = _held_by_other_returns(frappe._dict(warehouse=doc.from_warehouse, name=""), [item_code])
	for (_code, batch), qty in by_stock.items():
		held[batch] = held.get(batch, 0.0) + qty
	return held


def availability(doc, item_code, exclude_key=None) -> dict:
	"""What may still go on the truck per batch ("" without batches): the shelf, less other transfers and returns,
	less this transfer's other lines (all but `exclude_key`)."""
	shelf = _shelf(item_code, doc.from_warehouse)
	held = _held_elsewhere(doc, item_code)
	for l in doc.lines:
		if l.item_code == item_code and line_key(l) != exclude_key:
			held[l.batch_no or ""] = held.get(l.batch_no or "", 0.0) + flt(l.dispatched_qty)
	return {b: max(flt(q) - held.get(b, 0.0), 0.0) for b, q in shelf.items()}


def dispatch_problems(doc) -> list[str]:
	"""What the shelf no longer covers (stock moved, or another transfer or return took it)."""
	problems = []
	for l in doc.lines:
		if flt(l.dispatched_qty) <= EPSILON:
			continue
		left = availability(doc, l.item_code, exclude_key=line_key(l)).get(l.batch_no or "", 0.0)
		if flt(l.dispatched_qty) > left + EPSILON:
			what = f"{l.item_name} ({l.batch_no})" if l.batch_no else l.item_name
			problems.append(
				_("{0}: {1} to send, {2} left on the shelf in {3}.").format(
					what, frappe.format(flt(l.dispatched_qty)), frappe.format(left), doc.from_warehouse
				)
			)
	return problems


# ---------------------------------------------------------------- the phone


def get_doc(name, for_update=False):
	return stock_session.load(SESSION, name, for_update=for_update)


def phone_lines(doc, blind) -> list[dict]:
	out = []
	for l in doc.lines:
		if blind and flt(l.received_qty) <= EPSILON and flt(l.damaged_qty) <= EPSILON and flt(l.dispatched_qty) <= EPSILON:
			continue  # a requested item that was not sent: nothing for the receiver
		out.append(
			{
				"key": "|".join(line_key(l)),
				"item_code": l.item_code,
				"item_name": l.item_name,
				"batch_no": l.batch_no,
				"expiry_date": l.expiry_date,
				"stock_uom": l.stock_uom,
				"expected_qty": None if blind else flt(l.expected_qty),
				"dispatched_qty": None if blind else flt(l.dispatched_qty),
				"received_qty": flt(l.received_qty),
				"damaged_qty": flt(l.damaged_qty),
				"damage_reason": l.damage_reason,
				"damage_note": l.damage_note,
				"damage_photo": l.damage_photo,
				"dispatch_scanned": l.dispatch_scanned,
				"receipt_scanned": l.receipt_scanned,
			}
		)
	return out


def transfer_payload(doc):
	from hasr.counting import phone_items

	user = frappe.session.user
	blind = is_blind_to(doc, user)
	names = {
		w: frappe.db.get_value("Warehouse", w, "warehouse_name") or w for w in (doc.from_warehouse, doc.to_warehouse)
	}
	return {
		"name": doc.name,
		"status": doc.status,
		"stage": stage(doc),
		"editable": bool(doc.is_editable() and doc.worker() == user),
		"can_start_receipt": bool(doc.status == "In Transit" and user != doc.prepared_by),
		"blind": blind,
		"from_warehouse": doc.from_warehouse,
		"from_warehouse_name": names[doc.from_warehouse],
		"to_warehouse": doc.to_warehouse,
		"to_warehouse_name": names[doc.to_warehouse],
		"material_request": doc.material_request,
		"prepared_by": doc.prepared_by,
		"received_by": doc.received_by,
		"review_note": doc.review_note if doc.worker() == user else None,
		"driver_name": doc.driver_name,
		"vehicle_plate": doc.vehicle_plate,
		"seal_no": None if blind else doc.seal_no,
		"has_seal_photo": bool(doc.seal_photo),
		"note": doc.note,
		"arrival_seal_no": doc.arrival_seal_no,
		"receipt_note": doc.receipt_note,
		"damage_reasons": list(DAMAGE_REASONS),
		"lines": phone_lines(doc, blind),
		"items": phone_items([l.item_code for l in doc.lines]),
	}


def identify(session, code):
	"""Which item (and batch) a scanned code is. Loading: the batches on the shelf with what may still be sent.
	Receiving: the batches of the item, those on this transfer first, never a quantity."""
	from hasr.counting import phone_items
	from hasr.erpnext_adapter.stock_count import find_batch

	doc = get_doc(session)
	resolved = barcodes.resolve(code)
	if not resolved:
		return {"status": "unknown", "message": _("Barcode {0} is not linked to any item.").format(code)}
	if resolved.disabled:
		return {"status": "rejected", "message": _("Item {0} is disabled.").format(resolved.item_code)}
	if frappe.get_cached_value("Item", resolved.item_code, "has_serial_no"):
		return {
			"status": "rejected",
			"message": _("{0} has serial numbers. Transfer it in ERPNext, not in hasr.").format(resolved.item_name),
		}
	if not frappe.get_cached_value("Item", resolved.item_code, "is_stock_item"):
		return {"status": "rejected", "message": _("{0} is not a stock item.").format(resolved.item_name)}
	item = (phone_items([resolved.item_code]) or [None])[0]
	if stage(doc) == "dispatch":
		avail = availability(doc, resolved.item_code)
		expiry = dict(
			frappe.get_all("Batch", filters={"name": ["in", [b for b in avail if b] or [""]]}, fields=["name", "expiry_date"], as_list=True)
		)
		item["batches"] = sorted(
			({"batch_no": b, "expiry_date": expiry.get(b), "max": q} for b, q in avail.items() if b),
			key=lambda b: str(b["expiry_date"] or "9999"),
		)
		item["max"] = avail.get("", 0.0) if not item["has_batch_no"] else None
		# what this transfer's own line holds of each batch may go again: the phone sets totals, not additions
		for b in item["batches"]:
			b["max"] += sum(flt(l.dispatched_qty) for l in doc.lines if line_key(l) == (resolved.item_code, b["batch_no"]))
		if item["max"] is not None:
			item["max"] += sum(flt(l.dispatched_qty) for l in doc.lines if line_key(l) == (resolved.item_code, ""))
		if not any(q > EPSILON for q in avail.values()) and not any(l.item_code == resolved.item_code for l in doc.lines):
			return {
				"status": "not_available",
				"item_code": resolved.item_code,
				"message": _("No {0} is left on the shelf in {1}.").format(resolved.item_name, doc.from_warehouse),
			}
	else:
		on_transfer = [l.batch_no for l in doc.lines if l.item_code == resolved.item_code and l.batch_no]
		item["batches"] = sorted(item["batches"], key=lambda b: 0 if b["batch_no"] in on_transfer else 1)
	batch_no = None
	if resolved.get("gs1_batch"):
		batch_no = find_batch(resolved.item_code, resolved.gs1_batch)
	elif resolved.get("expiry_date"):
		same = [b["batch_no"] for b in item["batches"] if str(b["expiry_date"] or "") == str(resolved.expiry_date)]
		batch_no = same[0] if len(same) == 1 else None
	return {
		"status": "item",
		"item_code": resolved.item_code,
		"item_name": resolved.item_name,
		"item": item,
		"uom": resolved.uom if resolved.barcode else None,
		"conversion_factor": flt(resolved.conversion_factor) or 1.0,
		"batch_no": batch_no,
	}


def set_line(session, item_code, batch_no=None, qty=None, kind="good", reason=None, note=None, photo=None, scanned=0, client_uuid=None):
	"""How much of an item (and batch) goes on the truck, or arrived (in good condition or damaged), in stock units.
	Replaces what was set before; 0 takes it off. Safe to send twice (client_uuid)."""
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
		frappe.throw(_("{0} has serial numbers. Transfer it in ERPNext, not in hasr.").format(item.item_name))
	batch_no = ((batch_no or "").strip() or None) if item.has_batch_no else None
	if item.has_batch_no and not batch_no:
		frappe.throw(_("{0} is transferred per batch. Choose the batch.").format(item.item_name))
	expiry = None
	if batch_no:
		batch = frappe.db.get_value("Batch", batch_no, ["item", "expiry_date"], as_dict=True)
		if not batch or batch.item != item.name:
			frappe.throw(_("Batch {0} is not a batch of {1}.").format(batch_no, item.item_name))
		expiry = batch.expiry_date
	kind = kind or "good"
	if kind not in KINDS:
		frappe.throw(_("Say whether the goods arrived in good condition or damaged."))
	receiving = stage(doc) == "receipt"
	if kind == "damaged" and not receiving:
		frappe.throw(_("Damaged goods are recorded when the transfer arrives."))
	qty = parse_qty(qty)
	if qty > EPSILON and abs(qty - round(qty)) > EPSILON and erp.uom_must_be_whole(item.stock_uom):
		frappe.throw(_("{0} is counted in whole {1}. Type a whole number.").format(item.item_name, _(item.stock_uom)))
	key = (item.name, batch_no or "")
	line = next((l for l in doc.lines if line_key(l) == key), None)
	if line is None and qty > EPSILON:
		line = doc.append(
			"lines",
			{"item_code": item.name, "item_name": item.item_name, "batch_no": batch_no, "expiry_date": expiry, "stock_uom": item.stock_uom},
		)

	if not receiving:
		if qty > EPSILON:
			check_not_frozen(doc.from_warehouse, item.name)
			limit = availability(doc, item.name, exclude_key=key).get(batch_no or "", 0.0)
			if qty > limit + EPSILON:
				what = f"{item.item_name} ({batch_no})" if batch_no else item.item_name
				frappe.throw(
					_("At most {0} {1} of {2} can be sent: that is what is left on the shelf in {3}.").format(
						frappe.format(limit), _(item.stock_uom), what, doc.from_warehouse
					)
				)
		if line:
			line.dispatched_qty = qty
			line.dispatch_scanned = cint(scanned) or cint(line.dispatch_scanned)
	else:
		if qty > EPSILON:
			check_not_frozen(doc.to_warehouse, item.name)
		if line and kind == "good":
			line.received_qty = qty
			line.receipt_scanned = cint(scanned) or cint(line.receipt_scanned)
		elif line:
			if qty > EPSILON:
				if reason not in DAMAGE_REASONS:
					frappe.throw(_("Choose why the goods are damaged."))
				if not photo and not line.damage_photo:
					frappe.throw(_("Take a photo of the damaged goods."))
				if photo:
					from hasr.receiving import _save_image

					line.damage_photo = _save_image(photo, doc, f"transfer-{frappe.scrub(item.name)}").file_url
				line.damage_reason = reason
				line.damage_note = (note or "").strip()[:140] or None
			else:
				line.damage_reason = line.damage_note = None
			line.damaged_qty = qty
			line.receipt_scanned = cint(scanned) or cint(line.receipt_scanned)

	doc.set(
		"lines",
		[
			l
			for l in doc.lines
			if flt(l.expected_qty) > EPSILON or flt(l.dispatched_qty) > EPSILON or flt(l.received_qty) > EPSILON or flt(l.damaged_qty) > EPSILON
		],
	)
	if not receiving and doc.status == "Draft" and any(flt(l.dispatched_qty) > EPSILON for l in doc.lines):
		doc.status = "In Progress"
	stock_session.record_action(
		doc, uuid, "Transfer", item_code=item.name, batch_no=batch_no, qty=qty, qty_stock_uom=qty, uom=item.stock_uom
	)
	doc.save(ignore_permissions=True)
	return {"status": "applied", "client_uuid": uuid, "session": transfer_payload(doc)}


def finish_dispatch(session, driver_name=None, vehicle_plate=None, seal_no=None, seal_photo=None, note=None):
	"""The truck is loaded: who drives it, its plate, and the seal when there is one."""
	from hasr.receiving import _save_image

	doc = stock_session.load_editable(SESSION, session)
	if stage(doc) != "dispatch":
		frappe.throw(_("{0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	doc.driver_name = (driver_name or "").strip()[:140] or doc.driver_name
	doc.vehicle_plate = (vehicle_plate or "").strip()[:40] or doc.vehicle_plate
	if seal_no is not None:
		doc.seal_no = (seal_no or "").strip()[:60] or None
	if note is not None:
		doc.note = (note or "").strip()[:1000] or None
	if not doc.driver_name:
		frappe.throw(_("Enter the name of the driver who takes the goods."))
	if not doc.vehicle_plate:
		frappe.throw(_("Enter the plate of the vehicle."))
	if seal_photo:
		doc.seal_photo = _save_image(seal_photo, doc, "seal").file_url
	if not any(flt(l.dispatched_qty) > EPSILON for l in doc.lines):
		frappe.throw(_("Add at least one item first."))
	stock_session.finish(doc)
	doc.save(ignore_permissions=True)
	return doc


def cancel_transfer(session):
	doc = get_doc(session, for_update=True)
	if stage(doc) != "dispatch":
		frappe.throw(_("{0} has left the warehouse. It is received at {1}, not cancelled.").format(doc.name, doc.to_warehouse))
	return stock_session.cancel(doc)


def start_receipt(session):
	"""A worker of the receiving warehouse takes the arrived transfer to scan it."""
	doc = get_doc(session, for_update=True)
	user = frappe.session.user
	if doc.status in ("Receiving", "Pending Receipt Approval") and doc.received_by == user:
		return doc
	if doc.status != "In Transit":
		if doc.received_by:
			frappe.throw(_("{0} is already receiving {1}.").format(doc.received_by, doc.name), title=_("Already open"))
		frappe.throw(_("{0} is {1}, not on the way.").format(doc.name, _(doc.status)))
	if user == doc.prepared_by:
		frappe.throw(
			_("You dispatched this transfer. Someone at {0} receives it.").format(doc.to_warehouse), frappe.PermissionError
		)
	check_warehouse_access([doc.to_warehouse])
	doc.received_by = user
	doc.receipt_started_at = now_datetime()
	doc.status = "Receiving"
	doc.save(ignore_permissions=True)
	return doc


def finish_receipt(session, arrival_seal_no=None, note=None):
	"""Everything that arrived is scanned: the receiving supervisor compares it with what was sent."""
	doc = stock_session.load_editable(SESSION, session)
	if doc.status != "Receiving":
		frappe.throw(_("{0} is {1} and can no longer be changed.").format(doc.name, _(doc.status)))
	if arrival_seal_no is not None:
		doc.arrival_seal_no = (arrival_seal_no or "").strip()[:60] or None
	if note is not None:
		doc.receipt_note = (note or "").strip()[:1000] or None
	doc.status = "Pending Receipt Approval"
	doc.receipt_finished_at = now_datetime()
	doc.save(ignore_permissions=True)
	return doc


# ---------------------------------------------------------------- the supervisors


def receipt_block_reason(doc, user=None) -> str | None:
	"""The receipt is approved by an approver of the receiving warehouse who neither received nor dispatched it:
	otherwise one person could send goods and confirm that they were lost on the way."""
	user = user or frappe.session.user
	reason = separation_block_reason(doc.received_by, {doc.to_warehouse}, receipt_own_work(), user)
	if not reason and user == doc.prepared_by:
		return _("You dispatched this transfer. Another approver has to approve the receipt.")
	return reason


def block_reason(doc, user=None) -> str | None:
	if stage(doc) == "receipt":
		return receipt_block_reason(doc, user)
	return stock_session.block_reason(doc, dispatch_own_work(), user)


def check_can_approve(doc):
	reason = block_reason(doc)
	if reason:
		frappe.throw(reason, frappe.PermissionError)


def _remarks(doc, what) -> str:
	parts = [what]
	if doc.driver_name:
		parts.append(_("Driver {0}.").format(doc.driver_name + (f" ({doc.vehicle_plate})" if doc.vehicle_plate else "")))
	if doc.seal_no:
		parts.append(_("Seal {0}.").format(doc.seal_no))
	return " ".join(parts)


def approve_dispatch(session):
	"""Submit the Stock Entry into transit: the goods leave the sending warehouse's shelf."""
	doc = get_doc(session, for_update=True)
	stock_session.require_pending(doc)
	check_can_approve(doc)
	erp.require_stock_entry_permission()
	lines = [l for l in doc.lines if flt(l.dispatched_qty) > EPSILON]
	for code in sorted({l.item_code for l in lines}):
		check_not_frozen(doc.from_warehouse, code)
	problems = dispatch_problems(doc)
	if problems:
		frappe.throw("<br>".join(problems), title=_("Send it back to be corrected"))

	# the material request is followed up to what it still asks for (ERPNext refuses more)
	requested = {}
	for l in doc.lines:
		if l.material_request_item:
			requested.setdefault(l.item_code, []).append(l.material_request_item)
	left = erp.requested_left([r for rows in requested.values() for r in rows])
	rows, owners = [], []
	for l in lines:
		qty = flt(l.dispatched_qty)
		for mr_item in requested.get(l.item_code, []):
			take = min(qty, left.get(mr_item, 0.0))
			if take <= EPSILON:
				continue
			rows.append(_out_row(doc, l, take, mr_item))
			owners.append(l)
			left[mr_item] -= take
			qty -= take
		if qty > EPSILON:
			rows.append(_out_row(doc, l, qty))
			owners.append(l)
	se = erp.create_transfer_entry(
		doc.company, rows, remarks=_remarks(doc, _("Sent with hasr, transfer {0}, to {1}.").format(doc.name, doc.to_warehouse)), add_to_transit=1
	)
	details = {}
	for owner, row in zip(owners, se.items, strict=True):
		details.setdefault(owner.name, []).append(row.name)
	for l in lines:
		l.ste_details = ",".join(details.get(l.name, []))
	doc.outgoing_entry = se.name
	stock_session.mark_approved(doc, status="In Transit")
	doc.review_note = None
	doc.save(ignore_permissions=True)
	from hasr.receiving import attach_files

	attach_files(_files(doc), "Stock Entry", se.name)
	return doc


def _out_row(doc, line, qty, mr_item=None) -> dict:
	return {
		"item_code": line.item_code,
		"qty": qty,
		"s_warehouse": doc.from_warehouse,
		"t_warehouse": doc.transit_warehouse,
		"batch_no": line.batch_no,
		"material_request": doc.material_request if mr_item else None,
		"material_request_item": mr_item,
	}


def receipt_plan(line) -> dict:
	"""What a line's counts mean against what was sent. Damaged units came on the truck: they are taken out of
	transit first, then the good ones, up to what was sent. The rest is the shortage, or the extra."""
	sent, good, damaged = flt(line.dispatched_qty), flt(line.received_qty), flt(line.damaged_qty)
	damaged_in = min(damaged, sent)
	good_in = min(good, sent - damaged_in)
	return {
		"sent": sent,
		"good_in": good_in,
		"damaged_in": damaged_in,
		"short": max(sent - damaged_in - good_in, 0.0),
		"extra_good": max(good - good_in, 0.0),
		"extra_damaged": max(damaged - damaged_in, 0.0),
		"difference": good + damaged - sent,
	}


def _rejected_warehouse(doc) -> str:
	from hasr.returns import rejected_warehouse

	return rejected_warehouse() or doc.to_warehouse


def apply_decisions(doc, decisions) -> None:
	"""The supervisor's choice for each line that differs; a shortage needs one, extra units default to not booked."""
	by_key = {}
	for d in parse_json_arg(decisions, []) or []:
		d = frappe._dict(d)
		by_key[d.get("key") or f"{d.get('item_code')}|{d.get('batch_no') or ''}"] = d
	for l in doc.lines:
		plan = receipt_plan(l)
		d = by_key.get("|".join(line_key(l)), frappe._dict())
		what = f"{l.item_name} ({l.batch_no})" if l.batch_no else l.item_name
		l.shortage_decision = l.over_decision = None
		note = (d.get("note") or "").strip()[:140] or None
		if plan["short"] > EPSILON:
			if d.get("shortage") not in SHORTAGE_DECISIONS:
				frappe.throw(
					_("Decide what happens to the {0} {1} of {2} that did not arrive.").format(
						frappe.format(plan["short"]), _(l.stock_uom), what
					)
				)
			if d.shortage == "Lost in transit" and not note:
				frappe.throw(_("Say why {0} of {1} is lost in transit.").format(frappe.format(plan["short"]), what))
			l.shortage_decision = d.shortage
		if plan["extra_good"] + plan["extra_damaged"] > EPSILON:
			choice = d.get("over") or "Not booked"
			if choice not in OVER_DECISIONS:
				frappe.throw(_("Decide what happens to the extra units of {0}.").format(what))
			l.over_decision = choice
		l.decision_note = note if (l.shortage_decision or l.over_decision) else None


def _allocate(rows, pieces, line) -> list[dict]:
	"""Rows of the entry out of transit: each piece (target warehouse, qty) taken from the outgoing rows of the
	line in order, so every row stays within what it sent."""
	out = []
	for target, qty in pieces:
		for r in rows:
			if qty <= EPSILON:
				break
			take = min(qty, r["left"])
			if take <= EPSILON:
				continue
			out.append(
				{
					"item_code": line.item_code,
					"qty": take,
					"s_warehouse": r["t_warehouse"],
					"t_warehouse": target,
					"batch_no": line.batch_no,
					"against_stock_entry": r["parent"],
					"ste_detail": r["name"],
				}
			)
			r["left"] -= take
			qty -= take
		if qty > EPSILON:
			frappe.throw(_("{0}: more than what is in transit for it.").format(line.item_name))
	return out


def approve_receipt(session, decisions=None):
	"""Book what arrived out of transit, as the supervisor decided the differences."""
	doc = get_doc(session, for_update=True)
	stock_session.require_pending(doc, "Pending Receipt Approval")
	check_can_approve(doc)
	erp.require_stock_entry_permission()
	apply_decisions(doc, decisions)
	rejected = _rejected_warehouse(doc)

	transit_rows, extra_rows, lost = [], [], []
	for l in doc.lines:
		plan = receipt_plan(l)
		pieces = [(doc.to_warehouse, plan["good_in"]), (rejected, plan["damaged_in"])]
		if l.shortage_decision == "Back to source":
			pieces.append((doc.from_warehouse, plan["short"]))
		elif l.shortage_decision == "Lost in transit":
			lost.append((l, plan["short"]))
		pieces = [(w, q) for w, q in pieces if q > EPSILON]
		if pieces:
			for w, _q in pieces:
				check_not_frozen(w, l.item_code)
			outgoing = [
				dict(r, parent=doc.outgoing_entry)
				for r in erp.outgoing_rows(doc.outgoing_entry, [n for n in (l.ste_details or "").split(",") if n])
			]
			transit_rows += _allocate(outgoing, pieces, l)
		if l.over_decision == "From source":
			extra = [(w, q) for w, q in ((doc.to_warehouse, plan["extra_good"]), (rejected, plan["extra_damaged"])) if q > EPSILON]
			need = sum(q for _w, q in extra)
			check_not_frozen(doc.from_warehouse, l.item_code)
			on_shelf = _shelf(l.item_code, doc.from_warehouse).get(l.batch_no or "", 0.0)
			if need > on_shelf + EPSILON:
				what = f"{l.item_name} ({l.batch_no})" if l.batch_no else l.item_name
				frappe.throw(
					_("{0}: {1} extra units cannot come from {2}, which has {3}.").format(
						what, frappe.format(need), doc.from_warehouse, frappe.format(on_shelf)
					)
				)
			for w, q in extra:
				check_not_frozen(w, l.item_code)
				extra_rows.append(
					{"item_code": l.item_code, "qty": q, "s_warehouse": doc.from_warehouse, "t_warehouse": w, "batch_no": l.batch_no}
				)

	lost_text = " ".join(
		_("{0} {1} of {2} lost in transit: {3}.").format(
			frappe.format(q), _(l.stock_uom), f"{l.item_name} ({l.batch_no})" if l.batch_no else l.item_name, l.decision_note
		)
		for l, q in lost
	)
	if transit_rows:
		se = erp.create_transfer_entry(
			doc.company,
			transit_rows,
			remarks=_remarks(doc, _("Received with hasr, transfer {0}, from {1}.").format(doc.name, doc.from_warehouse))
			+ (" " + lost_text if lost_text else ""),
			outgoing_stock_entry=doc.outgoing_entry,
		)
		doc.receipt_entry = se.name
		from hasr.receiving import attach_files

		attach_files(_files(doc), "Stock Entry", se.name)
	if extra_rows:
		doc.over_entry = erp.create_transfer_entry(
			doc.company,
			extra_rows,
			remarks=_("Extra units that arrived with transfer {0}, sent from {1} without being scanned.").format(
				doc.name, doc.from_warehouse
			),
		).name
	if lost:
		doc.lost_in_transit = 1
		erp.stock_transfer.add_comment(
			"Stock Entry",
			doc.outgoing_entry,
			_("Transfer {0}: {1} They stay in {2}.").format(doc.name, lost_text, doc.transit_warehouse),
		)
	doc.status = "Received"
	doc.receipt_approved_by = frappe.session.user
	doc.receipt_approved_at = now_datetime()
	doc.review_note = None
	doc.save(ignore_permissions=True)
	return doc


def send_back(session, note=None):
	doc = get_doc(session, for_update=True)
	if stage(doc) == "dispatch":
		return stock_session.send_back(
			doc, note, dispatch_own_work(), _("Another transfer on the same route is being loaded. Finish or cancel it first.")
		)
	stock_session.require_pending(doc, "Pending Receipt Approval")
	check_can_approve(doc)
	doc.status = "Receiving"
	doc.review_note = (note or "").strip()[:1000] or None
	doc.save(ignore_permissions=True)
	return doc


def _files(doc):
	return frappe.get_all(
		"File",
		filters={"attached_to_doctype": SESSION, "attached_to_name": doc.name},
		fields=["name", "file_name", "file_url", "is_private"],
	)


def get_review(session):
	"""Desk: what was requested, sent and received per line, with the differences and what each decision books."""
	doc = get_doc(session)
	payload = transfer_payload(doc)
	blind = payload["blind"]
	lines = []
	for l in doc.lines:
		plan = receipt_plan(l)
		lines.append(
			{
				"key": "|".join(line_key(l)),
				"item_code": l.item_code,
				"item_name": l.item_name,
				"batch_no": l.batch_no,
				"expiry_date": l.expiry_date,
				"stock_uom": l.stock_uom,
				"expected_qty": None if blind else flt(l.expected_qty),
				"dispatched_qty": None if blind else flt(l.dispatched_qty),
				"received_qty": flt(l.received_qty),
				"damaged_qty": flt(l.damaged_qty),
				"damage_reason": l.damage_reason,
				"damage_note": l.damage_note,
				"damage_photo": l.damage_photo,
				"dispatch_scanned": l.dispatch_scanned,
				"receipt_scanned": l.receipt_scanned,
				"short": None if blind else plan["short"],
				"extra": None if blind else plan["extra_good"] + plan["extra_damaged"],
				"difference": None if blind else plan["difference"],
				"shortage_decision": l.shortage_decision,
				"over_decision": l.over_decision,
				"decision_note": l.decision_note,
			}
		)
	if blind:
		lines = [l for l in lines if l["received_qty"] or l["damaged_qty"]]
	payload.update(
		{
			"lines": lines,
			"company": doc.company,
			"transit_warehouse": doc.transit_warehouse,
			"rejected_warehouse": _rejected_warehouse(doc),
			"seal_photo": doc.seal_photo,
			"outgoing_entry": doc.outgoing_entry,
			"receipt_entry": doc.receipt_entry,
			"over_entry": doc.over_entry,
			"lost_in_transit": doc.lost_in_transit,
			"finished_at": doc.finished_at,
			"approved_by": doc.approved_by,
			"receipt_finished_at": doc.receipt_finished_at,
			"receipt_approved_by": doc.receipt_approved_by,
			"seal_matches": None if blind or not doc.seal_no or doc.status in DISPATCH_OPEN else (doc.seal_no or "") == (doc.arrival_seal_no or ""),
			"problems": dispatch_problems(doc) if doc.status == "Pending Approval" else [],
			"approval_block_reason": block_reason(doc) if doc.status in ("Pending Approval", "Pending Receipt Approval") else None,
		}
	)
	return payload
