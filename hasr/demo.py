"""Invented demo data to try hasr: bench --site <site> execute hasr.demo.setup

Creates items with barcodes, two suppliers, purchase orders to receive, some stock and a draft stock count, and
fills the Hasr Dashboard: approved shipments over the last two weeks (some short, late, rejected or sent back),
an approved count with a difference, shelf locations and an open missing item report.
Meant for a test site: it changes Stock Settings and adds stock. All names are invented. Run it once.
"""

import base64

import frappe
from frappe.utils import add_days, nowdate

SESSION = "Hasr Receiving Session"
COUNT = "Hasr Count Session"
PNG = (
	"data:image/png;base64,"
	+ base64.b64encode(bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")).decode()
)


def setup():
	from hasr.tests import fixtures as fx

	fx.setup_all()
	main = fx.warehouse("Hasr Main")
	fx.make_po([("HASR-MILK", 4, "Box", 12), ("HASR-YOGURT", 24), ("HASR-CREAM-B", 36)])
	fx.make_po([("HASR-CHEESE", 20), ("HASR-BUTTER", 30)], supplier_name="Riverside Foods")

	for item_code, qty, rate in (
		("HASR-MILK", 30, 900),
		("HASR-CHEESE", 15, 4000),
		("HASR-BUTTER", 12, 3500),
	):
		_receipt(item_code, qty, rate, main)

	shelves()
	shipments = dashboard()
	counted = approved_count()
	report = missing_report()

	count = frappe.get_doc(
		{
			"doctype": COUNT,
			"warehouse": main,
			"count_type": "Cycle",
			"entry_method": "Scan",
			"scope_type": "Items",
			"scope_items": [{"item_code": i} for i in ("HASR-MILK", "HASR-CHEESE", "HASR-BUTTER")],
			"zones": [{"zone_name": "Cold room", "counter": fx.COUNTER}],
			"note": "Demo count: open it in Desk and press Start count.",
		}
	).insert(ignore_permissions=True)
	frappe.db.commit()
	print(
		"Demo ready. Users (set a password in Desk): "
		f"{fx.COUNTER} and {fx.COUNTER_2} (Hasr Counter), {fx.SUPERVISOR} and {fx.SUPERVISOR_2} (Hasr Supervisor). "
		f"{shipments} approved shipments and count {counted} on the Hasr Dashboard, "
		f"missing item report {report}, draft stock count {count.name}."
	)


def _receipt(item_code, qty, rate, warehouse):
	from hasr.tests import fixtures as fx

	frappe.set_user("Administrator")
	se = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": "Material Receipt",
			"company": fx.company().name,
			"items": [{"item_code": item_code, "qty": qty, "basic_rate": rate, "t_warehouse": warehouse}],
		}
	)
	se.insert(ignore_permissions=True)
	se.submit()


def _setting(**values):
	for field, value in values.items():
		frappe.db.set_single_value("Hasr Settings", field, value)
	frappe.clear_document_cache("Hasr Settings", "Hasr Settings")


def shelves():
	"""Where the demo items sit in Hasr Main."""
	from hasr.tests import fixtures as fx

	main = fx.warehouse("Hasr Main")
	for item_code, location in (
		("HASR-MILK", "C-01-1"),
		("HASR-YOGURT", "C-01-2"),
		("HASR-CREAM-B", "C-02-1"),
		("HASR-LABNEH-B", "C-02-2"),
		("HASR-CHEESE", "C-03-1"),
		("HASR-BUTTER", "C-03-2"),
	):
		if not frappe.db.exists("Hasr Item Location", {"item_code": item_code, "warehouse": main}):
			frappe.get_doc(
				{
					"doctype": "Hasr Item Location",
					"item_code": item_code,
					"warehouse": main,
					"location": location,
				}
			).insert(ignore_permissions=True)


# ---------------------------------------------------------------- dashboard: shipments


def _po_item(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)["po_item"]


def _move(session, days_ago, start_h, finish_h, approve_h):
	"""Put a shipment and its approval on an earlier day (the approval time is the approve call in the log)."""
	day = add_days(nowdate(), -days_ago)
	frappe.db.set_value(
		SESSION,
		session,
		{"started_at": f"{day} {start_h:02d}:00:00", "finished_at": f"{day} {finish_h:02d}:00:00"},
		update_modified=False,
	)
	frappe.db.sql(
		"""update `tabHasr Activity Log` set creation = %s where reference_doctype = %s and reference_name = %s
		and status = 'Done'""",
		(f"{day} {approve_h:02d}:00:00", SESSION, session),
	)


def _shipment(
	rows,
	supplier,
	days_ago,
	times,
	received,
	rejected=None,
	unknown=False,
	invoice=True,
	send_back=False,
	late=False,
):
	"""rows: [(item_code, ordered)]; received: {item_code: qty}; rejected: {item_code: (qty, reason)}."""
	from hasr.api import receiving as api
	from hasr.tests import fixtures as fx

	po = fx.make_po(rows, wh=fx.warehouse("Hasr Main"), supplier_name=supplier)
	if late:
		frappe.db.set_value("Purchase Order", po.name, "schedule_date", add_days(nowdate(), -days_ago - 1))
		frappe.db.set_value(
			"Purchase Order Item", {"parent": po.name}, "schedule_date", add_days(nowdate(), -days_ago - 1)
		)
	frappe.set_user(fx.COUNTER)
	s = api.start_session(po.name)
	for item_code, qty in received.items():
		api.set_line(s["name"], _po_item(s, item_code), qty)
	for item_code, (qty, reason) in (rejected or {}).items():
		api.set_rejected(s["name"], _po_item(s, item_code), qty, reason, photo=PNG)
	if unknown:
		api.report_unknown_barcode(s["name"], "2999999999993", 1, photo=PNG)
	invoice_no = {"supplier_invoice_no": f"INV-{frappe.generate_hash(length=5).upper()}"} if invoice else {}
	api.finish_session(s["name"], **invoice_no)
	frappe.set_user(fx.SUPERVISOR)
	if send_back:
		api.send_back(s["name"], "Please count the butter again")
		frappe.set_user(fx.COUNTER)
		api.finish_session(s["name"], **invoice_no)
		frappe.set_user(fx.SUPERVISOR)
	if unknown:
		api.dismiss_unknown_barcode(frappe.db.get_value("Hasr Unknown Barcode", {"session": s["name"]}))
	ordered = dict(rows)
	decisions = {_po_item(s, code): "Accept" for code, qty in received.items() if qty > ordered[code]}
	# an accepted over-receipt stays a draft: ERPNext submits it only for its over-receipt role
	api.approve(s["name"], decisions=decisions or None, submit=0 if decisions else 1)
	frappe.set_user("Administrator")
	_move(s["name"], days_ago, *times)
	return s["name"]


def dashboard() -> int:
	"""Eight approved shipments over the last two weeks: one steady supplier and one with problems."""
	from hasr.tests import fixtures as fx

	frappe.set_user("Administrator")
	_setting(rejected_warehouse=fx.warehouse("Hasr Rejected"))
	north = fx.supplier("Northfield Dairy Co.")
	river = fx.supplier("Riverside Foods")
	plan = [
		# Northfield: mostly exact and on time
		(
			[("HASR-MILK", 10), ("HASR-YOGURT", 10)],
			north,
			13,
			(8, 9, 10),
			{"HASR-MILK": 10, "HASR-YOGURT": 10},
			{},
		),
		([("HASR-MILK", 12)], north, 10, (8, 9, 11), {"HASR-MILK": 12}, {}),
		(
			[("HASR-YOGURT", 20)],
			north,
			7,
			(9, 10, 10),
			{"HASR-YOGURT": 18},
			{"rejected": {"HASR-YOGURT": (2, "Damaged")}},
		),
		(
			[("HASR-MILK", 8), ("HASR-YOGURT", 6)],
			north,
			3,
			(8, 9, 12),
			{"HASR-MILK": 8, "HASR-YOGURT": 6},
			{},
		),
		# Riverside: late, short or over, problems
		(
			[("HASR-CHEESE", 10)],
			river,
			12,
			(7, 9, 15),
			{"HASR-CHEESE": 12},
			{"unknown": True, "invoice": False, "late": True},
		),
		(
			[("HASR-BUTTER", 20)],
			river,
			8,
			(10, 12, 20),
			{"HASR-BUTTER": 15},
			{"send_back": True, "late": True},
		),
		(
			[("HASR-CHEESE", 15), ("HASR-BUTTER", 10)],
			river,
			5,
			(8, 10, 18),
			{"HASR-CHEESE": 15, "HASR-BUTTER": 10},
			{"rejected": {"HASR-CHEESE": (3, "Expired or short shelf life")}},
		),
		([("HASR-BUTTER", 12)], river, 1, (9, 11, 13), {"HASR-BUTTER": 12}, {}),
	]
	done = 0
	for rows, supplier, days_ago, times, received, extra in plan:
		try:
			_shipment(rows, supplier, days_ago, times, received, **extra)
			done += 1
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="hasr demo: a shipment could not be made")
			print(f"Skipped one demo shipment from {supplier}: {frappe.get_traceback().splitlines()[-1]}")
		finally:
			frappe.set_user("Administrator")
	frappe.db.commit()
	return done


# ---------------------------------------------------------------- dashboard: an approved count with a difference


def approved_count():
	"""Cheese is counted two short, recounted by a second counter and approved with a reason."""
	from hasr.api import counting as api
	from hasr.tests import fixtures as fx

	main = fx.warehouse("Hasr Main")
	keep = ("test_count_sample_pct", "tolerance_a_pct", "tolerance_b_pct", "tolerance_c_pct")
	before = {f: frappe.db.get_single_value("Hasr Settings", f) for f in keep}
	_setting(**dict.fromkeys(keep, 0))
	try:
		return _approved_count(api, fx, main)
	finally:
		# the site keeps its own tolerances and test count share
		frappe.set_user("Administrator")
		_setting(**before)
		frappe.db.commit()


def _approved_count(api, fx, main):
	frappe.set_user(fx.SUPERVISOR)
	doc = frappe.get_doc(
		{
			"doctype": COUNT,
			"warehouse": main,
			"count_type": "Cycle",
			"entry_method": "Scan",
			"scope_type": "Location",
			"location_prefix": "C-03",
			"zones": [{"zone_name": "Shelf C-03", "counter": fx.COUNTER}],
			"note": "Demo: shelf C-03, counted and approved.",
		}
	).insert()
	api.start(doc.name)
	balance = {
		i: frappe.db.get_value("Bin", {"item_code": i, "warehouse": main}, "actual_qty") or 0
		for i in ("HASR-CHEESE", "HASR-BUTTER")
	}
	counted = {"HASR-CHEESE": balance["HASR-CHEESE"] - 2, "HASR-BUTTER": balance["HASR-BUTTER"]}

	def count(user, items):
		frappe.set_user(user)
		for item_code in items:
			api.set_count(
				doc.name, item_code, counted[item_code], client_uuid=frappe.generate_hash(length=20)
			)

	count(fx.COUNTER, counted)
	frappe.set_user(fx.SUPERVISOR)
	review = api.close_counting(doc.name)
	if review["status"] == "Recount":
		recount = [l["item_code"] for l in review["lines"] if l.get("needs_recount")]
		api.assign_recount(doc.name, fx.COUNTER_2)
		count(fx.COUNTER_2, recount)
		frappe.set_user(fx.SUPERVISOR)
		review = api.finish_review(doc.name)
	reasons = {
		l["name"]: {"reason": "Damage", "note": "Two packs found torn and thrown away"}
		for l in review["lines"]
		if l.get("variance_qty")
	}
	if reasons:
		api.set_reasons(doc.name, reasons)
	frappe.set_user(fx.SUPERVISOR_2)
	api.approve(doc.name, submit=1)
	frappe.set_user("Administrator")
	frappe.db.commit()
	return doc.name


def missing_report():
	"""A counter could not find the yogurt on C-01-2, twice."""
	from hasr.api import missing as api
	from hasr.tests import fixtures as fx

	main = fx.warehouse("Hasr Main")
	_receipt("HASR-YOGURT", 6, 1500, main)
	frappe.set_user(fx.COUNTER)
	name = api.report(item_code="HASR-YOGURT", warehouse=main, note="Not on its shelf this morning")["name"]
	frappe.set_user(fx.COUNTER_2)
	api.report(item_code="HASR-YOGURT", warehouse=main, note="Still not there")
	frappe.set_user("Administrator")
	frappe.db.commit()
	return name
