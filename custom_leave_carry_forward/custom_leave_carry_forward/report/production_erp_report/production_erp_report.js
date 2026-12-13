// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["Production ERP Report"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{
			fieldname: "month",
			label: __("Month"),
			fieldtype: "Select",
			options: ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"],
			description: __("When set, replaces From / To Date"),
		},
		{ fieldname: "year", label: __("Year"), fieldtype: "Int", default: new Date().getFullYear(), depends_on: "eval:doc.month" },
		{
			fieldname: "item_category",
			label: __("Finished / Semi Finished"),
			fieldtype: "Select",
			options: ["", "Finished Goods", "Semi Finished Goods"],
		},
		{ fieldname: "item_code", label: __("Product"), fieldtype: "Link", options: "Item" },
		{
			fieldname: "work_order_status",
			label: __("Production Status"),
			fieldtype: "Select",
			options: ["", "Draft", "Not Started", "In Process", "Completed", "Stopped", "Closed", "No Work Order"],
		},
	],
};
