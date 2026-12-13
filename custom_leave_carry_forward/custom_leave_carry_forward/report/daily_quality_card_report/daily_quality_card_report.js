// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Daily Quality Card Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "item_code", label: __("Product Code"), fieldtype: "Link", options: "Item" },
		{ fieldname: "item_name", label: __("Product Name"), fieldtype: "Data" },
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
		if (!data) return value;
		const colors = { Approved: "#2fa36b", "Not Approved": "#d63b3b", "Under Deviation": "#e07b00" };
		const color = colors[data.quality_status];
		if (column.fieldname === "quality_status" && color) {
			return `<span style="color:${color};font-weight:600">${value}</span>`;
		}
		// the rest of a rejected / deviation row is tinted so it stands out
		if (color && data.quality_status !== "Approved" && ["item_code", "item_name", "batch_no", "qty"].includes(column.fieldname)) {
			return `<span style="color:${color}">${value}</span>`;
		}
		return value;
	},
};
