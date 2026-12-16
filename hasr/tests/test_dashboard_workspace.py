"""The Hasr Dashboard workspace: its cards, charts and reports exist, call working methods, and explain
themselves in Arabic."""

import csv
import json
import os
import re

import frappe
from frappe.tests.utils import FrappeTestCase

from hasr.tests import fixtures as fx

WORKSPACE = "Hasr Dashboard"
REPORTS = ("Hasr Supplier Scorecard", "Hasr Receiving Problem Items", "Hasr Count Differences by Item", "Hasr Scans per Worker")


def arabic():
	with open(frappe.get_app_path("hasr", "translations", "ar.csv")) as f:
		return {row[0]: row[1] for row in csv.reader(f) if row}


def blocks():
	return json.loads(frappe.get_doc("Workspace", WORKSPACE).content)


def method(path):
	fn = frappe.get_attr(path)
	frappe.is_whitelisted(fn)  # raises when it is not
	return fn


def source_method(source):
	"""The method a chart source's script names."""
	name = frappe.scrub(source)
	path = frappe.get_app_path("hasr", "hasr", "dashboard_chart_source", name, f"{name}.js")
	return re.search(r'method:\s*"([\w.]+)"', open(path).read()).group(1)


class TestDashboardWorkspace(FrappeTestCase):
	def test_the_workspace_takes_the_old_route(self):
		self.assertTrue(frappe.db.exists("Workspace", WORKSPACE))
		self.assertFalse(frappe.db.exists("Page", "hasr-dashboard"), "the old page would take /app/hasr-dashboard")
		ws = frappe.get_doc("Workspace", WORKSPACE)
		self.assertEqual({r.role for r in ws.roles}, {"Hasr Supervisor", "Stock Manager", "System Manager"})

	def test_every_block_points_to_a_record(self):
		ws = frappe.get_doc("Workspace", WORKSPACE)
		cards = {r.number_card_name for r in ws.number_cards}
		charts = {r.chart_name for r in ws.charts}
		shortcuts = {r.label for r in ws.shortcuts}
		link_cards = {r.label for r in ws.links if r.type == "Card Break"}
		for b in blocks():
			data = b["data"]
			if b["type"] == "number_card":
				self.assertIn(data["number_card_name"], cards)
			elif b["type"] == "chart":
				self.assertIn(data["chart_name"], charts)
			elif b["type"] == "shortcut":
				self.assertIn(data["shortcut_name"], shortcuts)
			elif b["type"] == "card":
				self.assertIn(data["card_name"], link_cards)
		for link in ws.links:
			if link.type == "Link":
				self.assertTrue(frappe.db.exists("Report", link.link_to), link.link_to)

	def test_cards_and_charts_call_their_methods(self):
		frappe.set_user(fx.SUPERVISOR)
		try:
			for row in frappe.get_doc("Workspace", WORKSPACE).number_cards:
				card = frappe.get_doc("Number Card", row.number_card_name)
				self.assertEqual((card.type, card.is_standard), ("Custom", 1))
				# the workspace only shows the cards the user may see (a Custom card: by its document type)
				self.assertTrue(frappe.has_permission("Number Card", doc=card.name), card.name)
				value = method(card.method)(filters="{}")
				self.assertTrue(value == "—" or "value" in value, card.name)
			for row in frappe.get_doc("Workspace", WORKSPACE).charts:
				chart = frappe.get_doc("Dashboard Chart", row.chart_name)
				self.assertEqual((chart.chart_type, chart.is_standard), ("Custom", 1))
				self.assertTrue(frappe.has_permission("Dashboard Chart", doc=chart.name), chart.name)
				data = method(source_method(chart.source))(filters="{}")
				for ds in data["datasets"]:
					self.assertEqual(len(ds["values"]), len(data["labels"]), chart.name)
		finally:
			frappe.set_user("Administrator")

	def test_counters_are_refused(self):
		card = frappe.get_doc("Number Card", "Shipments Received")
		chart = frappe.get_doc("Dashboard Chart", "Where the Shipments Are")
		frappe.set_user(fx.COUNTER)
		try:
			self.assertRaises(frappe.PermissionError, method(card.method))
			self.assertRaises(frappe.PermissionError, method(source_method(chart.source)))
		finally:
			frappe.set_user("Administrator")

	def test_everything_explains_itself_in_arabic(self):
		ar = arabic()
		missing = []
		ws = frappe.get_doc("Workspace", WORKSPACE)
		for b in blocks():
			if b["type"] == "paragraph" and b["data"]["text"] not in ar:
				missing.append(b["data"]["text"][:60])
			if b["type"] == "header":
				text = re.sub(r"<[^>]+>", "", b["data"]["text"])
				if text not in ar:
					missing.append(text)
		labels = [ws.title] + [r.label for r in ws.number_cards] + [r.label for r in ws.charts]
		labels += [r.label for r in ws.shortcuts] + [r.label for r in ws.links]
		missing += [label for label in labels if label not in ar]
		self.assertFalse(missing, f"add to hasr/translations/ar.csv: {missing}")
		# every chart has its explanation right beside it
		bl = blocks()
		for i, b in enumerate(bl):
			if b["type"] == "chart":
				nxt = bl[i + 1]
				self.assertEqual(nxt["type"], "paragraph", b["data"]["chart_name"])
				self.assertIn("<b>What it shows:</b>", nxt["data"]["text"])

	def test_reports_run_and_explain_their_columns(self):
		frappe.set_user(fx.SUPERVISOR)
		try:
			for name in REPORTS:
				report = frappe.get_doc("Report", name)
				columns, data, message, *_rest = report.execute_script_report({})
				self.assertTrue(columns, name)
				self.assertIn("<ul>", message, name)
				self.assertTrue(os.path.exists(frappe.get_app_path("hasr", "hasr", "report", frappe.scrub(name), f"{frappe.scrub(name)}.js")))
		finally:
			frappe.set_user("Administrator")
