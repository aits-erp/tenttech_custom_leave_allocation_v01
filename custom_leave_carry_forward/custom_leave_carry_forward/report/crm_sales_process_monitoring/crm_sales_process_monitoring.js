// Copyright (c) 2026, Sukku and contributors
// For license information, please see license.txt

frappe.query_reports["CRM Sales Process Monitoring"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.add_months(frappe.datetime.get_today(), -3) },
		{ fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
		{ fieldname: "opportunity", label: __("Opportunity Number"), fieldtype: "Link", options: "Opportunity" },
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "region", label: __("Region"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "marketing_person", label: __("Marketing Person"), fieldtype: "Link", options: "User" },
		{ fieldname: "assigned_to", label: __("Assigned Person"), fieldtype: "Link", options: "User" },
		{
			fieldname: "current_stage",
			label: __("Current Stage"),
			fieldtype: "Select",
			options: [
				"",
				"Opportunity Generation",
				"R&D Evaluation and Sample Request",
				"Customer Trial and Feedback",
				"Opportunity Status Update",
				"Quotation and Price Approval",
				"Sales Order Creation",
				"Order Planning and Stock Check",
				"Dispatch and Delivery",
			],
		},
		{ fieldname: "delay_status", label: __("Delay / Overdue Status"), fieldtype: "Select", options: ["", "Overdue", "On Track", "No Date Set", "Completed", "Closed"] },
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (column.fieldname === "delay_status") {
			const colours = { Overdue: "#d63b3b", "On Track": "#2fa36b", "No Date Set": "#e07b00", Completed: "#2fa36b", Closed: "#8d99a6" };
			value = `<span style="color:${colours[data.delay_status]};font-weight:600">${value}</span>`;
		} else if (data.delay_status === "Overdue" && ["next_follow_up", "delay_days"].includes(column.fieldname)) {
			value = `<span style="color:#d63b3b;font-weight:600">${value}</span>`;
		}
		return value;
	},
};
