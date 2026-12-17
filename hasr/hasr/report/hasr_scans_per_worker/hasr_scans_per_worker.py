# Copyright (c) 2026, hasr contributors
# License: GNU General Public License v3. See LICENSE

"""Scans per worker per working day, in receiving and counting."""

from frappe import _

from hasr.api import dashboard as d
from hasr.api.dashboard_widgets import explain, report_filters

LIMIT = 200


def execute(filters=None):
	f = report_filters(filters)
	rows = d.operations(f, limit=LIMIT)["workers"]
	return columns(), rows, message()


def columns():
	return [
		{"fieldname": "user", "label": _("User"), "fieldtype": "Link", "options": "User", "width": 220},
		{"fieldname": "full_name", "label": _("Worker"), "fieldtype": "Data", "width": 180},
		{"fieldname": "scans", "label": _("Scans"), "fieldtype": "Int", "width": 100},
		{"fieldname": "days", "label": _("Days"), "fieldtype": "Int", "width": 90},
		{"fieldname": "per_day", "label": _("Scans per day"), "fieldtype": "Float", "width": 120},
	]


def message():
	return explain(
		_("Scans per worker per working day, in receiving and counting, the most first. Compare workers doing the same work: a low number can mean slow work, or a lot of typing instead of scanning."),
		[
			(_("Scans"), _("Scans that were applied and not undone.")),
			(_("Days"), _("Days the worker scanned at least once.")),
			(_("Scans per day"), _("Scans divided by days.")),
		],
	)
