"""Create Purchase Receipts in ERPNext. hasr only ever inserts drafts here; submit is a separate call."""

import frappe
from frappe import _
from frappe.utils import flt

from hasr.erpnext_adapter.batches import attach_batch, create_batch, get_batch_settings, link_batches_to_voucher
from hasr.erpnext_adapter.offers import get_or_create_free_item_rule, make_free_row


def create_draft_purchase_receipt(
	purchase_order: str,
	lines: list[dict],
	supplier_delivery_note: str | None = None,
	default_rejected_warehouse: str | None = None,
	remarks: str | None = None,
):
	"""Insert a draft Purchase Receipt for `lines` of `purchase_order`.

	Each line: {"po_item", "qty", "rejected_qty", "rejected_warehouse"?, "free_qty"?, "batches"?} with quantities
	in stock UOM. `batches` is [{"expiry_date", "qty", "free_qty"?}] for batch-tracked items: one Batch is created
	per expiry date and the PO row is split into one Purchase Receipt row per batch (rejected qty goes on the first
	one). `free_qty` (a supplier offer) becomes a free row at price 0, linked to a Pricing Rule.
	Returns the inserted (docstatus 0) Purchase Receipt.
	"""
	try:
		from erpnext.buying.doctype.purchase_order.mapper import make_purchase_receipt
	except ImportError:  # ERPNext 16 and older
		from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt

	wanted = {
		line["po_item"]: line
		for line in lines
		if flt(line.get("qty")) > 0 or flt(line.get("rejected_qty")) > 0 or flt(line.get("free_qty")) > 0
	}
	if not wanted:
		frappe.throw(_("Nothing was received in this session."))

	pr = make_purchase_receipt(purchase_order, args={"filtered_children": list(wanted)})

	planned = []  # (template row, accepted, rejected, batch_no)
	free = []  # (template row, free qty, batch_no)
	created_batches = {}
	for row in pr.items:
		line = wanted.get(row.purchase_order_item)
		if not line:
			continue
		accepted, rejected = flt(line.get("qty")), flt(line.get("rejected_qty"))
		batches = line.get("batches") or []
		if not get_batch_settings(row.item_code).has_batch_no:
			if accepted or rejected:
				planned.append((row, accepted, rejected, None))
			if flt(line.get("free_qty")):
				free.append((row, flt(line.get("free_qty")), None))
			continue
		if not batches:
			frappe.throw(_("{0} is batch tracked. Enter the expiry date for what was received.").format(row.item_code))
		for i, entry in enumerate(batches):
			key = (row.item_code, str(entry["expiry_date"]))
			if key not in created_batches:
				created_batches[key] = create_batch(row.item_code, entry["expiry_date"], entry.get("manufacturing_date"))
			# hasr says which expiry date the rejected goods are; otherwise they go on the first one
			rej = flt(entry["rejected_qty"]) if "rejected_qty" in entry else (rejected if i == 0 else 0.0)
			qty = flt(entry.get("qty"))
			if qty or rej:
				planned.append((row, qty, rej, created_batches[key]))
			if flt(entry.get("free_qty")):
				free.append((row, flt(entry.get("free_qty")), created_batches[key]))

	items = []
	for row, accepted, rejected, batch_no in planned:
		if any(r is row for r in items):
			row = frappe._dict(row.as_dict(no_default_fields=True))  # another batch of the same PO line
			row = pr.append("items", row)
		_set_row_quantities(row, accepted, rejected)
		if batch_no:
			attach_batch(row, batch_no)
		if flt(row.rejected_qty):
			line = wanted[row.purchase_order_item]
			row.rejected_warehouse = line.get("rejected_warehouse") or default_rejected_warehouse
			if not row.rejected_warehouse:
				frappe.throw(
					_(
						"Row {0}: {1} has a rejected quantity but no rejected warehouse. Set the Rejected Goods Warehouse in Hasr Settings."
					).format(row.idx, row.item_code)
				)
		items.append(row)

	free_rows = []
	for template, qty, batch_no in free:
		rule = get_or_create_free_item_rule(
			pr.supplier, pr.company, template.item_code, wanted[template.purchase_order_item].get("qty"), qty, pr.posting_date,
			_("Supplier offer recorded on receipt of purchase order {0}.").format(purchase_order),
		)
		row = make_free_row(pr, template, qty, rule)
		if batch_no:
			attach_batch(row, batch_no)
		free_rows.append(row)

	missing = set(wanted) - {row.purchase_order_item for row in items} - {t.purchase_order_item for t, _q, _b in free}
	if missing:
		names = ", ".join(
			frappe.db.get_value("Purchase Order Item", po_item, "item_code") or po_item for po_item in missing
		)
		frappe.throw(
			_("ERPNext considers these lines fully received already, so they cannot be added: {0}").format(names)
		)

	pr.set("items", items + free_rows)
	if free_rows:
		pr.ignore_pricing_rule = 1  # the free rows are already there; ERPNext must not add or drop any
	for idx, row in enumerate(pr.items, start=1):
		row.idx = idx
	if supplier_delivery_note:
		pr.supplier_delivery_note = supplier_delivery_note
	if remarks:
		pr.remarks = remarks
	pr.insert()
	link_batches_to_voucher(list(created_batches.values()), pr.doctype, pr.name)
	return pr


def _set_row_quantities(row, accepted_stock_qty: float, rejected_stock_qty: float) -> None:
	"""Set accepted/rejected qty from stock-UOM numbers, in the PO line's UOM.

	VERIFIED on v15: Purchase Receipt validate_with_previous_doc requires the row UOM to equal the
	Purchase Order Item UOM, so the row cannot be switched to the stock UOM.
	"""
	cf = flt(row.conversion_factor) or 1.0
	qty, rejected = accepted_stock_qty / cf, rejected_stock_qty / cf
	if not (_is_whole(qty) and _is_whole(rejected)) and frappe.get_cached_value("UOM", row.uom, "must_be_whole_number"):
		frappe.throw(
			_(
				"{0}: {1} received and {2} rejected {3} is not a whole number of {4} (1 {4} = {5} {3}). "
				"Adjust the quantity, or change the unit on the purchase order."
			).format(
				row.item_code,
				frappe.format(accepted_stock_qty),
				frappe.format(rejected_stock_qty),
				row.stock_uom,
				row.uom,
				frappe.format(cf),
			),
			title=_("Not a whole number of {0}").format(row.uom),
		)
	if _is_whole(qty):
		qty = float(round(qty))  # 0.9999999 of a box is one box: ERPNext checks the unit's whole numbers exactly
	if _is_whole(rejected):
		rejected = float(round(rejected))

	row.qty = qty
	row.rejected_qty = rejected
	row.received_qty = qty + rejected
	row.stock_qty = accepted_stock_qty
	if row.meta.has_field("received_stock_qty"):
		row.received_stock_qty = accepted_stock_qty + rejected_stock_qty
	if row.meta.has_field("rejected_stock_qty"):
		row.rejected_stock_qty = rejected_stock_qty
	row.amount = flt(row.qty) * flt(row.rate)


def _is_whole(value: float) -> bool:
	return abs(value - round(value)) < 1e-6  # the same tolerance as hasr.receiving


def submit_purchase_receipt(name: str):
	pr = frappe.get_doc("Purchase Receipt", name)
	pr.submit()
	return pr


def get_purchase_receipt_docstatus(name: str) -> int | None:
	return frappe.db.get_value("Purchase Receipt", name, "docstatus")
