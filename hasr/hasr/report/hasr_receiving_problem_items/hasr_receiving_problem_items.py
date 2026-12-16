# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

"""The items whose lines were most often short, over or with rejected goods in the period's shipments."""

from frappe import _

from hasr.api import dashboard as d
from hasr.api.dashboard_widgets import explain, report_filters

LIMIT = 200


def execute(filters=None):
	f = report_filters(filters)
	rows = d.receiving_charts(f, [], limit=LIMIT)["problem_items"]
	return columns(), rows, message()


def columns():
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 160},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 200},
		{"fieldname": "lines", "label": _("Lines"), "fieldtype": "Int", "width": 90},
		{"fieldname": "short", "label": _("Short"), "fieldtype": "Int", "width": 90},
		{"fieldname": "over", "label": _("Over"), "fieldtype": "Int", "width": 90},
		{"fieldname": "rejected", "label": _("With rejected goods"), "fieldtype": "Int", "width": 140},
		{"fieldname": "rejected_pct", "label": _("Rejected"), "fieldtype": "Percent", "width": 100},
	]


def message():
	return explain(
		_("The items whose lines were most often short, over or with rejected goods in the period's shipments, the most problems first. Check their unit and barcode in ERPNext, and raise them with the supplier."),
		[
			(_("Lines"), _("Order lines of this item in the period's shipments.")),
			(_("Short"), _("Lines where less was paid for than was still expected.")),
			(_("Over"), _("Lines that went over what may be received.")),
			(_("With rejected goods"), _("Lines with goods rejected at the door.")),
			(_("Rejected"), _("Rejected quantity against the quantity received.")),
		],
	)
