# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

"""The items whose approved count differences were worth the most in the period, gains or losses."""

from frappe import _

from hasr.api import dashboard as d
from hasr.api.dashboard_widgets import explain, report_filters

LIMIT = 200


def execute(filters=None):
	f = report_filters(filters)
	rows = d.counting_charts(f, limit=LIMIT)["items"]
	return columns(), rows, message()


def columns():
	return [
		{"fieldname": "item_code", "label": _("Item"), "fieldtype": "Link", "options": "Item", "width": 160},
		{"fieldname": "item_name", "label": _("Item Name"), "fieldtype": "Data", "width": 200},
		{"fieldname": "counts", "label": _("Counts"), "fieldtype": "Int", "width": 90},
		{"fieldname": "qty", "label": _("Difference"), "fieldtype": "Float", "width": 110},
		{"fieldname": "value", "label": _("Value"), "fieldtype": "Currency", "width": 130},
	]


def message():
	return explain(
		_("The items whose approved count differences were worth the most in the period, gains or losses. Count these items more often, and check how they are received and picked."),
		[
			(_("Counts"), _("Approved counts in which the item had a difference.")),
			(_("Difference"), _("Counted less the system balance, in stock units: below zero is missing stock.")),
			(_("Value"), _("The difference at the valuation rate stored on the count line.")),
		],
	)
