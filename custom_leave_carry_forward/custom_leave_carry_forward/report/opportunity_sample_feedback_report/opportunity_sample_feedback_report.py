# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import getdate

from custom_leave_carry_forward import crm_data, report_utils as ru


PENDING = "Pending"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	status = filters.get("feedback_status")
	if status and status not in (*crm_data.FEEDBACK_STATUSES, PENDING):
		frappe.throw(_("Invalid Feedback Status: {0}").format(status))

	# Pending = a sample went out but the stage is not Won / Lost / Re-Sample yet
	pending = status == PENDING
	scope = frappe._dict(filters)
	scope.opportunity_stage = None if pending else (status or filters.get("opportunity_stage"))
	opportunities = [
		o
		for o in crm_data.get_opportunities(scope, from_date, to_date)
		if (o.sales_stage not in crm_data.FEEDBACK_STATUSES) == pending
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
	wanted_commercial = filters.get("commercial_code")
	data = []
	for o in opportunities:
		if pending and not codes.get(o.name):
			continue  # nothing was sent, so no feedback is awaited
		for code in codes.get(o.name) or [None]:
			if filters.get("development_code") and code != filters.development_code:
				continue
			if wanted_commercial and wanted_commercial not in commercial.get(code, []):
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
					"feedback_status": PENDING if pending else o.sales_stage,
					"feedback_date": None if pending else getdate(o.modified),
					"product_category": o.product_category,
					"product": o.custom_product_identification,
					"assign_to": o.assign_to,
					"development_code": code,
					"commercial_code": ", ".join(commercial.get(code, [])),
					"remarks": o.remarks,
				}
			)
	message = None
	if not data:
		message = _("No sampled Opportunities match the selected filters.")
	return get_columns(), data, message, get_chart(data), get_summary(data)


def get_summary(data):
	# one Opportunity can have several codes: count Opportunities, not rows
	stage_of = {r["opportunity"]: r["feedback_status"] for r in data}
	count = lambda value: sum(1 for v in stage_of.values() if v == value)  # noqa: E731
	total = len(stage_of)
	won, lost = count("Won"), count("Lost")
	return [
		ru.card(_("Sampled Opportunities"), total),
		ru.card(_("Won"), won, indicator="Green"),
		ru.card(_("Lost"), lost, indicator="Red"),
		ru.card(_("Re-Sample"), count("Re-Sample"), indicator="Orange"),
		ru.card(_("Pending Feedback"), count(PENDING), indicator="Orange"),
		ru.card(_("Won %"), ru.percent(won, total), "Percent", "Green"),
		ru.card(_("Lost %"), ru.percent(lost, total), "Percent", "Red"),
		ru.card(_("Codes Without Commercial Code"), sum(1 for r in data if r["development_code"] and not r["commercial_code"]), indicator="Orange"),
	]


def get_chart(data):
	stage_of = {r["opportunity"]: r["feedback_status"] for r in data}
	if not stage_of:
		return None
	labels = [*crm_data.FEEDBACK_STATUSES, PENDING]
	return {"data": {"labels": [_(x) for x in labels], "datasets": [{"name": _("Opportunities"), "values": [list(stage_of.values()).count(x) for x in labels]}]}, "type": "bar"}


def get_columns():
	return [
		{"label": _("Create Date"), "fieldname": "create_date", "fieldtype": "Date", "width": 100},
		{"label": _("Opportunity Number"), "fieldname": "opportunity", "fieldtype": "Link", "width": 150, "options": "Opportunity"},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 90},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "width": 110, "options": "Territory"},
		{"label": _("Marketing"), "fieldname": "marketing", "fieldtype": "Data", "width": 130},
		{"label": _("Opportunity Stage"), "fieldname": "stage", "fieldtype": "Link", "width": 120, "options": "Sales Stage"},
		{"label": _("Feedback Date (Last Updated)"), "fieldname": "feedback_date", "fieldtype": "Date", "width": 110},
		{"label": _("Product Category"), "fieldname": "product_category", "fieldtype": "Data", "width": 140},
		{"label": _("Product"), "fieldname": "product", "fieldtype": "Data", "width": 130},
		{"label": _("Activity Assigned To"), "fieldname": "assign_to", "fieldtype": "Data", "width": 150},
		{"label": _("Development Code"), "fieldname": "development_code", "fieldtype": "Link", "width": 150, "options": "Item"},
		{"label": _("Commercial Code"), "fieldname": "commercial_code", "fieldtype": "Data", "width": 150},
		{"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 280},
	]
