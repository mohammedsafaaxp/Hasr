import frappe


def execute():
	"""The Hasr Dashboard is now a workspace of the same name (/app/hasr-dashboard), built from Number Cards and
	Dashboard Charts; the old custom page would take its route."""
	frappe.delete_doc_if_exists("Page", "hasr-dashboard", force=True)
