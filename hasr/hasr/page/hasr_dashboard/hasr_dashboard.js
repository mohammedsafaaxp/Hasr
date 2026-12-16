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

	// every number says what it means and which way is better; every chart says what it shows,
	// how it is counted and how to read it
	function card(label, value, hint, better) {
		const tag = better === "up" ? __("Higher is better") : better === "down" ? __("Lower is better") : "";
		return `<div class="hasr-card"><div class="hasr-card-label">${esc(label)}</div>
			<div class="hasr-card-value">${value}</div><div class="hasr-card-hint">${esc(hint)}</div>
			${tag ? `<div class="hasr-better hasr-better-${better}">${esc(tag)}</div>` : ""}</div>`;
	}

	function section(title, hint, inner, id) {
		return `<section class="hasr-section"${id ? ` id="hasr-${id}"` : ""}><h4>${esc(title)}</h4><p class="hasr-hint">${esc(hint)}</p>${inner}</section>`;
	}

	function empty(text) {
		return `<div class="hasr-empty">${esc(text)}</div>`;
	}

	function explain(what, how, read) {
		return `<dl class="hasr-explain">
			<div><dt>${esc(__("What it shows"))}</dt><dd>${esc(what)}</dd></div>
			<div><dt>${esc(__("How it is counted"))}</dt><dd>${esc(how)}</dd></div>
			<div><dt>${esc(__("How to read it"))}</dt><dd>${esc(read)}</dd></div>
		</dl>`;
	}

	let charts = [];
	// a chart with its explanation; `spec` is null when there is nothing to draw
	function panel(title, spec, text, wide) {
		let body = empty(__("Nothing to show for these filters."));
		if (spec) {
			charts.push(spec);
			body = `<div class="hasr-chart" data-chart="${charts.length - 1}"></div>`;
		}
		return `<div class="hasr-panel${wide ? " hasr-wide" : ""}"><h5>${esc(title)}</h5>${body}${text}</div>`;
	}

	const any = (values) => values.some((v) => v);

	// horizontal bars drawn in HTML: full labels in any language, and they grow from the reading side
	function bars(rows, opts = {}) {
		const max = Math.max(...rows.map((r) => Math.abs(r[1] || 0)), 0);
		if (!max) return null;
		const fmt = opts.format || num;
		return `<div class="hasr-bars">${rows.map(([label, value]) => {
			const width = Math.max((Math.abs(value || 0) / max) * 100, value ? 2 : 0);
			const color = opts.color ? opts.color(value) : "#5e64ff";
			return `<div class="hasr-bar-row"><div class="hasr-bar-label">${esc(label)}</div>
				<div class="hasr-bar-track"><div class="hasr-bar" style="width:${width}%;background:${color}"></div></div>
				<div class="hasr-bar-value">${fmt(value)}</div></div>`;
		}).join("")}</div>`;
	}

	// like panel(), for bars(); `html` is null when there is nothing to draw
	function barPanel(title, html, text, wide) {
		return `<div class="hasr-panel${wide ? " hasr-wide" : ""}"><h5>${esc(title)}</h5>${html || empty(__("Nothing to show for these filters."))}${text}</div>`;
	}
	const signColor = (v) => (v < 0 ? "#ff5858" : "#29cd42");

	function guide() {
		return `<details class="hasr-guide" open><summary>${esc(__("How to read this dashboard"))}</summary><ul>
			<li>${esc(__("This page only reads. Nothing you do here changes a shipment, a count or the stock."))}</li>
			<li>${esc(__("The period is the last 30 days unless you change it. A shipment belongs to the day the counter handed it in for approval; a stock count to the day it was approved."))}</li>
			<li>${esc(__("The filters apply to the whole page, except that the supplier filter does not apply to stock counts. You only see the warehouses you are allowed to see."))}</li>
			<li>${esc(__("Under every number: what it means and whether higher or lower is better. Under every chart: what it shows, how it is counted and how to read it."))}</li>
			<li>${esc(__("A dash (—) means there is nothing to compute yet, for example no approved shipment in the period."))}</li>
		</ul></details>
		<nav class="hasr-jump">
			<a href="#hasr-receiving">${esc(__("Receiving"))}</a>
			<a href="#hasr-counting">${esc(__("Stock counts"))}</a>
			<a href="#hasr-suppliers">${esc(__("Supplier scorecard"))}</a>
			<a href="#hasr-operations">${esc(__("Operations"))}</a>
			<a href="#hasr-daily">${esc(__("Day by day"))}</a>
		</nav>`;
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
				<li>${esc(__("Over-receipts: lines that went over what may be received. Does not match: items the counter reported as different from the order. Unknown barcodes and Not on order: items scanned that the order does not know."))}</li>
				<li>${esc(__("No invoice number: shipments handed in without the supplier's invoice number. Sent back: shipments an approver returned to the counter."))}</li>
			</ul>`;
	}

	// ---------------------------------------------------------------- the other sections

	function receiving(r, c, series) {
		if (!r.shipments && !r.waiting_now && !c.states.some((s) => s.count)) {
			return empty(__("No shipments were handed in for these filters."));
		}
		const lo = c.line_outcomes;
		const pr = c.problems;
		const cards = `<div class="hasr-cards">
			${card(__("Shipments received"), num(r.shipments), __("Shipments the counters handed in for approval in the period: waiting, approved or sent back."))}
			${card(__("Waiting for approval now"), num(r.waiting_now), __("Shipments waiting for an approver at this moment, whatever the period. Goods wait at the door until they are approved."), "down")}
			${card(__("Time to approve (median)"), hours(r.median_hours_to_approve), __("Half of the approved shipments waited less than this after being handed in, half waited longer."), "down")}
			${card(__("Time to approve (90%)"), hours(r.p90_hours_to_approve), __("Nine in ten approved shipments waited less than this. Far above the median means a few shipments wait very long."), "down")}
			${card(__("Lines exactly as ordered"), pct(r.exact_lines_pct), __("Lines received exactly as still expected: nothing short, over, free or rejected. {0} of {1} lines.", [num(r.exact_lines), num(r.lines)]), "up")}
			${card(__("Sent back rate"), pct(r.sent_back_pct), __("Shipments an approver sent back to the counter to be corrected at least once. {0} shipments.", [num(r.sent_back)]), "down")}
		</div>`;
		const states = c.states;
		const wait = c.wait;
		const reasons = c.rejected_by_reason;
		const outcomes = [
			[__("Exactly as ordered"), lo.exact],
			[__("Short"), lo.short],
			[__("Over"), lo.over],
			[__("With rejected goods"), lo.rejected],
			[__("With free goods"), lo.free],
		];
		const problems = [
			[__("Over-receipts"), pr.over_receipts],
			[__("Does not match"), pr.mismatches],
			[__("Unknown barcodes"), pr.unknown_barcodes],
			[__("Not on order"), pr.not_on_order],
			[__("No invoice number"), pr.missing_invoice_no],
			[__("Sent back"), pr.sent_back],
		];
		const days = series.labels.map((l) => frappe.datetime.str_to_user(l));
		const exact = series.exact_pct;
		const exactDays = exact.map((v, i) => (v === null || v === undefined ? null : i)).filter((i) => i !== null);
		const grid = `<div class="hasr-panels">
			${panel(__("Where the shipments are"), any(states.map((s) => s.count)) && {
				type: "donut",
				data: { labels: states.map((s) => (s.status === "Open" ? __("Being received") : __(s.status))), datasets: [{ values: states.map((s) => s.count) }] },
				colors: ["#5e64ff", "#ffa00a", "#ff5858", "#29cd42"],
			}, explain(
				__("Every shipment of the period by where it is now: still being received, waiting for approval, sent back to the counter, or approved."),
				__("Shipments handed in during the period, by their status now; being received is counted at this moment, whatever the period."),
				__("Most should be approved. Many waiting means approvers are behind; many sent back means counting mistakes worth looking at."),
			))}
			${barPanel(__("How long shipments wait for approval"), bars(wait.map((w) => [__(w.label), w.count]), {
				color: (_v) => "#5e64ff",
			}), explain(
				__("Approved shipments grouped by how long they waited between the counter handing them in and the approval."),
				__("From the hand-in time on the shipment to the approve call in the activity log."),
				__("Most shipments should be in the first rows. The last rows are goods that stood at the door, often a day or more."),
			))}
			${barPanel(__("How the lines arrived"), lo.lines > 0 && bars(outcomes, {
				color: (v) => (v === lo.exact ? "#29cd42" : "#ffa00a"),
				format: (v) => `${num(v)} <span class="text-muted small">(${pct(Math.round((v * 1000) / lo.lines) / 10)})</span>`,
			}), explain(
				__("For the order lines in the period's shipments: how many came exactly as expected, short, over, with rejected goods or with free goods."),
				__("A line is short when less was paid for than was still expected, over when it went past what may be received. A line can be in more than one bar, so the bars do not add up to the total."),
				__("The first bar should be the longest. Short and over lines cost money: short is goods paid for but not delivered, over is goods you did not order."),
			))}
			${barPanel(__("Problems reported on shipments"), bars(problems, { color: (_v) => "#ff5858" }), explain(
				__("The problems found while receiving, by kind: over-receipts, items that did not match the order, unknown barcodes, items not on the order, shipments without the supplier's invoice number, and shipments sent back."),
				__("Counted on the period's shipments, the same figures as the supplier scorecard, added up for all suppliers."),
				__("A long bar tells you where to act: unknown barcodes mean items to set up in ERPNext, mismatches mean the supplier sends the wrong goods, sent back means counting mistakes."),
			))}
			${panel(__("Rejected goods by reason"), reasons.length > 0 && {
				type: "pie",
				data: { labels: reasons.map((x) => __(x.reason)), datasets: [{ values: reasons.map((x) => x.qty) }] },
			}, explain(
				__("The quantity rejected at the door in the period, by the reason the counter chose."),
				__("Rejected quantity on the shipments' lines, in stock units."),
				__("One big slice is one problem to raise with the suppliers, for example damaged goods from poor packing or short shelf life."),
			))}
			${panel(__("Lines exactly as ordered, day by day"), exactDays.length > 0 && {
				type: exactDays.length > 1 ? "line" : "bar",
				data: { labels: exactDays.map((i) => days[i]), datasets: [{ name: __("Lines exactly as ordered") + " %", values: exactDays.map((i) => exact[i]) }] },
				colors: ["#29cd42"],
				lineOptions: { dotSize: 4, spline: 0 },
				axisOptions: { xIsSeries: 1, xAxisMode: "tick" },
			}, explain(
				__("For each day: the share of the lines in that day's shipments that came exactly as expected."),
				__("Lines exactly as ordered divided by the lines in the shipments handed in that day; days without shipments are left out."),
				__("A line going up means suppliers deliver closer to the order. A sudden drop is a day worth opening."),
			))}
		</div>`;
		const items = c.problem_items.length
			? `<div class="hasr-table-wrap"><table class="table table-bordered table-sm"><thead><tr>
				<th>${__("Item")}</th><th>${__("Lines")}</th><th>${__("Short")}</th><th>${__("Over")}</th><th>${__("With rejected goods")}</th><th>${__("Rejected")}</th></tr></thead>
				<tbody>${c.problem_items.map((i) => `<tr><td><a href="/app/item/${encodeURIComponent(i.item_code)}">${esc(i.item_name || i.item_code)}</a> <span class="text-muted small">${esc(i.item_code)}</span></td>
					<td>${num(i.lines)}</td><td>${num(i.short)}</td><td>${num(i.over)}</td><td>${num(i.rejected)}</td><td>${pct(i.rejected_pct)}</td></tr>`).join("")}</tbody></table></div>`
			: empty(__("No item had a problem in these shipments."));
		return `${cards}${grid}
			<div class="hasr-panel hasr-wide"><h5>${esc(__("Items with the most problems"))}</h5>${items}${explain(
				__("The ten items whose lines were most often short, over or with rejected goods in the period's shipments."),
				__("For each item: lines received, and how many of them were short, over, or had rejected goods; Rejected is the rejected quantity against the quantity received."),
				__("Start with the items at the top: check their unit and barcode in ERPNext, and raise them with the supplier."),
			)}</div>`;
	}

	function counting(k, c) {
		if (!k.counts) return empty(__("No counts were approved for these filters."));
		const cards = `<div class="hasr-cards">
			${card(__("Counts approved"), num(k.counts), __("Stock counts approved in the period, with {0} counted lines.", [num(k.lines)]))}
			${card(__("Accuracy"), pct(k.accuracy_pct), __("Counted lines where the count matched the system balance exactly. {0} of {1} lines.", [num(k.exact_lines), num(k.lines)]), "up")}
			${card(__("Within tolerance"), pct(k.within_tolerance_pct), __("Counted lines whose difference stays within the tolerance set for the item's ABC class."), "up")}
			${card(__("Recount rate"), pct(k.recount_pct), __("Counted lines that had to be counted a second time because the first count was off. {0} lines in {1} counts.", [num(k.recount_lines), num(k.recounted_counts)]), "down")}
			${card(__("Difference value"), format_currency(k.net_value), __("What the differences are worth at the valuation rate: gains {0}, losses {1}. Below zero means stock is missing.", [format_currency(k.gain_value), format_currency(k.loss_value)]))}
		</div>`;
		const daily = c.daily;
		const classes = c.by_class;
		const reasons = c.by_reason;
		const whs = c.by_warehouse;
		const grid = `<div class="hasr-panels">
			${panel(__("Count accuracy, day by day"), daily.length > 0 && {
				type: daily.length > 1 ? "line" : "bar",
				data: {
					labels: daily.map((d) => frappe.datetime.str_to_user(d.day)),
					datasets: [{ name: __("Accuracy") + " %", values: daily.map((d) => d.accuracy_pct ?? 0) }],
				},
				colors: ["#29cd42"],
				lineOptions: { dotSize: 5, spline: 0 },
				tooltipOptions: { formatTooltipY: (v) => `${format_number(v, null, 1)}%` },
				axisOptions: { xIsSeries: 1, xAxisMode: "tick" },
			}, explain(
				__("For each day a count was approved: the accuracy of the lines counted in it."),
				__("Lines whose final count equals the system balance, divided by the counted lines, by approval day."),
				__("Accuracy should stay high and steady. A low day with many lines matters more than a low day with a few."),
			))}
			${barPanel(__("Accuracy by ABC class"), classes.length > 0 && bars(
				classes.map((x) => [`${x.abc ? __("Class {0}", [x.abc]) : __("No class")} · ${__("{0} lines", [num(x.lines)])}`, x.accuracy_pct ?? 0]),
				{ color: (v) => (v >= 95 ? "#29cd42" : v >= 80 ? "#ffa00a" : "#ff5858"), format: pct },
			), explain(
				__("Count accuracy for the items of each ABC class: A are the items that move the most value, C the least."),
				__("Lines with no difference divided by the counted lines, for each class the line had when it was counted."),
				__("Class A should be the most accurate: those items are worth the most. A low A bar is the first thing to fix."),
			))}
			${barPanel(__("Differences by reason"), reasons.length > 0 && bars(
				reasons.map((x) => [`${x.reason ? __(x.reason) : __("No reason")} · ${__("{0} lines", [num(x.lines)])}`, x.value]),
				{ color: signColor, format: (v) => format_currency(v) },
			), explain(
				__("What the counted differences are worth, by the reason the supervisor gave when approving."),
				__("Difference quantity times the valuation rate stored on the line, for lines with a difference; a loss is below zero."),
				__("The longest bar below zero is where stock goes missing: theft, damage, receiving or picking errors."),
			))}
			${panel(__("Gains and losses by warehouse"), whs.length > 0 && {
				type: "bar",
				data: {
					labels: whs.map((w) => w.warehouse),
					datasets: [
						{ name: __("Gains"), values: whs.map((w) => w.gain) },
						{ name: __("Losses"), values: whs.map((w) => w.loss) },
					],
				},
				colors: ["#29cd42", "#ff5858"],
			}, explain(
				__("For each warehouse: the value of the stock found over the system balance (gains) and under it (losses)."),
				__("Positive and negative differences at the valuation rate, added up separately; the ten warehouses with the largest losses."),
				__("Losses and gains in the same warehouse often mean goods are put in the wrong place or booked under the wrong item, not lost."),
			))}
		</div>`;
		const items = c.items.length
			? `<div class="hasr-table-wrap"><table class="table table-bordered table-sm"><thead><tr>
				<th>${__("Item")}</th><th>${__("Counts")}</th><th>${__("Difference")}</th><th>${__("Value")}</th></tr></thead>
				<tbody>${c.items.map((i) => `<tr><td><a href="/app/item/${encodeURIComponent(i.item_code)}">${esc(i.item_name || i.item_code)}</a> <span class="text-muted small">${esc(i.item_code)}</span></td>
					<td>${num(i.counts)}</td><td>${num(i.qty)}</td><td class="${i.value < 0 ? "text-danger" : ""}">${format_currency(i.value)}</td></tr>`).join("")}</tbody></table></div>`
			: empty(__("No counted item had a difference."));
		return `${cards}${grid}
			<div class="hasr-panel hasr-wide"><h5>${esc(__("Items with the largest differences"))}</h5>${items}${explain(
				__("The ten items whose counted differences were worth the most in the period, gains or losses."),
				__("For each item: the approved counts it had a difference in, the difference in stock units, and its value at the valuation rate."),
				__("Count these items more often, and check how they are received and picked."),
			)}</div>`;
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
			<div class="hasr-panel"><h5>${__("Scans per worker per day")}</h5>${workers}${explain(
				__("The ten workers who scanned the most per working day, in receiving and counting."),
				__("Scans that were applied and not undone, divided by the days the worker scanned at least once."),
				__("Compare workers doing the same work. A low number can mean slow work, or a lot of typing instead of scanning."),
			)}</div>
			<div class="hasr-panel"><h5>${__("Refused and failed calls")}</h5>${refused}${explain(
				__("Actions on the phones or in Desk that a rule or a permission refused, and errors, by action."),
				__("From the activity log, grouped by area, action and result; Last is the latest time it happened."),
				__("Refused is usually a rule doing its job, such as someone working on another person's shipment. Many errors of one action should be reported."),
			)}</div>
		</div>`;
	}

	function render() {
		const d = data;
		const f = d.filters;
		charts = [];
		const filtered = f.supplier ? `<p class="hasr-filtered">${__("Showing supplier {0}.", [`<b>${esc(f.supplier)}</b>`])} <a href="#" data-clear-supplier>${__("Show all suppliers")}</a></p>` : "";
		const s = d.series;
		const daily = panel(__("Shipments and scans, day by day"), (any(s.shipments) || any(s.scans)) && {
			type: "axis-mixed",
			data: {
				labels: s.labels.map((l) => frappe.datetime.str_to_user(l)),
				datasets: [
					{ name: __("Shipments"), values: s.shipments, chartType: "bar" },
					{ name: __("Scans"), values: s.scans, chartType: "line" },
				],
			},
			colors: ["#5e64ff", "#ffa00a"],
			axisOptions: { xIsSeries: 1, xAxisMode: "tick" },
		}, explain(
			__("How busy each day was: shipments handed in (bars) and scans applied in receiving and counting (line)."),
			__("Shipments by the day they were handed in; scans by the day they were made, without undone scans."),
			__("Use it to see the busy days of the week and plan people for them. A day with shipments but few scans means quantities were typed, not scanned."),
		), true);
		$body.html(`
			<style>
				.hasr-dash { padding-block: 12px; }
				.hasr-section { margin-block-end: 36px; scroll-margin-top: 80px; }
				.hasr-section h4 { margin-block-end: 2px; }
				.hasr-hint { color: var(--text-muted); font-size: 12px; margin-block-end: 10px; }
				.hasr-guide { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: 10px 14px; margin-block-end: 12px; background: var(--subtle-fg); }
				.hasr-guide summary { font-weight: 600; cursor: pointer; }
				.hasr-guide ul { margin: 8px 0 0; padding-inline-start: 18px; font-size: 13px; }
				.hasr-jump { display: flex; flex-wrap: wrap; gap: 8px; margin-block-end: 20px; }
				.hasr-jump a { border: 1px solid var(--border-color); border-radius: 999px; padding: 4px 12px; font-size: 13px; }
				.hasr-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; margin-block-end: 16px; }
				.hasr-card { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: 12px; text-align: start; display: flex; flex-direction: column; }
				.hasr-card-label { font-size: 12px; color: var(--text-muted); }
				.hasr-card-value { font-size: 22px; font-weight: 600; margin-block: 4px; }
				.hasr-card-hint { font-size: 11.5px; color: var(--text-muted); flex: 1; }
				.hasr-better { font-size: 11px; margin-block-start: 6px; font-weight: 600; }
				.hasr-better-up::before { content: "▲ "; color: var(--green-500, #29cd42); }
				.hasr-better-down::before { content: "▼ "; color: var(--red-500, #ff5858); }
				.hasr-panels { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 420px), 1fr)); gap: 16px; margin-block-end: 16px; }
				.hasr-panel { border: 1px solid var(--border-color); border-radius: var(--border-radius-md); padding: 12px; }
				.hasr-panel h5 { margin-block-end: 6px; }
				.hasr-wide { grid-column: 1 / -1; }
				.hasr-explain { margin: 8px 0 0; padding-block-start: 8px; border-block-start: 1px dashed var(--border-color); font-size: 12px; }
				.hasr-explain div { display: grid; grid-template-columns: 9em 1fr; gap: 8px; margin-block-end: 3px; }
				.hasr-explain dt { color: var(--text-muted); font-weight: 600; }
				.hasr-explain dd { margin: 0; }
				.hasr-table-wrap { overflow-x: auto; }
				.hasr-dash th, .hasr-dash td { text-align: start; vertical-align: top; }
				.hasr-sortable { cursor: pointer; white-space: nowrap; }
				.hasr-legend { color: var(--text-muted); font-size: 12px; padding-inline-start: 18px; }
				.hasr-empty { padding-block: 24px; text-align: center; color: var(--text-muted); }
				.hasr-bars { display: grid; gap: 8px; padding-block: 6px 4px; }
				.hasr-bar-row { display: grid; grid-template-columns: minmax(8em, 34%) 1fr auto; gap: 10px; align-items: center; font-size: 12.5px; }
				.hasr-bar-track { background: var(--subtle-fg); border-radius: 4px; height: 16px; overflow: hidden; }
				.hasr-bar { height: 100%; border-radius: 4px; }
				.hasr-bar-value { font-weight: 600; white-space: nowrap; min-width: 3em; text-align: end; }
				.hasr-two { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }
				.hasr-filtered { margin-block-end: 12px; }
				@media (max-width: 600px) { .hasr-explain div { grid-template-columns: 1fr; gap: 0; } }
			</style>
			${guide()}
			${filtered}
			${section(__("Receiving"), __("Shipments handed in during the period."), receiving(d.receiving, d.receiving_charts, s), "receiving")}
			${section(__("Stock counts"), __("Stock counts approved during the period. A supplier filter does not apply here."), counting(d.counting, d.counting_charts), "counting")}
			${section(__("Supplier scorecard"), __("Per supplier, for the shipments handed in during the period. Click a column to sort, a supplier to see only them."), scorecard(d.suppliers), "suppliers")}
			${section(__("Operations"), __("Work on the phones during the period."), operations(d.operations), "operations")}
			${section(__("Day by day"), __("Shipments handed in and scans applied each day."), daily, "daily")}
		`);
		$body.find("[data-chart]").each((_i, el) => {
			const spec = charts[Number(el.getAttribute("data-chart"))];
			new frappe.Chart(el, { height: 230, ...spec });
		});
		$body.find(".hasr-jump a").on("click", (e) => {
			e.preventDefault();
			const target = $body.find($(e.currentTarget).attr("href"))[0];
			if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
		});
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
