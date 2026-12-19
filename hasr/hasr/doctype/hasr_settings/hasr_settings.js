// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

frappe.ui.form.on("Hasr Settings", {
	refresh(frm) {
		if (frm.doc.weekly_scorecard && !frm.is_dirty()) {
			frm.add_custom_button(__("Send the scorecard now"), () =>
				frappe.call("hasr.scorecard_email.send_now").then((r) => {
					if (r.message) {
						frappe.show_alert({
							message: __("Scorecard sent to {0}", [r.message.recipients.join(", ")]),
							indicator: "green",
						});
					}
				})
			);
		}
	},
});
