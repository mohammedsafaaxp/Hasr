"""What the Hasr Dashboard workspace's Number Cards and Dashboard Charts show.

Each card and chart is a standard record (hasr/hasr/number_card, hasr/hasr/dashboard_chart) of type Custom
that calls one method here. They reuse the figures of hasr.api.dashboard, so a card, a chart and the reports
always agree. The cards cover the last 30 days; a chart's filter button sets its own period, warehouse,
supplier and company. Warehouse User Permissions apply as everywhere in hasr.
"""

import frappe
from frappe import _

from hasr.api import dashboard as d

# ---------------------------------------------------------------- helpers


def _f(filters=None):
	"""The dashboard filters from a card's or chart's filters (a dict or its JSON)."""
	f = frappe.parse_json(filters) or {}
	return d._filters(f.get("from_date"), f.get("to_date"), f.get("warehouse"), f.get("supplier"), f.get("company"))


def _card(value, fieldtype="Int", **extra):
	"""A Number Card result; a figure with nothing to compute yet shows a dash."""
	if value is None:
		return "—"
	if fieldtype in ("Float", "Percent"):
		extra.setdefault("precision", 1)  # the figures are rounded to one decimal; Desk would show three
	return {"value": value, "fieldtype": fieldtype, **extra}


def _chart(labels, *datasets):
	return {"labels": labels, "datasets": [{"name": name, "values": values} for name, values in datasets]}


def _currency(f):
	company = f.company or frappe.defaults.get_user_default("Company")
	return frappe.get_cached_value("Company", company, "default_currency") if company else None


# ---------------------------------------------------------------- number cards: receiving


@frappe.whitelist()
def card_shipments(filters=None):
	return _card(d.receiving_kpis(_f(filters))["shipments"])


@frappe.whitelist()
def card_waiting_now(filters=None):
	return _card(d.receiving_kpis(_f(filters))["waiting_now"])


@frappe.whitelist()
def card_median_hours_to_approve(filters=None):
	return _card(d.receiving_kpis(_f(filters))["median_hours_to_approve"], "Float")


@frappe.whitelist()
def card_p90_hours_to_approve(filters=None):
	return _card(d.receiving_kpis(_f(filters))["p90_hours_to_approve"], "Float")


@frappe.whitelist()
def card_exact_lines_pct(filters=None):
	return _card(d.receiving_kpis(_f(filters))["exact_lines_pct"], "Percent")


@frappe.whitelist()
def card_sent_back_pct(filters=None):
	return _card(d.receiving_kpis(_f(filters))["sent_back_pct"], "Percent")


# ---------------------------------------------------------------- number cards: stock counts


@frappe.whitelist()
def card_counts(filters=None):
	return _card(d.counting_kpis(_f(filters))["counts"])


@frappe.whitelist()
def card_count_accuracy_pct(filters=None):
	return _card(d.counting_kpis(_f(filters))["accuracy_pct"], "Percent")


@frappe.whitelist()
def card_recount_pct(filters=None):
	return _card(d.counting_kpis(_f(filters))["recount_pct"], "Percent")


@frappe.whitelist()
def card_difference_value(filters=None):
	f = _f(filters)
	return _card(d.counting_kpis(f)["net_value"], "Currency", options=_currency(f))


# ---------------------------------------------------------------- charts: receiving
# A Dashboard Chart of type Custom calls its source's method with the chart's filters (and a few
# arguments hasr does not use: chart_name, timespan, ...).


@frappe.whitelist()
def chart_shipment_status(filters=None, **_kwargs):
	f = _f(filters)
	states = d.receiving_charts(f, d.supplier_rows(f))["states"]
	label = {"Open": _("Still being received")}
	return _chart([label.get(s["status"]) or _(s["status"]) for s in states], (_("Shipments"), [s["count"] for s in states]))


@frappe.whitelist()
def chart_approval_wait(filters=None, **_kwargs):
	f = _f(filters)
	wait = d.receiving_charts(f, [])["wait"]
	return _chart([_(w["label"]) for w in wait], (_("Shipments"), [w["count"] for w in wait]))


@frappe.whitelist()
def chart_line_outcomes(filters=None, **_kwargs):
	f = _f(filters)
	lo = d.receiving_charts(f, [])["line_outcomes"]
	rows = [
		(_("Exactly as ordered"), lo["exact"]),
		(_("Short"), lo["short"]),
		(_("Over"), lo["over"]),
		(_("With rejected goods"), lo["rejected"]),
		(_("With free goods"), lo["free"]),
	]
	return _chart([r[0] for r in rows], (_("Lines"), [r[1] for r in rows]))


@frappe.whitelist()
def chart_receiving_problems(filters=None, **_kwargs):
	f = _f(filters)
	p = d.receiving_charts(f, d.supplier_rows(f))["problems"]
	rows = [
		(_("Over-receipts"), p["over_receipts"]),
		(_("Does not match"), p["mismatches"]),
		(_("Unknown barcodes"), p["unknown_barcodes"]),
		(_("Not on order"), p["not_on_order"]),
		(_("No invoice number"), p["missing_invoice_no"]),
		(_("Sent back"), p["sent_back"]),
	]
	return _chart([r[0] for r in rows], (_("Reports"), [r[1] for r in rows]))


@frappe.whitelist()
def chart_rejected_by_reason(filters=None, **_kwargs):
	f = _f(filters)
	reasons = d.receiving_charts(f, d.supplier_rows(f))["rejected_by_reason"]
	return _chart([_(r["reason"]) for r in reasons], (_("Quantity"), [r["qty"] for r in reasons]))


@frappe.whitelist()
def chart_exact_lines_daily(filters=None, **_kwargs):
	"""Days without shipments are left out: a 0 there would read as a bad day."""
	f = _f(filters)
	series = d.daily_series(f)
	days = [(day, pct) for day, pct in zip(series["labels"], series["exact_pct"]) if pct is not None]
	return _chart([day for day, _pct in days], (_("Lines exactly as ordered") + " %", [pct for _day, pct in days]))


@frappe.whitelist()
def chart_shipments_and_scans_daily(filters=None, **_kwargs):
	f = _f(filters)
	series = d.daily_series(f)
	return _chart(series["labels"], (_("Shipments"), series["shipments"]), (_("Scans"), series["scans"]))


# ---------------------------------------------------------------- charts: stock counts


@frappe.whitelist()
def chart_count_accuracy_daily(filters=None, **_kwargs):
	daily = d.counting_charts(_f(filters))["daily"]
	return _chart([r["day"] for r in daily], (_("Accuracy") + " %", [r["accuracy_pct"] or 0 for r in daily]))


@frappe.whitelist()
def chart_accuracy_by_abc_class(filters=None, **_kwargs):
	classes = d.counting_charts(_f(filters))["by_class"]
	labels = [_("Class {0}").format(r["abc"]) if r["abc"] else _("No class") for r in classes]
	return _chart(labels, (_("Accuracy") + " %", [r["accuracy_pct"] or 0 for r in classes]))


@frappe.whitelist()
def chart_differences_by_reason(filters=None, **_kwargs):
	reasons = d.counting_charts(_f(filters))["by_reason"]
	labels = [_(r["reason"]) if r["reason"] else _("No reason") for r in reasons]
	return _chart(labels, (_("Value"), [r["value"] for r in reasons]))


@frappe.whitelist()
def chart_gains_and_losses_by_warehouse(filters=None, **_kwargs):
	rows = d.counting_charts(_f(filters))["by_warehouse"]
	return _chart(
		[r["warehouse"] for r in rows], (_("Gains"), [r["gain"] for r in rows]), (_("Losses"), [r["loss"] for r in rows])
	)


# ---------------------------------------------------------------- reports


def report_filters(filters):
	"""A report's filters as the dashboard's."""
	f = frappe._dict(filters or {})
	return d._filters(f.from_date, f.to_date, f.warehouse, f.supplier, f.company)


def explain(intro, columns):
	"""The message above a report: what it lists, then what each column means (all already translated)."""
	items = "".join(f"<li><b>{frappe.utils.escape_html(c)}</b>: {frappe.utils.escape_html(t)}</li>" for c, t in columns)
	return f'<div class="text-muted small"><p>{frappe.utils.escape_html(intro)}</p><ul>{items}</ul></div>'
