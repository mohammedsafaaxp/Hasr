# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

"""One row per supplier for the shipments handed in during the period, worst score first."""

import frappe
from frappe import _

from hasr.api import dashboard as d
from hasr.api.dashboard_widgets import explain, report_filters


def execute(filters=None):
	rows = d.supplier_rows(report_filters(filters))
	for r in rows:
		r["rejected_by_reason"] = ", ".join(f"{_(k)}: {frappe.format(v, 'Float')}" for k, v in r["rejected_by_reason"].items())
	return columns(), rows, message(), chart(rows)


def columns():
	def col(fieldname, label, fieldtype="Int", width=110, **extra):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, **extra}

	return [
		col("supplier", _("Supplier"), "Link", 200, options="Supplier"),
		col("score", _("Score"), "Float", 90),
		col("shipments", _("Shipments"), width=95),
		col("fill_rate", _("Fill rate"), "Percent", 100),
		col("on_time_rate", _("On time"), "Percent", 100),
		col("rejected_pct", _("Rejected"), "Percent", 100),
		col("rejected_by_reason", _("Rejected by reason"), "Data", 180),
		col("over_receipts", _("Over-receipts")),
		col("mismatches", _("Does not match")),
		col("unknown_barcodes", _("Unknown barcodes")),
		col("not_on_order", _("Not on order")),
		col("missing_invoice_no", _("No invoice number")),
		col("sent_back", _("Sent back")),
		col("avg_hours_to_approve", _("Hours from start to approval"), "Float", 150),
	]


def message():
	return explain(
		_("One row per supplier, for the shipments handed in during the period. The worst score comes first."),
		[
			(_("Score"), _("0 to 100, higher is better: the mean of fill rate, on-time rate and the share not rejected, less 5 points for each problem report per shipment.")),
			(_("Fill rate"), _("Quantity paid for in these shipments (at most what was ordered) against the ordered quantity of the order lines they covered.")),
			(_("On time"), _("Orders whose first shipment started in the period on or before the order's required-by date.")),
			(_("Rejected"), _("Rejected quantity against the quantity received, and by reason.")),
			(_("Over-receipts"), _("Lines that went over what may be received.")),
			(_("Does not match"), _("Items the counter reported as different from the order.")),
			(_("Unknown barcodes"), _("Barcodes scanned that ERPNext does not know.")),
			(_("Not on order"), _("Items scanned that the order does not have.")),
			(_("No invoice number"), _("Shipments handed in without the supplier's invoice number.")),
			(_("Sent back"), _("Shipments an approver returned to the counter to be corrected.")),
			(_("Hours from start to approval"), _("Average time from starting to receive a shipment to its approval.")),
		],
	)


def chart(rows):
	scored = [r for r in rows if r["score"] is not None]
	if not scored:
		return None
	return {
		"data": {"labels": [r["supplier_name"] for r in scored], "datasets": [{"name": _("Score"), "values": [r["score"] for r in scored]}]},
		"type": "bar",
		"colors": ["#5e64ff"],
	}
