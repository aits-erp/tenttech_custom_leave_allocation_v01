"""Shared helpers to build real ERPNext masters/transactions inside a test transaction."""

import frappe
from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as make_wo_stock_entry
from frappe.utils import add_months, get_first_day, get_last_day, getdate, nowdate


def get_company():
	return frappe.db.get_value("Company", {"name": ["like", "%Demo%"]}) or frappe.db.get_value(
		"Company", {}, "name"
	)


def prepare_company(test_class):
	"""Company for the test, with an active Fiscal Year from two months back to today.

	A Fiscal Year limited to other companies gets this company added. The change lives in the
	test transaction (rolled back by FrappeTestCase); ERPNext's fiscal year cache is cleared when
	the class finishes so it cannot outlive the rollback.
	"""
	company = get_company()
	test_class.addClassCleanup(frappe.cache().delete_value, "fiscal_years")
	today = getdate(nowdate())
	for day in (add_months(get_first_day(today), -2), today):
		ensure_fiscal_year(company, day)
	return company


def ensure_fiscal_year(company, day):
	from erpnext.accounts.utils import FiscalYearError, get_fiscal_year

	try:
		get_fiscal_year(day, company=company, verbose=0)
		return
	except FiscalYearError:
		pass
	name = frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ["<=", day], "year_end_date": [">=", day], "disabled": 0}
	)
	if name:
		fiscal_year = frappe.get_doc("Fiscal Year", name)
		fiscal_year.append("companies", {"company": company})
		fiscal_year.save()
	else:
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"Test {day:%Y-%m}",
				"year_start_date": get_first_day(day),
				"year_end_date": get_last_day(day),
				"companies": [{"company": company}],
			}
		).insert()
	frappe.cache().delete_value("fiscal_years")


def make_item_group(name):
	if frappe.db.exists("Item Group", name):
		return name
	return frappe.get_doc(
		{"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups"}
	).insert().name


def make_item(code, item_group="All Item Groups", valuation_rate=10):
	if frappe.db.exists("Item", code):
		return code
	item = frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": item_group,
			"stock_uom": "Nos",
			"is_stock_item": 1,
			"valuation_rate": valuation_rate,
		}
	)
	# India Compliance (if installed) makes an HSN code mandatory on Items
	if frappe.get_meta("Item").has_field("gst_hsn_code"):
		hsn = "99999999"
		if not frappe.db.exists("GST HSN Code", hsn):
			frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": hsn, "description": "Test"}).insert(
				ignore_permissions=True
			)
		item.gst_hsn_code = hsn
	return item.insert().name


def make_warehouse(company, name, parent=None, is_group=0):
	abbr = frappe.db.get_value("Company", company, "abbr")
	wh = frappe.get_doc(
		{
			"doctype": "Warehouse",
			"warehouse_name": name,
			"company": company,
			"is_group": is_group,
			"parent_warehouse": parent or f"All Warehouses - {abbr}",
		}
	).insert()
	return wh.name


def make_bom(company, item, components):
	bom = frappe.get_doc(
		{
			"doctype": "BOM",
			"item": item,
			"quantity": 1,
			"company": company,
			"rm_cost_as_per": "Valuation Rate",
			"items": [{"item_code": rm, "qty": qty, "rate": 0} for rm, qty in components],
		}
	)
	bom.insert()
	bom.submit()
	return bom.name


def make_work_order(company, item, bom, qty, stores, wip, fg_wh, skip_transfer=0, multi_level=1):
	wo = frappe.new_doc("Work Order")
	wo.use_multi_level_bom = multi_level
	wo.production_item = item
	wo.bom_no = bom
	wo.qty = qty
	wo.company = company
	wo.fg_warehouse = fg_wh
	wo.wip_warehouse = wip
	wo.source_warehouse = stores
	wo.skip_transfer = skip_transfer
	wo.get_items_and_operations_from_bom()
	for row in wo.required_items:
		row.source_warehouse = stores
	wo.insert()
	wo.submit()
	return wo.name


def work_order_entry(wo, purpose, qty, posting_date, submit=True):
	se = frappe.get_doc(make_wo_stock_entry(wo, purpose, qty))
	se.posting_date = posting_date
	se.set_posting_time = 1
	se.insert()
	if submit:
		se.submit()
	return se.name


def run_from_desk(report_name, filters):
	"""Run a report the way the Desk does (permission check, columns, rows)."""
	from frappe.desk.query_report import run

	return run(report_name, filters=frappe._dict(filters), ignore_prepared_report=True)


def export_xlsx(report_name, filters):
	"""The Desk's own Excel export of a report, as rows of cell values (header row first)."""
	from io import BytesIO

	from frappe.desk.query_report import _export_query
	from openpyxl import load_workbook

	params = frappe._dict(
		report_name=report_name, file_format_type="Excel", filters=filters, applied_filters=filters,
		include_indentation=0, include_filters=0, visible_idx=[],
	)  # fmt: skip
	_name, _ext, content = _export_query(params, {}, populate_response=False)
	return [[cell.value for cell in row] for row in load_workbook(BytesIO(content)).active.iter_rows()]
