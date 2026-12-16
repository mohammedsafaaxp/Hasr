// Copyright (c) 2026, hasr contributors
// License: GNU General Public License v3. See LICENSE

// Figures for managers: the supplier scorecard first, then receiving, counting and operations.
// Read only. Every figure comes from hasr.api.dashboard and follows the filters and the user's warehouses.
frappe.pages["hasr-dashboard"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Hasr Dashboard"), single_column: true });
	const esc = frappe.utils.escape_html;
	const $body = $('<div class="hasr-dash"></div>').appendTo(page.main);
	let sort = { key: "score", asc: true };
	let data = null;

	const fields = {
		from_date: page.add_field({ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_days(frappe.datetime.get_today(), -29), change: load }),
		to_date: page.add_field({ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today(), change: load }),
		warehouse: page.add_field({ fieldname: "warehouse", label: __("Warehouse"), fieldtype: "Link", options: "Warehouse", change: load }),
		supplier: page.add_field({ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier", change: load }),
		company: page.add_field({ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", change: load }),
	};
	page.set_secondary_action(__("Refresh"), () => load());

	function num(v, suffix = "") {
		if (v === null || v === undefined) return "—";
		return `${format_number(v, null, Number.isInteger(v) ? 0 : 1)}${suffix}`;
	}
	const pct = (v) => num(v, "%");
	const hours = (v) => (v === null || v === undefined ? "—" : __("{0} h", [format_number(v, null, 1)]));

	function card(label, value, hint) {
		return `<div class="hasr-card"><div class="hasr-card-label">${esc(label)}</div>
			<div class="hasr-card-value">${value}</div><div class="hasr-card-hint">${esc(hint)}</div></div>`;
	}

	function section(title, hint, inner) {
		return `<section class="hasr-section"><h4>${esc(title)}</h4><p class="hasr-hint">${esc(hint)}</p>${inner}</section>`;
	}

	function empty(text) {
		return `<div class="hasr-empty">${esc(text)}</div>`;
	}

	// ---------------------------------------------------------------- supplier scorecard

	const COLUMNS = [
		["supplier_name", __("Supplier"), (r) => `<a href="#" data-supplier="${esc(r.supplier)}">${esc(r.supplier_name)}</a>`],
		["score", __("Score"), (r) => num(r.score)],
		["shipments", __("Shipments"), (r) => num(r.shipments)],
		["fill_rate", __("Fill rate"), (r) => pct(r.fill_rate)],
		["on_time_rate", __("On time"), (r) => pct(r.on_time_rate) + (r.orders ? ` <span class="text-muted small">(${num(r.orders)})</span>` : "")],
		["rejected_pct", __("Rejected"), (r) => pct(r.rejected_pct) + reasons(r.rejected_by_reason)],
		["over_receipts", __("Over-receipts"), (r) => num(r.over_receipts)],
		["mismatches", __("Does not match"), (r) => num(r.mismatches)],
		["unknown_barcodes", __("Unknown barcodes"), (r) => num(r.unknown_barcodes)],
		["not_on_order", __("Not on order"), (r) => num(r.not_on_order)],
		["missing_invoice_no", __("No invoice number"), (r) => num(r.missing_invoice_no)],
		["sent_back", __("Sent back"), (r) => num(r.sent_back)],
		["avg_hours_to_approve", __("Start to approval"), (r) => hours(r.avg_hours_to_approve)],
	];
	// numbers where a higher value is better: sorted from the lowest first, the others from the highest
	const HIGHER_IS_BETTER = ["score", "fill_rate", "on_time_rate", "shipments"];

	function reasons(by) {
		const parts = Object.entries(by || {}).map(([k, v]) => `${esc(__(k))}: ${num(v)}`);
		return parts.length ? `<div class="text-muted small">${parts.join(" · ")}</div>` : "";
	}

	function scorecard(rows) {
		if (!rows.length) return empty(__("No shipments were handed in for these filters."));
		const sorted = [...rows].sort((a, b) => {
			const x = a[sort.key], y = b[sort.key];
			if (x === y) return 0;
			if (x === null || x === undefined) return 1;
			if (y === null || y === undefined) return -1;
			const cmp = typeof x === "string" ? x.localeCompare(y) : x - y;
			return sort.asc ? cmp : -cmp;
		});
		const head = COLUMNS.map(([key, label]) => {
			const mark = sort.key === key ? (sort.asc ? " ▲" : " ▼") : "";
			return `<th data-sort="${key}" class="hasr-sortable">${esc(label)}${mark}</th>`;
		}).join("");
		const body = sorted.map((r) => `<tr>${COLUMNS.map(([, , cell]) => `<td>${cell(r)}</td>`).join("")}</tr>`).join("");
		return `<div class="hasr-table-wrap"><table class="table table-bordered table-sm"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
			<ul class="hasr-legend">
				<li>${esc(__("Score: the mean of fill rate, on-time rate and the share not rejected, less 5 points for each problem report per shipment. Lowest first."))}</li>
				<li>${esc(__("Fill rate: quantity paid for in these shipments (at most what was ordered) against the ordered quantity of the order lines they covered."))}</li>
				<li>${esc(__("On time: orders whose first shipment started in the period on or before the order's required-by date."))}</li>
				<li>${esc(__("Rejected: rejected quantity against the quantity received, by reason."))}</li>
				<li>${esc(__("Start to approval: average time from starting to receive a shipment to its approval."))}</li>
			</ul>`;
	}

	// ---------------------------------------------------------------- the other sections

	function receiving(r) {
		if (!r.shipments && !r.waiting_now) return empty(__("No shipments were handed in for these filters."));
		return `<div class="hasr-cards">
			${card(__("Shipments received"), num(r.shipments), __("Shipments handed in for approval in the period."))}
			${card(__("Waiting for approval now"), num(r.waiting_now), __("Shipments waiting for an approver at this moment."))}
			${card(__("Time to approve (median)"), hours(r.median_hours_to_approve), __("Half of the approved shipments waited less than this after being handed in."))}
			${card(__("Time to approve (90%)"), hours(r.p90_hours_to_approve), __("Nine in ten approved shipments waited less than this."))}
			${card(__("Lines exactly as ordered"), pct(r.exact_lines_pct), __("Lines received exactly as still expected: nothing over, free or rejected."))}
			${card(__("Sent back rate"), pct(r.sent_back_pct), __("Shipments an approver sent back to be corrected at least once."))}
		</div>`;
	}

	function counting(c) {
		if (!c.counts) return empty(__("No counts were approved for these filters."));
		return `<div class="hasr-cards">
			${card(__("Counts approved"), num(c.counts), __("Stock counts approved in the period."))}
			${card(__("Accuracy"), pct(c.accuracy_pct), __("Counted lines with no difference from the system balance."))}
			${card(__("Within tolerance"), pct(c.within_tolerance_pct), __("Counted lines whose difference is within the item's tolerance."))}
			${card(__("Recount rate"), pct(c.recount_pct), __("Counted lines that had to be counted a second time."))}
			${card(__("Difference value"), format_currency(c.net_value), __("Value of the differences: gains {0}, losses {1}.", [format_currency(c.gain_value), format_currency(c.loss_value)]))}
		</div>`;
	}

	function operations(o) {
		const workers = o.workers.length
			? `<table class="table table-bordered table-sm"><thead><tr><th>${__("Worker")}</th><th>${__("Scans")}</th><th>${__("Days")}</th><th>${__("Scans per day")}</th></tr></thead>
				<tbody>${o.workers.map((w) => `<tr><td>${esc(w.full_name)}</td><td>${num(w.scans)}</td><td>${num(w.days)}</td><td>${num(w.per_day)}</td></tr>`).join("")}</tbody></table>`
			: empty(__("No scans for these filters."));
		const refused = o.refused.length
			? `<table class="table table-bordered table-sm"><thead><tr><th>${__("Area")}</th><th>${__("Action")}</th><th>${__("Status")}</th><th>${__("Calls")}</th><th>${__("Last")}</th></tr></thead>
				<tbody>${o.refused.map((r) => `<tr><td>${esc(__(r.area))}</td><td><code>${esc(r.action)}</code></td><td>${esc(__(r.status))}</td><td>${num(r.calls)}</td><td>${frappe.datetime.str_to_user(r.last_at)}</td></tr>`).join("")}</tbody></table>`
			: empty(__("No refused or failed calls for these filters."));
		return `<div class="hasr-two">
			<div><h5>${__("Scans per worker per day")}</h5><p class="hasr-hint">${esc(__("Scans that were applied, divided by the days the worker scanned. Top ten."))}</p>${workers}</div>
			<div><h5>${__("Refused and failed calls")}</h5><p class="hasr-hint">${esc(__("From the activity log: calls a rule or a permission refused, and errors, by action."))}</p>${refused}</div>
		</div>`;
	}

	function render() {
		const d = data;
		const f = d.filters;
		const filtered = f.supplier ? `<p class="hasr-filtered">${__("Showing supplier {0}.", [`<b>${esc(f.supplier)}</b>`])} <a href="#" data-clear-supplier>${__("Show all suppliers")}</a></p>` : "";
		$body.html(`
			<style>
				.hasr-dash { padding-block: 12px; }
				.hasr-section { margin-block-end: 28px; }
				.hasr-section h4 { margin-block-end: 2px; }
				.hasr-hint { color: var(--text-muted); font-size: 12px; margin-block-end: 10px; }
				.hasr-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 12px; }
				.hasr-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: 12px; text-align: start; }
				.hasr-card-label { font-size: 12px; color: var(--text-muted); }
				.hasr-card-value { font-size: 22px; font-weight: 600; margin-block: 4px; }
				.hasr-card-hint { font-size: 11px; color: var(--text-muted); }
				.hasr-table-wrap { overflow-x: auto; }
				.hasr-dash th, .hasr-dash td { text-align: start; vertical-align: top; }
				.hasr-sortable { cursor: pointer; white-space: nowrap; }
				.hasr-legend { color: var(--text-muted); font-size: 12px; padding-inline-start: 18px; }
				.hasr-empty { padding-block: 24px; text-align: center; color: var(--text-muted); }
				.hasr-two { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 20px; }
				.hasr-filtered { margin-block-end: 12px; }
			</style>
			${filtered}
			${section(__("Supplier scorecard"), __("Per supplier, for the shipments handed in during the period. Click a column to sort, a supplier to see only them."), scorecard(d.suppliers))}
			${section(__("Receiving"), __("Shipments handed in during the period."), receiving(d.receiving))}
			${section(__("Stock counts"), __("Stock counts approved during the period. A supplier filter does not apply here."), counting(d.counting))}
			${section(__("Operations"), __("Work on the phones during the period."), operations(d.operations))}
			${section(__("Day by day"), __("Shipments handed in and scans applied each day."), '<div class="hasr-chart"></div>')}
		`);
		const s = d.series;
		if (s.shipments.some(Boolean) || s.scans.some(Boolean)) {
			new frappe.Chart($body.find(".hasr-chart")[0], {
				type: "axis-mixed",
				height: 240,
				data: {
					labels: s.labels.map((l) => frappe.datetime.str_to_user(l)),
					datasets: [
						{ name: __("Shipments"), values: s.shipments, chartType: "bar" },
						{ name: __("Scans"), values: s.scans, chartType: "line" },
					],
				},
				axisOptions: { xIsSeries: 1, xAxisMode: "tick" },
			});
		} else {
			$body.find(".hasr-chart").html(empty(__("Nothing happened in this period.")));
		}
		$body.find("[data-sort]").on("click", (e) => {
			const key = $(e.currentTarget).attr("data-sort");
			sort = sort.key === key ? { key, asc: !sort.asc } : { key, asc: HIGHER_IS_BETTER.includes(key) };
			render();
		});
		$body.find("[data-supplier]").on("click", (e) => {
			e.preventDefault();
			fields.supplier.set_value($(e.currentTarget).attr("data-supplier"));
		});
		$body.find("[data-clear-supplier]").on("click", (e) => {
			e.preventDefault();
			fields.supplier.set_value("");
		});
	}

	let pending = null;
	function load() {
		const args = {};
		for (const [key, field] of Object.entries(fields)) args[key] = field.get_value() || null;
		const call = frappe.call({ method: "hasr.api.dashboard.get_dashboard", type: "GET", args });
		pending = call;
		call.then((r) => {
			if (call !== pending) return; // a newer filter change is on its way
			data = r.message;
			render();
		});
	}

	page.hasr_apply_route_options = () => {
		const opts = frappe.route_options || {};
		frappe.route_options = null;
		let changed = false;
		for (const key of Object.keys(fields)) {
			if (opts[key] !== undefined) {
				fields[key].set_value(opts[key]);
				changed = true;
			}
		}
		return changed;
	};
	wrapper.hasr_page = page;
	if (!page.hasr_apply_route_options()) load();
};

frappe.pages["hasr-dashboard"].on_page_show = function (wrapper) {
	// opened again from a Supplier's "Scorecard" button: take its filter
	if (wrapper.hasr_page && frappe.route_options) wrapper.hasr_page.hasr_apply_route_options();
};
