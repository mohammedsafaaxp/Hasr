"""Read-only figures for managers: the supplier scorecard and the receiving, counting and operations KPIs.

Every figure is one SQL aggregate (no loop over the rows of a large table) and follows the same filters: a
date range, a warehouse, a supplier and a company. Warehouse User Permissions apply as everywhere in hasr: a
user restricted to some warehouses only sees shipments, lines, counts and scans of those warehouses. The
definitions are written out in docs/FEATURES.md ("Dashboard").
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

from hasr.permissions import get_allowed_warehouses, has_any_role

DASHBOARD_ROLES = ("Hasr Supervisor", "Stock Manager", "System Manager")
SESSION = "Hasr Receiving Session"
COUNT = "Hasr Count Session"
# shipments the counter has handed in: waiting, approved, or sent back to be corrected
FINISHED = ("Pending Approval", "Approved", "Sent Back")
APPROVE_ACTIONS = ("approve", "quick_approve")
MAX_DAYS = 366
EPS = 1e-9
TOP = 10


def require_dashboard():
	if not has_any_role(DASHBOARD_ROLES):
		frappe.throw(_("Only a Hasr Supervisor or a Stock Manager can see the dashboard."), frappe.PermissionError)


class Filters:
	"""The page filters as SQL conditions, with the user's warehouse restriction always added."""

	def __init__(self, from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
		self.to_date = getdate(to_date or nowdate())
		self.from_date = getdate(from_date or add_days(self.to_date, -29))
		if self.from_date > self.to_date:
			frappe.throw(_("The start date is after the end date."))
		if (self.to_date - self.from_date).days >= MAX_DAYS:
			frappe.throw(_("Choose a period of at most {0} days.").format(MAX_DAYS))
		self.warehouse = warehouse or None
		self.supplier = supplier or None
		self.company = company or None
		self.allowed = get_allowed_warehouses()
		if self.warehouse and self.allowed is not None and self.warehouse not in self.allowed:
			frappe.throw(_("You do not have access to this warehouse."), frappe.PermissionError)
		self.values = {
			"from_dt": f"{self.from_date} 00:00:00",
			"to_dt": f"{add_days(self.to_date, 1)} 00:00:00",
			"warehouse": self.warehouse,
			"supplier": self.supplier,
			"company": self.company,
			"allowed": tuple(self.allowed or ()) or ("",),
			"finished": FINISHED,
			"approve_actions": APPROVE_ACTIONS,
		}

	def as_dict(self):
		return {
			"from_date": str(self.from_date),
			"to_date": str(self.to_date),
			"warehouse": self.warehouse,
			"supplier": self.supplier,
			"company": self.company,
			"restricted": self.allowed is not None,
		}

	# receiving -------------------------------------------------------------------------------------------

	def session(self, s="s", dated=True):
		"""Shipments handed in during the period (or now, when `dated` is False) that the filters let through."""
		conds = [f"{s}.status in %(finished)s"] if dated else []
		if dated:
			conds.append(f"{s}.finished_at >= %(from_dt)s and {s}.finished_at < %(to_dt)s")
		if self.supplier:
			conds.append(f"{s}.supplier = %(supplier)s")
		if self.company:
			conds.append(f"{s}.company = %(company)s")
		for key, op in (("warehouse", "= %(warehouse)s"), ("allowed", "in %(allowed)s")):
			if (key == "warehouse" and self.warehouse) or (key == "allowed" and self.allowed is not None):
				# a shipment belongs to every warehouse one of its lines goes to
				conds.append(
					f"""({s}.warehouse {op} or exists (select 1 from `tabHasr Receiving Line` wl
					where wl.parent = {s}.name and wl.parenttype = '{SESSION}' and wl.warehouse {op}))"""
				)
		return " and ".join(conds) or "1=1"

	def line(self, l="l"):
		"""Lines of those shipments that go to a warehouse the filters let through."""
		conds = []
		if self.warehouse:
			conds.append(f"{l}.warehouse = %(warehouse)s")
		if self.allowed is not None:
			conds.append(f"{l}.warehouse in %(allowed)s")
		return " and ".join(conds) or "1=1"

	# counting --------------------------------------------------------------------------------------------

	def count(self, c="c"):
		conds = [f"{c}.status = 'Approved'", f"{c}.approved_at >= %(from_dt)s and {c}.approved_at < %(to_dt)s"]
		if self.company:
			conds.append(f"{c}.company = %(company)s")
		if self.warehouse:
			conds.append(f"{c}.warehouse = %(warehouse)s")
		if self.allowed is not None:
			conds.append(f"{c}.warehouse in %(allowed)s")
		return " and ".join(conds)

	# scans and the activity log: receiving or count session, whichever the row belongs to -----------------

	def joined(self, rs="rs", cs="cs", extra_warehouse=None):
		conds = []
		warehouse = f"coalesce({extra_warehouse + ', ' if extra_warehouse else ''}{rs}.warehouse, {cs}.warehouse)"
		if self.supplier:
			conds.append(f"{rs}.supplier = %(supplier)s")
		if self.company:
			conds.append(f"coalesce({rs}.company, {cs}.company) = %(company)s")
		if self.warehouse:
			conds.append(f"{warehouse} = %(warehouse)s")
		if self.allowed is not None:
			conds.append(f"{warehouse} in %(allowed)s")
		return " and ".join(conds) or "1=1"


def _filters(from_date=None, to_date=None, warehouse=None, supplier=None, company=None) -> Filters:
	require_dashboard()
	return Filters(from_date, to_date, warehouse, supplier, company)


def _sql(query, f: Filters):
	return frappe.db.sql(query, f.values, as_dict=True)


def _pct(part, whole):
	return round(flt(part) * 100.0 / flt(whole), 1) if flt(whole) else None


def _hours(seconds):
	return round(flt(seconds) / 3600.0, 1) if seconds is not None else None


def _approved_at(s="s"):
	"""When the shipment was approved: the approve call in the activity log (the session keeps no time)."""
	return f"""(select min(a.creation) from `tabHasr Activity Log` a where a.reference_doctype = '{SESSION}'
		and a.reference_name = {s}.name and a.action in %(approve_actions)s and a.status = 'Done')"""


def _sent_back(s="s"):
	return f"""exists (select 1 from `tabHasr Activity Log` b where b.reference_doctype = '{SESSION}'
		and b.reference_name = {s}.name and b.action = 'send_back' and b.status = 'Done')"""


def _exact(l="l"):
	"""A line received exactly as still expected: no over-receipt, nothing free, nothing rejected."""
	return f"""(coalesce({l}.over_allowance_state, 'OK') in ('', 'OK')
		and abs({l}.received_qty - {l}.free_qty - {l}.pending_qty) < 0.000001
		and {l}.free_qty = 0 and {l}.rejected_qty = 0)"""


# ---------------------------------------------------------------- supplier scorecard


def supplier_rows(f: Filters) -> list[dict]:
	sessions = _sql(
		f"""select s.supplier, count(*) as shipments,
			sum(coalesce(s.supplier_invoice_no, '') = '') as missing_invoice,
			sum(s.status = 'Sent Back' or {_sent_back()}) as sent_back,
			avg(case when s.status = 'Approved' then timestampdiff(second, s.started_at, {_approved_at()}) end)
				as start_to_approve
		from `tab{SESSION}` s where {f.session()} group by s.supplier""",
		f,
	)
	lines = _sql(
		f"""select s.supplier, count(*) as line_count, sum(l.received_qty) as received, sum(l.rejected_qty) as rejected,
			sum(coalesce(l.over_allowance_state, 'OK') not in ('', 'OK')) as over_lines,
			sum({_exact()}) as exact_lines
		from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
		where {f.session()} and {f.line()} group by s.supplier""",
		f,
	)
	reasons = _sql(
		f"""select s.supplier, coalesce(nullif(l.rejected_reason, ''), 'Other') as reason,
			sum(l.rejected_qty) as qty
		from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
		where {f.session()} and {f.line()} and l.rejected_qty > 0 group by s.supplier, reason""",
		f,
	)
	# fill rate: per order line, what was paid for (capped at what was ordered) against what was ordered
	fill = _sql(
		f"""select x.supplier, sum(least(x.paid, x.ordered)) as filled, sum(x.ordered) as ordered from (
			select s.supplier, s.purchase_order, l.po_item, sum(l.received_qty - l.free_qty) as paid,
				max(l.ordered_qty) as ordered
			from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
			where {f.session()} and {f.line()} group by s.supplier, s.purchase_order, l.po_item
		) x group by x.supplier""",
		f,
	)
	# on time: orders whose first shipment (ever) started in the period, on or before the required-by date
	on_time = _sql(
		f"""select po.supplier, count(*) as orders, sum(date(x.first_start) <= po.schedule_date) as on_time
		from (
			select s2.purchase_order, min(s2.started_at) as first_start from `tab{SESSION}` s2
			where s2.status != 'Cancelled' and s2.purchase_order in (
				select s.purchase_order from `tab{SESSION}` s where {f.session()})
			group by s2.purchase_order
		) x join `tabPurchase Order` po on po.name = x.purchase_order
		where x.first_start >= %(from_dt)s and x.first_start < %(to_dt)s
		group by po.supplier""",
		f,
	)
	reports = _sql(
		f"""select s.supplier, 'mismatch' as kind, count(*) as n from `tabHasr Item Mismatch` m
			join `tab{SESSION}` s on s.name = m.session and m.session_doctype = '{SESSION}'
			where {f.session()} group by s.supplier
		union all
		select s.supplier, u.kind, count(*) as n from `tabHasr Unknown Barcode` u
			join `tab{SESSION}` s on s.name = u.session and u.session_doctype = '{SESSION}'
			where {f.session()} group by s.supplier, u.kind""",
		f,
	)
	names = dict(
		frappe.db.sql(
			"select name, supplier_name from `tabSupplier` where name in %(s)s",
			{"s": tuple(r.supplier for r in sessions) or ("",)},
		)
	)

	def by_supplier(rows):
		return {r.supplier: r for r in rows}

	lines, fill, on_time = by_supplier(lines), by_supplier(fill), by_supplier(on_time)
	out = []
	for s in sessions:  # one row per supplier, not per shipment
		ln = lines.get(s.supplier) or frappe._dict()
		fl = fill.get(s.supplier) or frappe._dict()
		ot = on_time.get(s.supplier) or frappe._dict()
		row = {
			"supplier": s.supplier,
			"supplier_name": names.get(s.supplier) or s.supplier,
			"shipments": cint(s.shipments),
			"fill_rate": _pct(fl.get("filled"), fl.get("ordered")),
			"orders": cint(ot.get("orders")),
			"on_time_rate": _pct(ot.get("on_time"), ot.get("orders")),
			"received_qty": flt(ln.get("received")),
			"rejected_qty": flt(ln.get("rejected")),
			"rejected_pct": _pct(ln.get("rejected"), ln.get("received")) if flt(ln.get("received")) else None,
			"rejected_by_reason": {
				r.reason: flt(r.qty) for r in reasons if r.supplier == s.supplier
			},
			"over_receipts": cint(ln.get("over_lines")),
			"mismatches": sum(cint(r.n) for r in reports if r.supplier == s.supplier and r.kind == "mismatch"),
			"unknown_barcodes": sum(cint(r.n) for r in reports if r.supplier == s.supplier and r.kind == "Unknown barcode"),
			"not_on_order": sum(cint(r.n) for r in reports if r.supplier == s.supplier and r.kind == "Not on order"),
			"missing_invoice_no": cint(s.missing_invoice),
			"sent_back": cint(s.sent_back),
			"avg_hours_to_approve": _hours(s.start_to_approve),
		}
		row["score"] = score(row)
		out.append(row)
	out.sort(key=lambda r: (r["score"] if r["score"] is not None else 101, r["supplier"]))
	return out


def score(row):
	"""0-100, higher is better: the mean of fill rate, on-time rate and the share not rejected, less 5 points
	for each problem report (over-receipt, mismatch, unknown or unexpected item) per shipment."""
	parts = [p for p in (row["fill_rate"], row["on_time_rate"]) if p is not None]
	if row["rejected_pct"] is not None:
		parts.append(100 - row["rejected_pct"])
	if not parts:
		return None
	problems = row["over_receipts"] + row["mismatches"] + row["unknown_barcodes"] + row["not_on_order"]
	penalty = 5.0 * problems / row["shipments"] if row["shipments"] else 0
	return round(max(sum(parts) / len(parts) - penalty, 0), 1)


# ---------------------------------------------------------------- receiving, counting, operations


def receiving_kpis(f: Filters) -> dict:
	s = _sql(
		f"""select count(*) as shipments, sum(s.status = 'Approved') as approved,
			sum(s.status = 'Sent Back' or {_sent_back()}) as sent_back
		from `tab{SESSION}` s where {f.session()}""",
		f,
	)[0]
	lines = _sql(
		f"""select count(*) as line_count, sum({_exact()}) as exact_lines
		from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
		where {f.session()} and {f.line()} and (l.pending_qty > 0 or l.received_qty > 0)""",
		f,
	)[0]
	waiting = _sql(
		f"select count(*) as n from `tab{SESSION}` s where s.status = 'Pending Approval' and {f.session(dated=False)}",
		f,
	)[0].n
	# waiting time from handing in to approval; percentiles computed by the database
	times = _sql(
		f"""select distinct
			percentile_cont(0.5) within group (order by x.d) over () as median,
			percentile_cont(0.9) within group (order by x.d) over () as p90
		from (select timestampdiff(second, s.finished_at, {_approved_at()}) as d from `tab{SESSION}` s
			where {f.session()} and s.status = 'Approved') x where x.d is not null""",
		f,
	)
	t = times[0] if times else frappe._dict()
	return {
		"shipments": cint(s.shipments),
		"approved": cint(s.approved),
		"waiting_now": cint(waiting),
		"median_hours_to_approve": _hours(t.get("median")),
		"p90_hours_to_approve": _hours(t.get("p90")),
		"lines": cint(lines.line_count),
		"exact_lines": cint(lines.exact_lines),
		"exact_lines_pct": _pct(lines.exact_lines, lines.line_count),
		"sent_back": cint(s.sent_back),
		"sent_back_pct": _pct(s.sent_back, s.shipments),
	}


def counting_kpis(f: Filters) -> dict:
	r = _sql(
		f"""select count(distinct c.name) as counts, count(l.name) as line_count,
			sum(abs(l.variance_qty) < 0.000001) as exact_lines, sum(l.within_tolerance) as within_tolerance,
			sum(l.needs_recount) as recount_lines,
			count(distinct case when l.needs_recount = 1 then c.name end) as recounted_counts,
			sum(case when l.variance_value > 0 then l.variance_value else 0 end) as gain_value,
			sum(case when l.variance_value < 0 then l.variance_value else 0 end) as loss_value
		from `tab{COUNT}` c left join `tabHasr Count Line` l on l.parent = c.name and l.parenttype = '{COUNT}'
			and (l.counted = 1 or l.recounted = 1 or l.system_qty != 0)
		where {f.count()}""",
		f,
	)[0]
	return {
		"counts": cint(r.counts),
		"lines": cint(r.line_count),
		"exact_lines": cint(r.exact_lines),
		"accuracy_pct": _pct(r.exact_lines, r.line_count),
		"within_tolerance_pct": _pct(r.within_tolerance, r.line_count),
		"recount_lines": cint(r.recount_lines),
		"recount_pct": _pct(r.recount_lines, r.line_count),
		"recounted_counts": cint(r.recounted_counts),
		"gain_value": flt(r.gain_value),
		"loss_value": flt(r.loss_value),
		"net_value": flt(r.gain_value) + flt(r.loss_value),
	}


SCAN_JOIN = f"""from `tabHasr Scan` sc
	left join `tab{SESSION}` rs on sc.session_doctype = '{SESSION}' and rs.name = sc.session
	left join `tab{COUNT}` cs on sc.session_doctype = '{COUNT}' and cs.name = sc.session"""


def operations(f: Filters, limit=TOP) -> dict:
	scan_where = f"""sc.status = 'Applied' and sc.undone = 0 and sc.scanned_at >= %(from_dt)s
		and sc.scanned_at < %(to_dt)s and {f.joined()}"""
	workers = _sql(
		f"""select sc.user, coalesce(u.full_name, sc.user) as full_name, count(*) as scans,
			count(distinct date(sc.scanned_at)) as days, count(*) / count(distinct date(sc.scanned_at)) as per_day
		{SCAN_JOIN} left join `tabUser` u on u.name = sc.user
		where {scan_where} group by sc.user, u.full_name order by per_day desc, scans desc, sc.user limit {cint(limit)}""",
		f,
	)
	refused = _sql(
		f"""select al.area, al.action, al.status, count(*) as calls, max(al.creation) as last_at
		from `tabHasr Activity Log` al
		left join `tab{SESSION}` rs on al.reference_doctype = '{SESSION}' and rs.name = al.reference_name
		left join `tab{COUNT}` cs on al.reference_doctype = '{COUNT}' and cs.name = al.reference_name
		where al.status in ('Refused', 'Error') and al.creation >= %(from_dt)s and al.creation < %(to_dt)s
			and {f.joined(extra_warehouse='al.warehouse')}
		group by al.area, al.action, al.status order by calls desc, al.action limit 20""",
		f,
	)
	return {
		"workers": [
			{
				"user": w.user,
				"full_name": w.full_name,
				"scans": cint(w.scans),
				"days": cint(w.days),
				"per_day": round(flt(w.per_day), 1),
			}
			for w in workers
		],
		"refused": [
			{"area": r.area, "action": r.action, "status": r.status, "calls": cint(r.calls), "last_at": r.last_at}
			for r in refused
		],
	}


def daily_series(f: Filters) -> dict:
	shipments = dict(
		frappe.db.sql(
			f"""select date(s.finished_at), count(*) from `tab{SESSION}` s where {f.session()}
			group by date(s.finished_at)""",
			f.values,
		)
	)
	scans = dict(
		frappe.db.sql(
			f"""select date(sc.scanned_at), count(*) {SCAN_JOIN}
			where sc.status = 'Applied' and sc.undone = 0 and sc.scanned_at >= %(from_dt)s
				and sc.scanned_at < %(to_dt)s and {f.joined()}
			group by date(sc.scanned_at)""",
			f.values,
		)
	)
	exact = {
		r.day: _pct(r.exact_lines, r.line_count)
		for r in _sql(
			f"""select date(s.finished_at) as day, count(*) as line_count, sum({_exact()}) as exact_lines
			from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
			where {f.session()} and {f.line()} and (l.pending_qty > 0 or l.received_qty > 0)
			group by date(s.finished_at)""",
			f,
		)
	}
	days = [add_days(f.from_date, i) for i in range((f.to_date - f.from_date).days + 1)]
	return {
		"exact_pct": [exact.get(getdate(d)) for d in days],
		"labels": [str(d) for d in days],
		"shipments": [cint(shipments.get(getdate(d))) for d in days],
		"scans": [cint(scans.get(getdate(d))) for d in days],
	}


# ---------------------------------------------------------------- charts

COUNTED = "(l.counted = 1 or l.recounted = 1 or l.system_qty != 0)"
# waiting from hand-in to approval, in seconds: under 1 h, 1-4 h, 4-24 h, 1-3 days, over 3 days
WAIT_BUCKETS = (("Under 1 hour", 0, 3600), ("1 to 4 hours", 3600, 14400), ("4 to 24 hours", 14400, 86400),
	("1 to 3 days", 86400, 259200), ("Over 3 days", 259200, None))
SHIPMENT_STATES = ("Open", "Pending Approval", "Sent Back", "Approved")


def _short(l="l"):
	"""Less was paid for than was still expected."""
	return f"(({l}.received_qty - {l}.free_qty) < {l}.pending_qty - 0.000001)"


def _over(l="l"):
	return f"(coalesce({l}.over_allowance_state, 'OK') not in ('', 'OK'))"


def receiving_charts(f: Filters, suppliers: list[dict], limit=TOP) -> dict:
	states = dict(
		frappe.db.sql(f"select s.status, count(*) from `tab{SESSION}` s where {f.session()} group by s.status", f.values)
	)
	states["Open"] = cint(
		_sql(f"select count(*) as n from `tab{SESSION}` s where s.status = 'Open' and {f.session(dated=False)}", f)[0].n
	)
	buckets = ", ".join(
		f"sum(x.d >= {lo}{f' and x.d < {hi}' if hi else ''}) as b{i}" for i, (_label, lo, hi) in enumerate(WAIT_BUCKETS)
	)
	wait = _sql(
		f"""select {buckets} from (select timestampdiff(second, s.finished_at, {_approved_at()}) as d
			from `tab{SESSION}` s where {f.session()} and s.status = 'Approved') x where x.d is not null""",
		f,
	)[0]
	lines = _sql(
		f"""select count(*) as line_count, sum({_exact()}) as exact_lines, sum({_short()}) as short_lines,
			sum({_over()}) as over_lines, sum(l.rejected_qty > 0) as rejected_lines, sum(l.free_qty > 0) as free_lines
		from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
		where {f.session()} and {f.line()} and (l.pending_qty > 0 or l.received_qty > 0)""",
		f,
	)[0]
	items = _sql(
		f"""select l.item_code, max(l.item_name) as item_name, count(*) as line_count,
			sum({_short()}) as short_lines, sum({_over()}) as over_lines, sum(l.rejected_qty > 0) as rejected_lines,
			sum(l.rejected_qty) as rejected_qty, sum(l.received_qty) as received_qty
		from `tab{SESSION}` s join `tabHasr Receiving Line` l on l.parent = s.name and l.parenttype = '{SESSION}'
		where {f.session()} and {f.line()} and (l.pending_qty > 0 or l.received_qty > 0)
		group by l.item_code
		having sum({_short()}) + sum({_over()}) + sum(l.rejected_qty > 0) > 0
		order by sum({_short()}) + sum({_over()}) + sum(l.rejected_qty > 0) desc, l.item_code limit {cint(limit)}""",
		f,
	)
	reasons = {}
	for row in suppliers:
		for reason, qty in row["rejected_by_reason"].items():
			reasons[reason] = reasons.get(reason, 0) + qty
	total = lambda key: sum(cint(r[key]) for r in suppliers)  # noqa: E731
	return {
		"states": [{"status": k, "count": cint(states.get(k))} for k in SHIPMENT_STATES],
		"wait": [{"label": label, "count": cint(wait.get(f"b{i}"))} for i, (label, _lo, _hi) in enumerate(WAIT_BUCKETS)],
		"line_outcomes": {
			"lines": cint(lines.line_count),
			"exact": cint(lines.exact_lines),
			"short": cint(lines.short_lines),
			"over": cint(lines.over_lines),
			"rejected": cint(lines.rejected_lines),
			"free": cint(lines.free_lines),
		},
		"problems": {
			"over_receipts": total("over_receipts"),
			"mismatches": total("mismatches"),
			"unknown_barcodes": total("unknown_barcodes"),
			"not_on_order": total("not_on_order"),
			"missing_invoice_no": total("missing_invoice_no"),
			"sent_back": total("sent_back"),
		},
		"rejected_by_reason": [{"reason": k, "qty": flt(v)} for k, v in sorted(reasons.items(), key=lambda x: -x[1])],
		"problem_items": [
			{
				"item_code": r.item_code,
				"item_name": r.item_name,
				"lines": cint(r.line_count),
				"short": cint(r.short_lines),
				"over": cint(r.over_lines),
				"rejected": cint(r.rejected_lines),
				"rejected_pct": _pct(r.rejected_qty, r.received_qty),
			}
			for r in items
		],
	}


def counting_charts(f: Filters, limit=TOP) -> dict:
	join = f"""from `tab{COUNT}` c join `tabHasr Count Line` l on l.parent = c.name and l.parenttype = '{COUNT}'
		and {COUNTED} where {f.count()}"""
	daily = _sql(
		f"""select date(c.approved_at) as day, count(*) as line_count, sum(abs(l.variance_qty) < 0.000001) as exact_lines
		{join} group by date(c.approved_at) order by day""",
		f,
	)
	classes = _sql(
		f"""select coalesce(nullif(l.abc_class, ''), '') as abc, count(*) as line_count,
			sum(abs(l.variance_qty) < 0.000001) as exact_lines
		{join} group by abc order by abc = '', abc""",
		f,
	)
	reasons = _sql(
		f"""select coalesce(nullif(l.reason, ''), '') as reason, count(*) as line_count, sum(l.variance_value) as value
		{join} and abs(l.variance_qty) >= 0.000001 group by reason order by sum(l.variance_value)""",
		f,
	)
	warehouses = _sql(
		f"""select c.warehouse, sum(case when l.variance_value > 0 then l.variance_value else 0 end) as gain,
			sum(case when l.variance_value < 0 then l.variance_value else 0 end) as loss
		{join} group by c.warehouse order by loss, c.warehouse limit {TOP}""",
		f,
	)
	items = _sql(
		f"""select l.item_code, max(l.item_name) as item_name, count(distinct c.name) as counts,
			sum(l.variance_qty) as qty, sum(l.variance_value) as value
		{join} and abs(l.variance_qty) >= 0.000001
		group by l.item_code order by sum(abs(l.variance_value)) desc, l.item_code limit {cint(limit)}""",
		f,
	)
	return {
		"daily": [
			{"day": str(r.day), "lines": cint(r.line_count), "accuracy_pct": _pct(r.exact_lines, r.line_count)}
			for r in daily
		],
		"by_class": [
			{"abc": r.abc, "lines": cint(r.line_count), "accuracy_pct": _pct(r.exact_lines, r.line_count)}
			for r in classes
		],
		"by_reason": [{"reason": r.reason, "lines": cint(r.line_count), "value": flt(r.value)} for r in reasons],
		"by_warehouse": [{"warehouse": r.warehouse, "gain": flt(r.gain), "loss": flt(r.loss)} for r in warehouses],
		"items": [
			{
				"item_code": r.item_code,
				"item_name": r.item_name,
				"counts": cint(r.counts),
				"qty": flt(r.qty),
				"value": flt(r.value),
			}
			for r in items
		],
	}


# ---------------------------------------------------------------- whitelisted, read only


@frappe.whitelist(methods=["GET"])
def get_dashboard(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	"""Everything the dashboard page shows, in one call."""
	f = _filters(from_date, to_date, warehouse, supplier, company)
	suppliers = supplier_rows(f)
	return {
		"filters": f.as_dict(),
		"suppliers": suppliers,
		"receiving_charts": receiving_charts(f, suppliers),
		"counting_charts": counting_charts(f),
		"receiving": receiving_kpis(f),
		"counting": counting_kpis(f),
		"operations": operations(f),
		"series": daily_series(f),
	}


@frappe.whitelist(methods=["GET"])
def get_supplier_scorecard(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	return supplier_rows(_filters(from_date, to_date, warehouse, supplier, company))


@frappe.whitelist(methods=["GET"])
def get_receiving_kpis(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	return receiving_kpis(_filters(from_date, to_date, warehouse, supplier, company))


@frappe.whitelist(methods=["GET"])
def get_counting_kpis(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	return counting_kpis(_filters(from_date, to_date, warehouse, supplier, company))


@frappe.whitelist(methods=["GET"])
def get_operations(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	return operations(_filters(from_date, to_date, warehouse, supplier, company))


@frappe.whitelist(methods=["GET"])
def get_daily_series(from_date=None, to_date=None, warehouse=None, supplier=None, company=None):
	return daily_series(_filters(from_date, to_date, warehouse, supplier, company))
