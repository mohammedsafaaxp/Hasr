// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

const HASR_TRANSFERS = "hasr.api.transfers.";
const TRANSFER_COLORS = {
	Draft: "gray",
	"In Progress": "blue",
	"Pending Approval": "orange",
	"In Transit": "blue",
	Receiving: "blue",
	"Pending Receipt Approval": "orange",
	Received: "green",
	Cancelled: "gray",
};

frappe.ui.form.on("Hasr Transfer", {
	refresh(frm) {
		frm.disable_save();
		frm.page.set_indicator(__(frm.doc.status), TRANSFER_COLORS[frm.doc.status] || "gray");
		if (frappe.model.can_read("Hasr Activity Log")) {
			frm.add_custom_button(__("Activity"), () =>
				frappe.set_route("List", "Hasr Activity Log", { reference_doctype: frm.doctype, reference_name: frm.doc.name })
			);
		}
		if (frm.is_new()) return;
		frappe.call({ method: HASR_TRANSFERS + "get_review", args: { session: frm.doc.name } }).then((r) => {
			const data = r.message;
			hasr_render_transfer(frm, data);
			const is_supervisor = frappe.user.has_role(["Hasr Supervisor", "System Manager"]);
			if (is_supervisor && ["Draft", "In Progress", "Pending Approval"].includes(frm.doc.status)) {
				frm.add_custom_button(__("Cancel the transfer"), () =>
					frappe.confirm(__("Cancel this transfer? Nothing leaves the stock."), () =>
						hasr_transfer_call(frm, "cancel_transfer", { session: frm.doc.name })
					)
				);
			}
			if (!["Pending Approval", "Pending Receipt Approval"].includes(frm.doc.status)) return;
			if (data.approval_block_reason) {
				frm.dashboard.set_headline(`<span class="text-muted">${frappe.utils.escape_html(data.approval_block_reason)}</span>`);
				return;
			}
			frm.add_custom_button(__("Send back"), () =>
				frappe.prompt(
					{ fieldname: "note", fieldtype: "Small Text", label: __("What should the worker fix?") },
					(v) => hasr_transfer_call(frm, "send_back", { session: frm.doc.name, note: v.note }, __("Sent back")),
					__("Send back"),
					__("Send back")
				)
			);
			if (frm.doc.status === "Pending Approval") {
				frm.page.set_primary_action(__("Approve and send"), () =>
					frappe.confirm(
						__("The goods leave {0} into {1}: the Stock Entry into transit is submitted.", [
							frappe.utils.escape_html(data.from_warehouse),
							frappe.utils.escape_html(data.transit_warehouse),
						]),
						() => hasr_transfer_call(frm, "approve_dispatch", { session: frm.doc.name }, __("On the way"))
					)
				);
			} else {
				frm.page.set_primary_action(__("Approve the receipt"), () => hasr_approve_receipt(frm, data));
			}
		});
	},
});

function hasr_transfer_call(frm, method, args, message) {
	return frappe.call({ method: HASR_TRANSFERS + method, args, freeze: true }).then((r) => {
		if (message) frappe.show_alert({ message, indicator: "green" });
		frm.reload_doc();
		return r.message;
	});
}

function hasr_line_label(l) {
	return frappe.utils.escape_html(l.item_name || l.item_code) + (l.batch_no ? ` (${frappe.utils.escape_html(l.batch_no)})` : "");
}

// one choice per line that differs: what did not arrive (lost on the way, or back to the source) and extra units
function hasr_approve_receipt(frm, data) {
	const differing = (data.lines || []).filter((l) => l.short > 0 || l.extra > 0);
	const fields = [
		{
			fieldtype: "HTML",
			options: `<p class="text-muted">${__(
				"What arrived goes to {0}, damaged units to {1}. Decide what happens to each difference.",
				[frappe.utils.escape_html(data.to_warehouse), frappe.utils.escape_html(data.rejected_warehouse)]
			)}</p>`,
		},
	];
	differing.forEach((l, i) => {
		fields.push({ fieldtype: "Section Break", label: hasr_line_label(l) });
		if (l.short > 0) {
			fields.push({
				fieldname: `shortage_${i}`,
				fieldtype: "Select",
				label: __("{0} {1} did not arrive", [format_number(l.short), __(l.stock_uom || "")]),
				options: ["", "Lost in transit", "Back to source"].map((v) => ({ value: v, label: v ? __(v) : "" })),
				reqd: 1,
				description: __("Lost in transit: it stays in {0} and is reported. Back to source: it goes back to {1}.", [
					frappe.utils.escape_html(data.transit_warehouse),
					frappe.utils.escape_html(data.from_warehouse),
				]),
			});
		}
		if (l.extra > 0) {
			fields.push({
				fieldname: `over_${i}`,
				fieldtype: "Select",
				label: __("{0} {1} more than were sent", [format_number(l.extra), __(l.stock_uom || "")]),
				options: ["Not booked", "From source"].map((v) => ({ value: v, label: __(v) })),
				default: "Not booked",
				description: __("Not booked: a stock count settles them. From source: they were sent from {0} without being scanned.", [
					frappe.utils.escape_html(data.from_warehouse),
				]),
			});
		}
		fields.push({ fieldname: `note_${i}`, fieldtype: "Data", label: __("Reason") });
	});
	const d = new frappe.ui.Dialog({
		title: __("Approve the receipt"),
		fields,
		primary_action_label: __("Approve"),
		primary_action(values) {
			const decisions = differing.map((l, i) => ({
				key: l.key,
				shortage: values[`shortage_${i}`] || null,
				over: values[`over_${i}`] || null,
				note: values[`note_${i}`] || null,
			}));
			d.hide();
			hasr_transfer_call(frm, "approve_receipt", { session: frm.doc.name, decisions: JSON.stringify(decisions) }, __("Received"));
		},
	});
	d.show();
}

function hasr_render_transfer(frm, data) {
	const esc = frappe.utils.escape_html;
	const link = (doctype, name) =>
		name ? `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${esc(name)}</a>` : "";
	const num = (v) => (v === null || v === undefined ? "" : format_number(v));
	let html = "";
	if ((data.problems || []).length) {
		html += `<div class="alert alert-warning">${data.problems.map(esc).join("<br>")}</div>`;
	}
	if (data.lost_in_transit) {
		html += `<div class="alert alert-danger">${__("Part of this transfer was lost in transit and stays in {0}.", [esc(data.transit_warehouse)])}</div>`;
	}
	html += `<p>${esc(data.from_warehouse)} → ${esc(data.transit_warehouse || "")} → ${esc(data.to_warehouse)}`;
	if (data.material_request) html += ` · ${link("Material Request", data.material_request)}`;
	html += "</p>";
	html += `<p>${__("Driver")}: ${esc(data.driver_name || "-")}${data.vehicle_plate ? " · " + esc(data.vehicle_plate) : ""}`;
	if (data.seal_no) html += ` · ${__("Seal")}: ${esc(data.seal_no)}`;
	if (data.seal_photo) html += ` · <a href="${esc(data.seal_photo)}" target="_blank">${__("Seal photo")}</a>`;
	if (data.arrival_seal_no || data.seal_matches === false) {
		html += ` · ${__("On arrival")}: ${esc(data.arrival_seal_no || "-")}`;
		if (data.seal_matches === false) html += ` <span class="text-danger">${__("does not match")}</span>`;
	}
	html += "</p>";
	const entries = [
		[__("Into transit"), data.outgoing_entry],
		[__("Out of transit"), data.receipt_entry],
		[__("Extra units"), data.over_entry],
	].filter((e) => e[1]);
	if (entries.length) html += `<p>${entries.map((e) => `${e[0]}: ${link("Stock Entry", e[1])}`).join(" · ")}</p>`;

	const receipt = ["In Transit", "Receiving", "Pending Receipt Approval", "Received"].includes(data.status);
	html += `<table class="table table-bordered table-sm"><thead><tr><th>${__("Item")}</th><th>${__("Batch")}</th>`;
	if (data.material_request) html += `<th class="text-right">${__("Requested")}</th>`;
	html += `<th class="text-right">${__("Sent")}</th>`;
	if (receipt) {
		html += `<th class="text-right">${__("Arrived")}</th><th class="text-right">${__("Damaged")}</th><th class="text-right">${__(
			"Difference"
		)}</th><th>${__("Decision")}</th>`;
	}
	html += "</tr></thead><tbody>";
	for (const l of data.lines || []) {
		const scanned = receipt ? l.receipt_scanned : l.dispatch_scanned;
		html += `<tr><td>${esc(l.item_name || l.item_code)}${
			scanned || !(l.dispatched_qty || l.received_qty) ? "" : ` <span class="text-muted">(${__("not scanned")})</span>`
		}</td><td>${esc(l.batch_no || "")}${l.expiry_date ? " · " + frappe.datetime.str_to_user(l.expiry_date) : ""}</td>`;
		if (data.material_request) html += `<td class="text-right">${l.expected_qty ? num(l.expected_qty) : ""}</td>`;
		html += `<td class="text-right">${num(l.dispatched_qty)} ${esc(__(l.stock_uom || ""))}</td>`;
		if (receipt) {
			const diff = l.difference || 0;
			const cls = diff < 0 ? "text-danger" : diff > 0 ? "text-warning" : "";
			html += `<td class="text-right">${num(l.received_qty)}</td>`;
			html += `<td class="text-right">${l.damaged_qty ? num(l.damaged_qty) : ""}${
				l.damage_reason ? `<br><small>${esc(__(l.damage_reason))}${l.damage_note ? " · " + esc(l.damage_note) : ""}</small>` : ""
			}${l.damage_photo ? ` <a href="${esc(l.damage_photo)}" target="_blank"><img src="${esc(l.damage_photo)}" style="max-height:40px"></a>` : ""}</td>`;
			html += `<td class="text-right ${cls}">${diff ? (diff > 0 ? "+" : "") + num(diff) : ""}</td>`;
			const decision = [l.shortage_decision, l.over_decision].filter(Boolean).map((v) => esc(__(v)));
			html += `<td>${decision.join(" · ")}${l.decision_note ? " · " + esc(l.decision_note) : ""}</td>`;
		}
		html += "</tr>";
	}
	html += "</tbody></table>";
	frm.get_field("review_html").$wrapper.html(html);
}
