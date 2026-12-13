"""Helpers shared by the Quality, Production and CRM script reports.

Rules every report follows:

* Header documents are read with ``frappe.get_list`` (role permissions and User Permissions
  apply). Child tables and linked documents are then read only for the parents that survived,
  so a user never sees data of a document they cannot open.
* Every value reaches SQL as a parameter (``frappe.get_all`` / ``%(name)s``), never by string
  formatting.
* Cancelled documents are always excluded. Draft documents are excluded unless a report offers
  an explicit "Include Draft" switch.
"""

import calendar

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate, nowdate

CHUNK = 5000


def chunks(values, size=CHUNK):
	values = list(values)
	for start in range(0, len(values), size):
		yield values[start : start + size]


def get_all_for_parents(doctype, parent_field, parents, fields, extra_filters=None, order_by=None):
	"""Rows of ``doctype`` whose ``parent_field`` is in ``parents`` (chunked, parameterized)."""
	rows = []
	for part in chunks(parents):
		filters = {parent_field: ["in", part]}
		filters.update(extra_filters or {})
		rows += frappe.get_all(doctype, filters=filters, fields=fields, order_by=order_by, limit_page_length=0)
	return rows


# ------------------------------------------------------------------ filters

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def resolve_period(filters, required=False):
	"""(from_date, to_date) from From/To Date, or the Month + Year filters (they win when set)."""
	month = filters.get("month")
	if month:
		if month not in MONTHS:
			frappe.throw(_("Invalid Month: {0}").format(month))
		year = cint(filters.get("year")) or getdate(nowdate()).year
		number = MONTHS.index(month) + 1
		return getdate(f"{year}-{number:02d}-01"), getdate(f"{year}-{number:02d}-{calendar.monthrange(year, number)[1]}")

	from_date = getdate(filters.get("from_date")) if filters.get("from_date") else None
	to_date = getdate(filters.get("to_date")) if filters.get("to_date") else None
	if required and not (from_date and to_date):
		frappe.throw(_("From Date and To Date are mandatory"))
	if from_date and to_date and from_date > to_date:
		frappe.throw(_("From Date cannot be greater than To Date"))
	return from_date, to_date


def date_condition(from_date, to_date):
	"""frappe filter value for a date column."""
	if from_date and to_date:
		return ["between", [from_date, to_date]]
	if from_date:
		return [">=", from_date]
	if to_date:
		return ["<=", to_date]
	return None


def tree_members(doctype, name):
	"""``name`` plus all descendants of a tree DocType (Territory, Item Group, Warehouse)."""
	bounds = frappe.db.get_value(doctype, name, ["lft", "rgt"])
	if not bounds:
		return [name]
	return frappe.get_all(doctype, filters={"lft": [">=", bounds[0]], "rgt": ["<=", bounds[1]]}, pluck="name")


def full_names(users):
	users = [u for u in set(users) if u]
	if not users:
		return {}
	return {u.name: u.full_name or u.name for u in frappe.get_all("User", filters={"name": ["in", users]}, fields=["name", "full_name"])}


def assignees(doctype, names):
	"""name -> 'Full Name, Full Name' from open / closed ToDos (the Assign To feature)."""
	if not names:
		return {}
	todos = get_all_for_parents(
		"ToDo", "reference_name", names, ["reference_name", "allocated_to"],
		{"reference_type": doctype, "status": ["!=", "Cancelled"]}, order_by="creation",
	)  # fmt: skip
	label = full_names(t.allocated_to for t in todos)
	found = {}
	for t in todos:
		who = label.get(t.allocated_to, t.allocated_to)
		if who and who not in found.setdefault(t.reference_name, []):
			found[t.reference_name].append(who)
	return {k: ", ".join(v) for k, v in found.items()}


def assigned_to_names(doctype, user):
	"""Names of ``doctype`` documents assigned (not cancelled) to ``user``."""
	return set(
		frappe.get_all(
			"ToDo",
			filters={"reference_type": doctype, "allocated_to": user, "status": ["!=", "Cancelled"]},
			pluck="reference_name",
			limit_page_length=0,
		)
	)


# ------------------------------------------------------------------ units

_factor_cache = {}


def uom_factor(from_uom, to_uom):
	"""Multiply a quantity in ``from_uom`` by this to get ``to_uom``; None when no conversion is defined."""
	if not from_uom or not to_uom:
		return None
	if from_uom == to_uom:
		return 1.0
	key = (from_uom, to_uom)
	if key not in _factor_cache:
		factor = frappe.db.get_value("UOM Conversion Factor", {"from_uom": from_uom, "to_uom": to_uom}, "value")
		if factor:
			_factor_cache[key] = flt(factor)
		else:
			reverse = frappe.db.get_value("UOM Conversion Factor", {"from_uom": to_uom, "to_uom": from_uom}, "value")
			_factor_cache[key] = 1 / flt(reverse) if flt(reverse) else None
	return _factor_cache[key]


def clear_caches():
	_factor_cache.clear()


# ------------------------------------------------------------------ batches


def bundle_batches(bundles):
	"""Serial and Batch Bundle -> {batch_no: absolute qty} (v15 stores batches in bundles)."""
	bundles = [b for b in set(bundles) if b]
	found = {}
	for row in get_all_for_parents(
		"Serial and Batch Entry", "parent", bundles, ["parent", "batch_no", "qty"], {"batch_no": ["is", "set"]}
	):
		batch = found.setdefault(row.parent, {})
		batch[row.batch_no] = batch.get(row.batch_no, 0) + abs(flt(row.qty))
	return found


def company_filter(filters):
	return filters.get("company") or frappe.defaults.get_user_default("Company")


# ------------------------------------------------------------------ item categories


def item_categories(item_codes):
	"""item_code -> Stock Category Mapping category ("Finished Goods", ...); "Unmapped" when none.

	The nearest mapped Item Group at or above the item's group wins (sub-groups inherit).
	"""
	codes = list(item_codes)
	if not codes:
		return {}
	mapping = dict(frappe.get_all("Stock Category Mapping", fields=["item_group", "category"], as_list=True))
	parents = {g.name: g.parent_item_group for g in frappe.get_all("Item Group", fields=["name", "parent_item_group"])}

	def category_of(group):
		seen = set()
		while group and group not in seen:
			if group in mapping:
				return mapping[group]
			seen.add(group)
			group = parents.get(group)
		return "Unmapped"

	result = {}
	for part in chunks(codes):
		for item in frappe.get_all("Item", filters={"name": ["in", part]}, fields=["name", "item_group"]):
			result[item.name] = category_of(item.item_group)
	return result


# ------------------------------------------------------------------ summary helpers


def today():
	return getdate(nowdate())


def sum_by(rows, group_field, value_field):
	"""{group: sum of value} ignoring rows whose value is None (never counted as zero)."""
	totals = {}
	for r in rows:
		value = r.get(value_field)
		if value is None:
			continue
		totals[r.get(group_field)] = totals.get(r.get(group_field), 0.0) + flt(value)
	return totals


def card(label, value, datatype="Int", indicator="Blue", **extra):
	"""One report-summary card. ``value`` None is shown as 0 so the layout never breaks."""
	return {"label": label, "value": value if value is not None else 0, "datatype": datatype, "indicator": indicator, **extra}


def percent(part, whole):
	return flt(part / whole * 100, 2) if whole else 0.0


def split_card(label, per_group, datatype="Float", indicator="Blue"):
	"""One card per group (UOM / currency); a single group keeps the plain label."""
	if not per_group:
		return [card(label, 0, datatype, indicator)]
	cards = []
	for group, value in sorted(per_group.items(), key=lambda kv: str(kv[0])):
		text = f"{label} ({group})" if len(per_group) > 1 and group else label
		extra = {"currency": group} if datatype == "Currency" and group else {}
		cards.append(card(text, value, datatype, indicator, **extra))
	return cards
