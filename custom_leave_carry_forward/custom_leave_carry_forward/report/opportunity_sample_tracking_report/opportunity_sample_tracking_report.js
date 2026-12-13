// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Opportunity Sample Tracking Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -1) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "opportunity", label: __("Opportunity Number"), fieldtype: "Link", options: "Opportunity" },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "development_code", label: __("Development Code"), fieldtype: "Link", options: "Item" },
		{ fieldname: "assigned_to", label: __("Assigned Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "dispatch_from", label: __("Dispatch Date From"), fieldtype: "Date" },
		{ fieldname: "dispatch_to", label: __("Dispatch Date To"), fieldtype: "Date" },
		{ fieldname: "dispatch_status", label: __("Dispatch Status"), fieldtype: "Select", options: ["", "Delivered", "In Transit", "Delayed"] },
		{ fieldname: "delay_days", label: __("Delayed After (Days)"), fieldtype: "Int", default: 7, description: __("No delivery date recorded this many days after dispatch = Delayed") },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && column.fieldname === "dispatch_status") {
			const colours = { Delivered: "#2fa36b", "In Transit": "#e07b00", Delayed: "#d63b3b" };
			value = `<span style="color:${colours[data.dispatch_status]};font-weight:600">${value}</span>`;
		}
		return value;
	},
};
