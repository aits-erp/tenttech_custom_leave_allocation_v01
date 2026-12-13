# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

"""Production ERP Report (Script Report): actual input, output, batch and yield per production run.

Everything comes from **submitted Manufacture Stock Entries**, i.e. what was really consumed and
produced. Planned quantities (Work Order qty, BOM) are never used.

Run = Work Order + finished item + batch (a Manufacture entry without a Work Order is its own run).

=================  ==========================================================================
Output             Finished rows (``is_finished_item = 1``) of the Manufacture entries, in
                   stock UOM. Scrap and by-product rows are not output.
Input              Consumed rows (source warehouse, not finished, not scrap) of the same entry,
                   converted to the finished item's UOM through UOM Conversion Factor. Rows that
                   cannot be converted are left out and named in Remarks, not guessed. Entries
                   with several finished rows or batches split the input by output quantity.
                   "Material Consumption for Manufacture" entries of the same Work Order count
                   as input too, split by output over that Work Order's runs.
Batch              Serial and Batch Bundle of the finished row (or its batch_no).
Start Date         Work Order actual start; else earliest Job Card start; else first entry.
Completion Date    Work Order actual end when the order is Completed (or last entry date);
                   blank while production is still running.
Yield %            Output / Input x 100. Blank when no input was consumed.
=================  ==========================================================================

The date filter applies to the Manufacture entry's posting date. Item category (Finished /
Semi Finished Goods) comes from Stock Category Mapping.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from custom_leave_carry_forward import report_utils as ru

CATEGORIES = ("Finished Goods", "Semi Finished Goods")
WORK_ORDER_STATUSES = ("Draft", "Not Started", "In Process", "Completed", "Stopped", "Closed")
NO_WORK_ORDER = "No Work Order"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	if not filters.get("month") and cint(filters.get("year")):  # Year alone = the whole year
		year = cint(filters.year)
		from_date, to_date = getdate(f"{year}-01-01"), getdate(f"{year}-12-31")
	if filters.get("item_category") and filters.item_category not in CATEGORIES:
		frappe.throw(_("Invalid Item Category: {0}").format(filters.item_category))
	ru.clear_caches()

	runs = build_runs(filters, from_date, to_date)
	data = []
	for run in sorted(runs.values(), key=lambda r: (r["start_date"] or r["first_entry"], r["item_code"], r["batch_no"] or "")):
		input_qty = flt(run["input"], 6)
		output_qty = flt(run["output"], 6)
		scrap_qty = flt(run["scrap"], 6)
		data.append(
			{
				"item_code": run["item_code"],
				"item_name": run["item_name"],
				"batch_no": run["batch_no"],
				"input_qty": input_qty,
				"output_qty": output_qty,
				"uom": run["uom"],
				"start_date": run["start_date"],
				"completion_date": run["completion_date"],
				"yield_pct": flt(output_qty / input_qty * 100, 2) if input_qty else None,
				"scrap_qty": scrap_qty,
				# what went in and came out neither as product nor as recorded scrap
				"process_loss": flt(input_qty - output_qty - scrap_qty, 6) if input_qty else None,
				"work_order": run["work_order"],
				"status": run["status"],
				"remarks": "; ".join(run["remarks"]),
			}
		)
	for number, row in enumerate(data, start=1):
		row["sr_no"] = number
	message = None
	if not data:
		message = _("No production runs (submitted Manufacture Stock Entries) match the selected filters.")
	return get_columns(), data, message, get_chart(data), get_summary(data)


def build_runs(filters, from_date, to_date):
	conditions = {"docstatus": 1, "purpose": "Manufacture"}
	if filters.get("company"):
		conditions["company"] = filters.company
	if filters.get("work_order"):
		conditions["work_order"] = filters.work_order
	date = ru.date_condition(from_date, to_date)
	if date:
		conditions["posting_date"] = date
	entries = frappe.get_list(
		"Stock Entry",
		filters=conditions,
		fields=["name", "posting_date", "work_order"],
		order_by="posting_date asc, creation asc",
		limit_page_length=0,
	)
	if not entries:
		return {}

	rows = ru.get_all_for_parents(
		"Stock Entry Detail",
		"parent",
		[e.name for e in entries],
		["parent", "item_code", "item_name", "transfer_qty", "uom", "stock_uom", "s_warehouse", "t_warehouse",
		 "is_finished_item", "is_scrap_item", "batch_no", "serial_and_batch_bundle"],
		{"parenttype": "Stock Entry"},
	)  # fmt: skip
	by_entry = {}
	for r in rows:
		by_entry.setdefault(r.parent, []).append(r)
	bundles = ru.bundle_batches(r.serial_and_batch_bundle for r in rows if r.is_finished_item)

	work_orders = {
		w.name: w
		for w in ru.get_all_for_parents(
			"Work Order",
			"name",
			{e.work_order for e in entries if e.work_order},
			["name", "status", "actual_start_date", "actual_end_date", "production_item"],
		)
	}
	job_card_start = {}
	for card in ru.get_all_for_parents(
		"Job Card", "work_order", list(work_orders), ["work_order", "actual_start_date"], {"docstatus": ["!=", 2], "actual_start_date": ["is", "set"]}
	):
		if card.work_order not in job_card_start or card.actual_start_date < job_card_start[card.work_order]:
			job_card_start[card.work_order] = card.actual_start_date

	categories = ru.item_categories({r.item_code for r in rows if r.is_finished_item})

	runs = {}
	for entry in entries:
		lines = by_entry.get(entry.name, [])
		finished = [r for r in lines if r.is_finished_item and r.t_warehouse]
		if not finished:
			continue

		portions = []  # (row, batch, qty)
		for r in finished:
			split = bundles.get(r.serial_and_batch_bundle) or ({r.batch_no: flt(r.transfer_qty)} if r.batch_no else {None: flt(r.transfer_qty)})
			portions += [(r, batch, qty) for batch, qty in split.items()]
		total_output = sum(q for _r, _b, q in portions)

		consumed = [r for r in lines if r.s_warehouse and not r.is_finished_item and not r.is_scrap_item]
		scrap = [r for r in lines if r.is_scrap_item and r.t_warehouse]
		for r, batch, qty in portions:
			if filters_exclude(filters, r.item_code, categories) or (filters.get("batch_no") and batch != filters.batch_no):
				continue
			work_order = work_orders.get(entry.work_order)
			if filters.get("work_order_status") == NO_WORK_ORDER and entry.work_order:
				continue
			if filters.get("work_order_status") not in (None, "", NO_WORK_ORDER) and (
				not work_order or work_order.status != filters.work_order_status
			):
				continue

			key = (entry.work_order or entry.name, r.item_code, batch)
			run = runs.setdefault(
				key,
				{
					"item_code": r.item_code,
					"item_name": r.item_name,
					"batch_no": batch,
					"uom": r.stock_uom,
					"input": 0.0,
					"output": 0.0,
					"scrap": 0.0,
					"work_order": entry.work_order,
					"status": work_order.status if work_order else _(NO_WORK_ORDER),
					"first_entry": entry.posting_date,
					"last_entry": entry.posting_date,
					"remarks": [],
					"order": work_order,
					"entries": set(),
				},
			)
			share = qty / total_output if total_output else 0
			run["output"] += qty
			run["entries"].add(entry.name)
			run["last_entry"] = max(run["last_entry"], entry.posting_date)
			skipped = 0
			for c in consumed:
				factor = ru.uom_factor(c.stock_uom, r.stock_uom)
				if factor is None:
					skipped += 1
					continue
				run["input"] += flt(c.transfer_qty) * factor * share
			for c in scrap:
				factor = ru.uom_factor(c.stock_uom, r.stock_uom)
				if factor is not None:
					run["scrap"] += flt(c.transfer_qty) * factor * share
			if skipped:
				note = _("{0} input row(s) in a UOM that cannot be converted to {1} are not counted ({2})").format(skipped, r.stock_uom, entry.name)
				if note not in run["remarks"]:
					run["remarks"].append(note)

	add_consumption_entries(runs, filters, to_date)

	for run in runs.values():
		work_order = run["order"]
		if work_order:
			first = work_order.actual_start_date or job_card_start.get(work_order.name)
			run["start_date"] = getdate(first) if first else run["first_entry"]
			if work_order.status == "Completed":
				run["completion_date"] = getdate(work_order.actual_end_date) if work_order.actual_end_date else run["last_entry"]
			else:
				run["completion_date"] = None
		else:
			run["start_date"], run["completion_date"] = run["first_entry"], run["last_entry"]
	return runs


def filters_exclude(filters, item_code, categories):
	if filters.get("item_code") and item_code != filters.item_code:
		return True
	if filters.get("item_category") and categories.get(item_code) != filters.item_category:
		return True
	return False


def add_consumption_entries(runs, filters, to_date):
	"""'Material Consumption for Manufacture' entries of the Work Orders in the report."""
	work_orders = {k[0] for k in runs if runs[k]["work_order"]}
	if not work_orders:
		return
	conditions = {"docstatus": 1, "purpose": "Material Consumption for Manufacture"}
	if to_date:
		conditions["posting_date"] = ["<=", to_date]
	entries = []
	for part in ru.chunks(work_orders):  # get_list: the user's Stock Entry permissions apply
		entries += frappe.get_list(
			"Stock Entry", filters={**conditions, "work_order": ["in", part]}, fields=["name", "work_order"], limit_page_length=0
		)
	if not entries:
		return
	lines = ru.get_all_for_parents(
		"Stock Entry Detail", "parent", [e.name for e in entries], ["parent", "transfer_qty", "stock_uom"], {"parenttype": "Stock Entry"}
	)
	entry_order = {e.name: e.work_order for e in entries}
	for work_order in work_orders:
		group = [r for r in runs.values() if r["work_order"] == work_order]
		total = sum(r["output"] for r in group)
		if not total:
			continue
		for line in (l for l in lines if entry_order[l.parent] == work_order):
			for run in group:
				factor = ru.uom_factor(line.stock_uom, run["uom"])
				if factor is None:
					note = _("Consumption entry {0} has a UOM that cannot be converted to {1}").format(line.parent, run["uom"])
					if note not in run["remarks"]:
						run["remarks"].append(note)
					continue
				run["input"] += flt(line.transfer_qty) * factor * run["output"] / total


def get_columns():
	return [
		{"label": _("SR. NO."), "fieldname": "sr_no", "fieldtype": "Int", "width": 70},
		{"label": _("PRODUCT CODE"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 140},
		{"label": _("PRODUCT NAME"), "fieldname": "item_name", "fieldtype": "Data", "width": 200},
		{"label": _("BATCH NO."), "fieldname": "batch_no", "fieldtype": "Link", "options": "Batch", "width": 130},
		{"label": _("INPUT"), "fieldname": "input_qty", "fieldtype": "Float", "width": 110},
		{"label": _("OUTPUT"), "fieldname": "output_qty", "fieldtype": "Float", "width": 110},
		{"label": _("UOM"), "fieldname": "uom", "fieldtype": "Link", "options": "UOM", "width": 60},
		{"label": _("START DATE"), "fieldname": "start_date", "fieldtype": "Date", "width": 100},
		{"label": _("COMPLETION DATE"), "fieldname": "completion_date", "fieldtype": "Date", "width": 110},
		{"label": _("YIELD %"), "fieldname": "yield_pct", "fieldtype": "Percent", "width": 90},
		{"label": _("Work Order"), "fieldname": "work_order", "fieldtype": "Link", "options": "Work Order", "width": 140},
		{"label": _("Production Status"), "fieldname": "status", "fieldtype": "Data", "width": 120},
		{"label": _("Scrap"), "fieldname": "scrap_qty", "fieldtype": "Float", "width": 90},
		{"label": _("Process Loss"), "fieldname": "process_loss", "fieldtype": "Float", "width": 100},
		{"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 260},
	]


def get_summary(data):
	# Quantities of different UOMs are not added together
	totals = {}
	for r in data:
		t = totals.setdefault(r["uom"], [0.0, 0.0, 0.0, 0.0])
		t[0] += flt(r["input_qty"])
		t[1] += flt(r["output_qty"])
		t[2] += flt(r["scrap_qty"])
		t[3] += flt(r["process_loss"])
	running = sum(1 for r in data if r["status"] in ("In Process", "Not Started", "Draft"))
	cards = [
		ru.card(_("Production Runs"), len(data)),
		ru.card(_("Completed Runs"), sum(1 for r in data if r["status"] == "Completed"), indicator="Green"),
		ru.card(_("Runs Still In Progress"), running, indicator="Orange"),
		ru.card(_("Runs Without Input"), sum(1 for r in data if not r["input_qty"]), indicator="Red"),
	]
	for uom, (inp, out, scrap, loss) in sorted(totals.items(), key=lambda kv: str(kv[0])):
		cards.append(ru.card(_("Input ({0})").format(uom), inp, "Float", "Orange"))
		cards.append(ru.card(_("Output ({0})").format(uom), out, "Float", "Green"))
		cards.append(ru.card(_("Scrap ({0})").format(uom), scrap, "Float", "Orange"))
		cards.append(ru.card(_("Process Loss ({0})").format(uom), loss, "Float", "Red"))
		if inp:
			cards.append(ru.card(_("Yield % ({0})").format(uom), ru.percent(out, inp), "Percent"))
	return cards


def get_chart(data):
	rows = [r for r in data if r["yield_pct"] is not None][:30]
	if not rows:
		return None
	return {
		"data": {
			"labels": [f"{r['item_code']} {r['batch_no'] or ''}".strip() for r in rows],
			"datasets": [{"name": _("Yield %"), "values": [r["yield_pct"] for r in rows]}],
		},
		"type": "bar",
	}
