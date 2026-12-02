# # Copyright (c) 2026, Sukku and contributors
# # For license information, please see license.txt

# # import frappe

# """Stock Summary With Detailed Breakup (Script Report).

# Source of truth is the Stock Ledger Entry (same as ERPNext's Stock Balance report),
# never the current Bin, so any historical date is supported.

# Per (item, warehouse) between ``from_date`` and ``to_date``:

# * opening  = sum(actual_qty / stock_value_difference) of entries posted before From Date
# * inward   = entries in the period with qty (value) >= 0
# * outward  = entries in the period with qty (value) <  0  (shown as positive numbers)
# * closing  = everything posted up to To Date = opening + inward - outward

# ``stock_value_difference`` is the value ERPNext itself posted, so closing value follows the
# real valuation (FIFO / moving average, revaluations, landed cost) and is never qty x rate.
# Cancelled ledger rows (``is_cancelled = 1``) are excluded.

# The Total row is added by Frappe itself (Report.add_total_row = 1).

# Known difference to the standard report: vouchers flagged "Opening Stock" that fall *inside*
# the period are shown as inward here (standard report moves them to opening).
# """

# import frappe
# from frappe import _
# from frappe.desk.reportview import get_match_cond
# from frappe.utils import flt, getdate, nowdate

# GROUP_ITEM_WH = "Item and Warehouse"
# GROUP_ITEM = "Item"
# GROUP_WH = "Warehouse"
# GROUP_ITEM_GROUP = "Item Group"
# GROUPS = (GROUP_ITEM_WH, GROUP_ITEM, GROUP_WH, GROUP_ITEM_GROUP)

# SUM_FIELDS = ("opening_qty", "opening_val", "in_qty", "in_val", "out_qty", "out_val", "bal_qty", "bal_val")


# def execute(filters=None):
# 	filters = frappe._dict(filters or {})
# 	validate_filters(filters)

# 	base = get_base_rows(filters)  # one row per item + warehouse (non-zero unless requested)
# 	data = group_rows(base, filters.group_by)
# 	# No manual total row: Report.add_total_row = 1 makes Frappe append it.
# 	return get_columns(filters), data, None, get_chart(data, filters), get_summary(base)


# def validate_filters(filters):
# 	if not filters.get("company"):
# 		frappe.throw(_("Company is mandatory"))
# 	filters.to_date = getdate(filters.get("to_date") or nowdate())
# 	filters.from_date = getdate(filters.from_date) if filters.get("from_date") else None
# 	if filters.from_date and filters.from_date > filters.to_date:
# 		frappe.throw(_("From Date cannot be greater than To Date"))
# 	filters.group_by = filters.get("group_by") or GROUP_ITEM_WH
# 	if filters.group_by not in GROUPS:
# 		frappe.throw(_("Invalid Group By: {0}").format(filters.group_by))


# def get_base_rows(filters):
# 	conditions, values = get_conditions(filters)
# 	values["from_date"] = filters.from_date or getdate("1900-01-01")
# 	values["to_date"] = filters.to_date

# 	# One pass over a date-bounded slice of the ledger; conditional sums do the breakup.
# 	rows = frappe.db.sql(
# 		f"""
# 		SELECT sle.item_code, MAX(item.item_name) item_name, MAX(item.item_group) item_group,
# 			sle.warehouse, MAX(item.stock_uom) stock_uom,
# 			SUM(CASE WHEN sle.posting_date < %(from_date)s THEN sle.actual_qty ELSE 0 END) AS opening_qty,
# 			SUM(CASE WHEN sle.posting_date < %(from_date)s THEN sle.stock_value_difference ELSE 0 END) AS opening_val,
# 			SUM(CASE WHEN sle.posting_date >= %(from_date)s AND sle.actual_qty >= 0 THEN sle.actual_qty ELSE 0 END) AS in_qty,
# 			SUM(CASE WHEN sle.posting_date >= %(from_date)s AND sle.stock_value_difference >= 0 THEN sle.stock_value_difference ELSE 0 END) AS in_val,
# 			SUM(CASE WHEN sle.posting_date >= %(from_date)s AND sle.actual_qty < 0 THEN -sle.actual_qty ELSE 0 END) AS out_qty,
# 			SUM(CASE WHEN sle.posting_date >= %(from_date)s AND sle.stock_value_difference < 0 THEN -sle.stock_value_difference ELSE 0 END) AS out_val,
# 			SUM(sle.actual_qty) AS bal_qty,
# 			SUM(sle.stock_value_difference) AS bal_val
# 		FROM `tabStock Ledger Entry` sle
# 		INNER JOIN `tabItem` item ON item.name = sle.item_code
# 		WHERE sle.is_cancelled = 0
# 			AND sle.docstatus < 2
# 			AND sle.company = %(company)s
# 			AND sle.posting_date <= %(to_date)s
# 			{conditions}
# 		GROUP BY sle.item_code, sle.warehouse
# 		ORDER BY sle.item_code, sle.warehouse
# 		""",
# 		values,
# 		as_dict=True,
# 	)

# 	out = []
# 	for r in rows:
# 		for f in SUM_FIELDS:
# 			r[f] = flt(r[f], 6)
# 		if not filters.get("include_zero_stock") and not r.bal_qty and not r.bal_val:
# 			continue
# 		r.val_rate = r.bal_val / r.bal_qty if r.bal_qty else 0.0
# 		out.append(r)
# 	return out


# def group_rows(base, group_by):
# 	if group_by == GROUP_ITEM_WH:
# 		return base
# 	key, keep = {
# 		GROUP_ITEM: ("item_code", ("item_code", "item_name", "item_group", "stock_uom")),
# 		GROUP_WH: ("warehouse", ("warehouse",)),
# 		GROUP_ITEM_GROUP: ("item_group", ("item_group",)),
# 	}[group_by]
# 	grouped = {}
# 	for r in base:
# 		g = grouped.setdefault(r[key], frappe._dict({k: r[k] for k in keep}))
# 		for f in SUM_FIELDS:
# 			g[f] = flt(g.get(f)) + flt(r[f])
# 	rows = list(grouped.values())
# 	for g in rows:
# 		g.val_rate = g.bal_val / g.bal_qty if g.bal_qty else 0.0
# 	return sorted(rows, key=lambda g: str(g[key]))


# def get_conditions(filters):
# 	cond, values = "", {"company": filters.company}

# 	if filters.get("item_code"):
# 		cond += " AND sle.item_code = %(item_code)s"
# 		values["item_code"] = filters.item_code
# 	if filters.get("stock_uom"):
# 		cond += " AND item.stock_uom = %(stock_uom)s"
# 		values["stock_uom"] = filters.stock_uom
# 	if filters.get("project"):
# 		cond += " AND sle.project = %(project)s"
# 		values["project"] = filters.project
# 	if filters.get("item_group"):
# 		lft, rgt = frappe.db.get_value("Item Group", filters.item_group, ["lft", "rgt"]) or (0, 0)
# 		cond += """ AND item.item_group IN (
# 			SELECT name FROM `tabItem Group` WHERE lft >= %(ig_lft)s AND rgt <= %(ig_rgt)s)"""
# 		values.update(ig_lft=lft, ig_rgt=rgt)
# 	if filters.get("warehouse"):
# 		# a group warehouse includes all of its children
# 		lft, rgt = frappe.db.get_value("Warehouse", filters.warehouse, ["lft", "rgt"]) or (0, 0)
# 		cond += """ AND sle.warehouse IN (
# 			SELECT name FROM `tabWarehouse` WHERE lft >= %(wh_lft)s AND rgt <= %(wh_rgt)s)"""
# 		values.update(wh_lft=lft, wh_rgt=rgt)

# 	# User Permissions (company, item, warehouse ...) - ref_doctype is Stock Ledger Entry
# 	cond += get_match_cond("Stock Ledger Entry")
# 	return cond, values


# def get_columns(filters):
# 	g = filters.group_by
# 	cols = []
# 	if g in (GROUP_ITEM_WH, GROUP_ITEM):
# 		cols += [
# 			{"label": _("Item Code"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 140},
# 			{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 180},
# 		]
# 	if g in (GROUP_ITEM_WH, GROUP_ITEM, GROUP_ITEM_GROUP):
# 		cols.append(
# 			{"label": _("Item Group"), "fieldname": "item_group", "fieldtype": "Link", "options": "Item Group", "width": 130}
# 		)
# 	if g in (GROUP_ITEM_WH, GROUP_WH):
# 		cols.append(
# 			{"label": _("Warehouse"), "fieldname": "warehouse", "fieldtype": "Link", "options": "Warehouse", "width": 170}
# 		)
# 	if g in (GROUP_ITEM_WH, GROUP_ITEM):
# 		cols.append({"label": _("Stock UOM"), "fieldname": "stock_uom", "fieldtype": "Link", "options": "UOM", "width": 80})

# 	def num(label, field, ftype="Float", width=110, disable_total=0):
# 		col = {"label": _(label), "fieldname": field, "fieldtype": ftype, "width": width}
# 		if disable_total:
# 			col["disable_total"] = 1  # a summed rate is meaningless in the Total row
# 		return col

# 	if filters.from_date:
# 		cols += [
# 			num("Opening Qty", "opening_qty"),
# 			num("Opening Value", "opening_val", "Currency"),
# 			num("Inward Qty", "in_qty"),
# 			num("Inward Value", "in_val", "Currency"),
# 			num("Outward Qty", "out_qty"),
# 			num("Outward Value", "out_val", "Currency"),
# 		]
# 	cols += [
# 		num("Closing Qty", "bal_qty"),
# 		num("Closing Value", "bal_val", "Currency", 130),
# 		num("Valuation Rate", "val_rate", "Currency", disable_total=1),
# 	]
# 	if g in (GROUP_ITEM_WH, GROUP_ITEM, GROUP_WH):
# 		cols.append({"label": _("Stock Ledger"), "fieldname": "ledger_link", "fieldtype": "Data", "width": 100})
# 	return cols


# def get_summary(rows):
# 	return [
# 		{
# 			"value": sum(flt(r.bal_qty) for r in rows),
# 			"label": _("Total Stock Quantity"),
# 			"datatype": "Float",
# 			"indicator": "Blue",
# 		},
# 		{
# 			"value": sum(flt(r.bal_val) for r in rows),
# 			"label": _("Total Stock Value"),
# 			"datatype": "Currency",
# 			"indicator": "Green",
# 		},
# 		{
# 			"value": len({r.item_code for r in rows if r.get("item_code")}),
# 			"label": _("Total Items"),
# 			"datatype": "Int",
# 			"indicator": "Orange",
# 		},
# 		{
# 			"value": len({r.warehouse for r in rows if r.get("warehouse")}),
# 			"label": _("Total Warehouses"),
# 			"datatype": "Int",
# 			"indicator": "Purple",
# 		},
# 	]


# def get_chart(rows, filters):
# 	if not rows:
# 		return None
# 	key = {
# 		GROUP_ITEM_WH: "item_code",
# 		GROUP_ITEM: "item_code",
# 		GROUP_WH: "warehouse",
# 		GROUP_ITEM_GROUP: "item_group",
# 	}[filters.group_by]
# 	top = sorted(rows, key=lambda r: flt(r.bal_val), reverse=True)
# 	agg = {}
# 	for r in top:
# 		agg[r[key]] = agg.get(r[key], 0) + flt(r.bal_val)
# 	items = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:15]
# 	return {
# 		"data": {
# 			"labels": [k for k, _v in items],
# 			"datasets": [{"name": _("Closing Value"), "values": [v for _k, v in items]}],
# 		},
# 		"type": "bar",
# 		"colors": ["#2fa36b"],
# 	}




"""Stock Summary With Detailed Breakup (Script Report).

One report that gives the client's format:

    Type (Raw Material / Semi Finished Goods / Finished Goods / Packing Material) + Total
    Opening | Inward | Outward | Closing   -> each with Quantity AND Value
    + Item-wise breakup under every Type (filter "Show Item-wise Breakup")

Source of truth = Stock Ledger Entry (never Bin), so any past date works.

How every movement is classified (per Stock Ledger Entry row)
--------------------------------------------------------------
    Purchase     : Purchase Receipt / Purchase Invoice / Subcontracting Receipt (returns are
                   negative, so they automatically net off)        -> Inward  (Purchase - Pur. Return)
    Sales        : Delivery Note / Sales Invoice / POS Invoice (returns net off)
                                                                     -> Outward (Sales - Sales Return)
    Production   : Stock Entry (Manufacture / Repack), qty >= 0     -> Inward
    Consumption  : Stock Entry (Manufacture / Repack), qty < 0, and
                   "Material Consumption for Manufacture"            -> Outward
    Other In/Out : everything else (Stock Reconciliation, Material Receipt / Issue ...)
    Transfers    : Material Transfer etc. are internal moves; they are ignored in Inward /
                   Outward (they net to zero) unless a Warehouse filter is applied.

    Inward  = Purchase(net) + Production + Other In
    Outward = Sales(net) + Consumption + Other Out
    Closing = independent SUM of the ledger up to To Date
    Check   : Opening + Inward - Outward - Closing must be 0  (shown in "Equation Check")

Balance Sheet check : Opening / Closing value is compared with the GL balance of all
non-group accounts of type "Stock" (only when no item / warehouse / project filter is set).

>>> Edit CATEGORY_MAP below to match the client's Item Group names. <<<
"""

import frappe
from frappe import _
from frappe.desk.reportview import get_match_cond
from frappe.utils import flt, getdate, nowdate

SLE = "`tabStock Ledger Entry`"

# --------------------------------------------------------------------------------------
# CONFIGURATION: Report Type -> Item Group(s). A group also covers all of its child groups.
# --------------------------------------------------------------------------------------
CATEGORY_MAP = {
	"Raw Material": ["Raw Material"],
	"Semi Finished Goods": ["Semi Finished Goods", "Sub Assemblies"],
	"Finished Goods": ["Finished Goods", "Products"],
	"Packing Material": ["Packing Material"],
}
OTHER = "Other / Unclassified"

CATEGORY_NOTES = {
	"Raw Material": _("Inward = Purchase - Pur. Return | Outward = RM Consumption"),
	"Semi Finished Goods": _("Inward = Production | Outward = Consumption"),
	"Finished Goods": _("Inward = Production | Outward = Sales - Sales Return"),
	"Packing Material": _("Inward = Purchase - Pur. Return | Outward = Consumption"),
	OTHER: _("Items whose Item Group is not mapped in CATEGORY_MAP"),
}

PURCHASE_VOUCHERS = ("Purchase Receipt", "Purchase Invoice", "Subcontracting Receipt")
SALES_VOUCHERS = ("Delivery Note", "Sales Invoice", "POS Invoice")
PRODUCTION_PURPOSES = ("Manufacture", "Repack")
CONSUMPTION_PURPOSES = ("Material Consumption for Manufacture",)
TRANSFER_PURPOSES = (
	"Material Transfer",
	"Material Transfer for Manufacture",
	"Send to Subcontractor",
	"Send to Warehouse",
	"Receive at Warehouse",
)

BUCKETS = ("purchase", "sales", "production", "consumption", "other_in", "other_out", "transfer")
KEYS = ("opening", "in", "out", "bal", "pur", "prod", "cons", "sal", "oin", "oout", "diff")
NUM_FIELDS = [f"{k}_{s}" for k in KEYS for s in ("qty", "val")]
EPS_QTY, EPS_VAL = 0.001, 0.01


# --------------------------------------------------------------------------------------
def execute(filters=None):
	filters = frappe._dict(filters or {})
	validate_filters(filters)

	items = get_items(filters)
	ledger = get_ledger_rows(filters, items)
	categories = build_categories(ledger, items)
	data, total = build_data(categories, filters)
	if data:
		data += get_balance_sheet_rows(filters, total)

	return get_columns(filters), data, None, get_chart(categories), get_summary(total, bool(data))


def validate_filters(filters):
	if not filters.get("company"):
		frappe.throw(_("Company is mandatory"))
	if not filters.get("from_date"):
		frappe.throw(_("From Date is mandatory (needed for Opening stock)"))
	filters.from_date = getdate(filters.from_date)
	filters.to_date = getdate(filters.get("to_date") or nowdate())
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date cannot be greater than To Date"))
	filters.has_item_filter = any(filters.get(f) for f in ("item_code", "item_group", "stock_uom"))
	filters.is_full_view = not (
		filters.has_item_filter or filters.get("warehouse") or filters.get("project")
	)


# --------------------------------------------------------------------------------------
# Items & categories
# --------------------------------------------------------------------------------------
def get_items(filters):
	cond, values = "", {}
	if filters.get("item_code"):
		cond += " AND item.name = %(item_code)s"
		values["item_code"] = filters.item_code
	if filters.get("stock_uom"):
		cond += " AND item.stock_uom = %(stock_uom)s"
		values["stock_uom"] = filters.stock_uom
	if filters.get("item_group"):
		lft, rgt = frappe.db.get_value("Item Group", filters.item_group, ["lft", "rgt"]) or (0, 0)
		cond += """ AND item.item_group IN (
			SELECT name FROM `tabItem Group` WHERE lft >= %(ig_lft)s AND rgt <= %(ig_rgt)s)"""
		values.update(ig_lft=lft, ig_rgt=rgt)

	rows = frappe.db.sql(
		f"""SELECT item.name, item.item_name, item.item_group, item.stock_uom
		FROM `tabItem` item WHERE 1 = 1 {cond}""",
		values,
		as_dict=True,
	)
	return {r.name: r for r in rows}


def get_category_resolver():
	bounds = {g.name: (g.lft, g.rgt) for g in frappe.get_all("Item Group", fields=["name", "lft", "rgt"])}
	lower = {n.lower(): n for n in bounds}
	roots = []
	for category, names in CATEGORY_MAP.items():
		for n in names:
			real = lower.get(n.lower())
			if real:
				roots.append((category, bounds[real][0], bounds[real][1]))
	cache = {}

	def resolve(item_group):
		if item_group not in cache:
			lft, rgt = bounds.get(item_group, (0, 0))
			best = None  # narrowest (deepest) mapped root that contains this group
			for category, rl, rr in roots:
				if rl <= lft and rgt <= rr and (best is None or (rr - rl) < best[1]):
					best = (category, rr - rl)
			cache[item_group] = best[0] if best else OTHER
		return cache[item_group]

	return resolve


# --------------------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------------------
def get_ledger_rows(filters, items):
	values = {
		"company": filters.company,
		"from_date": filters.from_date,
		"to_date": filters.to_date,
		"pur_v": PURCHASE_VOUCHERS,
		"sal_v": SALES_VOUCHERS,
		"prod_p": PRODUCTION_PURPOSES,
		"cons_p": CONSUMPTION_PURPOSES,
		"trf_p": TRANSFER_PURPOSES,
	}
	cond = ""

	if filters.has_item_filter:
		if not items:
			return []
		cond += f" AND {SLE}.item_code IN %(items)s"
		values["items"] = tuple(items)
	if filters.get("project"):
		cond += f" AND {SLE}.project = %(project)s"
		values["project"] = filters.project
	if filters.get("warehouse"):
		lft, rgt = frappe.db.get_value("Warehouse", filters.warehouse, ["lft", "rgt"]) or (0, 0)
		cond += f""" AND {SLE}.warehouse IN (
			SELECT name FROM `tabWarehouse` WHERE lft >= %(wh_lft)s AND rgt <= %(wh_rgt)s)"""
		values.update(wh_lft=lft, wh_rgt=rgt)
	cond += get_match_cond("Stock Ledger Entry")  # user permissions

	# with a warehouse filter transfers are real in/out movements, so no "transfer" bucket
	transfer_when = (
		""
		if filters.get("warehouse")
		else f"WHEN {SLE}.voucher_type = 'Stock Entry' AND se.purpose IN %(trf_p)s THEN 'transfer'"
	)

	sums = []
	for b in BUCKETS:
		for s in ("qty", "val"):
			sums.append(
				f"SUM(IF(t.posting_date >= %(from_date)s AND t.bucket = '{b}', t.{s}, 0)) AS {b}_{s}"
			)

	return frappe.db.sql(
		f"""
		SELECT t.item_code,
			SUM(IF(t.posting_date < %(from_date)s, t.qty, 0)) AS opening_qty,
			SUM(IF(t.posting_date < %(from_date)s, t.val, 0)) AS opening_val,
			SUM(t.qty) AS bal_qty,
			SUM(t.val) AS bal_val,
			{", ".join(sums)}
		FROM (
			SELECT {SLE}.item_code, {SLE}.posting_date,
				{SLE}.actual_qty AS qty, {SLE}.stock_value_difference AS val,
				CASE
					WHEN {SLE}.voucher_type IN %(pur_v)s THEN 'purchase'
					WHEN {SLE}.voucher_type IN %(sal_v)s THEN 'sales'
					WHEN {SLE}.voucher_type = 'Stock Entry' AND se.purpose IN %(prod_p)s
						THEN IF({SLE}.actual_qty >= 0, 'production', 'consumption')
					WHEN {SLE}.voucher_type = 'Stock Entry' AND se.purpose IN %(cons_p)s
						THEN 'consumption'
					{transfer_when}
					ELSE IF({SLE}.actual_qty >= 0, 'other_in', 'other_out')
				END AS bucket
			FROM {SLE}
			LEFT JOIN `tabStock Entry` se
				ON se.name = {SLE}.voucher_no AND {SLE}.voucher_type = 'Stock Entry'
			WHERE {SLE}.is_cancelled = 0
				AND {SLE}.docstatus < 2
				AND {SLE}.company = %(company)s
				AND {SLE}.posting_date <= %(to_date)s
				{cond}
		) t
		GROUP BY t.item_code
		ORDER BY t.item_code
		""",
		values,
		as_dict=True,
	)


def add_derived(r):
	"""Inward / Outward / breakup / equation difference from the raw bucket sums."""
	for s in ("qty", "val"):
		g = lambda name: flt(r.get(f"{name}_{s}"), 6)  # noqa: E731
		r[f"opening_{s}"] = g("opening")
		r[f"bal_{s}"] = g("bal")
		r[f"pur_{s}"] = g("purchase")
		r[f"prod_{s}"] = g("production")
		r[f"cons_{s}"] = -g("consumption")
		r[f"sal_{s}"] = -g("sales")
		r[f"oin_{s}"] = g("other_in")
		r[f"oout_{s}"] = -g("other_out")
		r[f"in_{s}"] = r[f"pur_{s}"] + r[f"prod_{s}"] + r[f"oin_{s}"]
		r[f"out_{s}"] = r[f"sal_{s}"] + r[f"cons_{s}"] + r[f"oout_{s}"]
		r[f"diff_{s}"] = r[f"opening_{s}"] + r[f"in_{s}"] - r[f"out_{s}"] - r[f"bal_{s}"]
	return r


def build_categories(ledger, items):
	resolve = get_category_resolver()
	categories = {c: [] for c in CATEGORY_MAP}
	categories[OTHER] = []
	for r in ledger:
		item = items.get(r.item_code) or frappe._dict()
		add_derived(r)
		if not any(flt(r[f], 4) for f in NUM_FIELDS):
			continue
		r.item_name = item.get("item_name") or ""
		r.item_group = item.get("item_group")
		r.stock_uom = item.get("stock_uom")
		categories[resolve(r.item_group)].append(r)
	return categories


def check_text(row):
	if abs(flt(row.get("diff_qty"))) > EPS_QTY or abs(flt(row.get("diff_val"))) > EPS_VAL:
		return _("Mismatch: Qty {0} / Value {1}").format(
			flt(row.diff_qty, 3), flt(row.diff_val, 2)
		)
	return _("OK")


def build_data(categories, filters):
	data = []
	total = frappe._dict({f: 0.0 for f in NUM_FIELDS})
	show_items = filters.get("show_itemwise")

	for category, item_rows in categories.items():
		if category == OTHER and not item_rows:
			continue
		cat = frappe._dict(
			particulars=category, is_category=1, indent=0, notes=CATEGORY_NOTES.get(category)
		)
		for f in NUM_FIELDS:
			cat[f] = sum(flt(r[f]) for r in item_rows)
			total[f] += cat[f]
		cat.check = check_text(cat)
		data.append(cat)

		if show_items:
			for r in item_rows:
				r.particulars = r.item_code
				r.indent = 1
				r.check = check_text(r)
				data.append(r)

	if not any(r.get("is_category") and any(flt(r[f], 4) for f in NUM_FIELDS) for r in data):
		return [], total

	total.update(
		particulars=_("Total"),
		is_total=1,
		indent=0,
		notes=_("Total Opening Stock / Total Closing Stock"),
		check=check_text(total),
	)
	data.append(total)
	return data, total


# --------------------------------------------------------------------------------------
# Balance Sheet (GL) check
# --------------------------------------------------------------------------------------
def get_balance_sheet_rows(filters, total):
	if not filters.is_full_view:
		return []
	accounts = frappe.get_all(
		"Account",
		filters={"company": filters.company, "account_type": "Stock", "is_group": 0},
		pluck="name",
	)
	if not accounts:
		return []

	def gl_balance(op, date):
		return flt(
			frappe.db.sql(
				f"""SELECT SUM(debit - credit) FROM `tabGL Entry`
				WHERE company = %(company)s AND is_cancelled = 0
					AND account IN %(accounts)s AND posting_date {op} %(date)s""",
				{"company": filters.company, "accounts": tuple(accounts), "date": date},
			)[0][0]
		)

	gl_open = gl_balance("<", filters.from_date)
	gl_close = gl_balance("<=", filters.to_date)
	d_open = flt(total.opening_val) - gl_open
	d_close = flt(total.bal_val) - gl_close
	ok = abs(d_open) <= 1 and abs(d_close) <= 1

	return [
		frappe._dict(
			particulars=_("Balance Sheet - Stock Accounts (GL)"),
			is_category=1,
			indent=0,
			opening_val=gl_open,
			bal_val=gl_close,
			notes=_("Stock-in-Hand / Stock accounts of the Balance Sheet"),
		),
		frappe._dict(
			particulars=_("Difference (Stock Report - GL)"),
			is_total=1,
			indent=0,
			opening_val=d_open,
			bal_val=d_close,
			notes=_("Opening and Closing stock must match the Balance Sheet"),
			check=_("OK") if ok else _("Mismatch"),
		),
	]


# --------------------------------------------------------------------------------------
# Columns, summary, chart
# --------------------------------------------------------------------------------------
def get_columns(filters):
	def num(label, field, ftype="Float", width=115):
		return {"label": _(label), "fieldname": field, "fieldtype": ftype, "width": width}

	cols = [
		{"label": _("Type / Item Code"), "fieldname": "particulars", "fieldtype": "Data", "width": 230},
		{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 180},
		{"label": _("Item Group"), "fieldname": "item_group", "fieldtype": "Link", "options": "Item Group", "width": 130},
		{"label": _("UOM"), "fieldname": "stock_uom", "fieldtype": "Link", "options": "UOM", "width": 70},
		num("Opening Qty", "opening_qty"),
		num("Opening Value", "opening_val", "Currency", 130),
		num("Inward Qty", "in_qty"),
		num("Inward Value", "in_val", "Currency", 130),
		num("Outward Qty", "out_qty"),
		num("Outward Value", "out_val", "Currency", 130),
		num("Closing Qty", "bal_qty"),
		num("Closing Value", "bal_val", "Currency", 130),
	]

	if filters.get("show_breakup"):
		for key, label in (
			("pur", "Purchase (Net of Return)"),
			("prod", "Production"),
			("oin", "Other Inward"),
			("sal", "Sales (Net of Return)"),
			("cons", "Consumption"),
			("oout", "Other Outward"),
		):
			cols.append(num(f"{label} Qty", f"{key}_qty", width=130))
			cols.append(num(f"{label} Value", f"{key}_val", "Currency", 140))

	cols += [
		{"label": _("Equation Check (Opening + In - Out = Closing)"), "fieldname": "check", "fieldtype": "Data", "width": 230},
		{"label": _("To be checked / Notes"), "fieldname": "notes", "fieldtype": "Data", "width": 380},
		{"label": _("Stock Ledger"), "fieldname": "ledger_link", "fieldtype": "Data", "width": 100},
	]
	return cols


def get_summary(total, has_data):
	if not has_data:
		return []
	return [
		{"value": total.opening_val, "label": _("Opening Stock Value"), "datatype": "Currency", "indicator": "Blue"},
		{"value": total.in_val, "label": _("Inward Value"), "datatype": "Currency", "indicator": "Green"},
		{"value": total.out_val, "label": _("Outward Value"), "datatype": "Currency", "indicator": "Red"},
		{"value": total.bal_val, "label": _("Closing Stock Value"), "datatype": "Currency", "indicator": "Purple"},
	]


def get_chart(categories):
	labels, rows = [], []
	for category, item_rows in categories.items():
		if not item_rows:
			continue
		labels.append(category)
		rows.append({f: sum(flt(r[f]) for r in item_rows) for f in NUM_FIELDS})
	if not labels:
		return None
	return {
		"data": {
			"labels": labels,
			"datasets": [
				{"name": _("Opening"), "values": [r["opening_val"] for r in rows]},
				{"name": _("Inward"), "values": [r["in_val"] for r in rows]},
				{"name": _("Outward"), "values": [r["out_val"] for r in rows]},
				{"name": _("Closing"), "values": [r["bal_val"] for r in rows]},
			],
		},
		"type": "bar",
	}