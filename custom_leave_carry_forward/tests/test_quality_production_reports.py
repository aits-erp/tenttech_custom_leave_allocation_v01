"""Daily Quality Card Report and Production ERP Report, against real ERPNext documents."""

import frappe
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, get_first_day, getdate, nowdate

from custom_leave_carry_forward import report_utils as ru
from custom_leave_carry_forward.custom_leave_carry_forward.report.daily_quality_card_report import (
	daily_quality_card_report as quality,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.production_erp_report import (
	production_erp_report as production,
)
from custom_leave_carry_forward.tests import fixtures as fx

P = "RPT-QP"


def make_group(name, parent="All Item Groups"):
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": parent}).insert()
	return name


def make_item(code, group, uom="Kg", batch=False, **extra):
	if frappe.db.exists("Item", code):
		return code
	item = frappe.get_doc(
		{
			"doctype": "Item", "item_code": code, "item_name": f"{code} name", "item_group": group, "stock_uom": uom,
			"is_stock_item": 1, "valuation_rate": 10, "has_batch_no": 1 if batch else 0, **extra,
		}  # fmt: skip
	)
	if frappe.get_meta("Item").has_field("gst_hsn_code"):
		hsn = "99999999"
		if not frappe.db.exists("GST HSN Code", hsn):
			frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": hsn, "description": "Test"}).insert(ignore_permissions=True)
		item.gst_hsn_code = hsn
	return item.insert().name


def make_batch(item, batch_id):
	if not frappe.db.exists("Batch", batch_id):
		frappe.get_doc({"doctype": "Batch", "item": item, "batch_id": batch_id}).insert()
	return batch_id


class TestDailyQualityCard(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		c = cls.company = fx.prepare_company(cls)
		cls.today = getdate(nowdate())
		group = make_group(f"{P} Quality")
		cls.wh = fx.make_warehouse(c, f"{P} QWH")
		cls.item = make_item(f"{P}-QI-FG", group, batch=True)
		cls.plain = make_item(f"{P}-QI-PLAIN", group)
		cls.b1, cls.b2 = make_batch(cls.item, f"{P}-B1"), make_batch(cls.item, f"{P}-B2")

		def receive(item, qty, batch=None):
			return make_stock_entry(
				company=c, item_code=item, qty=qty, to_warehouse=cls.wh, rate=10, batch_no=batch, set_posting_time=1,
				posting_date=cls.today,
			)  # fmt: skip

		cls.se1, cls.se2, cls.se3 = receive(cls.item, 100, cls.b1), receive(cls.item, 40, cls.b2), receive(cls.plain, 7)

		def inspect(se, item, batch, status, custom=None, day=0, **extra):
			doc = frappe.get_doc(
				{
					"doctype": "Quality Inspection", "company": c, "report_date": add_days(cls.today, day),
					"inspection_type": "Incoming", "reference_type": "Stock Entry", "reference_name": se.name,
					"item_code": item, "batch_no": batch, "sample_size": 2, "inspected_by": "Administrator",
					"manual_inspection": 1, "status": status, "custom_quality_status": custom,
					"child_row_reference": se.items[0].name, **extra,
				}  # fmt: skip
			).insert()
			doc.submit()
			return doc

		cls.approved = inspect(cls.se1, cls.item, cls.b1, "Accepted", custom_sample_in_time="09:15:00", custom_sample_out_time="09:45:00")
		cls.rejected = inspect(cls.se2, cls.item, cls.b2, "Rejected", day=-1)
		cls.deviation = inspect(cls.se1, cls.item, cls.b1, "Accepted", custom="Under Deviation", day=-2)
		cls.plain_qi = inspect(cls.se3, cls.plain, None, "Accepted", day=-3)
		cls.cancelled = inspect(cls.se3, cls.plain, None, "Accepted", day=-3)
		cls.cancelled.cancel()
		cls.draft = frappe.get_doc(
			{
				"doctype": "Quality Inspection", "company": c, "report_date": cls.today, "inspection_type": "Incoming",
				"reference_type": "Stock Entry", "reference_name": cls.se3.name, "item_code": cls.plain, "sample_size": 1,
				"inspected_by": "Administrator", "manual_inspection": 1, "status": "Accepted",
			}  # fmt: skip
		).insert()

	def run_report(self, **filters):
		filters.setdefault("company", self.company)
		filters.setdefault("item_code", None)
		return quality.execute(frappe._dict({**filters, "from_date": add_days(self.today, -10), "to_date": self.today}))[1]

	def by_name(self, rows):
		return {r["name"]: r for r in rows}

	def test_rows_status_batch_quantity_and_times(self):
		rows = self.by_name(self.run_report(item_code=self.item))
		self.assertEqual(set(rows), {self.approved.name, self.rejected.name, self.deviation.name})
		a = rows[self.approved.name]
		self.assertEqual((a["item_code"], a["batch_no"], a["qty"], a["uom"]), (self.item, self.b1, 100, "Kg"))
		self.assertEqual(a["quality_status"], "Approved")
		self.assertEqual(str(a["sample_in_time"]), "9:15:00")
		self.assertEqual(str(a["sample_out_time"]), "9:45:00")
		self.assertEqual(rows[self.rejected.name]["quality_status"], "Not Approved")
		self.assertEqual(rows[self.rejected.name]["qty"], 40)
		self.assertEqual(rows[self.deviation.name]["quality_status"], "Under Deviation")  # custom beats derived

	def test_cancelled_and_draft_documents(self):
		names = {r["name"] for r in self.run_report()}
		self.assertNotIn(self.cancelled.name, names)
		self.assertNotIn(self.draft.name, names)
		self.assertIn(self.draft.name, {r["name"] for r in self.run_report(include_draft=1)})

	def test_filters(self):
		self.assertEqual({r["name"] for r in self.run_report(batch_no=self.b2)}, {self.rejected.name})
		self.assertEqual({r["name"] for r in self.run_report(quality_status="Under Deviation")}, {self.deviation.name})
		self.assertEqual({r["name"] for r in self.run_report(item_code=self.plain)}, {self.plain_qi.name})
		today_only = quality.execute(frappe._dict(company=self.company, from_date=self.today, to_date=self.today, item_code=self.item))[1]
		self.assertEqual({r["name"] for r in today_only}, {self.approved.name})
		with self.assertRaises(frappe.ValidationError):
			self.run_report(quality_status="Maybe")

	def test_serial_numbers_and_columns(self):
		rows = self.run_report(item_code=self.item)
		self.assertEqual([r["sr_no"] for r in rows], [1, 2, 3])
		self.assertEqual([r["report_date"] for r in rows], sorted(r["report_date"] for r in rows))
		labels = [c["label"] for c in quality.get_columns()][:10]
		self.assertEqual(
			labels,
			["SR. NUMBER", "DATE", "PRODUCT CODE", "PRODUCT NAME", "BATCH NUMBER", "QUANTITY", "UOM", "SAMPLE IN TIME", "SAMPLE OUT TIME", "QUALITY STATUS"],
		)

	def test_quantity_is_blank_when_reference_has_no_row(self):
		qi = frappe.get_doc(
			{
				"doctype": "Quality Inspection", "company": self.company, "report_date": self.today, "inspection_type": "Incoming",
				"reference_type": "Stock Entry", "reference_name": self.se1.name,  # this entry holds no PLAIN item
				"item_code": self.plain, "sample_size": 1, "inspected_by": "Administrator", "manual_inspection": 1, "status": "Accepted",
			}  # fmt: skip
		).insert()
		qi.submit()
		row = self.by_name(self.run_report(item_code=self.plain))[qi.name]
		self.assertIsNone(row["qty"])  # nothing is invented

	def test_runs_and_exports_through_the_desk(self):
		filters = {"company": self.company, "from_date": add_days(self.today, -10), "to_date": self.today, "item_code": self.item}
		shown = fx.run_from_desk("Daily Quality Card Report", filters)
		self.assertEqual(len(shown["result"]), 3)
		sheet = fx.export_xlsx("Daily Quality Card Report", filters)
		self.assertEqual(sheet[0][:6], ["SR. NUMBER", "DATE", "PRODUCT CODE", "PRODUCT NAME", "BATCH NUMBER", "QUANTITY"])
		self.assertEqual(len(sheet), 4)
		self.assertIn("Under Deviation", [row[9] for row in sheet[1:]])

	def test_summary_cards_quantities_and_percentages(self):
		columns, rows, message, chart, cards = quality.execute(
			frappe._dict(company=self.company, from_date=add_days(self.today, -10), to_date=self.today, item_code=self.item)
		)
		card = {c["label"]: c["value"] for c in cards}
		# approved 100 kg (batch 1), not approved 40 kg (batch 2), deviation 100 kg (batch 1)
		self.assertEqual((card["Total Inspections"], card["Approved"], card["Not Approved"], card["Under Deviation"]), (3, 1, 1, 1))
		self.assertEqual((card["Inspected Qty"], card["Approved Qty"], card["Not Approved Qty"], card["Under Deviation Qty"]), (240, 100, 40, 100))
		self.assertAlmostEqual(card["Approval % (Inspections)"], 33.33, 2)
		self.assertAlmostEqual(card["Approval % (Quantity)"], 100 / 240 * 100, 2)
		self.assertEqual(chart["data"]["datasets"][0]["values"], [1, 1, 1])
		self.assertIsNone(message)
		self.assertEqual({r["inspection_status"] for r in rows}, {"Accepted", "Rejected"})

	def test_product_name_filter_empty_state_and_draft_status(self):
		rows = self.run_report(item_name="QI-PLAIN")
		self.assertEqual({r["item_code"] for r in rows}, {self.plain})
		_c, none, message, chart, cards = quality.execute(frappe._dict(company=self.company, item_name="no such product"))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No Quality Inspections", message)
		self.assertEqual({c["label"]: c["value"] for c in cards}["Total Inspections"], 0)
		draft = {r["name"]: r for r in self.run_report(include_draft=1)}[self.draft.name]
		self.assertEqual(draft["inspection_status"], "Draft")
		# a name that is mostly SQL must only ever be data
		self.assertEqual(self.run_report(item_name="x' OR '1'='1"), [])

	def test_user_permissions_apply(self):
		user = f"{P.lower()}-q@example.com"
		if not frappe.db.exists("User", user):
			doc = frappe.get_doc({"doctype": "User", "email": user, "first_name": P, "send_welcome_email": 0})
			doc.append("roles", {"role": "Quality Manager"})
			doc.insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Item", "for_value": self.plain}).insert(ignore_permissions=True)
		frappe.set_user(user)
		try:
			self.assertEqual({r["item_code"] for r in self.run_report()}, {self.plain})
		finally:
			frappe.set_user("Administrator")


class TestProductionErpReport(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		c = cls.company = fx.prepare_company(cls)
		cls.today = getdate(nowdate())
		cls.start = get_first_day(cls.today)
		root = make_group(f"{P} Prod")
		cls.g_fg, cls.g_sfg = make_group(f"{P} FG", root), make_group(f"{P} SFG", root)
		for group, category in ((cls.g_fg, "Finished Goods"), (cls.g_sfg, "Semi Finished Goods")):
			frappe.get_doc({"doctype": "Stock Category Mapping", "item_group": group, "category": category}).insert()

		cls.stores = fx.make_warehouse(c, f"{P} Stores")
		cls.rm = make_item(f"{P}-RM", root)
		cls.pigment = make_item(f"{P}-PIG", root, uom="Gram")
		cls.other = make_item(f"{P}-OTH", root, uom="Nos")
		cls.fg = make_item(f"{P}-FG", cls.g_fg, batch=True)
		cls.sfg = make_item(f"{P}-SFG", cls.g_sfg)
		cls.fg_b1, cls.fg_b2 = make_batch(cls.fg, f"{P}-FGB1"), make_batch(cls.fg, f"{P}-FGB2")

		for item, qty, rate in ((cls.rm, 1000, 10), (cls.pigment, 50000, 0.01), (cls.other, 100, 1)):
			make_stock_entry(company=c, item_code=item, qty=qty, to_warehouse=cls.stores, rate=rate, set_posting_time=1, posting_date=add_days(cls.start, -40))

		cls.bom_fg = fx.make_bom(c, cls.fg, [(cls.rm, 1.2), (cls.pigment, 100)])  # 1.2 kg + 100 g per kg
		cls.bom_sfg = fx.make_bom(c, cls.sfg, [(cls.rm, 1), (cls.other, 1)])  # a Nos row cannot be converted

		def manufacture(item, bom, wo, qty, day, batch=None, submit=True):
			doc = frappe.get_doc(fx.make_wo_stock_entry(wo, "Manufacture", qty))
			for row in doc.items:
				if not row.is_finished_item:
					row.s_warehouse = cls.stores
				elif batch:
					row.use_serial_batch_fields = 1
					row.batch_no = batch
			doc.set_posting_time = 1
			doc.posting_date = add_days(cls.start, day)
			doc.posting_time = "10:00:00"
			doc.insert()
			if submit:
				doc.submit()
			return doc

		cls.wo_fg = fx.make_work_order(c, cls.fg, cls.bom_fg, 100, cls.stores, cls.stores, cls.stores, skip_transfer=1, multi_level=0)
		cls.m1 = manufacture(cls.fg, cls.bom_fg, cls.wo_fg, 60, 1, cls.fg_b1)
		cls.m2 = manufacture(cls.fg, cls.bom_fg, cls.wo_fg, 40, 2, cls.fg_b2)

		cls.wo_sfg = fx.make_work_order(c, cls.sfg, cls.bom_sfg, 20, cls.stores, cls.stores, cls.stores, skip_transfer=1, multi_level=0)
		cls.m3 = manufacture(cls.sfg, cls.bom_sfg, cls.wo_sfg, 10, 3)  # half of the order: still In Process

		wo_cancel = fx.make_work_order(c, cls.sfg, cls.bom_sfg, 5, cls.stores, cls.stores, cls.stores, skip_transfer=1, multi_level=0)
		cls.cancelled = manufacture(cls.sfg, cls.bom_sfg, wo_cancel, 5, 4)
		cls.cancelled.cancel()
		wo_draft = fx.make_work_order(c, cls.sfg, cls.bom_sfg, 5, cls.stores, cls.stores, cls.stores, skip_transfer=1, multi_level=0)
		cls.draft = manufacture(cls.sfg, cls.bom_sfg, wo_draft, 5, 4, submit=False)

	def run_report(self, **filters):
		f = frappe._dict(company=self.company, from_date=self.start, to_date=self.today)
		f.update(filters)
		return production.execute(f)

	def rows(self, **filters):
		return self.run_report(**filters)[1]

	def find(self, rows, item, batch=None):
		found = [r for r in rows if r["item_code"] == item and r["batch_no"] == batch]
		self.assertEqual(len(found), 1, f"{item} {batch}: {rows}")
		return found[0]

	def test_finished_goods_runs_by_batch(self):
		rows = self.rows(item_category="Finished Goods")
		first, second = self.find(rows, self.fg, self.fg_b1), self.find(rows, self.fg, self.fg_b2)
		self.assertEqual((first["output_qty"], second["output_qty"]), (60, 40))
		# 1.2 kg + 100 g = 1.3 kg of input per kg produced
		self.assertAlmostEqual(first["input_qty"], 78, 3)
		self.assertAlmostEqual(second["input_qty"], 52, 3)
		self.assertAlmostEqual(first["yield_pct"], 60 / 78 * 100, 2)
		self.assertEqual((first["uom"], first["work_order"], first["status"]), ("Kg", self.wo_fg, "Completed"))
		self.assertEqual(first["start_date"], getdate(frappe.db.get_value("Work Order", self.wo_fg, "actual_start_date")))
		self.assertEqual(first["completion_date"], getdate(frappe.db.get_value("Work Order", self.wo_fg, "actual_end_date")))
		self.assertEqual({r["item_code"] for r in rows}, {self.fg})

	def test_semi_finished_in_process_has_no_completion_and_flags_unconvertible_input(self):
		rows = self.rows(item_category="Semi Finished Goods")
		sfg = self.find(rows, self.sfg)  # the cancelled and draft entries are absent
		self.assertEqual((sfg["output_qty"], sfg["status"], sfg["completion_date"]), (10, "In Process", None))
		self.assertAlmostEqual(sfg["input_qty"], 10, 3)  # 10 kg RM; the 10 Nos are not counted ...
		self.assertIn("cannot be converted", sfg["remarks"])  # ... and that is said
		self.assertEqual(sfg["yield_pct"], 100)

	def test_cancelled_and_draft_entries_are_ignored(self):
		names = {e for r in self.rows() for e in [r["work_order"]]}
		self.assertEqual(names, {self.wo_fg, self.wo_sfg})
		self.assertEqual(sum(r["output_qty"] for r in self.rows(item_code=self.sfg)), 10)

	def test_filters(self):
		self.assertEqual({r["item_code"] for r in self.rows(item_code=self.sfg)}, {self.sfg})
		self.assertEqual({r["status"] for r in self.rows(work_order_status="Completed")}, {"Completed"})
		self.assertEqual({r["item_code"] for r in self.rows(work_order_status="In Process")}, {self.sfg})
		self.assertEqual(self.rows(work_order_status="No Work Order"), [])
		month = ru.MONTHS[self.start.month - 1]
		self.assertEqual(len(self.rows(month=month, year=self.start.year, from_date=None, to_date=None)), 3)
		other = ru.MONTHS[(self.start.month % 12)]
		self.assertEqual(self.rows(month=other, year=self.start.year, from_date=None, to_date=None), [])
		day = add_days(self.start, 2)  # only the second FG entry (batch 2)
		only = self.rows(from_date=day, to_date=day, item_code=self.fg)
		self.assertEqual([(r["batch_no"], r["output_qty"]) for r in only], [(self.fg_b2, 40)])
		self.assertEqual(only[0]["start_date"], getdate(frappe.db.get_value("Work Order", self.wo_fg, "actual_start_date")))
		with self.assertRaises(frappe.ValidationError):
			self.run_report(item_category="Raw Material")
		with self.assertRaises(frappe.ValidationError):
			self.run_report(month="Smarch")

	def test_batch_work_order_year_filters_loss_cards_and_empty_state(self):
		only = self.rows(batch_no=self.fg_b1)
		self.assertEqual([(r["batch_no"], r["output_qty"]) for r in only], [(self.fg_b1, 60)])
		self.assertEqual({r["work_order"] for r in self.rows(work_order=self.wo_sfg)}, {self.wo_sfg})
		# Year alone is the whole year, whatever From / To say
		self.assertEqual(len(self.rows(year=self.start.year, from_date=None, to_date=None)), 3)
		self.assertEqual(self.rows(year=self.start.year - 1, from_date=None, to_date=None), [])
		first = self.find(self.rows(), self.fg, self.fg_b1)
		self.assertEqual(first["scrap_qty"], 0)
		self.assertAlmostEqual(first["process_loss"], 78 - 60, 3)  # input - output - scrap
		cards = {c["label"]: c["value"] for c in self.run_report()[4]}
		self.assertEqual((cards["Production Runs"], cards["Completed Runs"], cards["Runs Still In Progress"]), (3, 2, 1))
		self.assertAlmostEqual(cards["Process Loss (Kg)"], 18 + 12 + 0, 3)
		self.assertAlmostEqual(cards["Yield % (Kg)"], 110 / 140 * 100, 2)
		_c, none, message, chart, _s = self.run_report(batch_no="no-such-batch")
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No production runs", message)

	def test_runs_and_exports_through_the_desk(self):
		filters = {"company": self.company, "from_date": self.start, "to_date": self.today}
		self.assertEqual(len(fx.run_from_desk("Production ERP Report", filters)["result"]), 3)
		sheet = fx.export_xlsx("Production ERP Report", filters)
		self.assertEqual(sheet[0][:5], ["SR. NO.", "PRODUCT CODE", "PRODUCT NAME", "BATCH NO.", "INPUT"])
		self.assertEqual(len(sheet), 4)

	def test_columns_totals_and_sr_no(self):
		columns, rows, _msg, chart, summary = self.run_report()
		self.assertEqual([r["sr_no"] for r in rows], [1, 2, 3])
		labels = [c["label"] for c in columns]
		for label in ("SR. NO.", "PRODUCT CODE", "PRODUCT NAME", "BATCH NO.", "INPUT", "OUTPUT", "START DATE", "COMPLETION DATE", "YIELD %"):
			self.assertIn(label, labels)
		self.assertIsNotNone(chart)
		kg = {c["label"]: c["value"] for c in summary}
		self.assertAlmostEqual(kg["Output (Kg)"], 110, 3)
