// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

frappe.listview_settings["Hasr Transfer"] = {
	add_fields: ["status", "lost_in_transit"],
	get_indicator(doc) {
		if (doc.status === "Received" && doc.lost_in_transit) return [__("Lost in Transit"), "red", "lost_in_transit,=,1"];
		const colors = {
			Draft: "gray",
			"In Progress": "blue",
			"Pending Approval": "orange",
			"In Transit": "blue",
			Receiving: "blue",
			"Pending Receipt Approval": "orange",
			Received: "green",
			Cancelled: "gray",
		};
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
