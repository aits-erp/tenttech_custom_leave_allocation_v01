// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Opportunity Sample Feedback Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "opportunity", label: __("Opportunity Number"), fieldtype: "Link", options: "Opportunity" },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "feedback_status", label: __("Feedback Status"), fieldtype: "Select", options: ["", "Won", "Lost", "Re-Sample", "Pending"] },
		{ fieldname: "development_code", label: __("Development Code"), fieldtype: "Link", options: "Item" },
		{ fieldname: "commercial_code", label: __("Commercial Code"), fieldtype: "Link", options: "Item" },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "stage") {
			const colours = { Won: "#2fa36b", Lost: "#d63b3b", "Re-Sample": "#e07b00" };
			if (colours[data.stage]) value = `<span style="color:${colours[data.stage]};font-weight:600">${value}</span>`;
		}
		return value;
	},
};
