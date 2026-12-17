"""Upgrade check, step 2: after `bench migrate` to this version, the 1.0.0 data is still there and can be finished,
and the new parts work (the demo data uses all of them).

Run from the bench's sites folder: ../env/bin/python check_upgrade.py <site>
"""

import sys

import frappe


def main(site):
	frappe.init(site=site)
	frappe.connect()
	from hasr import demo
	from hasr.api import counting as capi
	from hasr.api import receiving as api
	from hasr.tests import fixtures as fx

	for doctype in (
		"Hasr Return Session",
		"Hasr Transfer",
		"Hasr Activity Log",
		"Hasr Item Location",
		"Hasr Missing Report",
	):
		assert frappe.db.table_exists(doctype), f"{doctype} was not created"
	assert not frappe.db.exists("Page", "hasr-dashboard"), "the old dashboard page is still there"
	assert frappe.db.exists("Workspace", "Hasr Dashboard"), "the dashboard workspace is missing"

	sessions = dict(frappe.get_all("Hasr Receiving Session", fields=["name", "status"], as_list=True))
	assert "Approved" in sessions.values() and "Open" in sessions.values(), sessions
	open_session = next(n for n, s in sessions.items() if s == "Open")
	frappe.set_user(fx.COUNTER)
	api.finish_session(open_session, supplier_invoice_no="INV-V1-2")
	frappe.set_user(fx.SUPERVISOR)
	assert api.approve(open_session, submit=1)["status"] == "Approved"

	count = frappe.get_all("Hasr Count Session", filters={"status": "Counting"}, pluck="name")[0]
	assert capi.close_counting(count)["status"] in ("Recount", "Pending Approval")
	frappe.set_user("Administrator")
	frappe.db.commit()

	tolerance = frappe.db.get_single_value("Hasr Settings", "tolerance_a_pct")
	demo.setup()
	assert frappe.db.count("Hasr Missing Report") == 1
	assert frappe.db.get_single_value("Hasr Settings", "tolerance_a_pct") == tolerance, (
		"demo changed settings"
	)
	print("Upgrade from 1.0.0 checked.")


if __name__ == "__main__":
	main(sys.argv[1])
