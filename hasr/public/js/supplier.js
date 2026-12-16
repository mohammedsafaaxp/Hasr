// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

// The supplier's hasr scorecard: the dashboard, filtered to this supplier.
frappe.ui.form.on("Supplier", {
	refresh(frm) {
		if (frm.is_new() || !frappe.user.has_role(["Hasr Supervisor", "Stock Manager", "System Manager"])) return;
		frm.add_custom_button(__("Scorecard"), () => {
			frappe.route_options = { supplier: frm.doc.name };
			frappe.set_route("hasr-dashboard");
		});
	},
});
