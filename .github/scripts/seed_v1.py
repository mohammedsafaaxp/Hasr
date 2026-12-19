"""Upgrade check, step 1: data made with hasr 1.0.0 (run on a site that still has 1.0.0 installed).

Run from the bench's sites folder: ../env/bin/python seed_v1.py <site>
"""

import sys

import frappe


def run():
	from hasr.api import counting as capi
	from hasr.api import receiving as api
	from hasr.tests import fixtures as fx

	fx.setup_all()
	main = fx.warehouse("Hasr Main")
	for code in ("HASR-MILK", "HASR-CHEESE"):
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": fx.company().name,
				"items": [{"item_code": code, "qty": 20, "basic_rate": 100, "t_warehouse": main}],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()
	# an approved shipment and an open one
	po = fx.make_po([("HASR-MILK", 10), ("HASR-YOGURT", 5)])
	frappe.set_user(fx.COUNTER)
	s = api.start_session(po.name)
	for l in s["lines"]:
		api.set_line(s["name"], l["po_item"], l["pending_qty"] if "pending_qty" in l else 5)
	api.finish_session(s["name"], None, None, "INV-V1")
	frappe.set_user(fx.SUPERVISOR)
	api.approve(s["name"], submit=1)
	po2 = fx.make_po([("HASR-CHEESE", 4)])
	frappe.set_user(fx.COUNTER)
	open_s = api.start_session(po2.name)
	api.set_line(open_s["name"], open_s["lines"][0]["po_item"], 2)
	# a count in progress
	frappe.set_user(fx.SUPERVISOR)
	c = frappe.get_doc(
		{
			"doctype": "Hasr Count Session",
			"warehouse": main,
			"count_type": "Cycle",
			"entry_method": "Scan",
			"scope_type": "Items",
			"scope_items": [{"item_code": "HASR-CHEESE"}],
			"zones": [{"zone_name": "Aisle 1", "counter": fx.COUNTER}],
		}
	).insert()
	capi.start(c.name)
	frappe.set_user(fx.COUNTER)
	capi.set_count(c.name, "HASR-CHEESE", 19, client_uuid="v1-seed-1")
	frappe.set_user("Administrator")
	frappe.db.commit()
	print("seeded", s["name"], open_s["name"], c.name)


if __name__ == "__main__":
	frappe.init(site=sys.argv[1])
	frappe.connect()
	from hasr.tests.utils import before_tests

	before_tests()
	frappe.db.commit()
	run()
