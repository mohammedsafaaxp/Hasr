// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

const HASR_RETURNS = "hasr.api.returns.";
const RETURN_COLORS = {
	Draft: "gray",
	"In Progress": "blue",
	"Pending Approval": "orange",
	Approved: "green",
	Cancelled: "gray",
};

frappe.ui.form.on("Hasr Return Session", {
	refresh(frm) {
		frm.disable_save();
		frm.page.set_indicator(__(frm.doc.status), RETURN_COLORS[frm.doc.status] || "gray");
		if (frappe.model.can_read("Hasr Activity Log")) {
			frm.add_custom_button(__("Activity"), () =>
				frappe.set_route("List", "Hasr Activity Log", { reference_doctype: frm.doctype, reference_name: frm.doc.name })
			);
		}
		if (frm.is_new()) return;
		frappe.call({ method: HASR_RETURNS + "get_review", args: { session: frm.doc.name } }).then((r) => {
			const data = r.message;
			hasr_render_return(frm, data);
			const is_supervisor = frappe.user.has_role(["Hasr Supervisor", "System Manager"]);
			if (is_supervisor && ["Draft", "In Progress", "Pending Approval"].includes(frm.doc.status)) {
				frm.add_custom_button(__("Cancel the return"), () =>
					frappe.confirm(__("Cancel this return? Nothing leaves the stock."), () =>
						hasr_return_call(frm, "cancel_session", { session: frm.doc.name })
					)
				);
			}
			if (frm.doc.status === "Pending Approval") {
				if (data.approval_block_reason) {
					frm.dashboard.set_headline(
						`<span class="text-muted">${frappe.utils.escape_html(data.approval_block_reason)}</span>`
					);
				} else {
					frm.add_custom_button(__("Send back"), () =>
						frappe.prompt(
							{ fieldname: "note", fieldtype: "Small Text", label: __("What should the worker fix?") },
							(v) => hasr_return_call(frm, "send_back", { session: frm.doc.name, note: v.note }, __("Sent back")),
							__("Send back"),
							__("Send back")
						)
					);
					frm.page.set_primary_action(__("Approve and create the return"), () => hasr_approve_return(frm));
				}
			}
			if (
				frm.doc.status === "Approved" &&
				data.can_create_debit_notes &&
				(data.receipts || []).some((g) => g.debit_note_needed)
			) {
				frm.add_custom_button(__("Prepare debit notes"), () =>
					hasr_return_call(frm, "prepare_debit_notes", { session: frm.doc.name }, __("Debit notes prepared"))
				);
			}
		});
	},
});

function hasr_return_call(frm, method, args, message) {
	return frappe.call({ method: HASR_RETURNS + method, args, freeze: true }).then((r) => {
		if (message) frappe.show_alert({ message, indicator: "green" });
		frm.reload_doc();
		return r.message;
	});
}

function hasr_approve_return(frm) {
	const d = new frappe.ui.Dialog({
		title: __("Approve and create the return"),
		fields: [
			{
				fieldtype: "HTML",
				options: `<p class="text-muted">${__(
					"One draft Purchase Receipt return is created for each receipt the goods came on. Stock leaves the warehouse only when it is submitted. What the supplier already invoiced gets a draft debit note once the return is submitted."
				)}</p>`,
			},
			{
				fieldname: "submit",
				fieldtype: "Check",
				label: __("Submit the returns now"),
				hidden: frappe.model.can_submit("Purchase Receipt") ? 0 : 1,
			},
		],
		primary_action_label: __("Approve"),
		primary_action(values) {
			d.hide();
			hasr_return_call(frm, "approve", { session: frm.doc.name, submit: values.submit ? 1 : 0 }, __("Return created"));
		},
	});
	d.show();
}

function hasr_render_return(frm, data) {
	const esc = frappe.utils.escape_html;
	const link = (doctype, name) =>
		name ? `<a href="/app/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${esc(name)}</a>` : "";
	let html = "";
	if ((data.problems || []).length) {
		html += `<div class="alert alert-warning">${data.problems.map(esc).join("<br>")}</div>`;
	}
	html += `<p>${__("Handed to {0}", [esc(data.driver_name || "-")])}${
		data.vehicle_plate ? " · " + esc(data.vehicle_plate) : ""
	}${data.handover_photo ? ` · <a href="${esc(data.handover_photo)}" target="_blank">${__("Signed handover paper")}</a>` : ""}</p>`;
	for (const g of data.receipts || []) {
		html += `<h5 style="margin-top:16px">${__("From {0}", [link("Purchase Receipt", g.purchase_receipt)])}`;
		if (g.invoiced_by.length) html += ` · ${__("invoiced by {0}", [g.invoiced_by.map((n) => link("Purchase Invoice", n)).join(", ")])}`;
		html += "</h5>";
		if (g.return_receipt) {
			const state = g.return_docstatus === 1 ? __("submitted") : g.return_docstatus === 2 ? __("cancelled") : __("draft");
			html += `<p>${__("Return {0} ({1})", [link("Purchase Receipt", g.return_receipt), state])}`;
			if (g.debit_note) html += ` · ${__("Debit note {0}", [link("Purchase Invoice", g.debit_note)])}`;
			html += "</p>";
		}
		if (g.debit_note_needed) {
			html += `<div class="alert alert-info">${__(
				"The supplier already invoiced these goods: a debit note is needed. Someone who makes Purchase Invoices prepares it here, or from the return with Create, Purchase Invoice."
			)}</div>`;
		} else if (g.invoiced_by.length && !g.debit_note && g.return_docstatus !== 1) {
			html += `<p class="text-muted">${__("A draft debit note is prepared when the return is submitted.")}</p>`;
		}
		html += `<table class="table table-bordered table-sm"><thead><tr><th>${__("Item")}</th><th>${__("Batch")}</th><th>${__(
			"Kind"
		)}</th><th class="text-right">${__("Quantity")}</th><th>${__("Reason")}</th><th>${__("Photo")}</th></tr></thead><tbody>`;
		for (const l of g.lines) {
			html += `<tr><td>${esc(l.item_name || l.item_code)}${l.scanned ? "" : ` <span class="text-muted">(${__("not scanned")})</span>`}</td>
				<td>${esc(l.batch_no || "")}${l.expiry_date ? " · " + frappe.datetime.str_to_user(l.expiry_date) : ""}</td>
				<td>${esc(__(l.return_type))}</td>
				<td class="text-right">${format_number(l.qty)} ${esc(__(l.stock_uom || ""))}</td>
				<td>${esc(l.reason ? __(l.reason) : "")}${l.note ? " · " + esc(l.note) : ""}</td>
				<td>${l.photo ? `<a href="${esc(l.photo)}" target="_blank"><img src="${esc(l.photo)}" style="max-height:48px"></a>` : ""}</td></tr>`;
		}
		html += "</tbody></table>";
	}
	frm.get_field("review_html").$wrapper.html(html);
}
