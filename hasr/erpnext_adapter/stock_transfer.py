"""Transfers between warehouses in ERPNext: Material Transfer Stock Entries through an in-transit warehouse, and
the Material Requests they can start from.

VERIFIED on v15 (erpnext/stock/doctype/stock_entry/stock_entry.py):
- `add_to_transit` = 1 requires every target warehouse to be a warehouse of type Transit of the company
  (validate_transit_warehouses).
- The entry out of transit carries `outgoing_stock_entry` and, per row, `against_stock_entry` and `ste_detail`
  (the row it receives). On submit ERPNext adds the row's quantity to the outgoing row's `transferred_qty`, refuses
  more than was sent, and sets the outgoing entry's `per_transferred` (update_transferred_qty). The rows of one
  entry may go to different warehouses; ERPNext's own make_stock_in_entry fills them the same way.
- Outgoing rows linked to a Material Request row (material_request, material_request_item) count as transferred
  on it (update_completed_and_requested_qty); ERPNext refuses more than was requested (Stock Settings →
  mr_qty_allowance), so hasr links at most what is still requested.
"""

import frappe
from frappe import _
from frappe.utils import flt


def transit_warehouse(company: str) -> str | None:
	"""The company's Default In-Transit Warehouse, else its only enabled Transit warehouse."""
	wh = frappe.get_cached_value("Company", company, "default_in_transit_warehouse")
	if wh:
		return wh
	found = frappe.get_all(
		"Warehouse",
		filters={"company": company, "warehouse_type": "Transit", "is_group": 0, "disabled": 0},
		pluck="name",
		limit=2,
	)
	return found[0] if len(found) == 1 else None


def is_transit(warehouse: str) -> bool:
	return frappe.db.get_value("Warehouse", warehouse, "warehouse_type") == "Transit"


def transfer_material_request(name: str) -> dict | None:
	"""A submitted, open Material Request of type Material Transfer, with what is still to be sent per row."""
	mr = frappe.db.get_value(
		"Material Request",
		name,
		["name", "company", "material_request_type", "docstatus", "status", "set_warehouse", "set_from_warehouse"],
		as_dict=True,
	)
	if not mr or mr.material_request_type != "Material Transfer" or mr.docstatus != 1:
		return None
	mr["items"] = frappe.get_all(
		"Material Request Item",
		filters={"parent": name},
		fields=["name", "item_code", "item_name", "stock_uom", "stock_qty", "ordered_qty", "warehouse", "from_warehouse"],
		order_by="idx asc",
	)
	for row in mr["items"]:
		row["left"] = max(flt(row.stock_qty) - flt(row.ordered_qty), 0.0)
	return mr


def open_transfer_requests(warehouses: list[str] | None, limit=30) -> list[dict]:
	"""Material Requests of type Material Transfer still to be sent, from these warehouses (all when None)."""
	conditions = ""
	values = {}
	if warehouses is not None:
		conditions = "and coalesce(nullif(mr.set_from_warehouse, ''), mri.from_warehouse) in %(warehouses)s"
		values["warehouses"] = tuple(warehouses) or ("",)
	return frappe.db.sql(
		f"""select mr.name, mr.transaction_date, mr.schedule_date,
			coalesce(nullif(mr.set_from_warehouse, ''), max(mri.from_warehouse)) as from_warehouse,
			coalesce(nullif(mr.set_warehouse, ''), max(mri.warehouse)) as to_warehouse,
			count(mri.name) as item_count
		from `tabMaterial Request` mr join `tabMaterial Request Item` mri on mri.parent = mr.name
		where mr.docstatus = 1 and mr.material_request_type = 'Material Transfer'
			and mr.status not in ('Stopped', 'Cancelled', 'Transferred') and mr.per_ordered < 100
			and mri.stock_qty > mri.ordered_qty {conditions}
		group by mr.name order by mr.schedule_date asc, mr.name asc limit {int(limit)}""",
		values,
		as_dict=True,
	)


def requested_left(mr_items: list[str]) -> dict[str, float]:
	"""What is still requested on Material Request rows, now (other entries may have sent part of it)."""
	if not mr_items:
		return {}
	return {
		r.name: max(flt(r.stock_qty) - flt(r.ordered_qty), 0.0)
		for r in frappe.get_all(
			"Material Request Item", filters={"name": ["in", mr_items]}, fields=["name", "stock_qty", "ordered_qty"]
		)
	}


def create_transfer_entry(company, rows, remarks=None, add_to_transit=0, outgoing_stock_entry=None):
	"""Insert and submit a Material Transfer Stock Entry; returns it with its rows in the order of `rows`.

	rows: [{"item_code", "qty" (stock units), "s_warehouse", "t_warehouse", "batch_no"?, "material_request"?,
	"material_request_item"?, "against_stock_entry"?, "ste_detail"?}]. Saved with ignore_permissions: hasr has
	checked the approver's role, warehouses and Stock Entry permission; a warehouse User Permission must not stop
	the in-transit or the other branch's warehouse that the approver does not work in.
	"""
	se = frappe.new_doc("Stock Entry")
	se.stock_entry_type = "Material Transfer"
	se.purpose = "Material Transfer"
	se.company = company
	se.add_to_transit = 1 if add_to_transit else 0
	se.outgoing_stock_entry = outgoing_stock_entry
	se.remarks = remarks
	for r in rows:
		stock_uom = frappe.get_cached_value("Item", r["item_code"], "stock_uom")
		row = {
			"item_code": r["item_code"],
			"qty": flt(r["qty"]),
			"uom": stock_uom,
			"stock_uom": stock_uom,
			"conversion_factor": 1,
			"transfer_qty": flt(r["qty"]),
			"s_warehouse": r["s_warehouse"],
			"t_warehouse": r["t_warehouse"],
		}
		for key in ("material_request", "material_request_item", "against_stock_entry", "ste_detail"):
			if r.get(key):
				row[key] = r[key]
		if r.get("batch_no"):
			row.update(batch_no=r["batch_no"], use_serial_batch_fields=1)
		se.append("items", row)
	se.flags.ignore_permissions = True
	se.insert()
	se.submit()
	return se


def outgoing_rows(stock_entry: str, names: list[str]) -> list[dict]:
	"""Rows of an entry into transit, in the order given, with what is still in transit of each."""
	if not names:
		return []
	rows = {
		r.name: r
		for r in frappe.get_all(
			"Stock Entry Detail",
			filters={"parent": stock_entry, "name": ["in", names]},
			fields=["name", "item_code", "batch_no", "transfer_qty", "transferred_qty", "t_warehouse"],
		)
	}
	out = []
	for name in names:
		r = rows.get(name)
		if r:
			r["left"] = max(flt(r.transfer_qty) - flt(r.transferred_qty), 0.0)
			out.append(r)
	return out


def add_comment(doctype, name, text):
	frappe.get_doc(doctype, name).add_comment("Comment", text)


def require_stock_entry_permission():
	if not (frappe.has_permission("Stock Entry", "create") and frappe.has_permission("Stock Entry", "submit")):
		frappe.throw(_("You need permission to create and submit Stock Entries."), frappe.PermissionError)
