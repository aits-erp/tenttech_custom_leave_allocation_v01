"""The five CRM reports, against real ERPNext Opportunities, Delivery Notes, Quotations, Orders and Invoices."""

import frappe
from erpnext.selling.doctype.quotation.quotation import make_sales_order
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice
from erpnext.stock.doctype.stock_entry.stock_entry_utils import make_stock_entry
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, now_datetime, nowdate

from custom_leave_carry_forward.custom_leave_carry_forward.report.crm_sales_process_monitoring import (
	crm_sales_process_monitoring as monitoring,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.opportunity_pipeline_report import (
	opportunity_pipeline_report as pipeline,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.opportunity_sample_feedback_report import (
	opportunity_sample_feedback_report as feedback,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.opportunity_sample_invoice_report import (
	opportunity_sample_invoice_report as sample_invoice,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.opportunity_sample_invoice_vs_sales_report import (
	opportunity_sample_invoice_vs_sales_report as versus,
)
from custom_leave_carry_forward.custom_leave_carry_forward.report.opportunity_sample_tracking_report import (
	opportunity_sample_tracking_report as tracking,
)
from custom_leave_carry_forward.tests import fixtures as fx

P = "RPT-CRM"


def make_group(name):
	if not frappe.db.exists("Item Group", name):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": name, "parent_item_group": "All Item Groups"}).insert()
	return name


def make_territory(name, parent, is_group=0):
	if not frappe.db.exists("Territory", name):
		frappe.get_doc({"doctype": "Territory", "territory_name": name, "parent_territory": parent, "is_group": is_group}).insert()
	return name


def make_customer(name, territory):
	if not frappe.db.exists("Customer", name):
		frappe.get_doc({"doctype": "Customer", "customer_name": name, "territory": territory}).insert()
	return name


class TestCrmReports(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		c = cls.company = fx.prepare_company(cls)
		today = cls.today = getdate(nowdate())
		d = lambda n: add_days(today, n)  # noqa: E731

		# Region tree: a domestic region under the company country's territory and an export one
		home = frappe.get_cached_value("Company", c, "country")
		frappe.db.set_value("Territory", home, "is_group", 1)
		cls.west = make_territory(f"{P} West", home)
		cls.abroad = make_territory(f"{P} Overseas", "Rest Of The World")
		cls.cust_a = make_customer(f"{P} Sumeet Steel", cls.west)
		cls.cust_b = make_customer(f"{P} Kesvi Impex", cls.abroad)

		cookware, uv = make_group(f"{P} Cookware"), make_group(f"{P} UV Coatings")
		cls.cookware, cls.uv = cookware, uv

		def item(code, group, **extra):
			if frappe.db.exists("Item", code):
				return code
			doc = frappe.get_doc(
				{"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Kg", "is_stock_item": 1,
				 "valuation_rate": 5, **extra}  # fmt: skip
			)
			doc.append("uoms", {"uom": "Gram", "conversion_factor": 0.001})
			if frappe.get_meta("Item").has_field("gst_hsn_code"):
				if not frappe.db.exists("GST HSN Code", "99999999"):
					frappe.get_doc({"doctype": "GST HSN Code", "hsn_code": "99999999", "description": "Test"}).insert(ignore_permissions=True)
				doc.gst_hsn_code = "99999999"
			return doc.insert().name

		cls.dev1 = item(f"{P}-TECH1-2026-0001", cookware)
		cls.dev2 = item(f"{P}-TECH2-2026-0001", uv)
		cls.dev3 = item(f"{P}-TECH3-2026-0001", cookware)
		cls.com1 = item(f"{P}-210.11.01", cookware, custom_development_code=cls.dev1)
		cls.wh = fx.make_warehouse(c, f"{P} WH")
		for code in (cls.dev1, cls.dev2, cls.dev3):
			make_stock_entry(company=c, item_code=code, qty=50, to_warehouse=cls.wh, rate=5, set_posting_time=1, posting_date=d(-30))

		def opportunity(party, stage, day, territory, product, items, country=None, note=None, assign=None):
			doc = frappe.get_doc(
				{
					"doctype": "Opportunity", "opportunity_from": "Customer", "party_name": party, "company": c,
					"transaction_date": d(day), "territory": territory, "sales_stage": stage, "expected_closing": d(day + 5),
					"opportunity_owner": "Administrator", "custom_product_identification": product, "country": country,
					"items": [{"item_code": i, "qty": 1, "rate": 1} for i in items],
				}  # fmt: skip
			)
			if note:
				doc.append("notes", {"note": f"<p>{note}</p>", "added_by": "Administrator", "added_on": now_datetime()})
			doc.insert()
			if assign:
				frappe.get_doc(
					{"doctype": "ToDo", "reference_type": "Opportunity", "reference_name": doc.name, "allocated_to": assign, "description": "R&D sample"}
				).insert()
			return doc

		cls.opp1 = opportunity(cls.cust_a, "Won", -9, cls.west, "Existing Product", [cls.dev1], home, "Need to send interior black", "Administrator")
		cls.opp2 = opportunity(cls.cust_b, "Lost", -8, cls.abroad, "New Development", [cls.dev2], "United States", "Need LED topcoat")
		cls.opp3 = opportunity(cls.cust_a, "Re-Sample", -7, cls.west, "New Development", [cls.dev3], None, "Sample with modification")
		cls.opp4 = opportunity(cls.cust_a, "Open", -6, cls.west, "Project", [cls.dev1])

		def dispatch(opp, code, qty, uom, factor, day, courier, lr, delivered):
			doc = frappe.get_doc(
				{
					"doctype": "Delivery Note", "company": c, "customer": opp.party_name, "set_posting_time": 1, "posting_date": d(day),
					"custom_is_sample": 1, "custom_opportunity": opp.name, "transporter_name": courier, "lr_no": lr,
					"custom_delivery_date": d(delivered),
					"items": [{"item_code": code, "qty": qty, "uom": uom, "conversion_factor": factor, "warehouse": cls.wh, "rate": 0}],
				}  # fmt: skip
			).insert()
			doc.submit()
			return doc

		cls.dn1 = dispatch(cls.opp1, cls.dev1, 300, "Gram", 0.001, -8, "Shree Maruti", "123456789", -3)
		cls.dn2 = dispatch(cls.opp2, cls.dev2, 300, "Gram", 0.001, -7, "Blue Dart", "987654321", -2)
		cls.dn3 = dispatch(cls.opp3, cls.dev3, 0.5, "Kg", 1, -6, "DTDC", "55555", -1)

		tax_account = frappe.db.get_value("Account", {"company": c, "account_type": "Tax", "is_group": 0})
		cls.taxed = bool(tax_account)

		def invoice(customer, opp, code, qty_g, rate_per_g, day, sample=1):
			doc = frappe.get_doc(
				{
					"doctype": "Sales Invoice", "company": c, "customer": customer, "set_posting_time": 1, "posting_date": d(day),
					"territory": frappe.db.get_value("Customer", customer, "territory"),  # the form fills this from the customer
					"due_date": d(day + 30), "custom_is_sample": sample, "custom_opportunity": opp.name if opp else None,
					"items": [{"item_code": code, "qty": qty_g, "uom": "Gram", "conversion_factor": 0.001, "rate": rate_per_g}],
				}  # fmt: skip
			)
			if tax_account:
				doc.append("taxes", {"charge_type": "On Net Total", "account_head": tax_account, "rate": 18, "description": "Tax"})
			doc.insert()
			doc.submit()
			return doc

		cls.si1 = invoice(cls.cust_a, cls.opp1, cls.dev1, 300, 0.3, -8)  # 90 for 0.3 kg: 300 per kg
		cls.si2 = invoice(cls.cust_a, cls.opp1, cls.dev1, 500, 0.4, -5)  # a second sample of the same code
		cls.si_b = invoice(cls.cust_b, cls.opp2, cls.dev2, 300, 0.3, -7)
		cls.si_cancelled = invoice(cls.cust_a, cls.opp1, cls.dev1, 100, 0.3, -4)
		cls.si_cancelled.cancel()

		# commercial documents of customer A on the commercial code: quotation -> order -> invoice,
		# an order that is not invoiced yet, and a quotation that is not ordered yet
		def quotation(day, qty, rate):
			doc = frappe.get_doc(
				{
					"doctype": "Quotation", "company": c, "quotation_to": "Customer", "party_name": cls.cust_a, "transaction_date": d(day),
					"valid_till": d(day + 30), "opportunity": cls.opp1.name,
					"items": [{"item_code": cls.com1, "qty": qty, "rate": rate}],
				}  # fmt: skip
			).insert()
			doc.submit()
			return doc

		def order_from(q, day):
			so = frappe.get_doc(make_sales_order(q.name))
			so.transaction_date, so.delivery_date = d(day), d(day + 10)
			so.set("payment_schedule", [])  # copied terms are dated today; the fixture is backdated
			for row in so.items:
				row.delivery_date = d(day + 10)
				row.warehouse = cls.wh
			so.insert()
			so.submit()
			return so

		cls.q1 = quotation(-3, 100, 600)
		cls.so1 = order_from(cls.q1, -2)
		inv = frappe.get_doc(make_sales_invoice(cls.so1.name))
		inv.set_posting_time, inv.posting_date, inv.due_date = 1, d(-1), d(30)
		inv.set("payment_schedule", [])
		inv.insert()
		inv.submit()
		cls.si_comm = inv
		cls.q2 = quotation(-3, 20, 650)
		cls.so2 = order_from(cls.q2, -2)  # order only
		cls.q3 = quotation(-2, 5, 700)  # quotation only

	# ------------------------------------------------------------ helpers
	def args(self, **f):
		return frappe._dict({"company": self.company, "from_date": add_days(self.today, -20), "to_date": self.today, **f})

	def pipeline_rows(self, **f):
		return pipeline.execute(self.args(**f))[1]

	def opp_names(self, rows):
		return [r["opportunity"] for r in rows]

	# ------------------------------------------------------------ A pipeline
	def test_pipeline_values_come_from_the_opportunity(self):
		rows = {r["opportunity"]: r for r in self.pipeline_rows()}
		self.assertEqual(set(rows), {self.opp1.name, self.opp2.name, self.opp3.name, self.opp4.name})
		r = rows[self.opp1.name]
		self.assertEqual(r["create_date"], add_days(self.today, -9))
		self.assertEqual((r["customer_name"], r["region"], r["stage"]), (self.cust_a, self.west, "Won"))
		self.assertEqual((r["location"], r["product"], r["product_category"]), ("Domestic", "Existing Product", self.cookware))
		self.assertEqual((r["marketing"], r["assign_to"], r["target_date"]), ("Administrator", "Administrator", add_days(self.today, -4)))
		self.assertEqual(r["remarks"], "Need to send interior black")
		self.assertEqual(rows[self.opp2.name]["location"], "Export")
		self.assertEqual(rows[self.opp4.name]["location"], "Domestic")  # no country: from the territory tree
		self.assertEqual(rows[self.opp4.name]["assign_to"], "")

	def test_pipeline_filters(self):
		self.assertEqual(set(self.opp_names(self.pipeline_rows(customer=self.cust_b))), {self.opp2.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(region=self.abroad))), {self.opp2.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(opportunity_stage="Open"))), {self.opp4.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(product_category=self.uv))), {self.opp2.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(assigned_to="Administrator"))), {self.opp1.name})
		self.assertEqual(len(self.pipeline_rows(marketing_person="Administrator")), 4)
		self.assertEqual(self.pipeline_rows(marketing_person="Guest"), [])
		window = pipeline.execute(frappe._dict(company=self.company, from_date=add_days(self.today, -8), to_date=add_days(self.today, -7)))[1]
		self.assertEqual(set(self.opp_names(window)), {self.opp2.name, self.opp3.name})

	def test_pipeline_overdue_target_filters_cards_and_empty_state(self):
		rows = {r["opportunity"]: r for r in self.pipeline_rows()}
		# Won / Lost stages are finished: never overdue. Re-Sample and Open with a passed target date are
		self.assertEqual((rows[self.opp1.name]["overdue_days"], rows[self.opp2.name]["overdue_days"]), (0, 0))
		self.assertEqual((rows[self.opp3.name]["overdue_days"], rows[self.opp4.name]["overdue_days"]), (2, 1))
		self.assertEqual(rows[self.opp3.name]["days_open"], 7)
		self.assertIsNone(rows[self.opp1.name]["days_open"])
		self.assertEqual(set(self.opp_names(self.pipeline_rows(overdue_only=1))), {self.opp3.name, self.opp4.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(open_only=1))), {self.opp3.name, self.opp4.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(target_from=add_days(self.today, -4), target_to=add_days(self.today, -3)))), {self.opp1.name, self.opp2.name})
		self.assertEqual(set(self.opp_names(self.pipeline_rows(status="Open"))), {r["opportunity"] for r in rows.values() if r["status"] == "Open"})
		with self.assertRaises(frappe.ValidationError):
			self.pipeline_rows(target_from=self.today, target_to=add_days(self.today, -1))
		_c, data, message, chart, cards = pipeline.execute(self.args())
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Total Opportunities"], card["Open Opportunities"], card["Overdue (Target Date Passed)"]), (4, 2, 2))
		self.assertEqual((card["Won / Converted"], card["Lost"], card["Conversion %"]), (1, 1, 25.0))
		self.assertEqual(card["Overdue % of Open"], 100.0)
		self.assertIsNone(message)
		_c, none, message, chart, _cards = pipeline.execute(self.args(customer=self.cust_b, overdue_only=1))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No Opportunities", message)

	# ------------------------------------------------------------ B tracking
	def test_sample_tracking(self):
		rows = tracking.execute(self.args())[1]
		by = {r["opportunity"]: r for r in rows}
		self.assertEqual(set(by), {self.opp1.name, self.opp2.name, self.opp3.name})  # opp4 has no dispatch
		r = by[self.opp1.name]
		self.assertEqual((r["dispatch_date"], r["development_code"], r["qty"], r["uom"]), (add_days(self.today, -8), self.dev1, 300, "Gram"))
		self.assertEqual(r["courier"], "Shree Maruti - LR No: 123456789")
		self.assertEqual((r["delivery_date"], r["delivery_note"]), (add_days(self.today, -3), self.dn1.name))
		self.assertEqual(by[self.opp3.name]["qty"], 0.5)

		def only(**f):
			return {r["opportunity"] for r in tracking.execute(self.args(**f))[1]}

		self.assertEqual(only(development_code=self.dev2), {self.opp2.name})
		self.assertEqual(only(assigned_to="Administrator"), {self.opp1.name})
		self.assertEqual(only(opportunity=self.opp3.name), {self.opp3.name})
		self.assertEqual(only(customer=self.cust_b), {self.opp2.name})

	def test_tracking_status_cards_and_filters(self):
		from datetime import date

		today = date(2026, 6, 30)
		status = tracking.dispatch_status
		self.assertEqual(status(date(2026, 6, 1), date(2026, 6, 5), today, 7), "Delivered")
		self.assertEqual(status(date(2026, 6, 1), date(2026, 7, 5), today, 7), "Delayed")  # a future date is not a delivery
		self.assertEqual(status(date(2026, 6, 25), None, today, 7), "In Transit")
		self.assertEqual(status(date(2026, 6, 22), None, today, 7), "Delayed")
		_c, rows, message, chart, cards = tracking.execute(self.args())
		self.assertEqual({r["dispatch_status"] for r in rows}, {"Delivered"})
		self.assertEqual({r["opportunity"]: r["days_since_dispatch"] for r in rows}[self.opp1.name], 8)
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Sample Dispatches"], card["Delivered"], card["Delayed"], card["Delivered %"]), (3, 3, 0, 100.0))
		self.assertEqual(card["Opportunities Without Dispatch"], 1)  # opp4
		self.assertEqual(card["Sample Qty (Gram)"], 600)
		self.assertEqual(card["Sample Qty (Kg)"], 0.5)
		window = tracking.execute(self.args(dispatch_from=add_days(self.today, -7), dispatch_to=add_days(self.today, -7)))[1]
		self.assertEqual([r["opportunity"] for r in window], [self.opp2.name])
		_c, none, message, chart, _cards = tracking.execute(self.args(dispatch_status="Delayed"))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No sample dispatches", message)
		with self.assertRaises(frappe.ValidationError):
			tracking.execute(self.args(dispatch_status="Lost"))

	# ------------------------------------------------------------ C feedback
	def test_sample_feedback(self):
		def run(**f):
			return feedback.execute(self.args(**f))[1]

		rows = {r["opportunity"]: r for r in run()}
		self.assertEqual(set(rows), {self.opp1.name, self.opp2.name, self.opp3.name})  # Won / Lost / Re-Sample only
		self.assertEqual(rows[self.opp1.name]["commercial_code"], self.com1)  # dev code -> commercial code
		self.assertEqual(rows[self.opp1.name]["development_code"], self.dev1)
		self.assertEqual(rows[self.opp2.name]["commercial_code"], "")  # not commercialised: nothing invented
		self.assertEqual(rows[self.opp3.name]["remarks"], "Sample with modification")
		self.assertEqual({r["opportunity"] for r in run(feedback_status="Lost")}, {self.opp2.name})
		self.assertEqual({r["opportunity"] for r in run(feedback_status="Re-Sample")}, {self.opp3.name})
		self.assertEqual({r["opportunity"] for r in run(development_code=self.dev1)}, {self.opp1.name})
		with self.assertRaises(frappe.ValidationError):
			run(feedback_status="Open")

	def test_feedback_pending_commercial_filter_dates_and_cards(self):
		def run(**f):
			return feedback.execute(self.args(**f))
		self.assertEqual(run(feedback_status="Pending")[1], [])  # opp4 (Open) never had a sample dispatched
		frappe.db.set_value("Opportunity", self.opp3.name, "sales_stage", "Open", update_modified=False)  # rolled back
		waiting = run(feedback_status="Pending")
		self.assertEqual([(r["opportunity"], r["feedback_status"], r["feedback_date"]) for r in waiting[1]], [(self.opp3.name, "Pending", None)])
		self.assertEqual({c["label"]: c["value"] for c in waiting[4]}["Pending Feedback"], 1)
		frappe.db.set_value("Opportunity", self.opp3.name, "sales_stage", "Re-Sample", update_modified=False)
		rows = {r["opportunity"]: r for r in run()[1]}
		self.assertEqual(rows[self.opp1.name]["feedback_date"], getdate(frappe.db.get_value("Opportunity", self.opp1.name, "modified")))
		self.assertEqual({r["opportunity"] for r in run(commercial_code=self.com1)[1]}, {self.opp1.name})
		_c, data, message, chart, cards = run()
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Sampled Opportunities"], card["Won"], card["Lost"], card["Re-Sample"], card["Pending Feedback"]), (3, 1, 1, 1, 0))
		self.assertAlmostEqual(card["Won %"], 33.33, 2)
		self.assertEqual(card["Codes Without Commercial Code"], 2)  # dev2 and dev3 were never commercialised
		self.assertIsNone(message)
		_c, none, message, chart, _cards = run(customer=self.cust_b, feedback_status="Won")
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No sampled Opportunities", message)

	# ------------------------------------------------------------ D sample invoice
	def test_sample_invoice_report(self):
		def run(**f):
			return sample_invoice.execute(self.args(**f))[1]

		rows = {r["invoice"]: r for r in run()}
		self.assertEqual(set(rows), {self.si1.name, self.si2.name, self.si_b.name})  # cancelled one absent
		r = rows[self.si1.name]
		self.assertEqual((r["opportunity"], r["qty"], r["uom"], r["sample_code"]), (self.opp1.name, 300, "Gram", self.dev1))
		self.assertAlmostEqual(r["rate_kg"], 300, 4)
		self.assertAlmostEqual(r["amount"], 90, 4)
		self.assertAlmostEqual(r["amount_with_tax"], flt(self.si1.grand_total), 2)
		if self.taxed:
			self.assertGreater(r["amount_with_tax"], r["amount"])
		self.assertEqual(r["location"], "Domestic")
		self.assertAlmostEqual(rows[self.si2.name]["rate_kg"], 400, 4)
		self.assertEqual({x["invoice"] for x in run(customer=self.cust_b)}, {self.si_b.name})
		self.assertEqual({x["invoice"] for x in run(invoice=self.si2.name)}, {self.si2.name})
		self.assertEqual({x["invoice"] for x in run(opportunity=self.opp2.name)}, {self.si_b.name})
		self.assertEqual({x["invoice"] for x in run(region=self.abroad)}, {self.si_b.name})
		self.assertEqual({x["invoice"] for x in run(from_date=add_days(self.today, -6), to_date=self.today)}, {self.si2.name})

	def test_sample_invoice_cards_tax_and_filters(self):
		_c, rows, message, chart, cards = sample_invoice.execute(self.args())
		by = {r["invoice"]: r for r in rows}
		self.assertAlmostEqual(by[self.si1.name]["base_qty"], 0.3, 6)
		self.assertAlmostEqual(by[self.si1.name]["tax_amount"], by[self.si1.name]["amount_with_tax"] - by[self.si1.name]["amount"], 2)
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Sample Invoices"], card["Opportunities"], card["Sample Codes"]), (3, 2, 2))
		self.assertAlmostEqual(card["Quantity (Kg)"], 0.3 + 0.5 + 0.3, 3)
		self.assertAlmostEqual(card["Amount Without Tax"], sum(r["amount"] for r in rows), 2)
		self.assertAlmostEqual(card["Amount With Tax"] - card["Tax Amount"], card["Amount Without Tax"], 2)
		self.assertIsNone(message)
		self.assertEqual({r["invoice"] for r in sample_invoice.execute(self.args(sample_code=self.dev2))[1]}, {self.si_b.name})
		self.assertEqual({r["invoice"] for r in sample_invoice.execute(self.args(marketing_person="Administrator"))[1]}, {self.si1.name, self.si2.name, self.si_b.name})
		_c, none, message, chart, _cards = sample_invoice.execute(self.args(marketing_person="Guest"))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No sample invoices", message)

	# ------------------------------------------------------------ E invoice vs sales
	def test_sample_invoice_vs_sales_has_no_duplicates(self):
		rows = versus.execute(self.args())[1]
		documents = [r["document"] for r in rows if r.get("document")]
		# invoiced order -> the invoice only; un-invoiced order -> the order; un-ordered quotation -> the quotation
		self.assertEqual(sorted(documents), sorted([self.si_comm.name, self.so2.name, self.q3.name]))
		self.assertEqual(len(documents), len(set(documents)))
		# all of it hangs on the latest sample of that code; the first sample keeps an empty right side
		on_si2 = [r for r in rows if r["sample_invoice"] == self.si2.name]
		self.assertEqual(len([r for r in on_si2 if r.get("document")]), 3)
		on_si1 = [r for r in rows if r["sample_invoice"] == self.si1.name]
		self.assertEqual(len(on_si1), 1)
		self.assertNotIn("document", on_si1[0])

		invoice_row = next(r for r in rows if r.get("document") == self.si_comm.name)
		self.assertEqual((invoice_row["document_type"], invoice_row["commercial_code"]), ("Sales Invoice", self.com1))
		self.assertEqual((invoice_row["commercial_qty"], invoice_row["amount"]), (100, 60000))
		self.assertAlmostEqual(invoice_row["commercial_rate"], 600, 4)
		self.assertAlmostEqual(invoice_row["sample_rate"], 400, 4)  # latest sample: 0.4 per gram
		self.assertAlmostEqual(invoice_row["rate_difference"], 200, 4)
		self.assertAlmostEqual(invoice_row["qty_difference"], 100 - 0.5, 4)
		order_row = next(r for r in rows if r.get("document") == self.so2.name)
		self.assertEqual(order_row["document_type"], "Sales Order")

		# a sample whose code was never commercialised keeps one plain row
		b = [r for r in rows if r["sample_invoice"] == self.si_b.name]
		self.assertEqual(len(b), 1)
		self.assertNotIn("document", b[0])
		self.assertEqual(b[0]["opportunity"], self.opp2.name)

	def test_versus_filters(self):
		def run(**f):
			return versus.execute(self.args(**f))[1]

		self.assertEqual({r["customer_name"] for r in run(customer=self.cust_b)}, {self.cust_b})
		self.assertEqual({r["opportunity"] for r in run(opportunity=self.opp1.name)}, {self.opp1.name})
		self.assertEqual({r["region"] for r in run(region=self.west)}, {self.west})

	def test_versus_conversion_status_cards_and_filters(self):
		_c, rows, message, chart, cards = versus.execute(self.args())
		status = {(r["sample_invoice"], r.get("document")): r["conversion_status"] for r in rows}
		self.assertEqual(status[(self.si2.name, self.si_comm.name)], "Invoiced")
		self.assertEqual(status[(self.si2.name, self.so2.name)], "Ordered")
		self.assertEqual(status[(self.si_b.name, None)], "Not Converted")
		invoice_row = next(r for r in rows if r.get("document") == self.si_comm.name)
		self.assertAlmostEqual(invoice_row["rate_difference_pct"], invoice_row["rate_difference"] / invoice_row["sample_rate"] * 100, 2)
		self.assertEqual({r["conversion_status"] for r in versus.execute(self.args(conversion_status="Not Converted"))[1]}, {"Not Converted"})
		self.assertEqual({r["document_type"] for r in versus.execute(self.args(document_type="Sales Order"))[1]}, {"Sales Order"})
		self.assertEqual({r["sample_code"] for r in versus.execute(self.args(sample_code=self.dev2))[1]}, {self.dev2})
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Samples Sent"], card["Not Converted"]), (3, 2))  # si1 shares its code with the later si2, which owns the commercial lines
		self.assertGreaterEqual(card["Converted (Quoted / Ordered / Invoiced)"], 1)
		self.assertAlmostEqual(card["Conversion %"], card["Converted (Quoted / Ordered / Invoiced)"] / card["Samples Sent"] * 100, 2)
		self.assertEqual(sum(chart["data"]["datasets"][0]["values"]), card["Samples Sent"])
		_c, none, message, chart, _cards = versus.execute(self.args(conversion_status="Quoted", customer=self.cust_b))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No sample invoices", message)
		with self.assertRaises(frappe.ValidationError):
			versus.execute(self.args(conversion_status="Dispatched"))

	# ------------------------------------------------------------ H sales process monitoring
	def monitor(self, **f):
		return {r["opportunity"]: r for r in monitoring.execute(self.args(**f))[1]}

	def test_monitoring_stage_comes_from_existing_documents(self):
		rows = self.monitor()
		self.assertEqual(set(rows), {self.opp1.name, self.opp2.name, self.opp3.name, self.opp4.name})
		one = rows[self.opp1.name]  # two quotations, both ordered, no planning or delivery yet
		self.assertEqual((one["stage_no"], one["current_stage"], one["progress"]), (6, "Sales Order Creation", "6/8"))
		self.assertEqual(frappe.db.get_value("Quotation", one["quotation"], "opportunity"), self.opp1.name)  # the most recently modified
		self.assertIn(one["sales_order"], (self.so1.name, self.so2.name))
		self.assertIsNone(one["delivery_note"])
		self.assertIn("Plan the order", one["pending_activity"])
		self.assertEqual((one["customer_name"], one["assigned_person"]), (self.cust_a, "Administrator"))
		two = rows[self.opp2.name]  # Lost: stops at the status update
		self.assertEqual((two["stage_no"], two["delay_status"], two["pending_activity"]), (4, "Closed", ""))
		three = rows[self.opp3.name]  # feedback "Re-Sample" recorded, nothing quoted
		self.assertEqual((three["stage_no"], three["delay_status"]), (4, "Overdue"))  # target date passed 2 days ago
		self.assertEqual(three["delay_days"], 2)
		self.assertIn("Quotation", three["pending_activity"])
		four = rows[self.opp4.name]  # nothing but the Opportunity
		self.assertEqual((four["stage_no"], four["current_stage"], four["delay_days"]), (1, "Opportunity Generation", 1))
		for r in rows.values():  # dates are real: the latest of the linked documents, never a guess
			self.assertIsNotNone(r["last_updated"])
		self.assertEqual(rows[self.opp1.name]["last_updated"], max(
			getdate(frappe.db.get_value(dt, name, "modified")) for dt, name in
			(("Opportunity", self.opp1.name), ("Quotation", self.q1.name), ("Quotation", self.q2.name), ("Sales Order", self.so1.name),
			 ("Sales Order", self.so2.name), ("Delivery Note", self.dn1.name))
		))
		self.assertIsNone(rows[self.opp4.name]["next_follow_up"])  # no ToDo: not invented

	def test_monitoring_follow_up_department_draft_quotation_and_delivery(self):
		frappe.db.savepoint("monitoring")
		try:
			todo = frappe.get_all("ToDo", filters={"reference_type": "Opportunity", "reference_name": self.opp1.name}, pluck="name")[0]
			frappe.db.set_value("ToDo", todo, "date", add_days(self.today, -1))
			department = frappe.db.get_value("Department", {"company": self.company}) or frappe.db.get_value("Department", {})
			employee = frappe.get_doc(
				{
					"doctype": "Employee", "first_name": P, "gender": "Male", "date_of_birth": "1990-01-01", "date_of_joining": "2020-01-01",
					"company": self.company, "user_id": "Administrator", "department": department, "status": "Active",
				}
			).insert(ignore_permissions=True)
			one = self.monitor()[self.opp1.name]
			self.assertEqual((one["delay_status"], one["delay_days"], one["next_follow_up"]), ("Overdue", 1, add_days(self.today, -1)))
			self.assertEqual(one["responsible_department"], employee.department)

			draft = frappe.get_doc(
				{
					"doctype": "Quotation", "company": self.company, "quotation_to": "Customer", "party_name": self.cust_a, "transaction_date": add_days(self.today, -1),
					"valid_till": add_days(self.today, 10), "opportunity": self.opp4.name, "items": [{"item_code": self.com1, "qty": 1, "rate": 1}],
				}
			).insert()
			four = self.monitor()[self.opp4.name]
			self.assertEqual(four["stage_no"], 5)
			self.assertIn("Draft", four["pending_activity"])

			# order planning (Material Request on the order), then a partial and the final delivery
			make_stock_entry(company=self.company, item_code=self.com1, qty=200, to_warehouse=self.wh, rate=5, set_posting_time=1, posting_date=add_days(self.today, -30))
			request = frappe.get_doc(
				{
					"doctype": "Material Request", "material_request_type": "Purchase", "company": self.company, "transaction_date": self.today,
					"schedule_date": add_days(self.today, 5),
					"items": [{"item_code": self.com1, "qty": 10, "warehouse": self.wh, "schedule_date": add_days(self.today, 5), "sales_order": self.so1.name}],
				}
			).insert()
			request.submit()
			self.assertEqual(self.monitor()[self.opp1.name]["stage_no"], 7)

			def deliver(qty, order=self.so1):
				note = frappe.get_doc(make_delivery_note(order.name))
				note.items[0].qty = qty
				note.insert()
				note.submit()
				return note

			first = deliver(40)
			one = self.monitor()[self.opp1.name]
			self.assertEqual((one["stage_no"], one["delivery_note"], one["delay_status"]), (8, first.name, "Overdue"))
			self.assertIn("remaining quantity", one["pending_activity"])
			deliver(60)
			self.assertEqual(self.monitor()[self.opp1.name]["delay_status"], "Overdue")  # the second order (so2) is still undelivered
			deliver(20, self.so2)
			one = self.monitor()[self.opp1.name]
			self.assertEqual((one["delay_status"], one["pending_activity"], one["delay_days"]), ("Completed", "", 0))
			self.assertEqual({r["opportunity"] for r in monitoring.execute(self.args(delay_status="Completed"))[1]}, {self.opp1.name})
			self.assertEqual({r["opportunity"] for r in monitoring.execute(self.args(current_stage="Dispatch and Delivery"))[1]}, {self.opp1.name})
		finally:
			frappe.db.rollback(save_point="monitoring")

	def test_monitoring_cards_filters_and_empty_state(self):
		_c, rows, message, chart, cards = monitoring.execute(self.args())
		card = {c["label"]: c["value"] for c in cards}
		self.assertEqual((card["Total Opportunities"], card["Overdue"], card["Closed (Lost)"], card["Completed"]), (4, 2, 1, 0))
		self.assertEqual(card["1. Opportunity Generation"] + card["4. Opportunity Status Update"] + card["6. Sales Order Creation"], 4)
		self.assertEqual(card["Overdue %"], 50.0)
		self.assertEqual(sum(chart["data"]["datasets"][0]["values"]), 4)
		self.assertEqual({r["opportunity"] for r in monitoring.execute(self.args(delay_status="Closed"))[1]}, {self.opp2.name})
		self.assertEqual({r["opportunity"] for r in monitoring.execute(self.args(customer=self.cust_b))[1]}, {self.opp2.name})
		_c, none, message, chart, _cards = monitoring.execute(self.args(current_stage="Dispatch and Delivery"))
		self.assertEqual((none, chart), ([], None))
		self.assertIn("No Opportunities", message)
		for bad in ({"current_stage": "Packing"}, {"delay_status": "Late"}):
			with self.assertRaises(frappe.ValidationError):
				monitoring.execute(self.args(**bad))

	# ------------------------------------------------------------ Desk and Excel
	def test_all_five_run_and_export_through_the_desk(self):
		expected = {
			"Opportunity Pipeline Report": (4, ["Create Date", "Opportunity Number", "Customer Name", "Location", "Region", "Marketing", "Opportunity Stage"]),
			"Opportunity Sample Tracking Report": (3, ["Create Date", "Opportunity Number", "Customer Name", "Location", "Region", "Marketing", "Opportunity Stage"]),
			"Opportunity Sample Feedback Report": (3, ["Create Date", "Opportunity Number", "Customer Name", "Location", "Region", "Marketing", "Opportunity Stage"]),
			"Opportunity Sample Invoice Report": (3, ["Create Date", "Opportunity Number", "Customer Name", "Location", "Region", "Marketing", "Invoice Number"]),
			"CRM Sales Process Monitoring": (4, ["Related Opportunity", "Customer", "Region", "Current Stage"]),
			"Opportunity Sample Invoice vs Sales Report": (5, ["Create Date", "Opportunity Number", "Customer Name", "Region", "Sample Invoice Number", "Sample Invoice Date", "Sample Sent Code"]),
		}
		for name, (count, header) in expected.items():
			filters = dict(self.args())
			self.assertEqual(len(fx.run_from_desk(name, filters)["result"]), count, name)
			sheet = fx.export_xlsx(name, filters)
			self.assertEqual(sheet[0][: len(header)], header, name)
			self.assertEqual(len(sheet), count + 1, name)

	# ------------------------------------------------------------ permissions
	def test_user_permissions_hide_other_regions(self):
		user = f"{P.lower()}@example.com"
		if not frappe.db.exists("User", user):
			doc = frappe.get_doc({"doctype": "User", "email": user, "first_name": P, "send_welcome_email": 0})
			doc.append("roles", {"role": "Sales Manager"})
			doc.append("roles", {"role": "Accounts Manager"})
			doc.insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "User Permission", "user": user, "allow": "Territory", "for_value": self.abroad}).insert(ignore_permissions=True)
		frappe.set_user(user)
		try:
			self.assertEqual(set(self.opp_names(self.pipeline_rows())), {self.opp2.name})
			rows = sample_invoice.execute(self.args())[1]
			self.assertEqual({r["opportunity"] for r in rows}, {self.opp2.name})
			rows = versus.execute(self.args())[1]
			self.assertEqual({r["opportunity"] for r in rows}, {self.opp2.name})
			rows, message = monitoring.execute(self.args())[1:3]
			self.assertEqual({r["opportunity"] for r in rows}, {self.opp2.name})
			self.assertIn("You do not have permission to read", message)
			self.assertIn("Delivery Note", message)
		finally:
			frappe.set_user("Administrator")
