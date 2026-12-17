"""Whitelisted missing item report API: the phone (counters report) and the report's Desk form (supervisors)."""

import frappe

from hasr import missing
from hasr.activity import logged
from hasr.api import retry_on_conflict
from hasr.permissions import require_counter, require_supervisor


@frappe.whitelist(methods=["POST"])
@logged(
	"Count",
	doctype="Hasr Missing Report",
	reference=lambda result, kwargs: ("Hasr Missing Report", result["name"]),
)
@retry_on_conflict("Hasr Missing Report")
def report(item_code, warehouse, note=None):
	require_counter()
	return missing.report(item_code, warehouse, note)


@frappe.whitelist()
def my_reports():
	require_counter()
	return missing.my_reports()


@frappe.whitelist(methods=["POST"])
@logged("Count", doctype="Hasr Missing Report", arg="report")
@retry_on_conflict("Hasr Missing Report", arg="report")
def quick_count(report, counter):
	require_supervisor()
	return missing.quick_count(report, counter)


@frappe.whitelist(methods=["POST"])
@logged("Count", doctype="Hasr Missing Report", arg="report")
@retry_on_conflict("Hasr Missing Report", arg="report")
def dismiss(report, reason):
	require_supervisor()
	missing.dismiss(report, reason)
	return {"ok": True}
