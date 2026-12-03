"""Reverse Production Validation view.

Production is worked out twice, from independent sources, and the two are compared per item:

**Method 1 - Actual Production.** Finished rows (``is_finished_item = 1``) of submitted Stock Entries
with purpose Manufacture. Quantity is the row's ``transfer_qty`` (stock UOM); value is the row's
``amount`` (basic amount + additional costs), the incoming valuation ERPNext posts for it. A
valuation repost recalculates that amount (``recalculate_amounts_in_stock_entry``), so it follows
reposting, yet it comes from the documents and not from the ledger balances Method 2 uses. The
ledger rows of each finished row (``voucher_detail_no``) are read as well, to explain mismatches.
Raw-material consumption value is never used as production value.

**Method 2 - Reverse Production.** From the stock balances of the Category Summary view::

    Finished Goods       Closing + Net Sales Outward       - Opening
    Semi Finished Goods  Closing + Net Consumption Outward - Opening

Net outward is the ledger value of the outward entries, never a selling price. Sales returns and
consumption returns are netted into the outward figure, so they are counted once.

The reverse formula only holds when production and the outward type are the only movements.
Everything else in the period (purchases, stock reconciliation, material receipt / issue, repack,
disassembly, subcontracting receipts, scrap, sales of semi finished goods, consumption of finished
goods, and warehouse transfers when a warehouse filter cuts through them) is summed as
"Other Movements". Quantity / Value Difference follow the formula as given
(Actual - Reverse); the Validation Status is decided on the **Unexplained Difference**
(Actual - (Reverse - Other Movements)), so a known movement is never reported as a production
error, while the movement itself is named in Remarks and can be drilled into.

Company-wide, a warehouse transfer adds and removes the same quantity and value, so it nets to
zero. Cancelled ledger rows and cancelled Stock Entries are excluded on both sides. Backdated
entries are taken at their posting date; pending reposts are reported because they can still
change values.
"""

import frappe
from frappe import _
from frappe.desk.reportview import get_match_cond
from frappe.utils import cint, flt, formatdate

from custom_leave_carry_forward.custom_leave_carry_forward.report.stock_summary_with_detailed_breakup import (
	category_summary as cs,
)
from custom_leave_carry_forward.stock_ledger import _tree_range

SFG, FG = "Semi Finished Goods", "Finished Goods"
VALIDATED = (FG, SFG)
OUTWARD = {FG: ("sales", "sales_return"), SFG: ("consumption",)}
OUTWARD_LABEL = {FG: "Sales Outward", SFG: "Consumption Outward"}

MATCH = "MATCH"
QTY_MISMATCH = "QUANTITY MISMATCH"
VALUE_MISMATCH = "VALUE MISMATCH"
BOTH_MISMATCH = "BOTH MISMATCH"

FIELDS = (
	"opening_qty", "opening_val", "actual_qty", "actual_val", "out_qty", "out_val",
	"closing_qty", "closing_val", "reverse_qty", "reverse_val", "diff_qty", "diff_val",
	"other_qty", "other_val", "unexplained_qty", "unexplained_val",
)  # fmt: skip

MOVEMENT_LABELS = {
	"purchase": "Purchase",
	"purchase_return": "Purchase Return",
	"sales": "Sales",
	"sales_return": "Sales Return",
	"consumption": "Consumption",
	"transfer": "Warehouse Transfer",
}


# --------------------------------------------------------------------------- filters


def validate_filters(filters):
	filters = cs.validate_filters(filters)
	filters.qty_precision = frappe.get_precision("Stock Ledger Entry", "actual_qty") or 3
	filters.value_precision = frappe.get_precision("Stock Ledger Entry", "stock_value_difference") or 2
	# blank tolerance = half a unit of the last shown decimal, i.e. "equal once rounded"
	for field, precision in (("qty_tolerance", filters.qty_precision), ("value_tolerance", filters.value_precision)):
		value = filters.get(field)
		if value in (None, ""):
			filters[field] = 0.5 / 10 ** cint(precision)
		elif flt(value) < 0:
			frappe.throw(_("Tolerance cannot be negative"))
		else:
			filters[field] = flt(value)
	return filters


# --------------------------------------------------------------------------- method 1


def get_actual_production(filters, item_code=None):
	"""Finished rows of submitted Manufacture entries in the period, one row per entry row."""
	values = {"company": filters.company, "from_date": filters.from_date, "to_date": filters.to_date}
	conditions = ""
	item_code = item_code or filters.get("item_code")
	if item_code:
		conditions += " AND sed.item_code = %(item_code)s"
		values["item_code"] = item_code
	if filters.get("item_group"):
		values["ig_lft"], values["ig_rgt"] = _tree_range("Item Group", filters.item_group)
		conditions += """ AND sed.item_code IN (
			SELECT i.name FROM `tabItem` i INNER JOIN `tabItem Group` g ON g.name = i.item_group
			WHERE g.lft >= %(ig_lft)s AND g.rgt <= %(ig_rgt)s)"""
	if filters.get("warehouse"):
		values["wh_lft"], values["wh_rgt"] = _tree_range("Warehouse", filters.warehouse)
		conditions += """ AND sed.t_warehouse IN (
			SELECT w.name FROM `tabWarehouse` w WHERE w.lft >= %(wh_lft)s AND w.rgt <= %(wh_rgt)s)"""
	conditions += permitted_rows_condition(values)

	return frappe.db.sql(
		f"""
		SELECT `tabStock Entry`.name AS voucher_no, `tabStock Entry`.posting_date,
			`tabStock Entry`.work_order, sed.name AS detail, sed.item_code, sed.t_warehouse AS warehouse,
			sed.transfer_qty AS qty, sed.amount AS val,
			(SELECT SUM(sle.stock_value_difference) FROM `tabStock Ledger Entry` sle
				WHERE sle.voucher_type = 'Stock Entry' AND sle.voucher_no = `tabStock Entry`.name
					AND sle.voucher_detail_no = sed.name AND sle.is_cancelled = 0) AS ledger_val,
			(SELECT SUM(sle.actual_qty) FROM `tabStock Ledger Entry` sle
				WHERE sle.voucher_type = 'Stock Entry' AND sle.voucher_no = `tabStock Entry`.name
					AND sle.voucher_detail_no = sed.name AND sle.is_cancelled = 0) AS ledger_qty
		FROM `tabStock Entry`
		INNER JOIN `tabStock Entry Detail` sed ON sed.parent = `tabStock Entry`.name
			AND sed.parenttype = 'Stock Entry'
		INNER JOIN `tabItem` item ON item.name = sed.item_code AND item.is_stock_item = 1
		WHERE `tabStock Entry`.docstatus = 1
			AND `tabStock Entry`.purpose = 'Manufacture'
			AND IFNULL(`tabStock Entry`.is_opening, 'No') != 'Yes'
			AND `tabStock Entry`.company = %(company)s
			AND `tabStock Entry`.posting_date BETWEEN %(from_date)s AND %(to_date)s
			AND sed.is_finished_item = 1
			AND IFNULL(sed.t_warehouse, '') != ''
			{conditions}
		ORDER BY `tabStock Entry`.posting_date, `tabStock Entry`.name, sed.idx
		""",
		values,
		as_dict=True,
	)


def permitted_rows_condition(values):
	"""User Permissions on the entry, plus Warehouse / Item permissions on the finished row itself,
	so that Method 1 sees what the user's Stock Ledger sees."""
	condition = get_match_cond("Stock Entry")
	permissions = frappe.permissions.get_user_permissions(frappe.session.user)
	for doctype, field in (("Warehouse", "sed.t_warehouse"), ("Item", "sed.item_code")):
		allowed = [
			p.get("doc")
			for p in permissions.get(doctype, [])
			if not p.get("applicable_for") or p.get("applicable_for") in ("Stock Entry", "Stock Ledger Entry")
		]
		if allowed:
			key = f"allowed_{doctype.lower()}"
			values[key] = tuple(allowed)
			condition += f" AND {field} IN %({key})s"
	return condition


# --------------------------------------------------------------------------- method 2


def movement_label(kind, voucher_type, voucher):
	if kind in MOVEMENT_LABELS:
		return MOVEMENT_LABELS[kind]
	if kind == "production":
		return "Subcontracting Receipt" if voucher_type == "Subcontracting Receipt" else "Scrap / By-product"
	return (voucher or {}).get("purpose") or voucher_type


def classify_for_validation(category, m, voucher):
	"""Yield (bucket, label, qty, value) for one ledger movement inside the period.

	bucket is out (the category's outward type), production (incoming finished goods of a
	Manufacture entry, counted per voucher) or other.
	"""
	is_manufacture = m.vtype == "Stock Entry" and (voucher or {}).get("purpose") == "Manufacture"
	for kind, qty, value in cs.split_movement(m, voucher):
		if kind in OUTWARD[category]:
			yield "out", _(MOVEMENT_LABELS[kind]), qty, value
		elif kind == "production" and is_manufacture:
			yield "production", _("Manufacture"), qty, value
		else:
			yield "other", _(movement_label(kind, m.vtype, voucher)), qty, value


def empty():
	return frappe._dict(dict.fromkeys(FIELDS, 0.0))


def calculate(filters):
	movements = cs.fetch_movements(filters)
	info = cs.get_voucher_info(movements, filters.company)
	actual = get_actual_production(filters)
	categories = cs.get_item_categories({m.item_code for m in movements} | {a.item_code for a in actual})

	items = {}  # item_code -> totals
	extra = {}  # item_code -> {label: [qty, value]} of other movements; production ledger totals
	balances = {}

	def item_row(item_code):
		if item_code not in items:
			items[item_code] = empty()
			extra[item_code] = frappe._dict(
				other={}, ledger_production_qty=0.0, ledger_production_val=0.0, ledger_rows_val=0.0, ledger_rows_qty=0.0
			)
		return items[item_code]

	for m in movements:
		category = categories.get(m.item_code)
		balance = balances.setdefault(
			(m.item_code, m.warehouse), frappe._dict(qty=0.0, value=0.0, ledger_qty=None, ledger_val=None)
		)
		balance.qty += flt(m.qty)
		balance.value += flt(m.value)
		if m.ledger_qty is not None:
			balance.ledger_qty, balance.ledger_val = flt(m.ledger_qty), flt(m.ledger_val)
		if category not in VALIDATED:
			continue

		row = item_row(m.item_code)
		qty, value = flt(m.qty), flt(m.value)
		row.closing_qty += qty
		row.closing_val += value
		voucher = info.get((m.vtype, m.vno))
		if not m.vno or cs.is_opening_voucher(m.vtype, voucher):
			row.opening_qty += qty
			row.opening_val += value
			continue
		for bucket, label, qty, value in classify_for_validation(category, m, voucher):
			if bucket == "out":
				row.out_qty -= qty
				row.out_val -= value
			elif bucket == "production":
				extra[m.item_code].ledger_production_qty += qty
				extra[m.item_code].ledger_production_val += value
			else:
				row.other_qty += qty
				row.other_val += value
				moved = extra[m.item_code].other.setdefault(label, [0.0, 0.0])
				moved[0] += qty
				moved[1] += value

	outside = set()  # produced items that are not Finished / Semi Finished Goods
	for a in actual:
		if categories.get(a.item_code) not in VALIDATED:
			outside.add(a.item_code)
			continue
		row = item_row(a.item_code)
		row.actual_qty += flt(a.qty)
		row.actual_val += flt(a.val)
		extra[a.item_code].ledger_rows_val += flt(a.ledger_val)
		extra[a.item_code].ledger_rows_qty += flt(a.ledger_qty)

	ledger_mismatches = cs.get_ledger_mismatches(balances, categories)
	unbalanced = {m.item_code for m in ledger_mismatches}
	pending = get_pending_reposts(filters)

	result = frappe._dict(
		categories={c: frappe._dict(rows=[], total=empty(), matched=0, mismatched=0) for c in VALIDATED},
		grand=empty(),
		matched=0,
		mismatched=0,
		outside=sorted(outside),
		pending_reposts=pending,
		ledger_mismatches=[m for m in ledger_mismatches if m.category in VALIDATED],
		currency=frappe.get_cached_value("Company", filters.company, "default_currency"),
	)
	for item_code in sorted(items):
		row = items[item_code]
		if not any(abs(row[f]) > 1e-9 for f in FIELDS):
			continue
		category = categories[item_code]
		row.reverse_qty = row.closing_qty + row.out_qty - row.opening_qty
		row.reverse_val = row.closing_val + row.out_val - row.opening_val
		row.diff_qty = row.actual_qty - row.reverse_qty
		row.diff_val = row.actual_val - row.reverse_val
		row.unexplained_qty = row.diff_qty + row.other_qty
		row.unexplained_val = row.diff_val + row.other_val
		for f in FIELDS:
			precision = filters.qty_precision if f.endswith("_qty") else filters.value_precision
			row[f] = flt(row[f], precision)
		row.status = get_status(row, filters)
		row.remarks = get_remarks(row, extra[item_code], filters, item_code in unbalanced, pending, item_code)
		row.item_code = item_code
		row.category = category

		group = result.categories[category]
		group.rows.append(row)
		for f in FIELDS:
			group.total[f] += row[f]
			result.grand[f] += row[f]
		key = "matched" if row.status == MATCH else "mismatched"
		group[key] += 1
		result[key] += 1

	item_names = dict(
		frappe.get_all("Item", filters={"name": ["in", list(items) or [""]]}, fields=["name", "item_name"], as_list=True)
	)
	for group in result.categories.values():
		for row in group.rows:
			row.item_name = item_names.get(row.item_code)
	return result


def get_status(row, filters):
	qty_off = abs(row.unexplained_qty) > filters.qty_tolerance
	value_off = abs(row.unexplained_val) > filters.value_tolerance
	if qty_off and value_off:
		return BOTH_MISMATCH
	if qty_off:
		return QTY_MISMATCH
	if value_off:
		return VALUE_MISMATCH
	return MATCH


def get_remarks(row, extra, filters, unbalanced, pending, item_code):
	def number(value, precision):
		return frappe.format_value(flt(value, precision), {"fieldtype": "Float", "precision": precision})

	q, v = filters.qty_precision, filters.value_precision
	remarks = []
	adjusted = [
		f"{label} {number(qty, q)} / {number(value, v)}"
		for label, (qty, value) in sorted(extra.other.items())
		if abs(qty) > filters.qty_tolerance or abs(value) > filters.value_tolerance
	]
	if adjusted:
		remarks.append(_("Adjusted for other movements: {0}").format("; ".join(adjusted)))

	if row.status != MATCH:
		if abs(extra.ledger_rows_qty - row.actual_qty) > filters.qty_tolerance:
			remarks.append(
				_("Manufacture entries without matching ledger rows: qty {0}").format(
					number(row.actual_qty - extra.ledger_rows_qty, q)
				)
			)
		if abs(extra.ledger_production_qty - extra.ledger_rows_qty) > filters.qty_tolerance:
			remarks.append(
				_("Ledger shows {0} produced by Manufacture vs {1} on finished rows").format(
					number(extra.ledger_production_qty, q), number(extra.ledger_rows_qty, q)
				)
			)
	if abs(extra.ledger_rows_val - row.actual_val) > filters.value_tolerance:
		remarks.append(
			_("Ledger value {0} of the Manufacture entries differs from their amount {1}: repost pending or failed?").format(
				number(extra.ledger_rows_val, v), number(row.actual_val, v)
			)
		)
	if unbalanced:
		remarks.append(_("Ledger running balance does not match its entries: check Repost Item Valuation"))
	if pending.get(item_code) or pending.get(None):
		remarks.append(_("Repost Item Valuation not completed: values may still change"))
	return "; ".join(remarks)


def get_pending_reposts(filters):
	"""item_code (None = whole vouchers) -> count of reposts not completed up to To Date."""
	pending = {}
	for repost in frappe.get_all(
		"Repost Item Valuation",
		filters={
			"company": filters.company,
			"docstatus": 1,
			"status": ["in", ("Queued", "In Progress", "Failed")],
			"posting_date": ["<=", filters.to_date],
		},
		fields=["item_code", "based_on"],
	):
		key = repost.item_code if repost.based_on == "Item and Warehouse" else None
		pending[key] = pending.get(key, 0) + 1
	return pending


# --------------------------------------------------------------------------- presentation


def execute(filters):
	filters = validate_filters(filters)
	result = calculate(filters)
	return get_columns(), build_rows(filters, result), get_message(result), None, get_report_summary(result), True


def get_columns():
	def column(label, fieldname, fieldtype="Float", width=115):
		c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
		if fieldtype == "Currency":
			c["options"] = "currency"
		return c

	return [
		column("Item Code", "label", "Data", 220),
		column("Item Name", "item_name", "Data", 160),
		column("Opening Qty", "opening_qty"),
		column("Opening Value", "opening_val", "Currency", 130),
		column("Actual Production Qty", "actual_qty"),
		column("Actual Production Value", "actual_val", "Currency", 130),
		column("Net Outward Qty", "out_qty"),
		column("Net Outward Value", "out_val", "Currency", 130),
		column("Closing Qty", "closing_qty"),
		column("Closing Value", "closing_val", "Currency", 130),
		column("Reverse Production Qty", "reverse_qty"),
		column("Reverse Production Value", "reverse_val", "Currency", 130),
		column("Quantity Difference", "diff_qty"),
		column("Value Difference", "diff_val", "Currency", 130),
		column("Other Movements Qty", "other_qty"),
		column("Other Movements Value", "other_val", "Currency", 130),
		column("Unexplained Qty Difference", "unexplained_qty"),
		column("Unexplained Value Difference", "unexplained_val", "Currency", 130),
		column("Validation Status", "status", "Data", 150),
		column("Remarks", "remarks", "Data", 320),
	]


def header_row(category=None):
	outward = _(OUTWARD_LABEL[category]) if category else _("Net Outward")
	labels = {
		"label": _("Item Code") if category else _("Category"),
		"item_name": _("Item Name") if category else "",
		"opening_qty": _("Opening Qty"),
		"opening_val": _("Opening Value"),
		"actual_qty": _("Actual Production Qty"),
		"actual_val": _("Actual Production Value"),
		"out_qty": f"{outward} {_('Qty')}",
		"out_val": f"{outward} {_('Value')}",
		"closing_qty": _("Closing Qty"),
		"closing_val": _("Closing Value"),
		"reverse_qty": _("Reverse Production Qty"),
		"reverse_val": _("Reverse Production Value"),
		"diff_qty": _("Quantity Difference"),
		"diff_val": _("Value Difference"),
		"other_qty": _("Other Movements Qty"),
		"other_val": _("Other Movements Value"),
		"unexplained_qty": _("Unexplained Qty Difference"),
		"unexplained_val": _("Unexplained Value Difference"),
		"status": _("Validation Status"),
		"remarks": _("Remarks"),
	}
	return {"row_type": "header", "category": category, **labels}


def value_row(row_type, label, totals, currency, **extra):
	row = {"row_type": row_type, "label": label, "currency": currency}
	row.update({f: totals[f] for f in FIELDS})
	row.update(extra)
	return row


def count_remarks(matched, mismatched):
	return _("Matched: {0}, Mismatched: {1}").format(matched, mismatched)


def build_rows(filters, result):
	currency = result.currency
	rows = [
		{"row_type": "title", "label": filters.company},
		{"row_type": "title", "label": _("Reverse Production Validation")},
		{
			"row_type": "title",
			"label": _("From {0} To {1}").format(formatdate(filters.from_date), formatdate(filters.to_date)),
		},
		{"row_type": "blank"},
		{"row_type": "section", "label": _("REVERSE PRODUCTION VALIDATION")},
	]
	for category in VALIDATED:
		group = result.categories[category]
		rows += [
			{"row_type": "blank"},
			{"row_type": "section", "label": _(category).upper(), "category": category},
			header_row(category),
		]
		for item in group.rows:
			rows.append(
				value_row(
					"item",
					item.item_code,
					item,
					currency,
					item_code=item.item_code,
					item_name=item.item_name,
					category=category,
					status=item.status,
					remarks=item.remarks,
				)
			)
		rows.append(
			value_row(
				"total",
				_("Total"),
				group.total,
				currency,
				category=category,
				status=MATCH if not group.mismatched else _("{0} MISMATCHED").format(group.mismatched),
				remarks=count_remarks(group.matched, group.mismatched),
			)
		)

	rows += [{"row_type": "blank"}, {"row_type": "section", "label": _("FINAL RECONCILIATION")}, header_row()]
	for category in VALIDATED:
		group = result.categories[category]
		rows.append(
			value_row(
				"summary",
				_(category),
				group.total,
				currency,
				category=category,
				status=MATCH if not group.mismatched else _("{0} MISMATCHED").format(group.mismatched),
				remarks=count_remarks(group.matched, group.mismatched),
			)
		)
	rows.append(
		value_row(
			"total",
			_("Total"),
			result.grand,
			currency,
			status=MATCH if not result.mismatched else _("{0} MISMATCHED").format(result.mismatched),
			remarks=count_remarks(result.matched, result.mismatched),
		)
	)
	return rows


def get_message(result):
	messages = [
		_(
			"Quantity / Value Difference = Actual - Reverse Production. Other Movements (purchases, stock reconciliation, receipts and issues, transfers across the warehouse filter ...) are not production; the Validation Status is decided on the Unexplained Difference, which leaves them out. Click an item to see both methods transaction by transaction."
		)
	]
	if result.mismatched:
		messages.append(
			'<span class="text-danger">'
			+ _("{0} item(s) do not reconcile.").format(result.mismatched)
			+ "</span>"
		)
	if result.outside:
		shown = ", ".join(frappe.utils.escape_html(i) for i in result.outside[:10])
		messages.append(
			_("Manufactured items outside Finished / Semi Finished Goods (not validated): {0}").format(shown)
		)
	if result.pending_reposts:
		messages.append(
			_("{0} Repost Item Valuation entries are queued, running or failed: values may change.").format(
				sum(result.pending_reposts.values())
			)
		)
	if result.ledger_mismatches:
		messages.append(
			_("{0} item/warehouse balance(s) do not match the Stock Ledger running balance.").format(
				len(result.ledger_mismatches)
			)
		)
	return "<br>".join(messages)


def get_report_summary(result):
	g, currency = result.grand, result.currency
	reverse_qty = g.reverse_qty - g.other_qty
	reverse_val = g.reverse_val - g.other_val

	def card(label, value, datatype="Float", indicator="Blue"):
		card = {"label": label, "value": value, "datatype": datatype, "indicator": indicator}
		if datatype == "Currency":
			card["currency"] = currency
		return card

	return [
		card(_("Total Actual Production Qty"), g.actual_qty),
		card(_("Total Reverse Production Qty"), reverse_qty),
		card(_("Quantity Difference"), g.unexplained_qty, indicator="Green" if not g.unexplained_qty else "Red"),
		card(_("Total Actual Production Value"), g.actual_val, "Currency"),
		card(_("Total Reverse Production Value"), reverse_val, "Currency"),
		card(_("Value Difference"), g.unexplained_val, "Currency", "Green" if not g.unexplained_val else "Red"),
		card(_("Matched Items"), result.matched, "Int", "Green"),
		card(_("Mismatched Items"), result.mismatched, "Int", "Red" if result.mismatched else "Green"),
	]


# --------------------------------------------------------------------------- drill-down


def get_transactions(filters, item_code, limit=500):
	"""Both methods for one item, transaction by transaction."""
	filters = validate_filters(filters)
	filters.item_code = item_code
	category = cs.get_item_categories({item_code}).get(item_code)
	if category not in VALIDATED:
		frappe.throw(_("{0} is not a Finished or Semi Finished Goods item").format(item_code))

	movements = cs.fetch_movements(filters)
	info = cs.get_voucher_info(movements, filters.company)
	ledger = []
	for m in movements:
		voucher = info.get((m.vtype, m.vno))
		if not m.vno or cs.is_opening_voucher(m.vtype, voucher):
			continue
		for bucket, label, qty, value in classify_for_validation(category, m, voucher):
			ledger.append(
				frappe._dict(
					posting_date=m.posting_date,
					voucher_type=m.vtype,
					voucher_no=m.vno,
					warehouse=m.warehouse,
					bucket=bucket,
					movement=label,
					qty=flt(qty, filters.qty_precision),
					value=flt(value, filters.value_precision),
				)
			)
	ledger.sort(key=lambda r: (r.posting_date, r.voucher_no, r.warehouse))

	production = [
		frappe._dict(
			posting_date=a.posting_date,
			voucher_type="Stock Entry",
			voucher_no=a.voucher_no,
			work_order=a.work_order,
			warehouse=a.warehouse,
			qty=flt(a.qty, filters.qty_precision),
			value=flt(a.val, filters.value_precision),
			ledger_value=flt(a.ledger_val, filters.value_precision),
			ledger_qty=flt(a.ledger_qty, filters.qty_precision),
		)
		for a in get_actual_production(filters, item_code)
	]

	totals = {}
	for r in ledger:
		t = totals.setdefault(r.bucket, [0.0, 0.0])
		t[0] += r.qty
		t[1] += r.value
	return frappe._dict(
		category=category,
		outward_label=_(OUTWARD_LABEL[category]),
		production=production[:limit],
		production_count=len(production),
		production_qty=sum(r.qty for r in production),
		production_value=sum(r.value for r in production),
		ledger=ledger[:limit],
		ledger_count=len(ledger),
		totals={k: {"qty": v[0], "value": v[1]} for k, v in totals.items()},
		currency=frappe.get_cached_value("Company", filters.company, "default_currency"),
	)
