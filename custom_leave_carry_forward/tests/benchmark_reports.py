"""Timing and query-count benchmark of the Quality, Production and CRM reports.

Builds a realistic dataset of real ERPNext documents inside ONE transaction that is always rolled
back (nothing stays on the site), runs every report and prints seconds + SQL statements.

    cd ~/frappe-bench/sites
    ../env/bin/python -m custom_leave_carry_forward.tests.benchmark_reports dev.local [scale]

scale 1 = 300 opportunities, 120 sample dispatches + 120 sample invoices, 150 quality
inspections, 40 Manufacture entries. Use a development site only.
"""

import importlib
import sys
import time

import frappe
from frappe.utils import add_days, getdate, nowdate

REPORTS = [
	("Daily Quality Card Report", "daily_quality_card_report"),
	("Production ERP Report", "production_erp_report"),
	("Opportunity Pipeline Report", "opportunity_pipeline_report"),
	("Opportunity Sample Tracking Report", "opportunity_sample_tracking_report"),
	("Opportunity Sample Feedback Report", "opportunity_sample_feedback_report"),
	("Opportunity Sample Invoice Report", "opportunity_sample_invoice_report"),
	("Opportunity Sample Invoice vs Sales Report", "opportunity_sample_invoice_vs_sales_report"),
	("CRM Sales Process Monitoring", "crm_sales_process_monitoring"),
]
PACKAGE = "custom_leave_carry_forward.custom_leave_carry_forward.report"


def build(scale):
	from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry

	from custom_leave_carry_forward.tests import fixtures as fx

	company = fx.get_company()
	for offset in (-200, 0):
		fx.ensure_fiscal_year(company, add_days(getdate(nowdate()), offset))
	today = getdate(nowdate())
	d = lambda n: add_days(today, n)  # noqa: E731
	wh = fx.make_warehouse(company, "BM WH")

	for name in ("BM Cookware", "BM UV"):
		if not frappe.db.exists("Item Group", name):
			frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups"}).insert()
	territories = []
	for name in ("BM North", "BM South", "BM Export"):
		if not frappe.db.exists("Territory", name):
			frappe.get_doc({"doctype": "Territory", "territory_name": name, "parent_territory": "All Territories", "is_group": 0}).insert()
		territories.append(name)
	customers = []
	for i in range(8):
		name = f"BM Customer {i}"
		if not frappe.db.exists("Customer", name):
			frappe.get_doc({"doctype": "Customer", "customer_name": name, "territory": territories[i % 3]}).insert()
		customers.append(name)

	def item(code, group, uom="Kg", batch=0, **extra):
		doc = frappe.get_doc(
			{"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": uom,
			 "is_stock_item": 1, "valuation_rate": 5, "has_batch_no": batch, **extra}  # fmt: skip
		)
		doc.append("uoms", {"uom": "Gram", "conversion_factor": 0.001})
		if frappe.get_meta("Item").has_field("gst_hsn_code"):
			if not frappe.db.exists("GST HSN Code", "99999999"):
				frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": "99999999", "description": "t"}).insert(ignore_permissions=True)
			doc.gst_hsn_code = "99999999"
		return doc.insert().name

	devs = [item(f"BM-DEV-{i}", "BM Cookware" if i % 2 else "BM UV") for i in range(10)]
	coms = [item(f"BM-COM-{i}", "BM Cookware", custom_development_code=devs[i]) for i in range(5)]
	for code in devs + coms:
		make_stock_entry(company=company, item_code=code, qty=100000, to_warehouse=wh, rate=5, set_posting_time=1, posting_date=d(-190))

	n = 300 * scale
	opps = []
	stages = ["Open", "In Process", "Dispatched", "Won", "Lost", "Re-Sample", "Close"]
	for i in range(n):
		party = customers[i % 8]
		doc = frappe.get_doc(
			{
				"doctype": "Opportunity", "opportunity_from": "Customer", "party_name": party, "company": company,
				"transaction_date": d(-(i % 170)), "territory": territories[i % 3], "sales_stage": stages[i % 7],
				"expected_closing": d(-(i % 170) + 15), "opportunity_owner": "Administrator",
				"custom_product_identification": ["Existing Product", "New Development", "Project"][i % 3],
				"items": [{"item_code": devs[i % 10], "qty": 1, "rate": 1}],
			}
		)
		doc.append("notes", {"note": f"<p>note {i}</p>", "added_by": "Administrator", "added_on": frappe.utils.now_datetime()})
		doc.insert()
		if i % 5 != 0:
			frappe.get_doc(
				{"doctype": "ToDo", "reference_type": "Opportunity", "reference_name": doc.name, "allocated_to": "Administrator", "description": "follow up", "date": d(-(i % 20) + 5)}
			).insert()
		opps.append(doc)

	def sample_dn(opp, code, day, submit=True):
		doc = frappe.get_doc(
			{
				"doctype": "Delivery Note", "company": company, "customer": opp.party_name, "set_posting_time": 1, "posting_date": d(day),
				"custom_is_sample": 1, "custom_opportunity": opp.name, "transporter_name": "Courier", "lr_no": f"LR{opp.name[-5:]}",
				"custom_delivery_date": d(day + 4) if hash(opp.name) % 3 else None,
				"items": [{"item_code": code, "qty": 300, "uom": "Gram", "conversion_factor": 0.001, "warehouse": wh, "rate": 0}],
			}
		).insert()
		if submit:
			doc.submit()

	def sample_si(opp, code, day):
		doc = frappe.get_doc(
			{
				"doctype": "Sales Invoice", "company": company, "customer": opp.party_name, "set_posting_time": 1, "posting_date": d(day), "due_date": d(day + 30),
				"territory": frappe.db.get_value("Customer", opp.party_name, "territory"), "custom_is_sample": 1, "custom_opportunity": opp.name,
				"items": [{"item_code": code, "qty": 300, "uom": "Gram", "conversion_factor": 0.001, "rate": 0.3}],
			}
		).insert()
		doc.submit()

	for i in range(120 * scale):
		opp = opps[i * 2 % n]
		sample_dn(opp, devs[i % 10], -(i % 160))
		sample_si(opp, devs[i % 10], -(i % 160))

	# a few commercial chains
	from erpnext.selling.doctype.quotation.quotation import make_sales_order
	from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice

	for i in range(20 * scale):
		opp = opps[i * 2 % n]
		q = frappe.get_doc(
			{
				"doctype": "Quotation", "company": company, "quotation_to": "Customer", "party_name": opp.party_name, "transaction_date": d(-5),
				"valid_till": d(30), "opportunity": opp.name, "items": [{"item_code": coms[i % 5], "qty": 100, "rate": 600}],
			}
		).insert()
		q.submit()
		if i % 2:
			so = frappe.get_doc(make_sales_order(q.name))
			so.delivery_date = d(10)
			so.set("payment_schedule", [])
			for row in so.items:
				row.delivery_date, row.warehouse = d(10), wh
			so.insert()
			so.submit()
			if i % 4 == 1:
				inv = frappe.get_doc(make_sales_invoice(so.name))
				inv.set_posting_time, inv.posting_date, inv.due_date = 1, d(-1), d(30)
				inv.set("payment_schedule", [])
				inv.insert()
				inv.submit()

	# quality
	qi_item = item("BM-QI-FG", "BM Cookware", batch=1)
	for i in range(50 * scale):
		batch = frappe.get_doc({"doctype": "Batch", "item": qi_item, "batch_id": f"BM-B{i}"}).insert().name
		se = make_stock_entry(company=company, item_code=qi_item, qty=100, to_warehouse=wh, rate=10, batch_no=batch, set_posting_time=1, posting_date=d(-(i % 150)))
		for j in range(3):
			qi = frappe.get_doc(
				{
					"doctype": "Quality Inspection", "company": company, "report_date": d(-(i % 150)), "inspection_type": "Incoming",
					"reference_type": "Stock Entry", "reference_name": se.name, "item_code": qi_item, "batch_no": batch, "sample_size": 2,
					"inspected_by": "Administrator", "manual_inspection": 1, "status": "Accepted" if (i + j) % 4 else "Rejected",
					"custom_quality_status": "Under Deviation" if (i + j) % 7 == 0 else None, "child_row_reference": se.items[0].name,
				}
			).insert()
			qi.submit()

	# production
	rm = item("BM-RM", "BM Cookware")
	make_stock_entry(company=company, item_code=rm, qty=1000000, to_warehouse=wh, rate=2, set_posting_time=1, posting_date=d(-190))
	fg = item("BM-FG", "BM Cookware", batch=1)
	bom = fx.make_bom(company, fg, [(rm, 1.2)])
	for i in range(40 * scale):
		wo = fx.make_work_order(company, fg, bom, 100, wh, wh, wh, skip_transfer=1, multi_level=0)
		doc = frappe.get_doc(fx.make_wo_stock_entry(wo, "Manufacture", 100))
		batch = frappe.get_doc({"doctype": "Batch", "item": fg, "batch_id": f"BM-FG{i}"}).insert().name
		for row in doc.items:
			if not row.is_finished_item:
				row.s_warehouse = wh
			else:
				row.use_serial_batch_fields, row.batch_no = 1, batch
		doc.set_posting_time, doc.posting_date, doc.posting_time = 1, d(-(i % 150)), "10:00:00"
		doc.insert()
		doc.submit()
	return company, today


def measure(label, module_name, filters):
	try:
		module = importlib.import_module(f"{PACKAGE}.{module_name}.{module_name}")
	except ModuleNotFoundError:
		return label, None, None, None
	counter = {"n": 0}
	original = frappe.db.sql

	def counting(*args, **kwargs):
		counter["n"] += 1
		return original(*args, **kwargs)

	frappe.db.sql = counting
	try:
		start = time.perf_counter()
		result = module.execute(frappe._dict(filters))
		elapsed = time.perf_counter() - start
	finally:
		frappe.db.sql = original
	data = result[1]
	return label, len(data or []), elapsed, counter["n"]


def main(site, scale=1):
	frappe.init(site=site, sites_path=".")
	frappe.connect()
	frappe.set_user("Administrator")
	try:
		t0 = time.perf_counter()
		company, today = build(scale)
		print(f"dataset built in {time.perf_counter() - t0:.0f}s")
		counts = {dt: frappe.db.count(dt) for dt in ("Opportunity", "Quality Inspection", "Delivery Note", "Sales Invoice", "Stock Entry")}
		print("dataset:", counts)
		filters = {"company": company, "from_date": add_days(today, -200), "to_date": today}
		print(f"{'report':45} {'rows':>6} {'seconds':>8} {'queries':>8}")
		for label, module in REPORTS:
			name, rows, seconds, queries = measure(label, module, filters)
			if rows is None:
				print(f"{name:45} {'(not in this version)':>24}")
			else:
				print(f"{name:45} {rows:6d} {seconds:8.2f} {queries:8d}")
	finally:
		frappe.db.rollback()
		frappe.destroy()


if __name__ == "__main__":
	main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1)
