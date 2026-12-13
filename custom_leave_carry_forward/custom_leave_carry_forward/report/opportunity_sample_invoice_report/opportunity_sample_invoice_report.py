# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import flt

from custom_leave_carry_forward import crm_data, report_utils as ru


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	data = []
	for r in crm_data.get_sample_invoice_rows(filters, from_date, to_date):
		if filters.get("sample_code") and r.sample_code != filters.sample_code:
			continue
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
				"base_qty": r.base_qty,
				"rate_kg": r.rate_kg,
				"amount": r.amount,
				"amount_with_tax": r.amount_with_tax,
				"tax_amount": flt(r.amount_with_tax - r.amount, 2),
				"currency": r.currency,
			}
		)
	message = None
	if not data:
		message = _("No sample invoices match the selected filters.")
	return get_columns(), data, message, get_chart(data), get_summary(data)


def get_summary(data):
	# amounts of different currencies are never added together
	cards = [
		ru.card(_("Sample Invoices"), len({r["invoice"] for r in data})),
		ru.card(_("Opportunities"), len({r["opportunity"] for r in data})),
		ru.card(_("Sample Codes"), len({r["sample_code"] for r in data})),
		ru.card(_("Quantity (Kg)"), flt(sum(flt(r["base_qty"]) for r in data), 3), "Float", "Blue"),
	]
	cards += ru.split_card(_("Amount Without Tax"), ru.sum_by(data, "currency", "amount"), "Currency", "Blue")
	cards += ru.split_card(_("Tax Amount"), ru.sum_by(data, "currency", "tax_amount"), "Currency", "Orange")
	cards += ru.split_card(_("Amount With Tax"), ru.sum_by(data, "currency", "amount_with_tax"), "Currency", "Green")
	unconverted = sum(1 for r in data if r["base_qty"] is None)
	if unconverted:
		cards.append(ru.card(_("Rows Not Convertible To Kg"), unconverted, indicator="Red"))
	return cards


def get_chart(data):
	totals = {}
	for r in data:
		if r["currency"] == data[0]["currency"]:
			totals[r["sample_code"]] = totals.get(r["sample_code"], 0) + flt(r["amount"])
	if not totals:
		return None
	top = sorted(totals.items(), key=lambda kv: -kv[1])[:15]
	return {"data": {"labels": [k for k, _v in top], "datasets": [{"name": _("Amount Without Tax"), "values": [flt(v, 2) for _k, v in top]}]}, "type": "bar"}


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
		{"label": _("Quantity (Kg)"), "fieldname": "base_qty", "fieldtype": "Float", "width": 100},
		{"label": _("Rate KG"), "fieldname": "rate_kg", "fieldtype": "Currency", "options": "currency", "width": 100},
		{"label": _("Amount Without Tax"), "fieldname": "amount", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Tax Amount"), "fieldname": "tax_amount", "fieldtype": "Currency", "options": "currency", "width": 110},
		{"label": _("Amount With Tax"), "fieldname": "amount_with_tax", "fieldtype": "Currency", "options": "currency", "width": 130},
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "width": 80, "options": "Currency"},
	]
