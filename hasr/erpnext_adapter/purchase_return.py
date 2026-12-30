"""Returns to suppliers in ERPNext: what came from a supplier and is still here, Purchase Receipt returns, and
the debit note for what was already invoiced.

Everything is traced to the original Purchase Receipt row, as ERPNext's own returns are: a return has
`return_against` the receipt, and each row `purchase_receipt_item` the row it gives back.
"""

import frappe
from frappe import _
from frappe.utils import flt

from hasr.erpnext_adapter.batches import attach_batch
from hasr.erpnext_adapter.stock_count import get_balance, get_batch_balances

# Purchase Receipt Item rows of submitted receipts that bring stock into a warehouse (`orig`), with the submitted
# returns against them (`r`): the original row itself, or a return row pointing at it.
_FROM = """
	from `tabPurchase Receipt Item` orig
	join `tabPurchase Receipt` pr on pr.name = orig.parent
	join `tabItem` i on i.name = orig.item_code
	join `tabPurchase Receipt Item` r on r.name = orig.name or r.purchase_receipt_item = orig.name
	join `tabPurchase Receipt` rp on rp.name = r.parent and rp.docstatus = 1
"""
_WHERE = """
	where pr.docstatus = 1 and pr.is_return = 0 and pr.supplier = %(supplier)s and pr.company = %(company)s
	and i.is_stock_item = 1 and i.has_serial_no = 0
	and (orig.warehouse = %(warehouse)s or orig.rejected_warehouse = %(warehouse)s)
"""
_COLUMNS = """
	orig.parent as purchase_receipt, orig.name as pr_item, pr.posting_date, pr.posting_time, orig.item_code,
	orig.uom, orig.stock_uom, orig.conversion_factor, orig.rate, orig.warehouse, orig.rejected_warehouse
"""


def supplier_receipt_balances(supplier, company, warehouse, item_codes=None) -> list[dict]:
	"""What each submitted Purchase Receipt row of `supplier` brought into `warehouse` (its accepted or its
	rejected part) and has not been returned yet, in stock units, per batch for batch items. Newest first.

	Rows: {purchase_receipt, pr_item, posting_date, item_code, batch_no, qty, from_rejected, uom, stock_uom,
	conversion_factor, rate}. This is what may go back to the supplier; how much of it is still on the shelf is
	`stock_balance`'s business.

	VERIFIED on v15: batches of submitted receipts and of their returns are in Serial and Batch Bundles (one per
	row, its entries negative for a return), also when the row was made with use_serial_batch_fields.
	"""
	args = {"supplier": supplier, "company": company, "warehouse": warehouse}
	items = ""
	if item_codes is not None:
		if not item_codes:
			return []
		args["items"] = tuple(item_codes)
		items = " and orig.item_code in %(items)s"

	plain = frappe.db.sql(
		f"""select {_COLUMNS}, null as batch_no,
			sum(case when r.warehouse = %(warehouse)s then r.stock_qty else 0 end
				+ case when r.rejected_warehouse = %(warehouse)s then r.rejected_qty * r.conversion_factor else 0 end) as qty
		{_FROM} {_WHERE} and i.has_batch_no = 0 {items}
		group by orig.name""",
		args,
		as_dict=True,
	)
	batched = frappe.db.sql(
		f"""select {_COLUMNS}, e.batch_no, sum(e.qty) as qty
		{_FROM}
		join `tabSerial and Batch Bundle` b on b.voucher_type = 'Purchase Receipt' and b.voucher_detail_no = r.name
			and b.docstatus = 1 and b.is_cancelled = 0
		join `tabSerial and Batch Entry` e on e.parent = b.name
		{_WHERE} and i.has_batch_no = 1 and coalesce(nullif(e.warehouse, ''), b.warehouse) = %(warehouse)s {items}
		group by orig.name, e.batch_no""",
		args,
		as_dict=True,
	)
	out = []
	for row in plain + batched:
		if flt(row.qty) <= 1e-9:
			continue
		row.qty = flt(row.qty)
		row.from_rejected = int(row.rejected_warehouse == warehouse and row.warehouse != warehouse)
		out.append(row)
	# newest receipt first; within a receipt the paid rows before a free row of an offer
	out.sort(key=lambda r: (str(r.posting_date), str(r.posting_time), r.purchase_receipt, flt(r.rate), r.pr_item), reverse=True)
	return out


def stock_balance(item_code, warehouse, batch_no=None) -> float:
	"""What is on the shelf now: of the batch, or of the item when it has no batches."""
	if batch_no:
		return flt(get_batch_balances(item_code, warehouse).get(batch_no))
	return get_balance(item_code, warehouse)


def batch_balances(item_code, warehouse) -> dict[str, float]:
	return get_batch_balances(item_code, warehouse)


def last_supplier(item_code, company) -> str | None:
	"""Who the item was bought from last (submitted receipts)."""
	row = frappe.db.sql(
		"""select pr.supplier from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
		where pri.item_code = %s and pr.company = %s and pr.docstatus = 1 and pr.is_return = 0
		order by pr.posting_date desc, pr.posting_time desc, pr.creation desc limit 1""",
		(item_code, company),
	)
	return row[0][0] if row else None


def create_purchase_return(purchase_receipt: str, rows: list[dict], remarks: str | None = None):
	"""Insert a draft Purchase Receipt return against `purchase_receipt`.

	rows: [{"pr_item", "qty" (stock units, positive), "batch_no"?, "from_rejected"?}]. Each becomes a row with a
	negative quantity in the receipt row's unit and rate, linked to its row by purchase_receipt_item. A row from
	the rejected goods leaves the rejected warehouse (ERPNext's "return qty from rejected warehouse").
	"""
	from erpnext.controllers.sales_and_purchase_return import make_return_doc

	ret = make_return_doc("Purchase Receipt", purchase_receipt)
	templates = {(r.purchase_receipt_item, 0): r for r in ret.items}
	if any(r.get("from_rejected") for r in rows):
		rejected = make_return_doc("Purchase Receipt", purchase_receipt, return_against_rejected_qty=True)
		templates.update({(r.purchase_receipt_item, 1): r for r in rejected.items})
	original_net = flt(frappe.db.get_value("Purchase Receipt", purchase_receipt, "net_total"))

	items = []
	for line in rows:
		key = (line["pr_item"], 1 if line.get("from_rejected") else 0)
		template = templates.get(key)
		if not template:
			frappe.throw(
				_("Row {0} of {1} has nothing left to return.").format(line["pr_item"], purchase_receipt),
				title=_("Already returned"),
			)
		row = ret.append("items", frappe._dict(template.as_dict(no_default_fields=True)))
		_set_return_quantities(row, flt(line["qty"]))
		row.rejected_qty = 0
		row.rejected_warehouse = None
		row.rejected_serial_and_batch_bundle = None
		row.serial_and_batch_bundle = None
		if line.get("from_rejected"):
			row.return_qty_from_rejected_warehouse = 1
		if line.get("batch_no"):
			attach_batch(row, line["batch_no"])
		items.append(row)

	ret.set("items", items)
	for idx, row in enumerate(ret.items, start=1):
		row.idx = idx
	# a fixed charge of the receipt (freight, say) goes back in proportion to what is returned, not whole
	returned_net = sum(abs(flt(r.qty) * flt(r.rate)) for r in items)
	share = min(returned_net / original_net, 1.0) if original_net else 0.0
	for tax in ret.get("taxes") or []:
		if tax.charge_type == "Actual":
			tax.tax_amount = flt(tax.tax_amount) * share
	if remarks:
		ret.remarks = remarks
	ret.insert()
	return ret


def return_unit_issue(item_code, stock_qty, uom, stock_uom, conversion_factor) -> str | None:
	"""Why `stock_qty` cannot be returned on a row in `uom`: ERPNext keeps the purchase order's unit on the
	return row and refuses a fraction of a unit that is never split."""
	cf = flt(conversion_factor) or 1.0
	qty = flt(stock_qty) / cf
	if abs(qty - round(qty)) < 1e-6 or not frappe.get_cached_value("UOM", uom, "must_be_whole_number"):
		return None
	return _("{0}: {1} {2} is not a whole number of {3} (1 {3} = {4} {2}), the unit it was received in.").format(
		item_code, frappe.format(flt(stock_qty)), stock_uom, uom, frappe.format(cf)
	)


def _set_return_quantities(row, stock_qty: float) -> None:
	"""Quantities of a return row from a stock-unit number, in the receipt row's unit."""
	issue = return_unit_issue(row.item_code, stock_qty, row.uom, row.stock_uom, row.conversion_factor)
	if issue:
		frappe.throw(issue, title=_("Not a whole number of {0}").format(row.uom))
	cf = flt(row.conversion_factor) or 1.0
	qty = stock_qty / cf
	if abs(qty - round(qty)) < 1e-6:
		qty = float(round(qty))
	row.qty = -qty
	row.received_qty = -qty
	row.stock_qty = -stock_qty
	if row.meta.has_field("received_stock_qty"):
		row.received_stock_qty = -stock_qty
	if row.meta.has_field("rejected_stock_qty"):
		row.rejected_stock_qty = 0
	row.amount = flt(row.qty) * flt(row.rate)


def receipt_row_unit(pr_item: str) -> dict:
	return frappe.db.get_value(
		"Purchase Receipt Item", pr_item, ["uom", "stock_uom", "conversion_factor", "rate"], as_dict=True
	) or frappe._dict()


def cancel_draft(doctype: str, name: str) -> None:
	if frappe.db.get_value(doctype, name, "docstatus") == 0:
		frappe.delete_doc(doctype, name)


# ---------------------------------------------------------------- invoiced receipts


def billed_qty(pr_items: list[str]) -> dict[str, dict]:
	"""How much of each original receipt row was invoiced (submitted, not a return), in stock units, and by
	which invoice rows: {pr_item: {"qty", "invoices": {purchase_invoice_item: purchase_invoice}}}."""
	out = {}
	if not pr_items:
		return out
	for r in frappe.db.sql(
		"""select pii.pr_detail, pii.name, pii.parent, pii.stock_qty
		from `tabPurchase Invoice Item` pii join `tabPurchase Invoice` pi on pi.name = pii.parent
		where pii.pr_detail in %s and pi.docstatus = 1 and pi.is_return = 0""",
		(tuple(pr_items),),
		as_dict=True,
	):
		entry = out.setdefault(r.pr_detail, {"qty": 0.0, "invoices": {}})
		entry["qty"] += flt(r.stock_qty)
		entry["invoices"][r.name] = r.parent
	return out


def debited_qty(pr_items: list[str], exclude_receipt: str | None = None) -> dict[str, float]:
	"""What debit notes (drafts too) already give back of each original row, made from the invoice or from an
	earlier return receipt, in stock units."""
	out = {}
	if not pr_items:
		return out
	for r in frappe.db.sql(
		"""select coalesce(nullif(ret.purchase_receipt_item, ''), pii.pr_detail) as orig, abs(pii.stock_qty) as qty
		from `tabPurchase Invoice Item` pii
		join `tabPurchase Invoice` pi on pi.name = pii.parent
		left join `tabPurchase Receipt Item` ret on ret.name = pii.pr_detail
		where pi.docstatus < 2 and pi.is_return = 1
		and (pii.pr_detail in %(rows)s or ret.purchase_receipt_item in %(rows)s)
		and (%(exclude)s is null or coalesce(pii.purchase_receipt, '') != %(exclude)s)""",
		{"rows": tuple(pr_items), "exclude": exclude_receipt},
		as_dict=True,
	):
		out[r.orig] = out.get(r.orig, 0.0) + flt(r.qty)
	return out


def needs_debit_note(return_receipt: str) -> bool:
	"""Whether a return receipt gives back goods the supplier has already invoiced."""
	rows = frappe.get_all(
		"Purchase Receipt Item",
		filters={"parent": return_receipt, "return_qty_from_rejected_warehouse": 0},
		pluck="purchase_receipt_item",
	)
	billed = billed_qty([r for r in rows if r])
	debited = debited_qty(list(billed), exclude_receipt=return_receipt)
	return any(b["qty"] - debited.get(pr_item, 0.0) > 1e-9 for pr_item, b in billed.items())


def create_debit_note(return_receipt: str, remarks: str | None = None):
	"""A draft Purchase Invoice return (debit note) for the invoiced part of a submitted return receipt, or None
	when nothing of it was invoiced.

	It is made from the return receipt, as ERPNext's "Create → Purchase Invoice" on a return does, so the return
	shows as billed; rejected goods (never invoiced) and what an earlier debit note covers are left out. When one
	invoice billed everything, the debit note is `return_against` it, which settles that invoice.
	"""
	try:
		from erpnext.stock.doctype.purchase_receipt.mapper import make_purchase_invoice
	except ImportError:  # ERPNext 16 and older
		from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice

	existing = frappe.db.sql(
		"""select pi.name from `tabPurchase Invoice` pi join `tabPurchase Invoice Item` pii on pii.parent = pi.name
		where pii.purchase_receipt = %s and pi.is_return = 1 and pi.docstatus < 2 limit 1""",
		return_receipt,
	)
	if existing:
		return frappe.get_doc("Purchase Invoice", existing[0][0])

	ret_rows = {
		r.name: r
		for r in frappe.get_all(
			"Purchase Receipt Item",
			filters={"parent": return_receipt},
			fields=["name", "purchase_receipt_item", "stock_qty", "return_qty_from_rejected_warehouse"],
		)
	}
	originals = [r.purchase_receipt_item for r in ret_rows.values() if r.purchase_receipt_item]
	billed = billed_qty(originals)
	debited = debited_qty(originals, exclude_receipt=return_receipt)
	left = {k: b["qty"] - debited.get(k, 0.0) for k, b in billed.items()}
	if not any(v > 1e-9 for v in left.values()):
		return None

	pi = make_purchase_invoice(return_receipt)
	items, invoices = [], set()
	for row in pi.items:
		src = ret_rows.get(row.pr_detail)
		if not src or src.return_qty_from_rejected_warehouse:
			continue  # rejected goods were never invoiced
		orig = src.purchase_receipt_item
		take = min(abs(flt(src.stock_qty)), max(left.get(orig, 0.0), 0.0))
		if take <= 1e-9:
			continue
		left[orig] -= take
		cf = flt(row.conversion_factor) or 1.0
		row.qty = -(take / cf)
		row.received_qty = row.qty
		row.stock_qty = -take
		row.rejected_qty = 0
		pi_rows = billed[orig]["invoices"]
		invoices.update(pi_rows.values())
		row.purchase_invoice_item = next(iter(pi_rows)) if len(pi_rows) == 1 else None
		items.append(row)
	if not items:
		return None
	pi.set("items", items)
	for idx, row in enumerate(pi.items, start=1):
		row.idx = idx
	pi.is_return = 1
	pi.return_against = invoices.pop() if len(invoices) == 1 else None
	if pi.return_against:
		# ERPNext defaults a debit note to keeping its own outstanding; settle the invoice it returns against
		# instead (ERPNext turns this back on by itself when the invoice's outstanding is smaller)
		pi.update_outstanding_for_self = 0
	else:
		for row in pi.items:
			row.purchase_invoice_item = None
	if remarks:
		pi.remarks = remarks
	pi.insert()
	return pi
