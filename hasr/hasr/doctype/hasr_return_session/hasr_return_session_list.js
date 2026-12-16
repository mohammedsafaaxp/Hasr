// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

frappe.listview_settings["Hasr Return Session"] = {
	add_fields: ["status"],
	get_indicator(doc) {
		const colors = { Draft: "gray", "In Progress": "blue", "Pending Approval": "orange", Approved: "green", Cancelled: "gray" };
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
