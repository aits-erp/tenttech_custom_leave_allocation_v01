// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Opportunity Sample Invoice vs Sales Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("Invoice From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("Invoice To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "opportunity", label: __("Opportunity Number"), fieldtype: "Link", options: "Opportunity" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "sample_code", label: __("Sample Sent Code"), fieldtype: "Link", options: "Item" },
		{ fieldname: "conversion_status", label: __("Conversion Status"), fieldtype: "Select", options: ["", "Not Converted", "Quoted", "Ordered", "Invoiced"] },
		{ fieldname: "document_type", label: __("Sales Document Type"), fieldtype: "Select", options: ["", "Quotation", "Sales Order", "Sales Invoice"] },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "conversion_status") {
			const colours = { "Not Converted": "#d63b3b", Quoted: "#e07b00", Ordered: "#e07b00", Invoiced: "#2fa36b" };
			value = `<span style="color:${colours[data.conversion_status]};font-weight:600">${value}</span>`;
		}
		if (data && column.fieldname === "rate_difference" && data.rate_difference < 0) {
			value = `<span style="color:#d63b3b">${value}</span>`;
		}
		return value;
	},
};
