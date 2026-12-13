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
		{ fieldname: "year", label: __("Year"), fieldtype: "Int", description: __("Alone: the whole year (replaces From / To Date). With Month: that month") },
		{
			fieldname: "item_category",
			label: __("Finished / Semi Finished"),
			fieldtype: "Select",
			options: ["", "Finished Goods", "Semi Finished Goods"],
		},
		{ fieldname: "item_code", label: __("Product"), fieldtype: "Link", options: "Item" },
		{ fieldname: "batch_no", label: __("Batch No."), fieldtype: "Link", options: "Batch" },
		{ fieldname: "work_order", label: __("Work Order"), fieldtype: "Link", options: "Work Order" },
		{
			fieldname: "work_order_status",
			label: __("Production Status"),
			fieldtype: "Select",
			options: ["", "Draft", "Not Started", "In Process", "Completed", "Stopped", "Closed", "No Work Order"],
		},
	],

	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (!data) return value;
		if (column.fieldname === "yield_pct" && data.yield_pct !== null && data.yield_pct !== undefined) {
			const colour = data.yield_pct < 80 ? "#d63b3b" : data.yield_pct < 95 ? "#e07b00" : "#2fa36b";
			value = `<span style="color:${colour};font-weight:600">${value}</span>`;
		}
		if (column.fieldname === "process_loss" && data.process_loss > 0) {
			value = `<span style="color:#d63b3b">${value}</span>`;
		}
		if (column.fieldname === "status") {
			const colours = { Completed: "#2fa36b", "In Process": "#e07b00", Stopped: "#d63b3b" };
			if (colours[data.status]) value = `<span style="color:${colours[data.status]}">${value}</span>`;
		}
		return value;
	},
};
