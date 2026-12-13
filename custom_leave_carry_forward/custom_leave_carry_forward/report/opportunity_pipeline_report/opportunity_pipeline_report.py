# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import getdate

from custom_leave_carry_forward import crm_data, report_utils as ru


CLOSED_STATUSES = ("Converted", "Lost", "Closed")
CLOSED_STAGES = ("Won", "Lost")
STATUSES = ("Open", "Quotation", "Replied", "Converted", "Lost", "Closed")


def is_open(o):
	"""Still being worked on: neither the Opportunity status nor the stage says it is finished."""
	return o.status not in CLOSED_STATUSES and o.sales_stage not in CLOSED_STAGES


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	target_from = getdate(filters.target_from) if filters.get("target_from") else None
	target_to = getdate(filters.target_to) if filters.get("target_to") else None
	if target_from and target_to and target_from > target_to:
		frappe.throw(_("Target From Date cannot be greater than Target To Date"))
	if filters.get("status") and filters.status not in STATUSES:
		frappe.throw(_("Invalid Status: {0}").format(filters.status))
	today = ru.today()

	data = []
	for o in crm_data.get_opportunities(filters, from_date, to_date):
		target = getdate(o.expected_closing) if o.expected_closing else None
		open_now = is_open(o)
		overdue_days = (today - target).days if (open_now and target and target < today) else 0
		if filters.get("status") and o.status != filters.status:
			continue
		if (target_from or target_to) and (not target or (target_from and target < target_from) or (target_to and target > target_to)):
			continue
		if filters.get("overdue_only") and not overdue_days:
			continue
		if filters.get("open_only") and not open_now:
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
				"status": o.status,
				"product_category": o.product_category,
				"product": o.custom_product_identification,
				"target_date": o.expected_closing,
				"days_open": (today - getdate(o.transaction_date)).days if open_now else None,
				"overdue_days": overdue_days,
				"assign_to": o.assign_to,
				"remarks": o.remarks,
				"is_open": 1 if open_now else 0,
				"no_target": 1 if (open_now and not target) else 0,
			}
		)
	message = None
	if not data:
		message = _("No Opportunities match the selected filters.")
	return get_columns(), data, message, get_chart(data), get_summary(data)


def get_summary(data):
	total = len(data)
	open_rows = [r for r in data if r["is_open"]]
	overdue = sum(1 for r in data if r["overdue_days"])
	converted = sum(1 for r in data if r["status"] == "Converted" or r["stage"] == "Won")
	lost = sum(1 for r in data if r["status"] == "Lost" or r["stage"] == "Lost")
	return [
		ru.card(_("Total Opportunities"), total),
		ru.card(_("Open Opportunities"), len(open_rows), indicator="Orange"),
		ru.card(_("Overdue (Target Date Passed)"), overdue, indicator="Red"),
		ru.card(_("Open Without Target Date"), sum(r["no_target"] for r in data), indicator="Orange"),
		ru.card(_("Won / Converted"), converted, indicator="Green"),
		ru.card(_("Lost"), lost, indicator="Red"),
		ru.card(_("Conversion %"), ru.percent(converted, total), "Percent", "Green"),
		ru.card(_("Overdue % of Open"), ru.percent(overdue, len(open_rows)), "Percent", "Red"),
	]


def get_chart(data):
	counts = {}
	for r in data:
		counts[r["stage"] or _("(no stage)")] = counts.get(r["stage"] or _("(no stage)"), 0) + 1
	if not counts:
		return None
	return {"data": {"labels": list(counts), "datasets": [{"name": _("Opportunities"), "values": list(counts.values())}]}, "type": "bar"}


def get_columns():
	return [
		{"label": _("Create Date"), "fieldname": "create_date", "fieldtype": "Date", "width": 100},
		{"label": _("Opportunity Number"), "fieldname": "opportunity", "fieldtype": "Link", "width": 150, "options": "Opportunity"},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Location"), "fieldname": "location", "fieldtype": "Data", "width": 90},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "width": 110, "options": "Territory"},
		{"label": _("Marketing"), "fieldname": "marketing", "fieldtype": "Data", "width": 130},
		{"label": _("Opportunity Stage"), "fieldname": "stage", "fieldtype": "Link", "width": 130, "options": "Sales Stage"},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 90},
		{"label": _("Product Category"), "fieldname": "product_category", "fieldtype": "Data", "width": 150},
		{"label": _("Product"), "fieldname": "product", "fieldtype": "Data", "width": 140},
		{"label": _("Target Date"), "fieldname": "target_date", "fieldtype": "Date", "width": 100},
		{"label": _("Days Open"), "fieldname": "days_open", "fieldtype": "Int", "width": 80},
		{"label": _("Days Overdue"), "fieldname": "overdue_days", "fieldtype": "Int", "width": 90},
		{"label": _("Assign To"), "fieldname": "assign_to", "fieldtype": "Data", "width": 150},
		{"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 300},
	]
