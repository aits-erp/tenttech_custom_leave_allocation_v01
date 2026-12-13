# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from custom_leave_carry_forward import crm_data, report_utils as ru


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	data = []
	for o in crm_data.get_opportunities(filters, from_date, to_date):
		data.append(
			{
				"create_date": o.transaction_date,
				"opportunity": o.name,
				"customer_name": o.customer_name or o.party_name,
				"location": o.location,
				"region": o.region,
				"marketing": o.marketing,
				"stage": o.sales_stage,
				"product_category": o.product_category,
				"product": o.custom_product_identification,
				"target_date": o.expected_closing,
				"assign_to": o.assign_to,
				"remarks": o.remarks,
			}
		)
	return get_columns(), data


def get_columns():
	return [
		{"label": _("Create Date"), "fieldname": "create_date", "fieldtype": "Date", "width": 100},
		{"label": _("Opportunity Number"), "fieldname": "opportunity", "fieldtype": "Link", "width": 150, "options": "Opportunity"},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 90},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "width": 110, "options": "Territory"},
		{"label": _("Marketing"), "fieldname": "marketing", "fieldtype": "Data", "width": 130},
		{"label": _("Opportunity Stage"), "fieldname": "stage", "fieldtype": "Link", "width": 130, "options": "Sales Stage"},
		{"label": _("Product Category"), "fieldname": "product_category", "fieldtype": "Data", "width": 150},
		{"label": _("Product"), "fieldname": "product", "fieldtype": "Data", "width": 140},
		{"label": _("Target Date"), "fieldname": "target_date", "fieldtype": "Date", "width": 100},
		{"label": _("Assign To"), "fieldname": "assign_to", "fieldtype": "Data", "width": 150},
		{"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 300},
	]
