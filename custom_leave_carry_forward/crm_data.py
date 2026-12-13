"""Data layer of the five CRM reports (Opportunity pipeline, sample tracking / feedback / invoice,
sample invoice vs sales).

How the client's sales process maps onto ERPNext (full table: REPORT_FIELD_MAPPING.md):

* Opportunity = standard Opportunity. Stage = ``sales_stage`` (Sales Stage master), Region =
  ``territory``, Marketing = ``opportunity_owner``, Target Date = ``expected_closing``,
  Product Category = Item Group of the Opportunity Items, Product = custom field
  ``custom_product_identification``, Assign To = ToDo (the "Assign To" feature), Remarks = CRM Notes.
* Sample dispatch = Delivery Note with ``custom_is_sample`` and ``custom_opportunity``.
  Courier = transporter name + LR No (or the linked Shipment's carrier + AWB).
* Sample invoice = Sales Invoice with ``custom_is_sample`` and ``custom_opportunity``.
* Development code = the item sent as the sample. Commercial code = Item whose
  ``custom_development_code`` is that development code.
* Commercial documents = Quotation (``opportunity``), Sales Order and Sales Invoice for the
  customer, on commercial codes.

Only submitted documents are used (cancelled and draft ones never appear). Header documents are read
with ``frappe.get_list``, so role and User Permissions apply.
"""

import frappe
from frappe import _
from frappe.utils import flt, strip_html_tags

from custom_leave_carry_forward import report_utils as ru

BASE_UOM = "Kg"
FEEDBACK_STATUSES = ("Won", "Lost", "Re-Sample")

OPPORTUNITY_FIELDS = [
	"name", "transaction_date", "opportunity_from", "party_name", "customer_name", "territory", "country",
	"company", "sales_stage", "status", "expected_closing", "opportunity_owner", "custom_product_identification", "modified",
]  # fmt: skip


# --------------------------------------------------------------------------- opportunities


def get_opportunities(filters, from_date=None, to_date=None, names=None):
	"""Opportunities that pass the report filters, enriched for display. ``names`` limits to a set."""
	conditions = {"docstatus": ["<", 2]}
	date = ru.date_condition(from_date, to_date)
	if date:
		conditions["transaction_date"] = date
	if filters.get("customer"):
		conditions.update({"opportunity_from": "Customer", "party_name": filters.customer})
	if filters.get("region"):
		conditions["territory"] = ["in", ru.tree_members("Territory", filters.region)]
	if filters.get("marketing_person"):
		conditions["opportunity_owner"] = filters.marketing_person
	if filters.get("opportunity_stage"):
		conditions["sales_stage"] = filters.opportunity_stage
	if filters.get("company"):
		conditions["company"] = filters.company

	allowed = None  # intersection of name restrictions
	if names is not None:
		allowed = set(names)
	if filters.get("opportunity"):
		wanted = {filters.opportunity}
		allowed = wanted if allowed is None else allowed & wanted
	if filters.get("product_category"):
		# The group comes from the Item master. Opportunity Item.item_group is a hidden field that only
		# the browser form fills in, so it is empty or stale for documents made by API or import.
		in_category = {
			r[0]
			for r in frappe.db.sql(
				"""SELECT DISTINCT oi.parent FROM `tabOpportunity Item` oi
				LEFT JOIN `tabItem` item ON item.name = oi.item_code
				WHERE oi.parenttype = 'Opportunity'
					AND IFNULL(NULLIF(item.item_group, ''), oi.item_group) IN %(groups)s""",
				{"groups": tuple(ru.tree_members("Item Group", filters.product_category))},
			)
		}
		allowed = in_category if allowed is None else allowed & in_category
	if filters.get("assigned_to"):
		assigned = ru.assigned_to_names("Opportunity", filters.assigned_to)
		allowed = assigned if allowed is None else allowed & assigned

	if allowed is not None:
		if not allowed:
			return []
		opportunities = []
		for part in ru.chunks(allowed):
			opportunities += frappe.get_list(
				"Opportunity", filters={**conditions, "name": ["in", part]}, fields=OPPORTUNITY_FIELDS, limit_page_length=0
			)
	else:
		opportunities = frappe.get_list(
			"Opportunity", filters=conditions, fields=OPPORTUNITY_FIELDS, limit_page_length=0
		)
	opportunities.sort(key=lambda o: (o.transaction_date, o.name))
	enrich_opportunities(opportunities)
	return opportunities


def enrich_opportunities(opportunities):
	names = [o.name for o in opportunities]
	owners = ru.full_names(o.opportunity_owner for o in opportunities)
	assigned = ru.assignees("Opportunity", names)

	rows = ru.get_all_for_parents("Opportunity Item", "parent", names, ["parent", "item_code", "item_group"], {"parenttype": "Opportunity"}, order_by="idx")
	master = {}
	for part in ru.chunks({r.item_code for r in rows if r.item_code}):
		master.update(frappe.get_all("Item", filters={"name": ["in", part]}, fields=["name", "item_group"], as_list=True))
	groups = {}
	for row in rows:
		group = master.get(row.item_code) or row.item_group
		if group and group not in groups.setdefault(row.parent, []):
			groups[row.parent].append(group)

	notes = {}
	for row in ru.get_all_for_parents("CRM Note", "parent", names, ["parent", "note"], {"parenttype": "Opportunity"}, order_by="added_on asc, idx asc"):
		text = strip_html_tags(row.note or "").strip()
		if text:
			notes.setdefault(row.parent, []).append(text)

	domestic = {}
	for o in opportunities:
		o.location = get_location(o, domestic)
		o.region = o.territory
		o.marketing = owners.get(o.opportunity_owner, o.opportunity_owner)
		o.product_category = ", ".join(groups.get(o.name, []))
		o.assign_to = assigned.get(o.name, "")
		o.remarks = " | ".join(notes.get(o.name, []))
		o.customer = o.party_name if o.opportunity_from == "Customer" else None


def get_location(opportunity, cache):
	"""Domestic / Export from the opportunity's country, else from its territory; blank when unknown."""
	company = opportunity.company
	if company not in cache:
		country = frappe.get_cached_value("Company", company, "country")
		cache[company] = (country, set(ru.tree_members("Territory", country)) if country and frappe.db.exists("Territory", country) else set())
	home_country, home_territories = cache[company]
	if opportunity.country:
		return _("Domestic") if opportunity.country == home_country else _("Export")
	if opportunity.territory and home_territories:
		return _("Domestic") if opportunity.territory in home_territories else _("Export")
	return None


# --------------------------------------------------------------------------- quantities and money


def to_base_qty(qty, uom, stock_qty=None, stock_uom=None):
	"""Quantity in kg, or None when the unit cannot be converted."""
	for amount, unit in ((qty, uom), (stock_qty, stock_uom)):
		factor = ru.uom_factor(unit, BASE_UOM)
		if factor is not None:
			return flt(amount) * factor
	return None


def rate_per_base(amount, base_qty):
	return flt(amount) / base_qty if base_qty else None


def with_tax(amount, document):
	"""Item net amount grossed up by the invoice's own tax ratio (grand total / net total)."""
	if flt(document.net_total):
		return flt(amount) * flt(document.grand_total) / flt(document.net_total)
	return flt(amount)


# --------------------------------------------------------------------------- sample dispatch


def get_sample_dispatches(opportunity_names, development_code=None):
	"""Delivery Note rows of sample dispatches, per opportunity."""
	if not opportunity_names:
		return []
	notes = []
	for part in ru.chunks(opportunity_names):
		notes += frappe.get_list(
			"Delivery Note",
			filters={"docstatus": 1, "is_return": 0, "custom_is_sample": 1, "custom_opportunity": ["in", part]},
			fields=["name", "custom_opportunity", "posting_date", "transporter_name", "lr_no", "custom_delivery_date"],
			order_by="posting_date asc, creation asc",
			limit_page_length=0,
		)
	if not notes:
		return []
	items = ru.get_all_for_parents(
		"Delivery Note Item", "parent", [n.name for n in notes], ["parent", "item_code", "item_name", "qty", "uom", "idx"], {"parenttype": "Delivery Note"}, order_by="idx"
	)
	shipments = {}
	for link in ru.get_all_for_parents("Shipment Delivery Note", "delivery_note", [n.name for n in notes], ["parent", "delivery_note"], {"parenttype": "Shipment"}):
		shipments.setdefault(link.delivery_note, []).append(link.parent)
	shipment_info = {
		s.name: s
		for s in ru.get_all_for_parents("Shipment", "name", {p for v in shipments.values() for p in v}, ["name", "carrier", "awb_number"], {"docstatus": 1})
	}

	by_note = {n.name: n for n in notes}
	rows = []
	for item in items:
		if development_code and item.item_code != development_code:
			continue
		note = by_note[item.parent]
		courier = [note.transporter_name, f"{_('LR No')}: {note.lr_no}" if note.lr_no else None]
		if not any(courier):
			for shipment in shipments.get(note.name, []):
				info = shipment_info.get(shipment)
				if info:
					courier = [info.carrier, f"{_('AWB')}: {info.awb_number}" if info.awb_number else None]
					break
		rows.append(
			frappe._dict(
				opportunity=note.custom_opportunity,
				delivery_note=note.name,
				dispatch_date=note.posting_date,
				courier=" - ".join(c for c in courier if c),
				development_code=item.item_code,
				qty=item.qty,
				uom=item.uom,
				delivery_date=note.custom_delivery_date,
			)
		)
	return rows


# --------------------------------------------------------------------------- sample invoices


def get_sample_invoice_rows(filters, from_date=None, to_date=None):
	"""One row per item of each submitted sample Sales Invoice whose opportunity is visible."""
	conditions = {"docstatus": 1, "is_return": 0, "custom_is_sample": 1, "custom_opportunity": ["is", "set"]}
	date = ru.date_condition(from_date, to_date)
	if date:
		conditions["posting_date"] = date
	if filters.get("customer"):
		conditions["customer"] = filters.customer
	if filters.get("invoice"):
		conditions["name"] = filters.invoice
	if filters.get("opportunity"):
		conditions["custom_opportunity"] = filters.opportunity
	if filters.get("company"):
		conditions["company"] = filters.company
	invoices = frappe.get_list(
		"Sales Invoice",
		filters=conditions,
		fields=["name", "customer", "posting_date", "custom_opportunity", "currency", "net_total", "grand_total"],
		order_by="posting_date asc, creation asc",
		limit_page_length=0,
	)
	if not invoices:
		return []

	# the customer filter was applied to the invoices; an opportunity may still come from a Lead
	opportunity_filters = frappe._dict(filters, customer=None)
	opportunities = {o.name: o for o in get_opportunities(opportunity_filters, names={i.custom_opportunity for i in invoices})}
	items = ru.get_all_for_parents(
		"Sales Invoice Item", "parent", [i.name for i in invoices],
		["parent", "name", "idx", "item_code", "qty", "uom", "stock_qty", "stock_uom", "net_amount"], {"parenttype": "Sales Invoice"}, order_by="idx",
	)  # fmt: skip
	by_invoice = {}
	for item in items:
		by_invoice.setdefault(item.parent, []).append(item)

	rows = []
	for invoice in invoices:
		opportunity = opportunities.get(invoice.custom_opportunity)
		if not opportunity:
			continue  # not visible to this user, or filtered out
		for item in by_invoice.get(invoice.name, []):
			base_qty = to_base_qty(item.qty, item.uom, item.stock_qty, item.stock_uom)
			rows.append(
				frappe._dict(
					opportunity=opportunity,
					invoice=invoice.name,
					invoice_date=invoice.posting_date,
					customer=invoice.customer,
					sample_code=item.item_code,
					qty=item.qty,
					uom=item.uom,
					base_qty=base_qty,
					rate_kg=rate_per_base(item.net_amount, base_qty),
					amount=flt(item.net_amount),
					amount_with_tax=with_tax(item.net_amount, invoice),
					currency=invoice.currency,
				)
			)
	return rows


def commercial_codes(development_codes):
	"""development code -> [commercial item codes]."""
	found = {}
	for part in ru.chunks(set(development_codes)):
		for item in frappe.get_all(
			"Item", filters={"custom_development_code": ["in", part], "disabled": 0}, fields=["name", "custom_development_code"], order_by="name", limit_page_length=0
		):
			found.setdefault(item.custom_development_code, []).append(item.name)
	return found


def get_sample_invoice_codes(opportunity_names):
	"""[(opportunity, item code)] of submitted sample invoices, in invoice order."""
	invoices = []
	for part in ru.chunks(opportunity_names):
		invoices += frappe.get_list(
			"Sales Invoice",
			filters={"docstatus": 1, "is_return": 0, "custom_is_sample": 1, "custom_opportunity": ["in", part]},
			fields=["name", "custom_opportunity"],
			order_by="posting_date asc, creation asc",
			limit_page_length=0,
		)
	opportunity_of = {i.name: i.custom_opportunity for i in invoices}
	items = ru.get_all_for_parents(
		"Sales Invoice Item", "parent", list(opportunity_of), ["parent", "item_code"], {"parenttype": "Sales Invoice"}, order_by="idx"
	)
	by_invoice = {}
	for item in items:
		by_invoice.setdefault(item.parent, []).append(item.item_code)
	return [(opportunity_of[i.name], code) for i in invoices for code in by_invoice.get(i.name, [])]
