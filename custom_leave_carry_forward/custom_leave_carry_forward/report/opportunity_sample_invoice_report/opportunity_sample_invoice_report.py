# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from custom_leave_carry_forward import crm_data, report_utils as ru


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	data = []
	for r in crm_data.get_sample_invoice_rows(filters, from_date, to_date):
		o = r.opportunity
		data.append(
			{
				"create_date": o.transaction_date,
				"opportunity": o.name,
				"customer_name": o.customer_name or r.customer,
				"location": o.location,
				"region": o.region,
				"marketing": o.marketing,
				"invoice": r.invoice,
				"invoice_date": r.invoice_date,
				"sample_code": r.sample_code,
				"qty": r.qty,
				"uom": r.uom,
				"rate_kg": r.rate_kg,
				"amount": r.amount,
				"amount_with_tax": r.amount_with_tax,
				"currency": r.currency,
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
		{"label": _("Invoice Number"), "fieldname": "invoice", "fieldtype": "Link", "width": 150, "options": "Sales Invoice"},
		{"label": _("Invoice Date"), "fieldname": "invoice_date", "fieldtype": "Date", "width": 100},
		{"label": _("Sample Sent Code"), "fieldname": "sample_code", "fieldtype": "Link", "width": 150, "options": "Item"},
		{"label": _("Quantity"), "fieldname": "qty", "fieldtype": "Float", "width": 90},
		{"label": _("UOM"), "fieldname": "uom", "fieldtype": "Link", "width": 70, "options": "UOM"},
		{"label": _("Rate KG"), "fieldname": "rate_kg", "fieldtype": "Currency", "options": "currency", "width": 100},
		{"label": _("Amount Without Tax"), "fieldname": "amount", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Amount With Tax"), "fieldname": "amount_with_tax", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "width": 80, "options": "Currency"},
	]
