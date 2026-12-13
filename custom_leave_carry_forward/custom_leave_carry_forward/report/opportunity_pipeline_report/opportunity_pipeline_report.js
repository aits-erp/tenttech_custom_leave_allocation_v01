// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Opportunity Pipeline Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "opportunity_stage", label: __("Opportunity Stage"), fieldtype: "Link", options: "Sales Stage" },
		{ fieldname: "product_category", label: __("Product Category"), fieldtype: "Link", options: "Item Group" },
		{ fieldname: "assigned_to", label: __("Assigned To"), fieldtype: "Link", options: "User" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: ["", "Open", "Quotation", "Replied", "Converted", "Lost", "Closed"] },
		{ fieldname: "target_from", label: __("Target Date From"), fieldtype: "Date" },
		{ fieldname: "target_to", label: __("Target Date To"), fieldtype: "Date" },
		{ fieldname: "open_only", label: __("Open Only"), fieldtype: "Check" },
		{ fieldname: "overdue_only", label: __("Overdue Only"), fieldtype: "Check" },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (data.overdue_days && ["target_date", "overdue_days"].includes(column.fieldname)) {
			value = `<span style="color:#d63b3b;font-weight:600">${value}</span>`;
		} else if (column.fieldname === "stage" && data.stage === "Won") {
			value = `<span style="color:#2fa36b;font-weight:600">${value}</span>`;
		} else if (column.fieldname === "stage" && data.stage === "Lost") {
			value = `<span style="color:#d63b3b">${value}</span>`;
		}
		return value;
	},
};
