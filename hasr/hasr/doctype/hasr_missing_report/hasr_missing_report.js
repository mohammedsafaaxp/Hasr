// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

frappe.ui.form.on("Hasr Missing Report", {
	refresh(frm) {
		if (frm.doc.status === "Open") {
			frm.add_custom_button(__("Quick count"), () => {
				const d = new frappe.ui.Dialog({
					title: __("Count {0} now", [frm.doc.item_name || frm.doc.item_code]),
					fields: [
						{
							fieldname: "counter",
							fieldtype: "Link",
							options: "User",
							label: __("Who counts it"),
							reqd: 1,
							description: __("They get the count on their phone, for this item only."),
						},
					],
					primary_action_label: __("Start the count"),
					primary_action({ counter }) {
						frappe
							.call("hasr.api.missing.quick_count", { report: frm.doc.name, counter })
							.then((r) => {
								d.hide();
								frm.reload_doc();
								if (r.message) frappe.show_alert({ message: __("Count {0} started", [r.message]), indicator: "green" });
							});
					},
				});
				d.show();
			}).addClass("btn-primary");
			frm.add_custom_button(__("Dismiss"), () => {
				frappe.prompt(
					{ fieldname: "reason", fieldtype: "Small Text", label: __("Why"), reqd: 1 },
					({ reason }) =>
						frappe.call("hasr.api.missing.dismiss", { report: frm.doc.name, reason }).then(() => frm.reload_doc()),
					__("Dismiss the report"),
					__("Dismiss")
				);
			});
		}
	},
});
