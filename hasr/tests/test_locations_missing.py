from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from hasr import locations, missing, scorecard_email
from hasr.api import counting as count_api
from hasr.api import items as items_api
from hasr.api import missing as api
from hasr.tests import fixtures as fx
from hasr.tests.test_counting import count, set_setting, stock_entry
from hasr.tests.utils import HasrTestCase

LOCATION = "Hasr Item Location"
REPORT = "Hasr Missing Report"
COUNT = "Hasr Count Session"


def place(item_code, wh, location):
	frappe.set_user("Administrator")
	name = frappe.db.get_value(LOCATION, {"item_code": item_code, "warehouse": wh})
	if name:
		frappe.db.set_value(LOCATION, name, "location", locations.clean_location(location))
		return name
	return (
		frappe.get_doc({"doctype": LOCATION, "item_code": item_code, "warehouse": wh, "location": location})
		.insert(ignore_permissions=True)
		.name
	)


class TestLocations(HasrTestCase, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.wh = fx.warehouse("Hasr Shelves")
		for code in ("HASR-MILK", "HASR-CHEESE", "HASR-BUTTER", "HASR-YOGURT"):
			stock_entry("Material Receipt", code, 10, cls.wh)
		place("HASR-MILK", cls.wh, "a-10-1")
		place("HASR-CHEESE", cls.wh, "A-2-1")
		place("HASR-BUTTER", cls.wh, "B-01-1")

	def setUp(self):
		set_setting(test_count_sample_pct=0, allow_freeze=0)

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all(
			COUNT, filters={"status": ["not in", ["Approved", "Cancelled"]]}, pluck="name"
		):
			frappe.db.set_value(COUNT, name, "status", "Cancelled")
		super().tearDown()

	def test_a_location_is_written_one_way(self):
		self.assertEqual(locations.clean_location("  a - 03 -2 "), "A-03-2")
		self.assertEqual(locations.clean_location("cold  room / 4"), "COLD ROOM/4")
		self.assertEqual(
			frappe.db.get_value(LOCATION, {"item_code": "HASR-MILK", "warehouse": self.wh}, "location"),
			"A-10-1",
		)

	def test_one_location_per_item_and_warehouse(self):
		self.assertRaises(
			frappe.ValidationError,
			frappe.get_doc(
				{"doctype": LOCATION, "item_code": "HASR-MILK", "warehouse": self.wh, "location": "C-1"}
			).insert,
			ignore_permissions=True,
		)

	def test_shelf_order_puts_numbers_in_order_and_items_without_a_place_last(self):
		at = locations.items_at(self.wh, "a")
		self.assertEqual(at, ["HASR-CHEESE", "HASR-MILK"], "A-2 comes before A-10")
		rows = sorted(
			[{"item_code": c, "location": l} for c, l in [("x", None), ("y", "A-10-1"), ("z", "A-2-1")]],
			key=lambda r: locations.sort_key(r["location"]),
		)
		self.assertEqual([r["item_code"] for r in rows], ["z", "y", "x"])

	def test_a_prefix_is_not_a_pattern(self):
		self.assertEqual(locations.items_at(self.wh, "%"), [])
		self.assertEqual(locations.items_at(self.wh, "_"), [])

	def test_a_count_can_cover_one_aisle(self):
		frappe.set_user(fx.SUPERVISOR)
		doc = frappe.get_doc(
			{
				"doctype": COUNT,
				"warehouse": self.wh,
				"count_type": "Cycle",
				"entry_method": "Scan",
				"scope_type": "Location",
				"location_prefix": "A-",
				"zones": [{"zone_name": "Aisle A", "counter": fx.COUNTER}],
			}
		).insert()
		count_api.start(doc.name)
		frappe.set_user(fx.COUNTER)
		payload = count_api.get_count(doc.name)
		self.assertEqual([i["item_code"] for i in payload["items"]], ["HASR-CHEESE", "HASR-MILK"])
		self.assertEqual(payload["items"][0]["location"], "A-2-1")

	def test_an_aisle_with_nothing_on_it_is_refused(self):
		frappe.set_user(fx.SUPERVISOR)
		doc = frappe.get_doc(
			{
				"doctype": COUNT,
				"warehouse": self.wh,
				"count_type": "Cycle",
				"entry_method": "Scan",
				"scope_type": "Location",
				"location_prefix": "Z-",
				"zones": [{"zone_name": "Aisle Z", "counter": fx.COUNTER}],
			}
		).insert()
		self.assertRaises(frappe.ValidationError, count_api.start, doc.name)

	def test_item_details_say_where_the_item_is(self):
		frappe.set_user(fx.COUNTER)
		details = items_api.get_item_details("HASR-MILK")
		self.assertIn(
			{"warehouse": self.wh, "location": "A-10-1"},
			[{"warehouse": r["warehouse"], "location": r["location"]} for r in details["locations"]],
		)


class TestMissingReports(HasrTestCase, FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.wh = fx.warehouse("Hasr Missing")
		stock_entry("Material Receipt", "HASR-YOGURT", 8, cls.wh)
		stock_entry("Material Receipt", "HASR-BUTTER", 5, cls.wh)
		place("HASR-YOGURT", cls.wh, "C-04-2")

	def setUp(self):
		set_setting(
			test_count_sample_pct=0, allow_freeze=0, tolerance_a_pct=0, tolerance_b_pct=0, tolerance_c_pct=0
		)
		frappe.set_user("Administrator")
		frappe.db.delete(REPORT, {"warehouse": self.wh})

	def tearDown(self):
		frappe.set_user("Administrator")
		for name in frappe.get_all(
			COUNT, filters={"status": ["not in", ["Approved", "Cancelled"]]}, pluck="name"
		):
			frappe.db.set_value(COUNT, name, "status", "Cancelled")
		super().tearDown()

	def report(self, item_code="HASR-YOGURT", user=fx.COUNTER, note=None):
		frappe.set_user(user)
		return api.report(item_code=item_code, warehouse=self.wh, note=note)

	def test_reports_of_the_same_item_add_up(self):
		first = self.report(note="not on C-04")
		again = self.report(user=fx.COUNTER_2, note="still not there")
		self.assertEqual(first["name"], again["name"])
		self.assertEqual((again["times_reported"], again["location"]), (2, "C-04-2"))
		doc = frappe.get_doc(REPORT, first["name"])
		self.assertEqual(doc.reporters.split("\n"), [fx.COUNTER, fx.COUNTER_2])
		self.assertIn("still not there", doc.note)
		frappe.set_user(fx.COUNTER_2)
		self.assertEqual([r["name"] for r in api.my_reports() if r["warehouse"] == self.wh], [first["name"]])

	def test_only_stock_items_in_a_warehouse_you_can_reach(self):
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.ValidationError, api.report, item_code="HASR-YOGURT", warehouse="")
		parent = frappe.db.get_value("Warehouse", {"company": fx.company().name, "is_group": 1}, "name")
		self.assertRaises(frappe.ValidationError, api.report, item_code="HASR-YOGURT", warehouse=parent)
		self.assertRaises(frappe.DoesNotExistError, api.report, item_code="NO-SUCH-ITEM", warehouse=self.wh)
		perm = fx.restrict(fx.COUNTER_2, fx.warehouse("Hasr Main"))
		try:
			frappe.set_user(fx.COUNTER_2)
			self.assertRaises(frappe.PermissionError, api.report, item_code="HASR-YOGURT", warehouse=self.wh)
		finally:
			frappe.set_user("Administrator")
			perm.delete(ignore_permissions=True)

	def test_a_counter_cannot_settle_a_report(self):
		name = self.report()["name"]
		frappe.set_user(fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.quick_count, report=name, counter=fx.COUNTER)
		self.assertRaises(frappe.PermissionError, api.dismiss, report=name, reason="found it")

	def test_the_report_is_not_edited_by_hand(self):
		name = self.report()["name"]
		frappe.set_user("Administrator")
		doc = frappe.get_doc(REPORT, name)
		doc.status = "Resolved"
		self.assertRaises(frappe.PermissionError, doc.save)

	def test_a_quick_count_settles_the_report_with_what_it_found(self):
		name = self.report()["name"]
		frappe.set_user(fx.SUPERVISOR)
		session = api.quick_count(report=name, counter=fx.COUNTER)
		self.assertEqual(
			frappe.db.get_value(REPORT, name, ["status", "count_session"]), ("Counting", session)
		)
		count_doc = frappe.get_doc(COUNT, session)
		self.assertEqual((count_doc.status, count_doc.missing_report), ("Counting", name))
		self.assertEqual([r.item_code for r in count_doc.scope_items], ["HASR-YOGURT"])
		self.assertEqual(count_doc.zones[0].zone_name, "C-04-2")
		self.assertRaises(frappe.ValidationError, api.quick_count, report=name, counter=fx.COUNTER)

		count(session, "HASR-YOGURT", 6)
		frappe.set_user(fx.SUPERVISOR)
		review = count_api.close_counting(session)
		if review["status"] == "Recount":
			count_api.assign_recount(session, fx.COUNTER_2)
			count(session, "HASR-YOGURT", 6, user=fx.COUNTER_2)
			frappe.set_user(fx.SUPERVISOR)
			review = count_api.finish_review(session)
		line = next(l for l in review["lines"] if l["item_code"] == "HASR-YOGURT")
		count_api.set_reasons(session, {line["name"]: {"reason": "Damage", "note": "two found broken"}})
		frappe.set_user(fx.SUPERVISOR_2)
		count_api.approve(session, submit=1)
		status, resolution = frappe.db.get_value(REPORT, name, ["status", "resolution"])
		self.assertEqual(status, "Resolved")
		self.assertIn(session, resolution)
		self.assertIn("6", resolution)

	def test_a_cancelled_quick_count_opens_the_report_again(self):
		name = self.report()["name"]
		frappe.set_user(fx.SUPERVISOR)
		session = api.quick_count(report=name, counter=fx.COUNTER)
		self.assertRaisesRegex(frappe.ValidationError, "still open", api.dismiss, report=name, reason="found")
		count_api.cancel(session)
		self.assertEqual(frappe.db.get_value(REPORT, name, ["status", "count_session"]), ("Open", None))

	def test_dismissing_needs_a_reason(self):
		name = self.report()["name"]
		frappe.set_user(fx.SUPERVISOR)
		self.assertRaises(frappe.ValidationError, api.dismiss, report=name, reason="  ")
		api.dismiss(report=name, reason="It was on the next shelf")
		self.assertEqual(frappe.db.get_value(REPORT, name, "status"), "Dismissed")
		self.assertNotEqual(self.report()["name"], name, "a new report after a dismissed one")

	def test_open_reports_go_into_a_problem_items_count(self):
		self.report("HASR-BUTTER")
		self.assertIn("HASR-BUTTER", missing.open_report_items(self.wh))


class TestScorecardEmail(HasrTestCase, FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value("Hasr Settings", {"weekly_scorecard": 0, "scorecard_recipients": ""})
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")
		super().tearDown()

	def settings(self, **values):
		frappe.db.set_single_value("Hasr Settings", values)
		frappe.clear_document_cache("Hasr Settings", "Hasr Settings")

	def test_recipients_are_checked_and_listed_once(self):
		self.settings(scorecard_recipients="a@example.com, b@example.com\na@example.com\n\nnot an email")
		self.assertEqual(scorecard_email.recipients(), ["a@example.com", "b@example.com"])

	def test_the_email_covers_the_week_that_ended_yesterday(self):
		mail = scorecard_email.build()
		yesterday = frappe.format(add_days(nowdate(), -1), "Date")
		week_start = frappe.format(add_days(nowdate(), -7), "Date")
		self.assertIn(yesterday, mail["subject"])
		self.assertIn(week_start, mail["subject"])
		self.assertIn("<table", mail["message"])

	def test_supplier_names_are_escaped(self):
		html = scorecard_email.render(
			[
				{
					"supplier_name": "<b>Bad</b> & Co",
					"score": 50.0,
					"shipments": 1,
					"fill_rate": 90.0,
					"on_time_rate": None,
					"rejected_pct": 0.0,
					"over_receipts": 1,
					"mismatches": 0,
					"unknown_barcodes": 0,
					"not_on_order": 0,
					"sent_back": 0,
				}
			],
			{"shipments": 1, "approved": 1},
			"this week",
		)
		self.assertNotIn("<b>Bad</b>", html)
		self.assertIn("&lt;b&gt;Bad&lt;/b&gt; &amp; Co", html)

	def test_the_weekly_job_sends_only_when_turned_on(self):
		self.settings(weekly_scorecard=0, scorecard_recipients="boss@example.com")
		with patch("frappe.sendmail") as sendmail:
			scorecard_email.send_weekly()
			sendmail.assert_not_called()
			self.settings(weekly_scorecard=1)
			scorecard_email.send_weekly()
			sendmail.assert_called_once()
			self.assertEqual(sendmail.call_args.kwargs["recipients"], ["boss@example.com"])

	def test_a_failed_send_is_logged_not_raised(self):
		self.settings(weekly_scorecard=1, scorecard_recipients="boss@example.com")
		with patch("frappe.sendmail", side_effect=frappe.OutgoingEmailError("no account")):
			scorecard_email.send_weekly()
		self.assertTrue(
			frappe.db.exists("Hasr Activity Log", {"action": "send_weekly_scorecard", "status": "Error"})
		)

	def test_send_now_is_for_system_managers(self):
		self.settings(scorecard_recipients="boss@example.com")
		frappe.set_user(fx.SUPERVISOR)
		with patch("frappe.sendmail") as sendmail:
			self.assertRaises(frappe.PermissionError, scorecard_email.send_now)
			sendmail.assert_not_called()
			frappe.set_user("Administrator")
			self.assertEqual(scorecard_email.send_now()["recipients"], ["boss@example.com"])

	def test_without_recipients_nothing_is_sent(self):
		self.settings(scorecard_recipients="")
		self.assertRaises(frappe.ValidationError, scorecard_email.send)
