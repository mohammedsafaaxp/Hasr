"""Item locations: the shelf, rack or bin an item sits on in a warehouse (Hasr Item Location).

One location per item and warehouse, written as the warehouse labels it (A-03-2). The phone shows it when
receiving and counting, counts list their items in shelf order, and a count can cover a part of the warehouse
by the start of the location (every item on A-03).
"""

import re

import frappe

LOCATION = "Hasr Item Location"
_SPACES = re.compile(r"\s+")


def clean_location(value) -> str:
	"""Upper case, single spaces, no spaces around the separators: "a - 03 -2" is "A-03-2"."""
	text = _SPACES.sub(" ", str(value or "")).strip().upper()
	return re.sub(r"\s*([-/.])\s*", r"\1", text)


def locations_for(item_codes, warehouse) -> dict[str, str]:
	"""{item_code: location} in one warehouse; items without a location are left out."""
	codes = list(dict.fromkeys(filter(None, item_codes or [])))
	if not codes or not warehouse:
		return {}
	rows = frappe.get_all(
		LOCATION,
		filters={"warehouse": warehouse, "item_code": ["in", codes]},
		fields=["item_code", "location"],
	)
	return {r.item_code: r.location for r in rows}


def locations_by_warehouse(pairs) -> dict[tuple[str, str], str]:
	"""{(item_code, warehouse): location} for a set of (item_code, warehouse) pairs, in one query."""
	pairs = {(i, w) for i, w in pairs if i and w}
	if not pairs:
		return {}
	rows = frappe.get_all(
		LOCATION,
		filters={
			"item_code": ["in", list({i for i, _ in pairs})],
			"warehouse": ["in", list({w for _, w in pairs})],
		},
		fields=["item_code", "warehouse", "location"],
	)
	return {(r.item_code, r.warehouse): r.location for r in rows if (r.item_code, r.warehouse) in pairs}


def items_at(warehouse, prefix) -> list[str]:
	"""Items whose location in this warehouse starts with `prefix` (A-03 finds A-03-1, A-03-2 …), in shelf order."""
	prefix = clean_location(prefix)
	if not prefix:
		return []
	rows = frappe.get_all(
		LOCATION,
		filters={"warehouse": warehouse, "location": ["like", f"{_escape_like(prefix)}%"]},
		fields=["item_code", "location"],
	)
	return [r.item_code for r in sorted(rows, key=lambda r: sort_key(r.location))]


def item_locations(item_code, warehouses=None) -> list[dict]:
	"""Every location of an item, for the item card; `warehouses` limits them (None: all)."""
	filters = {"item_code": item_code}
	if warehouses is not None:
		filters["warehouse"] = ["in", list(warehouses) or [""]]
	rows = frappe.get_all(LOCATION, filters=filters, fields=["warehouse", "location"])
	for r in rows:
		r.warehouse_name = frappe.get_cached_value("Warehouse", r.warehouse, "warehouse_name") or r.warehouse
	return sorted(rows, key=lambda r: (r.warehouse_name, sort_key(r.location)))


def sort_key(location):
	"""Shelf order: A-2 before A-10, items without a location last."""
	if not location:
		return (1, ())
	return (0, tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"[-/. ]", location)))


def _escape_like(text: str) -> str:
	return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
