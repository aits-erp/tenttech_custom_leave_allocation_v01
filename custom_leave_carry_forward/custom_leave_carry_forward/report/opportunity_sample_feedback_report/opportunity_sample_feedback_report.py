# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _

from custom_leave_carry_forward import crm_data, report_utils as ru


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	status = filters.get("feedback_status")
	if status and status not in crm_data.FEEDBACK_STATUSES:
		frappe.throw(_("Invalid Feedback Status: {0}").format(status))

	scope = frappe._dict(filters, opportunity_stage=status or filters.get("opportunity_stage"))
	opportunities = [
		o
		for o in crm_data.get_opportunities(scope, from_date, to_date)
		if o.sales_stage in crm_data.FEEDBACK_STATUSES
	]
	names = [o.name for o in opportunities]

	# development codes: what was dispatched or invoiced as a sample for the opportunity
	codes = {}
	for d in crm_data.get_sample_dispatches(names):
		found = codes.setdefault(d.opportunity, [])
		if d.development_code not in found:
			found.append(d.development_code)
	for opportunity, code in crm_data.get_sample_invoice_codes(names):
		found = codes.setdefault(opportunity, [])
		if code not in found:
			found.append(code)

	commercial = crm_data.commercial_codes([c for v in codes.values() for c in v])
	data = []
	for o in opportunities:
		for code in codes.get(o.name) or [None]:
			if filters.get("development_code") and code != filters.development_code:
				continue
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
					"assign_to": o.assign_to,
					"development_code": code,
					"commercial_code": ", ".join(commercial.get(code, [])),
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
		{"label": _("Opportunity Stage"), "fieldname": "stage", "fieldtype": "Link", "width": 120, "options": "Sales Stage"},
		{"label": _("Product Category"), "fieldname": "product_category", "fieldtype": "Data", "width": 140},
		{"label": _("Product"), "fieldname": "product", "fieldtype": "Data", "width": 130},
		{"label": _("Activity Assigned To"), "fieldname": "assign_to", "fieldtype": "Data", "width": 150},
		{"label": _("Development Code"), "fieldname": "development_code", "fieldtype": "Link", "width": 150, "options": "Item"},
		{"label": _("Commercial Code"), "fieldname": "commercial_code", "fieldtype": "Data", "width": 150},
		{"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 280},
	]
