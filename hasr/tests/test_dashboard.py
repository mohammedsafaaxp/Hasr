import base64

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from hasr.api import counting as count_api
from hasr.api import dashboard
from hasr.api import receiving as api
from hasr.api import sync
from hasr.tests import fixtures as fx
from hasr.tests import test_counting as tc
from hasr.tests.utils import HasrTestCase

SESSION = "Hasr Receiving Session"
PNG = "data:image/png;base64," + base64.b64encode(
	bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000")
).decode()


def line_of(payload, item_code):
	return next(l for l in payload["lines"] if l["item_code"] == item_code)


def at(hour):
	return f"{nowdate()} {hour:02d}:00:00"


def set_times(session, started, finished, approved):
	"""Known times for a shipment and its approval (the approval time is the approve call in the activity log)."""
	frappe.db.set_value(SESSION, session, {"started_at": at(started), "finished_at": at(finished)}, update_modified=False)
	frappe.db.sql(
		"""update `tabHasr Activity Log` set creation = %s where reference_doctype = %s and reference_name = %s
		and action in ('approve', 'quick_approve') and status = 'Done'""",
		(at(approved), SESSION, session),
	)


class TestDashboard(HasrTestCase, FrappeTestCase):
	"""Figures built from shipments and counts with known outcomes, through the real APIs."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.supplier = fx.supplier(f"Dashboard Dairy {frappe.generate_hash(length=6)}")
		tc.set_setting(rejected_warehouse=fx.warehouse("Hasr Rejected"))
		cls.build_shipments()

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		tc.set_setting(rejected_warehouse=None)
		super().tearDownClass()

	@classmethod
	def build_shipments(cls):
		main, second = fx.warehouse("Hasr Main"), fx.warehouse("Hasr Second")
		# 1: on time, milk exactly as ordered (one reported as not matching, judged correct), yogurt 8 of 10 with 1 damaged
		po1 = fx.make_po([("HASR-MILK", 10), ("HASR-YOGURT", 10)], wh=main, supplier_name=cls.supplier)
		frappe.set_user(fx.COUNTER)
		s1 = api.start_session(po1.name)
		milk, yogurt = line_of(s1, "HASR-MILK")["po_item"], line_of(s1, "HASR-YOGURT")["po_item"]
		sync.push_scans([fx.scan(s1["name"], fx.MILK_UNIT, qty=10)])
		api.set_line(s1["name"], yogurt, 8)
		api.set_rejected(s1["name"], yogurt, 1, "Damaged")
		api.report_mismatch(s1["name"], milk, 1, PNG, "different carton")
		api.finish_session(s1["name"], supplier_invoice_no="INV-1")
		frappe.set_user(fx.COUNTER_2)
		# a refused call on that shipment: someone else's session
		try:
			api.set_line(s1["name"], milk, 3)
		except frappe.PermissionError:
			pass
		frappe.set_user(fx.SUPERVISOR)
		api.decide_mismatch(frappe.db.get_value("Hasr Item Mismatch", {"session": s1["name"]}), "Correct")
		api.approve(s1["name"])

		# 2: late, in the second warehouse, cheese 12 of 10 (accepted), an unknown barcode, no invoice number, sent back once
		po2 = fx.make_po([("HASR-CHEESE", 10)], wh=second, supplier_name=cls.supplier)
		frappe.db.set_value("Purchase Order", po2.name, "schedule_date", add_days(nowdate(), -1))
		frappe.set_user(fx.COUNTER)
		s2 = api.start_session(po2.name)
		cheese = s2["lines"][0]["po_item"]
		api.set_line(s2["name"], cheese, 12)
		api.report_unknown_barcode(s2["name"], "2999999999993", 1)
		api.finish_session(s2["name"])
		frappe.set_user(fx.SUPERVISOR)
		api.send_back(s2["name"], "count the cheese again")
		frappe.set_user(fx.COUNTER)
		api.finish_session(s2["name"])
		frappe.set_user(fx.SUPERVISOR)
		api.dismiss_unknown_barcode(frappe.db.get_value("Hasr Unknown Barcode", {"session": s2["name"]}))
		api.approve(s2["name"], decisions={cheese: "Accept"})

		frappe.set_user("Administrator")
		set_times(s1["name"], 7, 8, 10)  # 3 h from start, 2 h waiting
		set_times(s2["name"], 7, 9, 13)  # 6 h from start, 4 h waiting
		cls.s1, cls.s2 = s1["name"], s2["name"]

	def board(self, user=fx.SUPERVISOR, **filters):
		frappe.set_user(user)
		filters.setdefault("supplier", self.supplier)
		return dashboard.get_dashboard(**filters)

	def test_supplier_scorecard(self):
		rows = self.board()["suppliers"]
		self.assertEqual(len(rows), 1)
		row = rows[0]
		self.assertEqual(row["supplier"], self.supplier)
		expected = {
			"shipments": 2,
			"fill_rate": 93.3,  # paid 10 + 8 + 10 (12 capped at 10) of 30 ordered
			"orders": 2,
			"on_time_rate": 50.0,
			"received_qty": 30,
			"rejected_qty": 1,
			"rejected_pct": 3.3,
			"rejected_by_reason": {"Damaged": 1},
			"over_receipts": 1,
			"mismatches": 1,
			"unknown_barcodes": 1,
			"not_on_order": 0,
			"missing_invoice_no": 1,
			"sent_back": 1,
			"avg_hours_to_approve": 4.5,
		}
		self.assertEqual({k: row[k] for k in expected}, expected)
		# mean of 93.3, 50 and 96.7, less 5 points for each of 3 problem reports over 2 shipments
		self.assertAlmostEqual(row["score"], 72.5)

	def test_receiving_kpis(self):
		r = self.board()["receiving"]
		expected = {
			"shipments": 2,
			"approved": 2,
			"waiting_now": 0,
			"median_hours_to_approve": 3.0,
			"p90_hours_to_approve": 3.8,
			"lines": 3,
			"exact_lines": 1,
			"exact_lines_pct": 33.3,
			"sent_back": 1,
			"sent_back_pct": 50.0,
		}
		self.assertEqual({k: r[k] for k in expected}, expected)

	def test_receiving_charts(self):
		out = self.board()
		c = out["receiving_charts"]
		self.assertEqual(
			{r["status"]: r["count"] for r in c["states"]},
			{"Open": 0, "Pending Approval": 0, "Sent Back": 0, "Approved": 2},
		)
		# waited 2 h and 4 h from hand-in to approval
		self.assertEqual([r["count"] for r in c["wait"]], [0, 1, 1, 0, 0])
		# milk exact; yogurt 8 of 10 with 1 rejected; cheese 12 of 10 accepted
		self.assertEqual(c["line_outcomes"], {"lines": 3, "exact": 1, "short": 1, "over": 1, "rejected": 1, "free": 0})
		self.assertEqual(
			c["problems"],
			{"over_receipts": 1, "mismatches": 1, "unknown_barcodes": 1, "not_on_order": 0, "missing_invoice_no": 1, "sent_back": 1},
		)
		self.assertEqual(c["rejected_by_reason"], [{"reason": "Damaged", "qty": 1.0}])
		self.assertEqual(
			[(i["item_code"], i["short"], i["over"], i["rejected"]) for i in c["problem_items"]],
			[("HASR-YOGURT", 1, 0, 1), ("HASR-CHEESE", 0, 1, 0)],  # two problems first
		)
		self.assertEqual(out["series"]["exact_pct"][-1], 33.3)
		# a period with nothing: the charts are empty, not missing
		empty = self.board(from_date=add_days(nowdate(), -60), to_date=add_days(nowdate(), -31))["receiving_charts"]
		self.assertEqual((sum(r["count"] for r in empty["wait"]), empty["problem_items"]), (0, []))

	def test_workspace_cards_charts_and_scorecard(self):
		from hasr.api import dashboard_widgets as w
		from hasr.hasr.report.hasr_supplier_scorecard import hasr_supplier_scorecard as scorecard

		frappe.set_user(fx.SUPERVISOR)
		f = {"supplier": self.supplier}
		self.assertEqual(w.card_shipments(f)["value"], 2)
		self.assertEqual(w.card_exact_lines_pct(f), {"value": 33.3, "fieldtype": "Percent", "precision": 1})
		self.assertEqual(w.card_median_hours_to_approve(f)["value"], 3.0)
		self.assertEqual(w.chart_line_outcomes(f)["datasets"][0]["values"], [1, 1, 1, 1, 0])
		self.assertEqual(w.chart_approval_wait(f)["datasets"][0]["values"], [0, 1, 1, 0, 0])
		self.assertEqual(w.chart_rejected_by_reason(f)["datasets"][0]["values"], [1.0])
		columns, rows, message, chart = scorecard.execute({"supplier": self.supplier})
		self.assertEqual([(r["supplier"], r["score"]) for r in rows], [(self.supplier, 72.5)])
		self.assertEqual(chart["data"]["datasets"][0]["values"], [72.5])
		# the counting cards show a dash when nothing was counted
		self.assertEqual(w.card_count_accuracy_pct({"from_date": add_days(nowdate(), -90), "to_date": add_days(nowdate(), -61)}), "—")

	def test_waiting_for_approval_now(self):
		po = fx.make_po([("HASR-BUTTER", 5)], supplier_name=self.supplier)
		frappe.set_user(fx.COUNTER)
		s = api.start_session(po.name)
		self.assertEqual(self.board()["receiving"]["waiting_now"], 0, "still being received")
		frappe.set_user(fx.COUNTER)
		sync.push_scans([fx.scan(s["name"], fx.BUTTER_UNIT, qty=5)])
		api.finish_session(s["name"])
		r = self.board()["receiving"]
		self.assertEqual((r["waiting_now"], r["shipments"], r["approved"]), (1, 3, 2))
		frappe.set_user(fx.SUPERVISOR)
		api.cancel_session(s["name"])
		self.assertEqual(self.board()["receiving"]["shipments"], 2, "a cancelled shipment does not count")

	def test_operations_and_daily_series(self):
		out = self.board()
		workers = out["operations"]["workers"]
		self.assertEqual([(w["user"], w["scans"], w["days"], w["per_day"]) for w in workers], [(fx.COUNTER, 1, 1, 1.0)])
		refused = out["operations"]["refused"]
		self.assertEqual(
			[(r["area"], r["action"], r["status"], r["calls"]) for r in refused], [("Receiving", "set_line", "Refused", 1)]
		)
		series = out["series"]
		self.assertEqual(len(series["labels"]), 30, "the last 30 days by default")
		self.assertEqual(series["labels"][-1], nowdate())
		self.assertEqual((series["shipments"][-1], series["scans"][-1]), (2, 1))
		self.assertEqual(sum(series["shipments"]), 2)

	def test_filters(self):
		# a period without shipments
		empty = self.board(from_date=add_days(nowdate(), -60), to_date=add_days(nowdate(), -31))
		self.assertEqual((empty["suppliers"], empty["receiving"]["shipments"]), ([], 0))
		self.assertIsNone(empty["receiving"]["median_hours_to_approve"])
		# one warehouse: only the shipment and lines that go there
		second = self.board(warehouse=fx.warehouse("Hasr Second"))
		self.assertEqual(second["receiving"]["shipments"], 1)
		self.assertEqual(second["suppliers"][0]["received_qty"], 12)
		self.assertEqual(second["operations"]["workers"], [], "the milk was scanned for the main warehouse")
		# another supplier sees none of this
		other = self.board(supplier=fx.supplier())
		self.assertNotIn(self.supplier, [r["supplier"] for r in other["suppliers"]])
		# a company with no shipments
		comp = fx.company().name
		self.assertEqual(self.board(company=comp)["receiving"]["shipments"], 2)
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaises(frappe.ValidationError, dashboard.get_dashboard, from_date=nowdate(), to_date=add_days(nowdate(), -1))
		self.assertRaises(frappe.ValidationError, dashboard.get_dashboard, from_date=add_days(nowdate(), -400))

	def test_edge_cases(self):
		# one day only, today: both shipments are in it
		today = self.board(from_date=nowdate(), to_date=nowdate())
		self.assertEqual(today["receiving"]["shipments"], 2)
		self.assertEqual(today["series"]["labels"], [str(nowdate())])
		# warehouse and supplier together: the second warehouse's one shipment of this supplier
		both = self.board(warehouse=fx.warehouse("Hasr Second"), supplier=self.supplier)
		self.assertEqual([r["supplier"] for r in both["suppliers"]], [self.supplier])
		self.assertEqual(both["suppliers"][0]["shipments"], 1)
		# a warehouse this supplier never delivered to: nothing, and no division by zero anywhere
		none = self.board(warehouse=fx.warehouse("Hasr Rejected"))
		self.assertEqual((none["suppliers"], none["receiving"]["shipments"]), ([], 0))
		for key in ("exact_lines_pct", "sent_back_pct", "median_hours_to_approve"):
			self.assertIsNone(none["receiving"][key], key)
		# the longest period allowed is accepted, one day more is not
		frappe.set_user(fx.SUPERVISOR)
		dashboard.get_receiving_kpis(from_date=add_days(nowdate(), -(dashboard.MAX_DAYS - 1)), to_date=nowdate())
		self.assertRaises(
			frappe.ValidationError, dashboard.get_receiving_kpis, from_date=add_days(nowdate(), -dashboard.MAX_DAYS), to_date=nowdate()
		)

	def test_counters_are_refused(self):
		for fn in (
			dashboard.get_dashboard,
			dashboard.get_supplier_scorecard,
			dashboard.get_receiving_kpis,
			dashboard.get_counting_kpis,
			dashboard.get_operations,
			dashboard.get_daily_series,
		):
			frappe.set_user(fx.COUNTER)
			self.assertRaises(frappe.PermissionError, fn)
		frappe.set_user("Administrator")
		fx.user("hasr.stockmanager@example.com", ["Stock Manager"])
		frappe.set_user("hasr.stockmanager@example.com")
		self.assertEqual(dashboard.get_receiving_kpis(supplier=self.supplier)["shipments"], 2)

	def test_warehouse_restriction(self):
		perm = fx.restrict(fx.SUPERVISOR_2, fx.warehouse("Hasr Main"))
		try:
			out = self.board(user=fx.SUPERVISOR_2)
			self.assertEqual(out["receiving"]["shipments"], 1)
			self.assertEqual(out["suppliers"][0]["received_qty"], 18, "only the main warehouse's lines")
			self.assertTrue(out["filters"]["restricted"])
			self.assertRaises(
				frappe.PermissionError, dashboard.get_dashboard, warehouse=fx.warehouse("Hasr Second"), supplier=self.supplier
			)
		finally:
			frappe.set_user("Administrator")
			perm.delete(ignore_permissions=True)


class TestCountingDashboard(HasrTestCase, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.set_user("Administrator")
		cls.wh = fx.warehouse(f"Hasr Dash {frappe.generate_hash(length=5)}")
		tc.stock_entry("Material Receipt", "HASR-MILK", 20, cls.wh, rate=1000)
		tc.stock_entry("Material Receipt", "HASR-CHEESE", 10, cls.wh, rate=50)

	def setUp(self):
		frappe.set_user("Administrator")
		tc.set_setting(test_count_sample_pct=0, tolerance_a_pct=0, tolerance_b_pct=0, tolerance_c_pct=0)

	def new_count(self, items):
		frappe.set_user(fx.SUPERVISOR)
		doc = frappe.get_doc(
			{
				"doctype": "Hasr Count Session",
				"warehouse": self.wh,
				"count_type": "Cycle",
				"entry_method": "Scan",
				"scope_type": "Items",
				"scope_items": [{"item_code": i} for i in items],
				"zones": [{"zone_name": "Aisle 1", "counter": fx.COUNTER}],
			}
		).insert()
		count_api.start(doc.name)
		return doc.name

	def test_counting_kpis(self):
		# one count: milk exact, cheese 2 short (recounted, then approved with a reason)
		name = self.new_count(["HASR-MILK", "HASR-CHEESE"])
		tc.count(name, "HASR-MILK", 20)
		tc.count(name, "HASR-CHEESE", 8)
		frappe.set_user(fx.SUPERVISOR)
		count_api.close_counting(name)
		count_api.assign_recount(name, fx.COUNTER_2)
		tc.count(name, "HASR-CHEESE", 8, user=fx.COUNTER_2)
		frappe.set_user(fx.SUPERVISOR)
		review = count_api.finish_review(name)
		cheese = next(l for l in review["lines"] if l["item_code"] == "HASR-CHEESE")
		count_api.set_reasons(name, {cheese["name"]: {"reason": "Damage"}})
		frappe.set_user(fx.SUPERVISOR_2)
		count_api.approve(name)
		# a second count, exact
		name = self.new_count(["HASR-MILK"])
		tc.count(name, "HASR-MILK", 20)
		frappe.set_user(fx.SUPERVISOR)
		count_api.close_counting(name)
		frappe.set_user(fx.SUPERVISOR_2)
		count_api.approve(name)

		frappe.set_user(fx.SUPERVISOR)
		c = dashboard.get_counting_kpis(warehouse=self.wh)
		expected = {
			"counts": 2,
			"lines": 3,
			"exact_lines": 2,
			"accuracy_pct": 66.7,
			"recount_lines": 1,
			"recount_pct": 33.3,
			"recounted_counts": 1,
		}
		self.assertEqual({k: c[k] for k in expected}, expected)
		self.assertAlmostEqual(c["loss_value"], -100)
		self.assertAlmostEqual(c["gain_value"], 0)
		self.assertAlmostEqual(c["net_value"], -100)
		ch = dashboard.get_dashboard(warehouse=self.wh)["counting_charts"]
		self.assertEqual([(d["lines"], d["accuracy_pct"]) for d in ch["daily"]], [(3, 66.7)])
		self.assertEqual(sum(r["lines"] for r in ch["by_class"]), 3)
		self.assertEqual([(r["reason"], r["lines"], r["value"]) for r in ch["by_reason"]], [("Damage", 1, -100.0)])
		self.assertEqual(ch["by_warehouse"], [{"warehouse": self.wh, "gain": 0.0, "loss": -100.0}])
		self.assertEqual(
			[(i["item_code"], i["counts"], i["qty"], i["value"]) for i in ch["items"]], [("HASR-CHEESE", 1, -2.0, -100.0)]
		)

		# restricted to another warehouse: none of these counts
		perm = fx.restrict(fx.SUPERVISOR_2, fx.warehouse("Hasr Main"))
		try:
			frappe.set_user(fx.SUPERVISOR_2)
			self.assertRaises(frappe.PermissionError, dashboard.get_counting_kpis, warehouse=self.wh)
			frappe.set_user(fx.SUPERVISOR)
			before = dashboard.get_counting_kpis()["counts"]
			frappe.set_user(fx.SUPERVISOR_2)
			self.assertLessEqual(dashboard.get_counting_kpis()["counts"], before - 2)
		finally:
			frappe.set_user("Administrator")
			perm.delete(ignore_permissions=True)

	def test_empty_counting(self):
		frappe.set_user(fx.SUPERVISOR)
		c = dashboard.get_counting_kpis(warehouse=self.wh, from_date=add_days(nowdate(), -90), to_date=add_days(nowdate(), -61))
		self.assertEqual((c["counts"], c["lines"], c["accuracy_pct"], c["recount_pct"]), (0, 0, None, None))
