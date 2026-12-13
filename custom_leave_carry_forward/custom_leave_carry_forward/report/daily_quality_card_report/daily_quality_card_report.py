# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

"""Daily Quality Card Report (Script Report on Quality Inspection).

One row per Quality Inspection (submitted; drafts only with *Include Draft*; cancelled never).

=================  ==========================================================================
Column             Source
=================  ==========================================================================
Date               Quality Inspection.report_date
Product Code/Name  Quality Inspection.item_code / item_name
Batch Number       Quality Inspection.batch_no
Quantity           The inspected row of the reference document (``child_row_reference``, else
                   the rows of that item), in stock UOM. When the row holds several batches
                   (Serial and Batch Bundle) only the inspected batch counts. Job Card: total
                   completed qty. Blank when there is no reference: nothing is invented.
Sample In / Out    Custom fields ``custom_sample_in_time`` / ``custom_sample_out_time``
Quality Status     Custom field ``custom_quality_status`` (Approved / Not Approved / Under
                   Deviation). When blank: Accepted -> Approved, Rejected -> Not Approved.
=================  ==========================================================================
"""

import frappe
from frappe import _
from frappe.utils import flt

from custom_leave_carry_forward import report_utils as ru

STATUSES = ("Approved", "Not Approved", "Under Deviation")
DERIVED = {"Accepted": "Approved", "Rejected": "Not Approved"}

# reference doctype -> (item doctype, quantity field)
REFERENCE_ROWS = {
	"Purchase Receipt": ("Purchase Receipt Item", "stock_qty"),
	"Purchase Invoice": ("Purchase Invoice Item", "stock_qty"),
	"Delivery Note": ("Delivery Note Item", "stock_qty"),
	"Sales Invoice": ("Sales Invoice Item", "stock_qty"),
	"Subcontracting Receipt": ("Subcontracting Receipt Item", "qty"),
	"Stock Entry": ("Stock Entry Detail", "transfer_qty"),
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	if filters.get("quality_status") and filters.quality_status not in STATUSES:
		frappe.throw(_("Invalid Quality Status: {0}").format(filters.quality_status))

	inspections = get_inspections(filters, from_date, to_date)
	quantities = get_quantities(inspections)

	data = []
	for qi in inspections:
		status = qi.custom_quality_status or DERIVED.get(qi.status)
		if filters.get("quality_status") and status != filters.quality_status:
			continue
		qty, uom = quantities.get(qi.name, (None, None))
		data.append(
			{
				"name": qi.name,
				"report_date": qi.report_date,
				"item_code": qi.item_code,
				"item_name": qi.item_name,
				"batch_no": qi.batch_no,
				"qty": qty,
				"uom": uom,
				"sample_in_time": qi.custom_sample_in_time,
				"sample_out_time": qi.custom_sample_out_time,
				"quality_status": status,
			}
		)
	for number, row in enumerate(data, start=1):
		row["sr_no"] = number
	return get_columns(), data, None, None, get_summary(data)


def get_inspections(filters, from_date, to_date):
	conditions = {"docstatus": ["in", (0, 1)] if filters.get("include_draft") else 1}
	if filters.get("company"):
		conditions["company"] = filters.company
	if filters.get("item_code"):
		conditions["item_code"] = filters.item_code
	if filters.get("batch_no"):
		conditions["batch_no"] = filters.batch_no
	date = ru.date_condition(from_date, to_date)
	if date:
		conditions["report_date"] = date
	return frappe.get_list(
		"Quality Inspection",
		filters=conditions,
		fields=[
			"name", "report_date", "item_code", "item_name", "batch_no", "status", "custom_quality_status",
			"custom_sample_in_time", "custom_sample_out_time", "reference_type", "reference_name",
			"child_row_reference", "creation",
		],  # fmt: skip
		order_by="report_date asc, creation asc",
		limit_page_length=0,
	)


def get_quantities(inspections):
	"""Quality Inspection name -> (stock qty, stock UOM) of what was inspected."""
	result = {}
	by_type = {}
	for qi in inspections:
		if qi.reference_type and qi.reference_name:
			by_type.setdefault(qi.reference_type, []).append(qi)

	for reference_type, group in by_type.items():
		if reference_type == "Job Card":
			cards = {
				c.name: c
				for c in ru.get_all_for_parents(
					"Job Card", "name", {q.reference_name for q in group}, ["name", "total_completed_qty", "production_item"]
				)
			}
			for qi in group:
				card = cards.get(qi.reference_name)
				if card and flt(card.total_completed_qty):
					result[qi.name] = (flt(card.total_completed_qty), frappe.get_cached_value("Item", card.production_item, "stock_uom"))
			continue
		if reference_type not in REFERENCE_ROWS:
			continue

		child, qty_field = REFERENCE_ROWS[reference_type]
		meta = frappe.get_meta(child)
		fields = ["name", "parent", "item_code", qty_field]
		fields += [f for f in ("batch_no", "serial_and_batch_bundle") if meta.has_field(f)]
		rows = ru.get_all_for_parents(child, "parent", {q.reference_name for q in group}, fields, {"parenttype": reference_type})
		bundles = ru.bundle_batches(r.get("serial_and_batch_bundle") for r in rows)
		by_parent = {}
		for r in rows:
			by_parent.setdefault(r.parent, []).append(r)

		for qi in group:
			candidates = by_parent.get(qi.reference_name, [])
			if qi.child_row_reference:
				candidates = [r for r in candidates if r.name == qi.child_row_reference]
			else:
				candidates = [r for r in candidates if r.item_code == qi.item_code]
			if not candidates:
				continue
			total = 0.0
			for r in candidates:
				in_bundle = bundles.get(r.get("serial_and_batch_bundle"))
				if qi.batch_no and in_bundle and qi.batch_no in in_bundle:
					total += in_bundle[qi.batch_no]
				elif qi.batch_no and in_bundle:
					continue  # the row holds other batches only
				elif qi.batch_no and r.get("batch_no") and r.batch_no != qi.batch_no:
					continue
				else:
					total += flt(r[qty_field])
			if total:
				result[qi.name] = (total, frappe.get_cached_value("Item", qi.item_code, "stock_uom"))
	return result


def get_columns():
	return [
		{"label": _("SR. NUMBER"), "fieldname": "sr_no", "fieldtype": "Int", "width": 80},
		{"label": _("DATE"), "fieldname": "report_date", "fieldtype": "Date", "width": 100},
		{"label": _("PRODUCT CODE"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 140},
		{"label": _("PRODUCT NAME"), "fieldname": "item_name", "fieldtype": "Data", "width": 200},
		{"label": _("BATCH NUMBER"), "fieldname": "batch_no", "fieldtype": "Link", "options": "Batch", "width": 140},
		{"label": _("QUANTITY"), "fieldname": "qty", "fieldtype": "Float", "width": 100},
		{"label": _("UOM"), "fieldname": "uom", "fieldtype": "Link", "options": "UOM", "width": 70},
		{"label": _("SAMPLE IN TIME"), "fieldname": "sample_in_time", "fieldtype": "Time", "width": 110},
		{"label": _("SAMPLE OUT TIME"), "fieldname": "sample_out_time", "fieldtype": "Time", "width": 110},
		{"label": _("QUALITY STATUS"), "fieldname": "quality_status", "fieldtype": "Data", "width": 130},
		{"label": _("Quality Inspection"), "fieldname": "name", "fieldtype": "Link", "options": "Quality Inspection", "width": 150},
	]


def get_summary(data):
	count = lambda status: sum(1 for r in data if r["quality_status"] == status)  # noqa: E731
	return [
		{"label": _("Inspections"), "value": len(data), "datatype": "Int", "indicator": "Blue"},
		{"label": _("Approved"), "value": count("Approved"), "datatype": "Int", "indicator": "Green"},
		{"label": _("Not Approved"), "value": count("Not Approved"), "datatype": "Int", "indicator": "Red"},
		{"label": _("Under Deviation"), "value": count("Under Deviation"), "datatype": "Int", "indicator": "Orange"},
	]
