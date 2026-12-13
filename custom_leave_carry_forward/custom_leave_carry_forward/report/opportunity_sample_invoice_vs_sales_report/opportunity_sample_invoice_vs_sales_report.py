# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

"""Opportunity Sample Invoice vs Sales (Quotation / Sales Order / Sales Invoice).

Left side: submitted sample Sales Invoices (``custom_is_sample``) linked to an Opportunity, one row
per invoice item. Right side: the commercial documents of the same customer for the *commercial
codes* of that sample (Item ``custom_development_code`` = sample code), dated on or after the
sample invoice.

No duplicates: a commercial line is traced Quotation Item -> Sales Order Item -> Sales Invoice Item
and only the most advanced document is shown (an invoiced order line appears as the invoice, not
also as the order and the quotation). Each commercial line is also assigned to one sample row
only, the latest sample of that code sent before it. A sample without any commercial document
keeps its row with an empty right side.
"""

import frappe
from frappe import _
from frappe.utils import flt

from custom_leave_carry_forward import crm_data, report_utils as ru


# stage of the most advanced commercial document found for the sample
STAGE_OF = {"Quotation": "Quoted", "Sales Order": "Ordered", "Sales Invoice": "Invoiced"}
CONVERSION_STATUSES = ("Not Converted", "Quoted", "Ordered", "Invoiced")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	if filters.get("conversion_status") and filters.conversion_status not in CONVERSION_STATUSES:
		frappe.throw(_("Invalid Conversion Status: {0}").format(filters.conversion_status))
	samples = crm_data.get_sample_invoice_rows(filters, from_date, to_date)
	if filters.get("sample_code"):
		samples = [s for s in samples if s.sample_code == filters.sample_code]
	for index, sample in enumerate(samples):
		sample.index = index

	commercial = crm_data.commercial_codes({s.sample_code for s in samples})
	lines = get_commercial_lines({s.customer for s in samples}, {c for v in commercial.values() for c in v})

	attached = {}  # sample index -> [lines]
	for line in lines:
		candidates = [
			s for s in samples
			if s.customer == line.customer and line.item_code in commercial.get(s.sample_code, []) and line.date >= s.invoice_date
		]  # fmt: skip
		if candidates:
			owner = max(candidates, key=lambda s: (s.invoice_date, s.invoice, s.index))
			attached.setdefault(owner.index, []).append(line)

	data = []
	for sample in samples:
		o = sample.opportunity
		sample_row = {
			"create_date": o.transaction_date,
			"opportunity": o.name,
			"customer_name": o.customer_name or sample.customer,
			"region": o.region,
			"sample_invoice": sample.invoice,
			"sample_date": sample.invoice_date,
			"sample_code": sample.sample_code,
			"sample_qty": sample.qty,
			"sample_uom": sample.uom,
			"sample_rate": sample.rate_kg,
			"sample_currency": sample.currency,
			"conversion_status": "Not Converted",
		}
		matches = sorted(attached.get(sample.index, []), key=lambda l: (l.date, l.doctype, l.name, l.idx))
		if not matches:
			data.append(sample_row)
		for line in matches:
			row = dict(sample_row)
			row.update(
				{
					"conversion_status": STAGE_OF[line.doctype],
					"document_type": line.doctype,
					"document": line.name,
					"document_date": line.date,
					"commercial_code": line.item_code,
					"commercial_qty": line.base_qty,
					"commercial_rate": line.rate_kg,
					"amount": line.amount,
					"currency": line.currency,
				}
			)
			if line.base_qty is not None and sample.base_qty is not None:
				row["qty_difference"] = flt(line.base_qty - sample.base_qty, 6)
			if line.rate_kg is not None and sample.rate_kg is not None and line.currency == sample.currency:
				row["rate_difference"] = flt(line.rate_kg - sample.rate_kg, 6)
				row["rate_difference_pct"] = flt((line.rate_kg - sample.rate_kg) / sample.rate_kg * 100, 2) if sample.rate_kg else None
			data.append(row)
	if filters.get("document_type"):
		data = [r for r in data if r.get("document_type") == filters.document_type]
	if filters.get("conversion_status"):
		data = [r for r in data if r["conversion_status"] == filters.conversion_status]
	message = None
	if not data:
		message = _("No sample invoices match the selected filters.")
	return get_columns(), data, message, get_chart(data), get_summary(data)


def get_summary(data):
	# a sample (invoice + code) can be matched by several commercial lines: count it once, at its best stage
	rank = {k: i for i, k in enumerate(CONVERSION_STATUSES)}
	best = {}
	for r in data:
		key = (r["sample_invoice"], r["sample_code"])
		if key not in best or rank[r["conversion_status"]] > rank[best[key]]:
			best[key] = r["conversion_status"]
	count = lambda status: sum(1 for v in best.values() if v == status)  # noqa: E731
	converted = sum(1 for v in best.values() if v != "Not Converted")
	commercial = [r for r in data if r.get("document")]
	cards = [
		ru.card(_("Samples Sent"), len(best)),
		ru.card(_("Converted (Quoted / Ordered / Invoiced)"), converted, indicator="Green"),
		ru.card(_("Not Converted"), count("Not Converted"), indicator="Red"),
		ru.card(_("Conversion %"), ru.percent(converted, len(best)), "Percent", "Green"),
		ru.card(_("Quoted Only"), count("Quoted"), indicator="Orange"),
		ru.card(_("Ordered, Not Invoiced"), count("Ordered"), indicator="Orange"),
		ru.card(_("Invoiced"), count("Invoiced"), indicator="Green"),
		ru.card(_("Commercial Quantity (Kg)"), flt(sum(flt(r["commercial_qty"]) for r in commercial), 3), "Float"),
	]
	cards += ru.split_card(_("Commercial Amount"), ru.sum_by(commercial, "currency", "amount"), "Currency", "Green")
	return cards


def get_chart(data):
	if not data:
		return None
	best = {}
	rank = {k: i for i, k in enumerate(CONVERSION_STATUSES)}
	for r in data:
		key = (r["sample_invoice"], r["sample_code"])
		if key not in best or rank[r["conversion_status"]] > rank[best[key]]:
			best[key] = r["conversion_status"]
	values = list(best.values())
	return {"data": {"labels": [_(k) for k in CONVERSION_STATUSES], "datasets": [{"name": _("Samples"), "values": [values.count(k) for k in CONVERSION_STATUSES]}]}, "type": "bar"}


def get_commercial_lines(customers, codes):
	"""Quotation, Sales Order and Sales Invoice lines on commercial codes, most advanced stage only."""
	if not customers or not codes:
		return []
	customers, codes = list(customers), list(codes)

	invoices = frappe.get_list(
		"Sales Invoice",
		filters={"docstatus": 1, "is_return": 0, "custom_is_sample": ["!=", 1], "customer": ["in", customers]},
		fields=["name", "customer", "posting_date as date", "currency"],
		limit_page_length=0,
	)
	orders = frappe.get_list(
		"Sales Order",
		filters={"docstatus": 1, "customer": ["in", customers]},
		fields=["name", "customer", "transaction_date as date", "currency"],
		limit_page_length=0,
	)
	quotations = frappe.get_list(
		"Quotation",
		filters={"docstatus": 1, "quotation_to": "Customer", "party_name": ["in", customers]},
		fields=["name", "party_name as customer", "transaction_date as date", "currency"],
		limit_page_length=0,
	)

	def item_rows(doctype, parents, extra=()):
		fields = ["name", "parent", "idx", "item_code", "qty", "uom", "stock_qty", "stock_uom", "net_amount", *extra]
		return ru.get_all_for_parents(
			f"{doctype} Item", "parent", [p.name for p in parents], fields, {"parenttype": doctype, "item_code": ["in", codes]}
		)

	invoice_items = item_rows("Sales Invoice", invoices, ("so_detail",))
	order_items = item_rows("Sales Order", orders, ("quotation_item",))
	quotation_items = item_rows("Quotation", quotations)
	invoiced = {i.so_detail for i in invoice_items if i.so_detail}
	ordered = {i.quotation_item for i in order_items if i.quotation_item}

	lines = []
	for doctype, parents, items, covered, key in (
		("Sales Invoice", invoices, invoice_items, set(), None),
		("Sales Order", orders, order_items, invoiced, "name"),
		("Quotation", quotations, quotation_items, ordered, "name"),
	):
		by_name = {p.name: p for p in parents}
		for item in items:
			if key and item.name in covered:
				continue
			parent = by_name[item.parent]
			base_qty = crm_data.to_base_qty(item.qty, item.uom, item.stock_qty, item.stock_uom)
			lines.append(
				frappe._dict(
					doctype=doctype,
					name=parent.name,
					idx=item.idx,
					customer=parent.customer,
					date=parent.date,
					item_code=item.item_code,
					base_qty=base_qty,
					rate_kg=crm_data.rate_per_base(item.net_amount, base_qty),
					amount=flt(item.net_amount),
					currency=parent.currency,
				)
			)
	return lines


def get_columns():
	money = lambda label, field, currency, width=110: {  # noqa: E731
		"label": _(label), "fieldname": field, "fieldtype": "Currency", "options": currency, "width": width
	}
	return [
		{"label": _("Create Date"), "fieldname": "create_date", "fieldtype": "Date", "width": 100},
		{"label": _("Opportunity Number"), "fieldname": "opportunity", "fieldtype": "Link", "options": "Opportunity", "width": 150},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "options": "Territory", "width": 110},
		{"label": _("Sample Invoice Number"), "fieldname": "sample_invoice", "fieldtype": "Link", "options": "Sales Invoice", "width": 150},
		{"label": _("Sample Invoice Date"), "fieldname": "sample_date", "fieldtype": "Date", "width": 110},
		{"label": _("Sample Sent Code"), "fieldname": "sample_code", "fieldtype": "Link", "options": "Item", "width": 150},
		{"label": _("Sample Quantity"), "fieldname": "sample_qty", "fieldtype": "Float", "width": 100},
		{"label": _("Sample UOM"), "fieldname": "sample_uom", "fieldtype": "Link", "options": "UOM", "width": 70},
		money("Sample Rate KG", "sample_rate", "sample_currency"),
		{"label": _("Conversion Status"), "fieldname": "conversion_status", "fieldtype": "Data", "width": 110},
		{"label": _("Sales Document Type"), "fieldname": "document_type", "fieldtype": "Data", "width": 120},
		{"label": _("Sales Invoice / Quotation / Order Number"), "fieldname": "document", "fieldtype": "Dynamic Link", "options": "document_type", "width": 170},
		{"label": _("Sales Document Date"), "fieldname": "document_date", "fieldtype": "Date", "width": 110},
		{"label": _("Commercial Code"), "fieldname": "commercial_code", "fieldtype": "Link", "options": "Item", "width": 140},
		{"label": _("Commercial Quantity KG"), "fieldname": "commercial_qty", "fieldtype": "Float", "width": 120},
		money("Commercial Rate KG", "commercial_rate", "currency"),
		money("Amount", "amount", "currency", 120),
		{"label": _("Currency"), "fieldname": "currency", "fieldtype": "Link", "options": "Currency", "width": 80},
		{"label": _("Quantity Difference (KG)"), "fieldname": "qty_difference", "fieldtype": "Float", "width": 120},
		{"label": _("Rate Difference"), "fieldname": "rate_difference", "fieldtype": "Float", "width": 110},
		{"label": _("Rate Difference %"), "fieldname": "rate_difference_pct", "fieldtype": "Percent", "width": 110},
	]
