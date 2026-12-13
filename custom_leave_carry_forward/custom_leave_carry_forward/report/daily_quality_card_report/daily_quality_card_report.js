// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Daily Quality Card Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "item_code", label: __("Product"), fieldtype: "Link", options: "Item" },
		{
			fieldname: "batch_no",
			label: __("Batch"),
			fieldtype: "Link",
			options: "Batch",
			get_query: () => {
				const item = frappe.query_report.get_filter_value("item_code");
				return { filters: item ? { item } : {} };
			},
		},
		{
			fieldname: "quality_status",
			label: __("Quality Status"),
			fieldtype: "Select",
			options: ["", "Approved", "Not Approved", "Under Deviation"],
		},
		{ fieldname: "include_draft", label: __("Include Draft"), fieldtype: "Check", default: 0 },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "quality_status" && data.quality_status) {
			const color = { Approved: "green", "Not Approved": "red", "Under Deviation": "orange" }[data.quality_status];
			value = `<span style="color:var(--${color}-600, ${color});font-weight:600">${value}</span>`;
		}
		return value;
	},
};
