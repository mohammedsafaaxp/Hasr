"""The weekly supplier scorecard by email (Hasr Settings → Weekly Supplier Scorecard).

The same figures as the dashboard's scorecard, for the 7 days that ended yesterday: one row per supplier,
worst score first, and the receiving totals above it. Sent every week by the scheduler, or at once with
"Send it now" in Hasr Settings.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, getdate, nowdate, validate_email_address

from hasr import activity

DAYS = 7


def recipients(settings=None) -> list[str]:
	settings = settings or frappe.get_cached_doc("Hasr Settings")
	out = []
	for line in (settings.scorecard_recipients or "").replace(",", "\n").splitlines():
		email = line.strip()
		if email and validate_email_address(email) and email not in out:
			out.append(email)
	return out


def build(to_date=None, company=None, warehouse=None) -> dict:
	"""Subject and HTML of the email, and the figures it was made from."""
	from hasr.api.dashboard import Filters, receiving_kpis, supplier_rows

	to_date = getdate(to_date or add_days(nowdate(), -1))
	f = Filters(add_days(to_date, -(DAYS - 1)), to_date, warehouse or None, None, company or None)
	rows = supplier_rows(f)
	kpis = receiving_kpis(f)
	period = _("{0} to {1}").format(frappe.format(f.from_date, "Date"), frappe.format(f.to_date, "Date"))
	subject = _("Supplier scorecard, {0}").format(period)
	return {
		"subject": subject,
		"message": render(rows, kpis, period, company, warehouse),
		"rows": rows,
		"kpis": kpis,
	}


def _cell(value, suffix=""):
	if value is None or value == "":
		return "–"
	if isinstance(value, float):
		value = frappe.format(value, "Float")
	return escape_html(f"{value}{suffix}")


def render(rows, kpis, period, company=None, warehouse=None) -> str:
	where = ", ".join(escape_html(x) for x in (company, warehouse) if x)
	head = [
		_("Supplier"),
		_("Score"),
		_("Shipments"),
		_("Fill rate"),
		_("On time"),
		_("Rejected"),
		_("Problem reports"),
		_("Sent back"),
	]
	th = "".join(
		f'<th style="text-align:start;padding:6px 8px;border-bottom:1px solid #ddd">{escape_html(h)}</th>'
		for h in head
	)
	body = []
	for r in rows:
		problems = r["over_receipts"] + r["mismatches"] + r["unknown_barcodes"] + r["not_on_order"]
		cells = [
			_cell(r["supplier_name"]),
			_cell(r["score"]),
			_cell(r["shipments"]),
			_cell(r["fill_rate"], "%"),
			_cell(r["on_time_rate"], "%"),
			_cell(r["rejected_pct"], "%"),
			_cell(problems),
			_cell(r["sent_back"]),
		]
		body.append(
			"<tr>"
			+ "".join(f'<td style="padding:6px 8px;border-bottom:1px solid #eee">{c}</td>' for c in cells)
			+ "</tr>"
		)
	if not body:
		body.append(
			f'<tr><td colspan="{len(head)}" style="padding:8px">{escape_html(_("No shipment was handed in this week."))}</td></tr>'
		)
	summary = _("{0} shipments handed in, {1} approved.").format(
		cint(kpis.get("shipments")), cint(kpis.get("approved"))
	)
	return f"""<div style="font-family:sans-serif;font-size:14px">
<p><b>{escape_html(_("Supplier scorecard"))}</b>, {escape_html(period)}{(" · " + where) if where else ""}</p>
<p>{escape_html(summary)} {escape_html(_("Worst score first. The score is the mean of fill rate, on-time rate and the share not rejected, less 5 points for each problem report per shipment."))}</p>
<table style="border-collapse:collapse">{"<tr>" + th + "</tr>"}{"".join(body)}</table>
<p style="color:#666">{escape_html(_("The Hasr Dashboard in Desk has the details. Change who gets this email in Hasr Settings."))}</p>
</div>"""


def send(to_date=None, now=False) -> dict:
	settings = frappe.get_cached_doc("Hasr Settings")
	to = recipients(settings)
	if not to:
		frappe.throw(_("Add at least one email address to Send It To in Hasr Settings."))
	mail = build(to_date, settings.scorecard_company, settings.scorecard_warehouse)
	frappe.sendmail(recipients=to, subject=mail["subject"], message=mail["message"], now=now)
	return {"recipients": to, "subject": mail["subject"], "suppliers": len(mail["rows"])}


def send_weekly():
	"""Scheduler (weekly): only when it is turned on in Hasr Settings."""
	settings = frappe.get_cached_doc("Hasr Settings")
	if not cint(settings.weekly_scorecard) or not recipients(settings):
		return
	try:
		result = send()
		activity.log("Scheduler", "send_weekly_scorecard", details=result)
	except Exception as e:
		frappe.log_error(title="hasr: weekly supplier scorecard")
		activity.log("Scheduler", "send_weekly_scorecard", status="Error", message=str(e)[:140])


@frappe.whitelist(methods=["POST"])
def send_now():
	"""Hasr Settings → Send it now (System Manager, who can open the settings)."""
	if "System Manager" not in frappe.get_roles():
		frappe.throw(_("Only a System Manager can send the scorecard."), frappe.PermissionError)
	result = send(now=True)
	activity.log("Scheduler", "send_scorecard_now", details=result)
	return result
