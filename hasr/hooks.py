app_name = "hasr"
app_title = "hasr"
app_publisher = "hasr contributors"
app_description = "Receiving and stock counts from a phone, on top of ERPNext"
app_email = "hasr@example.org"
app_license = "GPL-3.0"
required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": "hasr",
		"logo": "/assets/hasr/images/logo.svg",
		"title": "hasr",
		"route": "/hasr",
		"has_permission": "hasr.api.has_app_permission",
	}
]

# The phone app is a single-page app served from /hasr
website_route_rules = [{"from_route": "/hasr/<path:app_path>", "to_route": "hasr"}]
# its service worker, at /hasr-sw.js so it may control /hasr (works offline)
page_renderer = ["hasr.service_worker.ServiceWorker"]

fixtures = [
	{"dt": "Role", "filters": [["name", "in", ["Hasr Counter", "Hasr Supervisor"]]]},
	{"dt": "Custom Field", "filters": [["module", "=", "Hasr"]]},
]

# a "Scorecard" button on the Supplier opens the Hasr Supplier Scorecard report filtered to that supplier
doctype_js = {"Supplier": "public/js/supplier.js"}

doc_events = {
	# the supplier invoice and evidence photos follow the receipt into the Purchase Invoice
	"Purchase Invoice": {
		"validate": "hasr.receiving.set_supplier_invoice_no",
		"on_update": "hasr.receiving.copy_receipt_files_to_invoice",
	},
	# the approver said the supplier will not send the rest: the order closes with the receipt; a return to the
	# supplier of goods already invoiced gets its draft debit note
	"Purchase Receipt": {
		"on_submit": ["hasr.receiving.close_rest_of_order", "hasr.returns.return_receipt_submitted"],
	},
	# stock frozen for a count: every stock movement passes here
	"Stock Ledger Entry": {"validate": "hasr.stock_freeze.validate_sle"},
	# a count's reconciliation keeps "balance now + counted difference" and ends the freeze
	"Stock Reconciliation": {
		"before_validate": "hasr.counting.refresh_reconciliation",
		"on_submit": "hasr.counting.reconciliation_done",
		"on_cancel": "hasr.counting.reconciliation_cancelled",
	},
}

# open counts a supervisor counts in, and blind shipments and transfers a worker receives, stay out of their Desk lists and
# reports (blind counting and receiving)
permission_query_conditions = {
	"Hasr Count Session": "hasr.counting.count_query_conditions",
	"Hasr Receiving Session": "hasr.receiving.receiving_query_conditions",
	"Hasr Transfer": "hasr.transfers.transfer_query_conditions",
}
# the worker receiving a transfer counts blind: they do not open it in Desk, where the dispatched quantities are
has_permission = {"Hasr Transfer": "hasr.transfers.has_permission"}

scheduler_events = {
	"hourly": ["hasr.stock_freeze.release_expired_freezes"],
	"weekly": ["hasr.abc.recompute_abc_classes", "hasr.scorecard_email.send_weekly"],
}

# the activity log keeps a year by default; change it in Log Settings
default_log_clearing_doctypes = {"Hasr Activity Log": 365}

after_install = "hasr.install.after_install"
after_migrate = "hasr.install.after_migrate"

before_tests = "hasr.tests.utils.before_tests"

