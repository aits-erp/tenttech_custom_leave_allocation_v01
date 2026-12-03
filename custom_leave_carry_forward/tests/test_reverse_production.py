"""Reverse Production Validation, driven by real ERPNext documents (rolled back after the run)."""

from io import BytesIO

import frappe
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, add_months, flt, get_first_day, getdate, nowdate
from openpyxl import load_workbook

from custom_leave_carry_forward.custom_leave_carry_forward.report.stock_summary_with_detailed_breakup import (
	api,
	reverse_production as rp,
	stock_summary_with_detailed_breakup as report,
)
from custom_leave_carry_forward.tests import fixtures as fx

P = "MPR-RPV"


def make_group(name, parent="All Item Groups", is_group=0):
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc(
			{"doctype": "Item Group", "item_group_name": name, "parent_item_group": parent, "is_group": is_group}
		).insert()
	return name


class TestReverseProduction(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		c = cls.company = fx.prepare_company(cls)
		today = getdate(nowdate())
		cls.start = get_first_day(today)
		cls.before = add_days(get_first_day(add_months(today, -1)), 3)
		cls.today = today

		cls.root = make_group(f"{P} Root", is_group=1)
		groups = {}
		for category in ("Raw Material", "Semi Finished Goods", "Finished Goods"):
			groups[category] = make_group(f"{P} {category}", cls.root)
			frappe.get_doc(
				{"doctype": "Stock Category Mapping", "item_group": groups[category], "category": category}
			).insert()
		cls.stores = fx.make_warehouse(c, f"{P} Stores")
		cls.depot = fx.make_warehouse(c, f"{P} Depot")
		cls.rm = fx.make_item(f"{P}-RM", groups["Raw Material"])
		cls.sfg = fx.make_item(f"{P}-SFG", groups["Semi Finished Goods"])
		cls.fg = fx.make_item(f"{P}-FG", groups["Finished Goods"])
		customer = f"{P} Customer"
		if not frappe.db.exists("Customer", customer):
			frappe.get_doc({"doctype": "Customer", "customer_name": customer}).insert()

		def entry(**kw):
			return make_stock_entry(company=c, set_posting_time=1, **kw)

		def at(day, time):
			return {"posting_date": add_days(cls.start, day), "posting_time": time}

		# opening stock, last month
		for item, qty, rate in ((cls.rm, 500, 10), (cls.sfg, 5, 30), (cls.fg, 10, 50)):
			entry(item_code=item, qty=qty, to_warehouse=cls.stores, rate=rate, posting_date=cls.before)

		boms = {cls.sfg: fx.make_bom(c, cls.sfg, [(cls.rm, 2)]), cls.fg: fx.make_bom(c, cls.fg, [(cls.sfg, 1), (cls.rm, 1)])}

		def produce(item, qty, when, submit=True):
			wo = fx.make_work_order(c, item, boms[item], qty, cls.stores, cls.stores, cls.stores, skip_transfer=1, multi_level=0)
			doc = frappe.get_doc(fx.make_wo_stock_entry(wo, "Manufacture", qty))
			for row in doc.items:
				if not row.is_finished_item:
					row.s_warehouse = cls.stores
			doc.set_posting_time = 1
			doc.update(when)
			doc.insert()
			if submit:
				doc.submit()
			return doc

		produce(cls.sfg, 20, at(0, "01:00:00"))  # SFG +20, RM -40
		cls.fg_entry = produce(cls.fg, 15, at(0, "02:00:00"))  # FG +15, SFG -15, RM -15

		def sell(doctype, qty, when, **extra):
			doc = frappe.get_doc(
				{
					"doctype": doctype,
					"company": c,
					"customer": customer,
					"set_posting_time": 1,
					**when,
					"items": [{"item_code": cls.fg, "qty": qty, "rate": 999, "warehouse": cls.stores}],
					**extra,
				}
			).insert()
			doc.submit()
			return doc

		dn = sell("Delivery Note", 12, at(1, "01:00:00"))
		returned = make_return_doc("Delivery Note", dn.name)
		returned.set_posting_time = 1
		returned.update(at(1, "02:00:00"))
		returned.items[0].qty = -2
		returned.items[0].stock_qty = -2
		returned.insert()
		returned.submit()
		sell("Sales Invoice", 3, at(1, "03:00:00"), update_stock=1, due_date=add_days(cls.start, 30))

		# movements that are neither production nor the outward type
		entry(item_code=cls.fg, qty=4, from_warehouse=cls.stores, to_warehouse=cls.depot, **at(1, "04:00:00"))
		entry(item_code=cls.fg, qty=6, to_warehouse=cls.stores, rate=55, **at(1, "05:00:00"))  # receipt
		reco = frappe.get_doc(
			{
				"doctype": "Stock Reconciliation",
				"company": c,
				"purpose": "Stock Reconciliation",
				"set_posting_time": 1,
				**at(1, "06:00:00"),
				"items": [{"item_code": cls.sfg, "warehouse": cls.stores, "qty": 8, "valuation_rate": 33}],
			}
		).insert()
		reco.submit()  # SFG -> 8

		cancelled = produce(cls.fg, 5, at(1, "07:00:00"))
		cancelled.cancel()
		# backdated: posted before the sales, submitted after them, so the ledger is reposted
		cls.backdated = produce(cls.fg, 3, at(0, "03:00:00"))

	# ------------------------------------------------------------------ helpers
	def filters(self, **kw):
		f = {
			"company": self.company,
			"item_group": self.root,
			"from_date": self.start,
			"to_date": self.today,
			"view": "Reverse Production Validation",
		}
		f.update(kw)
		return frappe._dict(f)

	def calc(self, **kw):
		return rp.calculate(rp.validate_filters(self.filters(**kw)))

	def row(self, result, category, item):
		found = [r for r in result.categories[category].rows if r.item_code == item]
		self.assertEqual(len(found), 1, item)
		return found[0]

	def ledger_value(self, item, voucher_types, **extra):
		return flt(
			frappe.db.sql(
				"""SELECT SUM(stock_value_difference) FROM `tabStock Ledger Entry`
				WHERE item_code = %s AND voucher_type IN %s AND is_cancelled = 0 AND posting_date >= %s""",
				(item, tuple(voucher_types), self.start),
			)[0][0]
		)

	# ------------------------------------------------------------------ tests
	def test_finished_goods_reverse_production(self):
		fg = self.row(self.calc(), rp.FG, self.fg)
		self.assertEqual(
			(fg.opening_qty, fg.actual_qty, fg.out_qty, fg.closing_qty, fg.other_qty),
			(10, 18, 13, 21, 6),  # 15 + 3 backdated, cancelled 5 left out; 12 - 2 + 3 sold; +6 receipt
		)
		self.assertEqual(fg.reverse_qty, 24)  # Closing + Net Sales Outward - Opening
		self.assertEqual(fg.diff_qty, -6)  # = Actual - Reverse, the receipt is not production
		self.assertEqual(fg.unexplained_qty, 0)
		self.assertAlmostEqual(fg.unexplained_val, 0, 2)
		self.assertEqual(fg.status, rp.MATCH)
		self.assertIn("Material Receipt", fg.remarks)
		self.assertNotIn("Warehouse Transfer", fg.remarks)  # company-wide the transfer nets out

	def test_outward_and_production_values_come_from_the_ledger(self):
		fg = self.row(self.calc(), rp.FG, self.fg)
		self.assertAlmostEqual(fg.out_val, -self.ledger_value(self.fg, ("Delivery Note", "Sales Invoice")), 2)
		self.assertNotAlmostEqual(fg.out_val, 13 * 999, 0)  # never the selling price
		amounts = frappe.get_all(
			"Stock Entry Detail",
			filters={"parent": ["in", [self.fg_entry.name, self.backdated.name]], "is_finished_item": 1},
			pluck="amount",
		)
		self.assertAlmostEqual(fg.actual_val, sum(amounts), 2)  # the entries' own valuation
		self.assertAlmostEqual(fg.actual_val, self.ledger_value(self.fg, ("Stock Entry",)) - 6 * 55, 2)
		self.assertAlmostEqual(fg.reverse_val - fg.other_val, fg.actual_val, 2)

	def test_semi_finished_goods_use_consumption(self):
		sfg = self.row(self.calc(), rp.SFG, self.sfg)
		self.assertEqual(
			(sfg.opening_qty, sfg.actual_qty, sfg.out_qty, sfg.closing_qty, sfg.other_qty),
			(5, 20, 18, 8, 1),  # 15 + 3 consumed by the finished goods; reconciliation 7 -> 8
		)
		self.assertEqual(sfg.reverse_qty, 21)
		self.assertEqual(sfg.status, rp.MATCH)
		self.assertIn("Stock Reconciliation", sfg.remarks)

	def test_raw_materials_are_not_validated(self):
		res = self.calc()
		self.assertEqual({r.item_code for c in rp.VALIDATED for r in res.categories[c].rows}, {self.fg, self.sfg})

	def test_warehouse_filter_treats_transfers_as_other_movements(self):
		fg = self.row(self.calc(warehouse=self.depot), rp.FG, self.fg)
		self.assertEqual((fg.actual_qty, fg.other_qty, fg.reverse_qty, fg.status), (0, 4, 4, rp.MATCH))
		self.assertIn("Warehouse Transfer", fg.remarks)

	def test_mismatches_are_reported(self):
		detail = frappe.get_all(
			"Stock Entry Detail", filters={"parent": self.fg_entry.name, "is_finished_item": 1}, pluck="name"
		)[0]
		sle = frappe.db.get_value("Stock Ledger Entry", {"voucher_detail_no": detail, "is_cancelled": 0}, "name")

		shifted = []

		def shift_ledger_value(amount):
			shifted.append(amount)
			frappe.db.sql(
				"UPDATE `tabStock Ledger Entry` SET stock_value_difference = stock_value_difference + %s WHERE name = %s",
				(amount, sle),
			)

		try:
			frappe.db.set_value("Stock Entry Detail", detail, "transfer_qty", 16, update_modified=False)
			res = self.calc()
			fg = self.row(res, rp.FG, self.fg)
			self.assertEqual((fg.unexplained_qty, fg.status), (1, rp.QTY_MISMATCH))
			self.assertIn("without matching ledger rows", fg.remarks)
			self.assertEqual((res.mismatched, res.categories[rp.FG].mismatched), (1, 1))
			self.assertEqual(self.row(self.calc(qty_tolerance=1), rp.FG, self.fg).status, rp.MATCH)

			shift_ledger_value(100)  # e.g. a repost that has not reached the entry
			self.assertEqual(self.row(self.calc(), rp.FG, self.fg).status, rp.BOTH_MISMATCH)
			frappe.db.set_value("Stock Entry Detail", detail, "transfer_qty", 15, update_modified=False)
			fg = self.row(self.calc(), rp.FG, self.fg)
			self.assertEqual(fg.status, rp.VALUE_MISMATCH)
			self.assertAlmostEqual(fg.unexplained_val, -100, 2)
			self.assertIn("differs from their amount", fg.remarks)
			self.assertEqual(self.row(self.calc(value_tolerance=100), rp.FG, self.fg).status, rp.MATCH)
		finally:
			frappe.db.set_value("Stock Entry Detail", detail, "transfer_qty", 15, update_modified=False)
			if shifted:
				shift_ledger_value(-sum(shifted))

	def test_tolerance_validation(self):
		with self.assertRaises(frappe.ValidationError):
			rp.validate_filters(self.filters(value_tolerance=-1))
		f = rp.validate_filters(self.filters())
		self.assertEqual(f.qty_tolerance, 0.5 / 10**f.qty_precision)

	def test_final_reconciliation_totals(self):
		res = self.calc()
		for field in rp.FIELDS:
			self.assertAlmostEqual(
				res.grand[field], sum(res.categories[c].total[field] for c in rp.VALIDATED), 4, field
			)
		self.assertEqual((res.matched, res.mismatched), (2, 0))
		cards = {c["label"]: c["value"] for c in rp.get_report_summary(res)}
		self.assertEqual(cards["Total Actual Production Qty"], 38)
		self.assertEqual(cards["Total Reverse Production Qty"], 38)
		self.assertEqual(cards["Matched Items"], 2)

	def test_report_layout_and_excel(self):
		columns, data, message, _chart, summary, skip_total = report.execute(self.filters())
		fields = [c["fieldname"] for c in columns]
		for field in ("opening_qty", "actual_val", "reverse_qty", "diff_val", "status"):
			self.assertIn(field, fields)
		sections = [r["label"] for r in data if r["row_type"] == "section"]
		self.assertEqual(
			sections, ["REVERSE PRODUCTION VALIDATION", "FINISHED GOODS", "SEMI FINISHED GOODS", "FINAL RECONCILIATION"]
		)
		headers = [r for r in data if r["row_type"] == "header"]
		self.assertEqual(headers[0]["out_qty"], "Sales Outward Qty")
		self.assertEqual(headers[1]["out_qty"], "Consumption Outward Qty")
		self.assertTrue(skip_total)
		self.assertEqual(len(summary), 8)

		sheet = load_workbook(BytesIO(api.build_validation_workbook(rp.validate_filters(self.filters())))).active
		texts = [cell.value for cell in sheet["A"] if cell.value]
		for label in ("REVERSE PRODUCTION VALIDATION", "FINAL RECONCILIATION", self.fg):
			self.assertIn(label, texts)

	def test_drill_down_shows_both_methods(self):
		out = rp.get_transactions(self.filters(), self.fg)
		self.assertEqual(out.production_qty, 18)
		self.assertEqual({r.voucher_no for r in out.production}, {self.fg_entry.name, self.backdated.name})
		self.assertEqual(out.totals["production"]["qty"], 18)
		self.assertEqual(out.totals["out"]["qty"], -13)
		self.assertEqual(out.totals["other"]["qty"], 6)  # receipt; the transfer's two rows cancel
		with self.assertRaises(frappe.ValidationError):
			rp.get_transactions(self.filters(), self.rm)

	def test_drill_down_requires_report_access(self):
		user = f"{P.lower()}-none@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc({"doctype": "User", "email": user, "first_name": P, "send_welcome_email": 0}).insert(
				ignore_permissions=True
			)
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				api.get_validation_transactions(frappe.as_json(self.filters()), self.fg)
		finally:
			frappe.set_user("Administrator")
