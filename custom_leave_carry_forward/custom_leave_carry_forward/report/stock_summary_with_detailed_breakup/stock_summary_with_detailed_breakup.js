// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

// Stock Summary With Detailed Breakup
(() => {
	const REPORT = "Stock Summary With Detailed Breakup";
	const API =
		"custom_leave_carry_forward.custom_leave_carry_forward.report.stock_summary_with_detailed_breakup.api";
	const LISTING_ONLY = "eval:doc.view == 'Balance Listing'";
	const VALIDATION = "Reverse Production Validation";
	const VALIDATION_ONLY = `eval:doc.view == '${VALIDATION}'`;

	const is_category_view = () => frappe.query_report.get_filter_value("view") !== "Balance Listing";
	const is_validation_view = () => frappe.query_report.get_filter_value("view") === VALIDATION;
	const escape = (value) => frappe.utils.escape_html(cstr(value));

	function show_transactions(data, column) {
		const filters = frappe.query_report.get_filter_values();
		frappe.call({
			method: `${API}.get_transactions`,
			args: {
				filters,
				category: data.category,
				item_code: data.item_code,
				column,
				kind: data.kind,
			},
			freeze: true,
			callback: ({ message }) => {
				const money = (v) => format_currency(v, message.currency);
				const body = message.rows
					.map(
						(r) => `<tr>
							<td>${frappe.datetime.str_to_user(r.posting_date)}</td>
							<td><a href="${frappe.utils.get_form_link(r.voucher_type, r.voucher_no)}" target="_blank">${escape(r.voucher_no)}</a><br>
								<small class="text-muted">${escape(__(r.voucher_type))}</small></td>
							<td>${escape(r.movement)}</td>
							<td>${escape(r.item_code)}</td>
							<td>${escape(r.warehouse)}</td>
							<td class="text-right">${format_number(r.qty)}</td>
							<td class="text-right">${money(r.value)}</td>
						</tr>`
					)
					.join("");
				const more =
					message.count > message.rows.length
						? `<p class="text-muted">${__("Showing {0} of {1} movements. Totals cover all of them.", [message.rows.length, message.count])}</p>`
						: "";
				const dialog = new frappe.ui.Dialog({
					title: [data.item_code || __(data.category || "All Categories"), __("Transactions")].join(" - "),
					size: "extra-large",
				});
				dialog.$body.html(
					`${more}<div style="overflow:auto"><table class="table table-bordered table-sm">
						<thead><tr><th>${__("Date")}</th><th>${__("Voucher")}</th><th>${__("Movement")}</th>
						<th>${__("Item")}</th><th>${__("Warehouse")}</th><th class="text-right">${__("Qty (+ in / - out)")}</th>
						<th class="text-right">${__("Value")}</th></tr></thead>
						<tbody>${body || `<tr><td colspan="7" class="text-muted">${__("No movements")}</td></tr>`}</tbody>
						<tfoot><tr><th colspan="5">${__("Total")}</th><th class="text-right">${format_number(message.qty)}</th>
						<th class="text-right">${money(message.value)}</th></tr></tfoot>
					</table></div>`
				);
				dialog.show();
			},
		});
	}

	function transactions_table(rows, columns, money, footer) {
		const body = rows
			.map(
				(r) =>
					`<tr>${columns
						.map(([, field, type]) => {
							const v = r[field];
							if (field === "voucher_no") {
								return `<td><a href="${frappe.utils.get_form_link(r.voucher_type, v)}" target="_blank">${escape(v)}</a><br>
									<small class="text-muted">${escape(__(r.voucher_type))}</small></td>`;
							}
							if (type === "date") return `<td>${frappe.datetime.str_to_user(v)}</td>`;
							if (type === "qty") return `<td class="text-right">${format_number(v)}</td>`;
							if (type === "money") return `<td class="text-right">${money(v)}</td>`;
							return `<td>${escape(v)}</td>`;
						})
						.join("")}</tr>`
			)
			.join("");
		const head = columns.map(([label, , type]) => `<th class="${["qty", "money"].includes(type) ? "text-right" : ""}">${label}</th>`).join("");
		return `<div style="overflow:auto"><table class="table table-bordered table-sm">
			<thead><tr>${head}</tr></thead>
			<tbody>${body || `<tr><td colspan="${columns.length}" class="text-muted">${__("None")}</td></tr>`}</tbody>
			${footer || ""}</table></div>`;
	}

	function show_validation_transactions(item_code) {
		frappe.call({
			method: `${API}.get_validation_transactions`,
			args: { filters: frappe.query_report.get_filter_values(), item_code },
			freeze: true,
			callback: ({ message: m }) => {
				const money = (v) => format_currency(v, m.currency);
				const total = (bucket) => m.totals[bucket] || { qty: 0, value: 0 };
				const more = (shown, count) =>
					count > shown ? `<p class="text-muted">${__("Showing {0} of {1}. Totals cover all of them.", [shown, count])}</p>` : "";
				const production = transactions_table(
					m.production,
					[
						[__("Date"), "posting_date", "date"],
						[__("Manufacture Entry"), "voucher_no"],
						[__("Work Order"), "work_order"],
						[__("Warehouse"), "warehouse"],
						[__("Qty"), "qty", "qty"],
						[__("Ledger Qty"), "ledger_qty", "qty"],
						[__("Amount"), "value", "money"],
						[__("Ledger Value"), "ledger_value", "money"],
					],
					money,
					`<tfoot><tr><th colspan="4">${__("Actual Production")}</th><th class="text-right">${format_number(m.production_qty)}</th>
						<th></th><th class="text-right">${money(m.production_value)}</th><th></th></tr></tfoot>`
				);
				const bucket_label = { production: __("Manufacture (ledger)"), out: m.outward_label, other: __("Other Movement") };
				m.ledger.forEach((r) => (r.bucket_label = bucket_label[r.bucket]));
				const summary = ["production", "out", "other"]
					.map(
						(b) => `<tr><td>${escape(bucket_label[b])}</td><td class="text-right">${format_number(total(b).qty)}</td>
							<td class="text-right">${money(total(b).value)}</td></tr>`
					)
					.join("");
				const ledger = transactions_table(
					m.ledger,
					[
						[__("Date"), "posting_date", "date"],
						[__("Voucher"), "voucher_no"],
						[__("Bucket"), "bucket_label"],
						[__("Movement"), "movement"],
						[__("Warehouse"), "warehouse"],
						[__("Qty (+ in / - out)"), "qty", "qty"],
						[__("Value"), "value", "money"],
					],
					money
				);
				const dialog = new frappe.ui.Dialog({
					title: `${item_code} - ${__("Reverse Production Validation")}`,
					size: "extra-large",
				});
				dialog.$body.html(
					`<h5>${__("Method 1: Manufacture entries (finished rows)")}</h5>${more(m.production.length, m.production_count)}${production}
					<h5>${__("Method 2: Stock Ledger movements in the period")}</h5>
					<table class="table table-bordered table-sm" style="width:auto"><thead><tr><th>${__("Bucket")}</th>
						<th class="text-right">${__("Qty")}</th><th class="text-right">${__("Value")}</th></tr></thead><tbody>${summary}</tbody></table>
					${more(m.ledger.length, m.ledger_count)}${ledger}`
				);
				dialog.show();
			},
		});
	}

	function format_validation_cell(value, row, column, data, default_formatter) {
		const field = column.fieldname;
		const type = data.row_type;
		if (type === "header") return `<strong>${escape(data[field] || "")}</strong>`;
		if (field === "label") {
			if (type === "item") {
				return `<a href="#" class="ssb-validate" data-item="${encodeURIComponent(data.item_code)}">${escape(data.label)}</a>`;
			}
			return ["title", "section", "total", "summary"].includes(type)
				? `<strong>${escape(data.label || "")}</strong>`
				: escape(data.label || "");
		}
		if (field === "status") {
			if (!data.status) return "";
			const ok = data.status === "MATCH";
			return `<span class="${ok ? "text-success" : "text-danger"}"><strong>${escape(__(data.status))}</strong></span>`;
		}
		if (["remarks", "item_name"].includes(field)) {
			return `<span title="${escape(data[field] || "")}">${escape(data[field] || "")}</span>`;
		}
		if (data[field] === undefined || data[field] === null) return "";
		let html = default_formatter(value, row, column, data);
		if (field.startsWith("unexplained_") && data[field]) html = `<span class="text-danger">${html}</span>`;
		if (["total", "summary"].includes(type)) html = `<strong>${html}</strong>`;
		return html;
	}

	function stock_ledger_link(data) {
		return `<a href="#" class="ssb-ledger" data-row='${encodeURIComponent(
			JSON.stringify({ i: data.item_code || "", w: data.warehouse || "" })
		)}'>${escape(data.label || __("View Ledger"))}</a>`;
	}

	function format_category_cell(value, row, column, data, default_formatter) {
		const field = column.fieldname;
		const type = data.row_type;

		if (type === "header") {
			return `<strong>${escape(data[field] || "")}</strong>`;
		}
		if (field === "label") {
			if (["item", "return", "mismatch"].includes(type)) return stock_ledger_link(data);
			return ["title", "section", "total"].includes(type)
				? `<strong>${escape(data.label || "")}</strong>`
				: escape(data.label || "");
		}
		if (field === "remarks") {
			const text = escape(data.remarks || "");
			return data.remarks === __("DIFFERENCE") ? `<span class="text-danger"><strong>${text}</strong></span>` : text;
		}
		if (data[field] === undefined || data[field] === null) return "";

		let html = default_formatter(value, row, column, data);
		const bucket = field.replace(/_(qty|val)$/, "");
		if (["summary", "item", "return"].includes(type) && ["in", "out", "other"].includes(bucket) && data[field]) {
			html = `<a href="#" class="ssb-drill" data-column="${bucket}" data-row='${encodeURIComponent(
				JSON.stringify({ category: data.category, item_code: data.item_code || "", kind: data.kind || "" })
			)}'>${$(`<div>${html}</div>`).text()}</a>`;
			html = `<div style="text-align:right">${html}</div>`;
		}
		if (type === "difference" && data[field]) html = `<span class="text-danger">${html}</span>`;
		if (type === "total") html = `<strong>${html}</strong>`;
		return html;
	}

	frappe.query_reports[REPORT] = {
		filters: [
			{
				fieldname: "view",
				label: __("View"),
				fieldtype: "Select",
				options: ["Category Summary", "Balance Listing", VALIDATION],
				default: "Category Summary",
			},
			{
				fieldname: "company",
				label: __("Company"),
				fieldtype: "Link",
				options: "Company",
				default: frappe.defaults.get_user_default("Company"),
				reqd: 1,
			},
			{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start() },
			{
				fieldname: "to_date",
				label: __("To Date"),
				fieldtype: "Date",
				default: frappe.datetime.get_today(),
				reqd: 1,
			},
			{ fieldname: "item_code", label: __("Item"), fieldtype: "Link", options: "Item" },
			{ fieldname: "item_group", label: __("Item Group"), fieldtype: "Link", options: "Item Group" },
			{
				fieldname: "warehouse",
				label: __("Warehouse / Warehouse Group"),
				fieldtype: "Link",
				options: "Warehouse",
				get_query: () => {
					const company = frappe.query_report.get_filter_value("company");
					return { filters: company ? { company } : {} };
				},
			},
			{ fieldname: "stock_uom", label: __("Stock UOM"), fieldtype: "Link", options: "UOM", depends_on: LISTING_ONLY },
			{ fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project", depends_on: LISTING_ONLY },
			{
				fieldname: "group_by",
				label: __("Group By"),
				fieldtype: "Select",
				options: ["Item and Warehouse", "Item", "Warehouse", "Item Group"],
				default: "Item and Warehouse",
				depends_on: LISTING_ONLY,
			},
			{
				fieldname: "qty_tolerance",
				label: __("Qty Tolerance"),
				fieldtype: "Float",
				depends_on: VALIDATION_ONLY,
				description: __("Blank = stock quantity precision"),
			},
			{
				fieldname: "value_tolerance",
				label: __("Value Tolerance"),
				fieldtype: "Currency",
				depends_on: VALIDATION_ONLY,
				description: __("Blank = currency precision"),
			},
			{
				fieldname: "include_zero_stock",
				label: __("Include Zero Stock"),
				fieldtype: "Check",
				default: 0,
				depends_on: LISTING_ONLY,
			},
		],

		formatter(value, row, column, data, default_formatter) {
			if (data && data.row_type && is_validation_view()) {
				return format_validation_cell(value, row, column, data, default_formatter);
			}
			if (data && data.row_type) {
				return format_category_cell(value, row, column, data, default_formatter);
			}
			if (column.fieldname === "ledger_link") {
				if (!data || (!data.item_code && !data.warehouse)) return ""; // total row
				return stock_ledger_link({ item_code: data.item_code, warehouse: data.warehouse });
			}
			return default_formatter(value, row, column, data);
		},

		get_datatable_options(options) {
			// sorting would scramble the sections of the category view
			if (is_category_view()) {
				options.columns.forEach((column) => (column.sortable = false));
			}
			return options;
		},

		onload(report) {
			// Drill down: open the standard Stock Ledger for the clicked item / warehouse
			report.page.main.on("click", "a.ssb-ledger", function (e) {
				e.preventDefault();
				const d = JSON.parse(decodeURIComponent($(this).attr("data-row")));
				const f = report.get_filter_values();
				const to_date = f.to_date || frappe.datetime.get_today();
				const from_date = f.from_date || frappe.datetime.add_months(to_date, -12); // Stock Ledger needs a start date
				const route = { company: f.company, from_date, to_date };
				if (d.i) route.item_code = d.i;
				if (d.w || f.warehouse) route.warehouse = d.w || f.warehouse;
				frappe.set_route("query-report", "Stock Ledger", route);
			});

			report.page.main.on("click", "a.ssb-validate", function (e) {
				e.preventDefault();
				show_validation_transactions(decodeURIComponent($(this).attr("data-item")));
			});

			report.page.main.on("click", "a.ssb-drill", function (e) {
				e.preventDefault();
				show_transactions(
					JSON.parse(decodeURIComponent($(this).attr("data-row"))),
					$(this).attr("data-column")
				);
			});

			report.page.add_inner_button(__("Download Excel (Report Format)"), () => {
				if (!is_category_view()) {
					frappe.msgprint(__("The formatted Excel is available in the Category Summary and Reverse Production Validation views."));
					return;
				}
				const filters = JSON.stringify(report.get_filter_values(true));
				window.open(`/api/method/${API}.download_excel?filters=${encodeURIComponent(filters)}`);
			});
			report.page.add_inner_button(__("Category Mapping"), () =>
				frappe.set_route("List", "Stock Category Mapping")
			);
		},
	};
})();
