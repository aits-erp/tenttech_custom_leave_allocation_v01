// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Opportunity Sample Invoice Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("Invoice From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("Invoice To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "opportunity", label: __("Opportunity Number"), fieldtype: "Link", options: "Opportunity" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "invoice", label: __("Invoice Number"), fieldtype: "Link", options: "Sales Invoice" },
		{ fieldname: "sample_code", label: __("Sample Sent Code"), fieldtype: "Link", options: "Item" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
	],
};
