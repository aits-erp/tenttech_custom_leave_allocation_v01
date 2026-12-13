# Report Enhancement Project – Results

Branch: `feat/report-enhancements` (safety tag before any change: `pre-enhancement-20261213`).
Everything was built and tested on **dev.local** (never on the live site). No DocType, field, fixture
or existing data was changed. No new index was created.

## 1. Reports delivered

| # | Report | Status |
|---|--------|--------|
| A | Daily Quality Card Report | enhanced, tested |
| B | Production ERP Report | enhanced, tested |
| C | Opportunity Pipeline Report | enhanced, tested |
| D | Opportunity Sample Tracking Report | enhanced, tested |
| E | Opportunity Sample Feedback Report | enhanced, tested |
| F | Opportunity Sample Invoice Report | enhanced, tested |
| G | Opportunity Sample Invoice vs Sales Report | enhanced, tested |
| H | CRM Sales Process Monitoring (new) | created, tested |

"Tested" = run against real ERPNext documents created by the test suites (Opportunity, Quotation, Sales
Order, Delivery Note, Sales Invoice, Stock Entry, Work Order, Quality Inspection, Material Request,
ToDo, Employee) and run through the Desk report API and the Excel export. All fixtures are rolled back.
A comparison with the client's own Excel files was **not** possible from this environment (see section 9).

## 2. Modified / new files

Shared: `report_utils.py` (summary helpers `card`, `percent`, `sum_by`, `split_card`, `today`),
`crm_data.py` (`modified` added to the Opportunity fields read).

Per report (`.py` + `.js`, same folder pattern `custom_leave_carry_forward/report/<name>/`):
`daily_quality_card_report`, `production_erp_report`, `opportunity_pipeline_report`,
`opportunity_sample_tracking_report`, `opportunity_sample_feedback_report`,
`opportunity_sample_invoice_report`, `opportunity_sample_invoice_vs_sales_report`.
New: `crm_sales_process_monitoring/` (`.py`, `.js`, `.json`, `__init__.py`).
Tests: `tests/test_quality_production_reports.py`, `tests/test_crm_reports.py`,
`tests/benchmark_reports.py` (new, measurement tool; always rolls back).

Existing columns, their labels, order and calculations are unchanged; new columns were inserted
next to related ones. The only structural change to the return value is that `execute` now also returns
`message`, `chart` and `report_summary`.

## 3. Filters

| Report | Existing filters kept | New filters |
|---|---|---|
| A Quality | company, dates, item, batch, status … | Product Name (partial match, bound parameter) |
| B Production | company, dates, month, category, item, status | Year (alone = whole year), Batch No., Work Order |
| C Pipeline | company, dates, customer, region, marketing, stage, category, assigned | Status, Target Date From/To, Open Only, Overdue Only |
| D Tracking | company, dates, opportunity, customer, region, marketing, dev. code, assigned | Dispatch Date From/To, Dispatch Status, Delayed After (days, default 7) |
| E Feedback | …, feedback status, dev. code | Status "Pending", Commercial Code |
| F Sample Invoice | company, dates, customer, opportunity, region, invoice | Sample Sent Code, Marketing Person |
| G Invoice vs Sales | company, dates, customer, opportunity, region | Marketing Person, Sample Sent Code, Conversion Status, Sales Document Type |
| H Monitoring | – | company, dates, opportunity, customer, region, marketing, assigned, Current Stage, Delay Status |

Invalid values for Select-type filters raise a validation error instead of being ignored.

## 4. Summary cards

* A: Total Inspections, Approved, Not Approved, Under Deviation, Approval % (inspections), Inspected /
  Approved / Not Approved / Under Deviation quantity **per UOM**, Approval % (quantity).
* B: Production Runs, Completed Runs, Runs Still In Progress, Runs Without Input, and per UOM: Input,
  Output, Scrap, Process Loss, Yield %.
* C: Total, Open, Overdue, Open Without Target Date, Won/Converted, Lost, Conversion %, Overdue % of Open.
* D: Dispatches, Delivered, In Transit, Delayed, Delivered %, Opportunities Without Dispatch, Sample Qty per UOM.
* E: Sampled Opportunities, Won, Lost, Re-Sample, Pending Feedback, Won %, Lost %, Codes Without Commercial Code.
* F: Invoices, Opportunities, Sample Codes, Quantity (Kg), Amount Without Tax / Tax / With Tax **per currency**.
* G: Samples Sent, Converted, Not Converted, Conversion %, Quoted Only, Ordered Not Invoiced, Invoiced,
  Commercial Quantity (Kg), Commercial Amount per currency.
* H: Total, Overdue, On Track, No Date Set, Completed, Closed (Lost), Overdue %, and one card per stage.

Quantities of different UOMs and amounts of different currencies are never added together.
Cards are computed from the same rows as the table, so they always agree with it.

## 5. Calculations

* **Approval %** = approved / total (inspections, and separately quantity). 0 when nothing inspected.
* **Production** (unchanged): Output = finished rows of Manufacture entries; Input = consumed rows
  converted to the finished item's UOM; Yield % = Output / Input × 100 (blank without input).
  New: **Scrap** = scrap rows (`is_scrap_item`) of the same entries; **Process Loss** = Input − Output − Scrap
  (blank without input). Entries are shared out between several finished rows by output quantity.
* **Overdue (C)**: Opportunity still open (status not Converted/Lost/Closed **and** stage not Won/Lost),
  target date (`expected_closing`) before today → Days Overdue = today − target date.
* **Dispatch status (D)**: *Delivered* = Delivery Date recorded and ≤ today; *Delayed* = no such date and
  dispatch older than the threshold; otherwise *In Transit*. A future Delivery Date is not a delivery.
* **Feedback (E)**: Pending = a sample was dispatched/invoiced but the stage is not Won/Lost/Re-Sample.
  Feedback Date = the Opportunity's last-modified date (ERPNext keeps no history for Opportunity,
  `track_changes = 0`; the column is labelled "Last Updated" so it is not misread).
* **Tax Amount (F)** = Amount With Tax − Amount Without Tax (item net amount grossed up by the invoice's
  own grand total / net total ratio).
* **Conversion status (G)**: most advanced commercial document of the sample's commercial code
  (Quotation → Quoted, Sales Order → Ordered, Sales Invoice → Invoiced, none → Not Converted).
  Each commercial line is attached to one sample only (latest sample sent before it), no duplicates.
  Rate Difference % = (commercial rate − sample rate) / sample rate × 100.

## 6. Report H – field / document mapping (nothing invented)

| Stage | Evidence read from ERPNext |
|---|---|
| 1 Opportunity Generation | Opportunity exists |
| 2 R&D Evaluation and Sample Request | submitted sample Delivery Note (`custom_is_sample`, `custom_opportunity`) or sample Sales Invoice |
| 3 Customer Trial and Feedback | that sample has `custom_delivery_date` ≤ today |
| 4 Opportunity Status Update | sales stage Won / Lost / Re-Sample, or Opportunity status Converted / Lost / Closed |
| 5 Quotation and Price Approval | Quotation (`opportunity`); a **Draft** quotation shows "approval / submit pending" |
| 6 Sales Order Creation | submitted Sales Order whose items point to that Quotation (`prevdoc_docname`) |
| 7 Order Planning and Stock Check | submitted Work Order (`sales_order`) or Material Request item (`sales_order`) |
| 8 Dispatch and Delivery | submitted non-sample Delivery Note item (`against_sales_order`); Completed when all orders have `per_delivered` ≥ 100 |

Current Stage = highest stage with evidence (a Lost Opportunity without an order stops at stage 4).
Assigned Person = ToDo assignees. Responsible Department = Department of the assignee's active Employee
(`user_id`); blank if none. Next Follow-up = earliest due date of an **Open** ToDo of the Opportunity.
Last Updated = latest `modified` of the Opportunity and its linked documents. Delay: Overdue when the
follow-up date has passed (or, before the Sales Order stage, the target date has passed); On Track when a
date exists and is not past; No Date Set when neither exists; Completed; Closed (Lost).
If the user cannot read Delivery Note / Work Order / Material Request etc., those sources are skipped and
named in the report message rather than raising an error or guessing.

## 7. Test results (dev.local, real ERPNext documents)

| Suite | Tests | Result |
|---|---|---|
| `test_quality_production_reports` (A, B) | 16 | OK |
| `test_crm_reports` (C–H) | 17 | OK |

Covered per report: columns, every filter (old and new), calculations and totals, several dates /
customers / products, cancelled and draft documents ignored, NULL / missing optional values (no
quantity, no delivery date, no follow-up, no commercial code, unconvertible UOM → reported in Remarks),
empty-state message, summary cards against hand-computed numbers, Desk API run, **Excel export**
(row count + header), and a **non-admin user with a Territory User Permission** (only that region's
Opportunities appear; H names the sources the user cannot read).
Bugs found by the tests and fixed: wrong expected values in my own tests (kept the report's correct
output), a syntax slip from a comment inside an expression, and permission-denied crash in report H.

Known, pre-existing and **not** caused by this work: `tests/test_category_summary.py` imports a module
(`api`) that no longer exists on `main`, and `tests/test_stock_summary.py` fails with a FiscalYearError
for dates outside the demo company's fiscal years. Both belong to the Stock Summary report, were not
touched, and make `bench run-tests --app custom_leave_carry_forward` stop before reaching the new tests;
run the modules explicitly as above.

## 8. Performance (dev.local, generated dataset rolled back afterwards)

Dataset scale 1: 300 Opportunities, 150 Quality Inspections, 120 Delivery Notes, 130 Sales Invoices,
106 Stock Entries. Scale 3 = three times that.

| Report | Before: rows / s / queries | After scale 1: rows / s / queries | After scale 3: rows / s / queries |
|---|---|---|---|
| A Daily Quality Card | 150 / 0.02 / 6 | 150 / 0.02 / 6 | 450 / 0.04 / 6 |
| B Production ERP | 40 / 0.05 / 41 | 40 / 0.06 / 41 | 120 / 0.07 / 41 |
| C Pipeline | 300 / 0.05 / 18 | 300 / 0.05 / 18 | 900 / 0.12 / 18 |
| D Tracking | 120 / 0.06 / 29 | 120 / 0.07 / 29 | 360 / 0.15 / 29 |
| E Feedback | 129 / 0.05 / 19 | 129 / 0.06 / 19 | 385 / 0.15 / 19 |
| F Sample Invoice | 120 / 0.03 / 14 | 120 / 0.04 / 14 | 360 / 0.08 / 14 |
| G Invoice vs Sales | 120 / 0.05 / 19 | 120 / 0.05 / 19 | 380 / 0.12 / 19 |
| H Monitoring | (new) | 300 / 0.13 / 50 | 900 / 0.25 / 50 |

* The number of SQL queries is **constant** when the data triples → no N+1 anywhere; every child table is
  read with one `IN (…)` query per 1000 parents.
* Run time grows about linearly and stays below 0.3 s for 900 Opportunities. The enhancements (cards,
  status columns, charts) add about 0–0.01 s.
* Production's 41 queries are fixed overhead (UOM conversion lookups, item-group mapping, Work Order /
  Job Card / bundle reads), independent of the number of runs.
* Index check on dev.local: already indexed – ToDo(reference), Delivery Note / Sales Invoice
  `custom_opportunity`, Sales Order Item `prevdoc_docname`, Delivery Note Item `against_sales_order`,
  Stock Entry `work_order`, Item `custom_development_code`. **Not indexed** (optional, only worth it on
  very large live tables; not applied because they touch ERPNext's own tables):
  `tabQuotation.opportunity`, `tabWork Order.sales_order`, `tabMaterial Request Item.sales_order`,
  `tabOpportunity.transaction_date`. Measure on the live data volume first.

## 9. Missing fields / relationships (and minimal proposals – not implemented)

1. **No Opportunity history** (`track_changes = 0`): "feedback date", "stage changed on" and a true
   "last activity" cannot be known. Used: last-modified date, labelled as such.
   Proposal: enable *Track Changes* on Opportunity (one checkbox, only affects future changes).
2. **No Next Contact / Follow-up date on Opportunity** in this ERPNext version. Used: the due date of the
   open ToDo. Proposal: ask users to set the ToDo due date when assigning.
3. **Delivery Date** (`custom_delivery_date`) is treated as "reached the customer" when ≤ today; the
   field does not say whether it is planned or actual. Confirm with the client.
4. **Stage ↔ department** is not defined in ERPNext. Department comes from the assignee's Employee
   record. Proposal if a fixed owner per stage is wanted: a small Sales Stage → Department mapping.
5. **Price approval** has no workflow in the site. A Draft quotation is shown as "approval / submit
   pending". If a Workflow is added later, report H can read its state.
6. **Order planning / stock check** has no single document; Work Order or Material Request is used.
   A Pick List or Production Plan can be added to the evidence if the client uses them.
7. The Excel files supplied by the client could not be compared line by line here; please run the
   reports for one period on the live copy and compare the totals.

## 10. Deployment (Frappe Cloud bench tracking `main`)

1. Review and merge the pull request of `feat/report-enhancements` into `main` (merge is done by you).
2. Frappe Cloud → bench → **Update available** → deploy.
3. After the deploy, **migrate** the site (Frappe Cloud does this on deploy). Impact of the migrate: it
   syncs the standard Report records – it registers the new "CRM Sales Process Monitoring" report and
   refreshes the other report JSON. No DocType, custom field, fixture or data in this branch changes.
   (If the earlier CRM branch is not yet on `main`, its Custom Field / Sales Stage fixtures are applied
   by the same migrate; they only add fields and stages.)
4. Smoke test on live: open each report with a 1-month range, check the cards against the table, export
   to Excel once.

## 11. Rollback

* Before deploy nothing on live changes. After deploy, to go back: on Frappe Cloud choose the previous
  deploy (or deploy the commit before the merge), or `git revert` the merge commit on `main`.
* The pre-project state of the app is saved as tag `pre-enhancement-20261213` and as the archive
  `/home/frappe/backups/custom_leave_carry_forward_pre_enhancement_20261213.tar.gz` (WSL).
* Rolling back code needs no data restore: reports are read-only and no data or schema was changed.
  After a rollback run migrate once so the report JSON of the old version is synced (the new report H
  stays registered but becomes unusable if its code is removed; it can be deleted from the Report list).

## 12. Existing functionality preserved

* Original columns, labels, order and values of all seven reports are unchanged (existing tests that
  asserted them still pass); new columns were added, none removed.
* Existing filters and defaults work as before; new filters are optional.
* Report permissions are unchanged (`get_list`, User Permissions and roles still apply).
* No existing report was deleted or renamed; no DocType or field was changed; no production data touched.
