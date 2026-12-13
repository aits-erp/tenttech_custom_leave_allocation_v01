# Copyright (c) 2026, Sukku and contributors
# For license information, please see license.txt

"""CRM Opportunity and Sales Process Monitoring: where every Opportunity is in the eight-stage process.

Nothing is invented. The stage an Opportunity has reached is read from the ERPNext documents that
exist for it (the highest stage with evidence wins); dates are the documents' own ``modified`` dates
and the due date of the open ToDo (Assign To) - never a calculated or assumed workflow date.

====  ===================================  ======================================================
 #    Stage                                Evidence in ERPNext
====  ===================================  ======================================================
 1    Opportunity Generation               the Opportunity exists
 2    R&D Evaluation and Sample Request    a submitted sample Delivery Note / Sample Invoice
 3    Customer Trial and Feedback          that sample has a Delivery Date on or before today
 4    Opportunity Status Update            sales stage Won / Lost / Re-Sample, or status Converted / Lost / Closed
 5    Quotation and Price Approval         a Quotation of the Opportunity (a Draft one = approval / submission pending)
 6    Sales Order Creation                 a submitted Sales Order made from that Quotation
 7    Order Planning and Stock Check       a Work Order or Material Request for that Sales Order
 8    Dispatch and Delivery                a submitted (non-sample) Delivery Note against that Sales Order
====  ===================================  ======================================================

Assigned Person = ToDo assignees of the Opportunity. Responsible Department = Department of that
person's Employee record (blank when none). Next Follow-up = earliest due date of an Open ToDo of the
Opportunity. Last Updated = latest ``modified`` of the Opportunity and its linked documents.
Delay: Overdue when the Next Follow-up date has passed, or else the Target Date (expected closing)
has passed while the Opportunity is still open; "No Date Set" when neither exists.
"""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate

from custom_leave_carry_forward import crm_data, report_utils as ru

STAGES = (
	"Opportunity Generation",
	"R&D Evaluation and Sample Request",
	"Customer Trial and Feedback",
	"Opportunity Status Update",
	"Quotation and Price Approval",
	"Sales Order Creation",
	"Order Planning and Stock Check",
	"Dispatch and Delivery",
)
DELAY_STATUSES = ("Overdue", "On Track", "No Date Set", "Completed", "Closed")
FINISHED_OPPORTUNITY_STATUSES = ("Converted", "Lost", "Closed")

NEXT_ACTIVITY = {
	1: _("Evaluate in R&D and dispatch a sample, or prepare a Quotation"),
	2: _("Sample dispatched: record the Delivery Date once it reaches the customer"),
	3: _("Obtain customer feedback and update the Opportunity stage"),
	4: _("Prepare the Quotation and get the price approved"),
	5: _("Quotation approved by the customer: create the Sales Order"),
	6: _("Plan the order: Work Order / Material Request and stock check"),
	7: _("Dispatch the order: create the Delivery Note"),
	8: _("Complete the delivery of the remaining quantity"),
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	from_date, to_date = ru.resolve_period(filters)
	if filters.get("current_stage") and filters.current_stage not in STAGES:
		frappe.throw(_("Invalid Stage: {0}").format(filters.current_stage))
	if filters.get("delay_status") and filters.delay_status not in DELAY_STATUSES:
		frappe.throw(_("Invalid Delay Status: {0}").format(filters.delay_status))
	today = ru.today()

	opportunities = crm_data.get_opportunities(filters, from_date, to_date)
	links = collect_links([o.name for o in opportunities])
	data = []
	for o in opportunities:
		row = build_row(o, links, today)
		if filters.get("current_stage") and row["current_stage"] != filters.current_stage:
			continue
		if filters.get("delay_status") and row["delay_status"] != filters.delay_status:
			continue
		data.append(row)
	message = None if data else _("No Opportunities match the selected filters.")
	if links.hidden:
		note = _("You do not have permission to read: {0}. The stages that depend on them cannot be shown.").format(", ".join(_(d) for d in links.hidden))
		message = f"{message} {note}" if message else note
	return get_columns(), data, message, get_chart(data), get_summary(data)


# --------------------------------------------------------------------------- data


def collect_links(names):
	"""Every document the process needs for ``names``, in a fixed number of queries."""
	found = frappe._dict(
		samples={}, quotations={}, orders={}, planning={}, deliveries={}, todos={}, departments={}, hidden=[]
	)
	readable = {}

	def can_read(doctype):
		"""Documents the user may not read are left out (and named in the message), never guessed."""
		if doctype not in readable:
			readable[doctype] = bool(frappe.has_permission(doctype, "read"))
			if not readable[doctype]:
				found.hidden.append(doctype)
		return readable[doctype]

	if not names:
		return found

	if can_read("Delivery Note"):
		for d in crm_data.get_sample_dispatches(names):
			found.samples.setdefault(d.opportunity, []).append(d)
	invoices = []
	for part in ru.chunks(names if can_read("Sales Invoice") else []):
		invoices += frappe.get_list(
			"Sales Invoice",
			filters={"docstatus": 1, "is_return": 0, "custom_is_sample": 1, "custom_opportunity": ["in", part]},
			fields=["name", "custom_opportunity", "modified"],
			limit_page_length=0,
		)
	for i in invoices:
		found.samples.setdefault(i.custom_opportunity, []).append(frappe._dict(opportunity=i.custom_opportunity, delivery_date=None, modified=i.modified, invoice=i.name))

	quotations = []
	for part in ru.chunks(names if can_read("Quotation") else []):
		quotations += frappe.get_list(
			"Quotation",
			filters={"docstatus": ["<", 2], "opportunity": ["in", part]},
			fields=["name", "opportunity", "docstatus", "modified", "status"],
			limit_page_length=0,
		)
	for q in quotations:
		found.quotations.setdefault(q.opportunity, []).append(q)
	opportunity_of_quotation = {q.name: q.opportunity for q in quotations}

	# Sales Orders made from those Quotations
	items = ru.get_all_for_parents("Sales Order Item", "prevdoc_docname", list(opportunity_of_quotation), ["parent", "prevdoc_docname"], {"parenttype": "Sales Order"})
	order_quotations = {}
	for i in items:
		order_quotations.setdefault(i.parent, set()).add(i.prevdoc_docname)
	orders = []
	for part in ru.chunks(list(order_quotations) if can_read("Sales Order") else []):
		orders += frappe.get_list(
			"Sales Order",
			filters={"docstatus": 1, "name": ["in", part]},
			fields=["name", "modified", "per_delivered", "status"],
			limit_page_length=0,
		)
	opportunity_of_order = {}
	for order in orders:
		for quotation in order_quotations.get(order.name, ()):
			opportunity_of_order[order.name] = opportunity_of_quotation[quotation]
			found.orders.setdefault(opportunity_of_quotation[quotation], []).append(order)
	order_names = list(opportunity_of_order)

	# order planning: Work Order and Material Request of those Sales Orders
	for part in ru.chunks(order_names if can_read("Work Order") else []):
		for wo in frappe.get_list("Work Order", filters={"docstatus": 1, "sales_order": ["in", part]}, fields=["name", "sales_order", "modified"], limit_page_length=0):
			found.planning.setdefault(opportunity_of_order[wo.sales_order], []).append(wo)
	request_items = ru.get_all_for_parents("Material Request Item", "sales_order", order_names, ["parent", "sales_order"], {"parenttype": "Material Request"})
	parents = {}
	for r in request_items:
		parents.setdefault(r.parent, set()).add(r.sales_order)
	for part in ru.chunks(list(parents) if can_read("Material Request") else []):
		for mr in frappe.get_list("Material Request", filters={"docstatus": 1, "name": ["in", part]}, fields=["name", "modified"], limit_page_length=0):
			for order in parents[mr.name]:
				found.planning.setdefault(opportunity_of_order[order], []).append(mr)

	# dispatch: ordinary (non-sample) Delivery Notes against those Sales Orders
	note_items = ru.get_all_for_parents("Delivery Note Item", "against_sales_order", order_names, ["parent", "against_sales_order"], {"parenttype": "Delivery Note"})
	notes_of = {}
	for r in note_items:
		notes_of.setdefault(r.parent, set()).add(r.against_sales_order)
	for part in ru.chunks(list(notes_of) if can_read("Delivery Note") else []):
		for dn in frappe.get_list(
			"Delivery Note", filters={"docstatus": 1, "is_return": 0, "custom_is_sample": ["!=", 1], "name": ["in", part]}, fields=["name", "modified"], limit_page_length=0
		):
			for order in notes_of[dn.name]:
				found.deliveries.setdefault(opportunity_of_order[order], []).append(dn)

	# follow-ups and people
	for todo in ru.get_all_for_parents(
		"ToDo", "reference_name", names, ["reference_name", "allocated_to", "date", "status", "modified"], {"reference_type": "Opportunity", "status": ["!=", "Cancelled"]}
	):
		found.todos.setdefault(todo.reference_name, []).append(todo)
	users = {t.allocated_to for v in found.todos.values() for t in v if t.allocated_to}
	if users:
		for part in ru.chunks(users):
			for e in frappe.get_all("Employee", filters={"user_id": ["in", part], "status": "Active"}, fields=["user_id", "department"], limit_page_length=0):
				if e.department:
					found.departments.setdefault(e.user_id, e.department)
	return found


def build_row(o, links, today):
	samples = links.samples.get(o.name, [])
	quotations = links.quotations.get(o.name, [])
	orders = links.orders.get(o.name, [])
	planning = links.planning.get(o.name, [])
	deliveries = links.deliveries.get(o.name, [])
	todos = links.todos.get(o.name, [])

	lost = o.status == "Lost" or o.sales_stage == "Lost"
	status_updated = o.sales_stage in crm_data.FEEDBACK_STATUSES or o.status in FINISHED_OPPORTUNITY_STATUSES
	submitted_quotations = [q for q in quotations if q.docstatus == 1]
	evidence = {
		1: True,
		2: bool(samples),
		3: any(s.delivery_date and getdate(s.delivery_date) <= today for s in samples),
		4: status_updated,
		5: bool(quotations),
		6: bool(orders),
		7: bool(planning),
		8: bool(deliveries),
	}
	reached = max(n for n, ok in evidence.items() if ok)
	# a Lost Opportunity stops where it was lost, whatever documents exist
	if lost and not orders:
		reached = 4
	fully_delivered = bool(orders) and bool(deliveries) and all((x.per_delivered or 0) >= 100 for x in orders)

	pending = NEXT_ACTIVITY[reached]
	if reached == 5 and not submitted_quotations:
		pending = _("Quotation is in Draft: complete price approval and submit it")
	if fully_delivered:
		pending = ""
	elif lost and not orders:
		pending = ""

	open_todos = [t for t in todos if t.status == "Open"]
	follow_up = min((getdate(t.date) for t in open_todos if t.date), default=None)
	target = getdate(o.expected_closing) if o.expected_closing else None

	if fully_delivered:
		delay_status, delay_days = "Completed", 0
	elif lost and not orders:
		delay_status, delay_days = "Closed", 0
	elif follow_up and follow_up < today:
		delay_status, delay_days = "Overdue", date_diff(today, follow_up)
	elif target and target < today and reached < 6:
		delay_status, delay_days = "Overdue", date_diff(today, target)
	elif follow_up or target:
		delay_status, delay_days = "On Track", 0
	else:
		delay_status, delay_days = "No Date Set", 0

	modified = [o.modified]
	for group in (samples, quotations, orders, planning, deliveries, todos):
		modified += [x.modified for x in group if x.get("modified")]
	assigned = [t.allocated_to for t in todos if t.allocated_to]
	departments = []
	for user in assigned:
		department = links.departments.get(user)
		if department and department not in departments:
			departments.append(department)

	latest = lambda docs: max(docs, key=lambda d: d.modified).name if docs else None  # noqa: E731
	return {
		"opportunity": o.name,
		"customer_name": o.customer_name or o.party_name,
		"region": o.region,
		"marketing": o.marketing,
		"stage_no": reached,
		"current_stage": STAGES[reached - 1],
		"progress": f"{reached}/8",
		"responsible_department": ", ".join(departments),
		"assigned_person": o.assign_to,
		"pending_activity": pending,
		"last_updated": getdate(max(modified)),
		"next_follow_up": follow_up,
		"target_date": o.expected_closing,
		"delay_days": delay_days,
		"delay_status": delay_status,
		"quotation": latest(quotations),
		"sales_order": latest(orders),
		"delivery_note": latest(deliveries),
	}


# --------------------------------------------------------------------------- output


def get_columns():
	return [
		{"label": _("Related Opportunity"), "fieldname": "opportunity", "fieldtype": "Link", "options": "Opportunity", "width": 150},
		{"label": _("Customer"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Region"), "fieldname": "region", "fieldtype": "Link", "options": "Territory", "width": 110},
		{"label": _("Current Stage"), "fieldname": "current_stage", "fieldtype": "Data", "width": 230},
		{"label": _("Progress"), "fieldname": "progress", "fieldtype": "Data", "width": 70},
		{"label": _("Responsible Department"), "fieldname": "responsible_department", "fieldtype": "Data", "width": 160},
		{"label": _("Assigned Person"), "fieldname": "assigned_person", "fieldtype": "Data", "width": 150},
		{"label": _("Pending Activity"), "fieldname": "pending_activity", "fieldtype": "Data", "width": 330},
		{"label": _("Last Updated Date"), "fieldname": "last_updated", "fieldtype": "Date", "width": 110},
		{"label": _("Next Follow-up Date"), "fieldname": "next_follow_up", "fieldtype": "Date", "width": 120},
		{"label": _("Target Date"), "fieldname": "target_date", "fieldtype": "Date", "width": 100},
		{"label": _("Days Overdue"), "fieldname": "delay_days", "fieldtype": "Int", "width": 90},
		{"label": _("Delay / Overdue Status"), "fieldname": "delay_status", "fieldtype": "Data", "width": 130},
		{"label": _("Quotation"), "fieldname": "quotation", "fieldtype": "Link", "options": "Quotation", "width": 130},
		{"label": _("Sales Order"), "fieldname": "sales_order", "fieldtype": "Link", "options": "Sales Order", "width": 130},
		{"label": _("Delivery Note"), "fieldname": "delivery_note", "fieldtype": "Link", "options": "Delivery Note", "width": 130},
	]


def get_summary(data):
	total = len(data)
	count = lambda status: sum(1 for r in data if r["delay_status"] == status)  # noqa: E731
	cards = [
		ru.card(_("Total Opportunities"), total),
		ru.card(_("Overdue"), count("Overdue"), indicator="Red"),
		ru.card(_("On Track"), count("On Track"), indicator="Green"),
		ru.card(_("No Date Set"), count("No Date Set"), indicator="Orange"),
		ru.card(_("Completed"), count("Completed"), indicator="Green"),
		ru.card(_("Closed (Lost)"), count("Closed"), indicator="Red"),
		ru.card(_("Overdue %"), ru.percent(count("Overdue"), total), "Percent", "Red"),
	]
	for number, stage in enumerate(STAGES, start=1):
		cards.append(ru.card(f"{number}. {_(stage)}", sum(1 for r in data if r["stage_no"] == number)))
	return cards


def get_chart(data):
	if not data:
		return None
	return {
		"data": {
			"labels": [f"{n}. {_(s)}" for n, s in enumerate(STAGES, start=1)],
			"datasets": [{"name": _("Opportunities"), "values": [sum(1 for r in data if r["stage_no"] == n) for n in range(1, 9)]}],
		},
		"type": "bar",
	}
