# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from custom_leave_carry_forward import crm_data, report_utils as ru


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	opportunities = {o.name: o for o in crm_data.get_opportunities(filters, from_date, to_date)}
	data = []
	for d in crm_data.get_sample_dispatches(list(opportunities), filters.get("development_code")):
		o = opportunities[d.opportunity]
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
				"assign_to": o.assign_to,
				"dispatch_date": d.dispatch_date,
				"courier": d.courier,
				"development_code": d.development_code,
				"qty": d.qty,
				"uom": d.uom,
				"delivery_date": d.delivery_date,
				"delivery_note": d.delivery_note,
			}
		)
	data.sort(key=lambda r: (r["create_date"], r["opportunity"], r["dispatch_date"], r["development_code"]))
	return get_columns(), data


def get_columns():
	return [
		{"label": _("Create Date"), "fieldname": "create_date", "fieldtype": "Date", "width": 100},
		{"label": _("Opportunity Number"), "fieldname": "opportunity", "fieldtype": "Link", "width": 150, "options": "Opportunity"},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 90},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "width": 110, "options": "Territory"},
		{"label": _("Marketing"), "fieldname": "marketing", "fieldtype": "Data", "width": 130},
		{"label": _("Opportunity Stage"), "fieldname": "stage", "fieldtype": "Link", "width": 120, "options": "Sales Stage"},
		{"label": _("Product Category"), "fieldname": "product_category", "fieldtype": "Data", "width": 140},
		{"label": _("Assign To"), "fieldname": "assign_to", "fieldtype": "Data", "width": 140},
		{"label": _("Date Dispatch"), "fieldname": "dispatch_date", "fieldtype": "Date", "width": 100},
		{"label": _("Courier Tracking Details"), "fieldname": "courier", "fieldtype": "Data", "width": 200},
		{"label": _("Development Code"), "fieldname": "development_code", "fieldtype": "Link", "width": 150, "options": "Item"},
		{"label": _("Quantity"), "fieldname": "qty", "fieldtype": "Float", "width": 90},
		{"label": _("UOM"), "fieldname": "uom", "fieldtype": "Link", "width": 70, "options": "UOM"},
		{"label": _("Delivery Date"), "fieldname": "delivery_date", "fieldtype": "Date", "width": 100},
		{"label": _("Delivery Note"), "fieldname": "delivery_note", "fieldtype": "Link", "width": 140, "options": "Delivery Note"},
	]
