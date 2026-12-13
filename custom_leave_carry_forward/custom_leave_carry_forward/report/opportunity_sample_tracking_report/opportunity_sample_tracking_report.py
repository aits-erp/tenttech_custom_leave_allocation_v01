# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import cint, getdate

from custom_leave_carry_forward import crm_data, report_utils as ru


DISPATCH_STATUSES = ("Delivered", "In Transit", "Delayed")
DEFAULT_DELAY_DAYS = 7


def dispatch_status(dispatch_date, delivery_date, today, delay_days):
	"""Delivered = a delivery date on or before today is recorded on the Delivery Note.
	Delayed = no delivery date recorded and more than ``delay_days`` since dispatch. Else In Transit."""
	if delivery_date and getdate(delivery_date) <= today:
		return "Delivered"
	if (today - getdate(dispatch_date)).days > delay_days:
		return "Delayed"
	return "In Transit"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	dispatch_from = getdate(filters.dispatch_from) if filters.get("dispatch_from") else None
	dispatch_to = getdate(filters.dispatch_to) if filters.get("dispatch_to") else None
	if dispatch_from and dispatch_to and dispatch_from > dispatch_to:
		frappe.throw(_("Dispatch From Date cannot be greater than Dispatch To Date"))
	if filters.get("dispatch_status") and filters.dispatch_status not in DISPATCH_STATUSES:
		frappe.throw(_("Invalid Dispatch Status: {0}").format(filters.dispatch_status))
	delay_days = cint(filters.get("delay_days")) if filters.get("delay_days") not in (None, "") else DEFAULT_DELAY_DAYS
	today = ru.today()

	opportunities = {o.name: o for o in crm_data.get_opportunities(filters, from_date, to_date)}
	dispatches = crm_data.get_sample_dispatches(list(opportunities), filters.get("development_code"))
	data = []
	for d in dispatches:
		if (dispatch_from and d.dispatch_date < dispatch_from) or (dispatch_to and d.dispatch_date > dispatch_to):
			continue
		status = dispatch_status(d.dispatch_date, d.delivery_date, today, delay_days)
		if filters.get("dispatch_status") and status != filters.dispatch_status:
			continue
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
				"dispatch_status": status,
				"days_since_dispatch": (today - getdate(d.dispatch_date)).days,
				"delivery_note": d.delivery_note,
			}
		)
	data.sort(key=lambda r: (r["create_date"], r["opportunity"], r["dispatch_date"], r["development_code"]))
	message = None
	if not data:
		message = _("No sample dispatches match the selected filters.")
	not_dispatched = len(set(opportunities) - {d.opportunity for d in dispatches}) if not (filters.get("development_code") or dispatch_from or dispatch_to) else None
	return get_columns(), data, message, get_chart(data), get_summary(data, len(opportunities), not_dispatched)


def get_summary(data, opportunity_count, not_dispatched):
	by_status = {k: sum(1 for r in data if r["dispatch_status"] == k) for k in DISPATCH_STATUSES}
	cards = [
		ru.card(_("Sample Dispatches"), len(data)),
		ru.card(_("Delivered"), by_status["Delivered"], indicator="Green"),
		ru.card(_("In Transit"), by_status["In Transit"], indicator="Orange"),
		ru.card(_("Delayed"), by_status["Delayed"], indicator="Red"),
		ru.card(_("Delivered %"), ru.percent(by_status["Delivered"], len(data)), "Percent", "Green"),
	]
	if not_dispatched is not None:
		cards.append(ru.card(_("Opportunities Without Dispatch"), not_dispatched, indicator="Orange"))
	cards += ru.split_card(_("Sample Qty"), ru.sum_by(data, "uom", "qty"), "Float")
	return cards


def get_chart(data):
	if not data:
		return None
	counts = [sum(1 for r in data if r["dispatch_status"] == k) for k in DISPATCH_STATUSES]
	return {"data": {"labels": [_(k) for k in DISPATCH_STATUSES], "datasets": [{"name": _("Dispatches"), "values": counts}]}, "type": "bar"}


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
		{"label": _("Dispatch Status"), "fieldname": "dispatch_status", "fieldtype": "Data", "width": 110},
		{"label": _("Days Since Dispatch"), "fieldname": "days_since_dispatch", "fieldtype": "Int", "width": 90},
		{"label": _("Delivery Note"), "fieldname": "delivery_note", "fieldtype": "Link", "width": 140, "options": "Delivery Note"},
	]
