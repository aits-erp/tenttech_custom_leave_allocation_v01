# Quality, Production and CRM reports: DocType and field mapping

Seven Script Reports in the `custom_leave_carry_forward` app, module *custom_leave_carry_forward*
(Desk > search the report name). The client's three workbooks hold **seven** layouts: 1 quality,
1 production, 5 CRM.

Rules for all of them: only submitted documents are read (cancelled never; drafts only where an
*Include Draft* switch exists); header documents are read with `frappe.get_list`, so role permissions
and User Permissions apply; all filters are SQL parameters; Excel/CSV through the standard report
menu (**Menu > Export**).

## 1. Audit result (site `dev.local`, 13 Dec 2026)

| Item | Finding |
|---|---|
| Apps | frappe, erpnext, hrms, india_compliance, ppc_production_control, attendance_device_integration, asset_depreciation_control, custom_leave_carry_forward |
| `ppc_production_control` | Adds MRP planning DocTypes only. No production records, so the standard Work Order / Job Card / Stock Entry are the sources. |
| Existing reports of this app | Stock Summary With Detailed Breakup, WIP Breakup, Monthly Production Quantity and Value, Custom Monthly Attendance Sheet. Untouched. |
| Existing custom fields on Opportunity, Quality Inspection, Delivery Note, Sales Invoice/Order, Quotation | None (only India Compliance GST fields and `Item.custom_procurement_type`). |
| Standard Quality Inspection | `status` is only Accepted / Rejected. It has no "Under Deviation" and no sample in/out time. |
| Standard Opportunity | No Domestic/Export, no marketing person, no sample/dispatch data. `Opportunity Item.item_group` is hidden and filled only by the browser form. |
| Territory master | Only All Territories / India / Rest Of The World (no North/South/East/West). |
| Sales Stage master | ERPNext defaults only (Prospecting ... Negotiation/Review). |
| **Data** | **No Opportunity, Quality Inspection, Batch, Work Order, Job Card, Stock Entry or Delivery Note exists on `dev.local`** (5 Sales Orders / 5 Sales Invoices only). The reports were therefore tested on documents created by the test suite (rolled back). Run them on the live site and review the first results. |

## 2. Custom fields and master data added (and why)

Shipped as fixtures (`fixtures/custom_field.json`, `fixtures/sales_stage.json`, `hooks.py`), applied by `bench migrate`.

| DocType | Field | Type | Why it is needed |
|---|---|---|---|
| Quality Inspection | `custom_sample_in_time`, `custom_sample_out_time` | Time | Excel columns SAMPLE IN / OUT TIME. Nothing equivalent exists. |
| Quality Inspection | `custom_quality_status` | Select: Approved / Not Approved / Under Deviation | "Under Deviation" does not exist in the standard status. When blank, the report derives it (Accepted = Approved, Rejected = Not Approved). |
| Opportunity | `custom_product_identification` | Select: Existing Product / New Development / Project | The "Product" / "Identify" column of the CRM sheet. |
| Delivery Note | `custom_is_sample`, `custom_opportunity` (indexed), `custom_delivery_date` | Check, Link, Date | Marks a sample dispatch, links it to its opportunity, and records the customer delivery date (neither Delivery Note nor Shipment has one). |
| Sales Invoice | `custom_is_sample`, `custom_opportunity` (indexed) | Check, Link | Identifies sample invoices and links them to the opportunity. |
| Sales Order | `custom_opportunity` (indexed) | Link | Orders placed directly, without a quotation, still link to the opportunity. |
| Item | `custom_development_code` (indexed) | Link Item | Commercial item -> the R&D lab / development code it was converted from. This is the only way to link "Development Code" and "Commercial Code". |
| Sales Stage (records) | Open, In Process, Dispatched, Won, Lost, Re-Sample, Close | master data | The stage list in the client's sheet. Inserted if missing, never deleted. |

No new DocTypes. Nothing in ERPNext core is modified.

## 3. Report 1: Daily Quality Card Report (ref. DocType Quality Inspection)

| Excel column | Source |
|---|---|
| SR. NUMBER | running number |
| DATE | `Quality Inspection.report_date` |
| PRODUCT CODE / NAME | `item_code` / `item_name` |
| BATCH NUMBER | `batch_no` |
| QUANTITY (+ UOM) | Quantity of the reference document row, in stock UOM: `child_row_reference` row, else rows of that item, in Stock Entry, Purchase Receipt/Invoice, Delivery Note, Sales Invoice, Subcontracting Receipt. A row holding several batches counts only the inspected batch (Serial and Batch Bundle). Job Card: total completed qty. Blank if the reference has no such row. |
| SAMPLE IN / OUT TIME | `custom_sample_in_time` / `custom_sample_out_time` |
| QUALITY STATUS | `custom_quality_status`, else derived from `status` |

Filters: Company, From/To Date (report date), Product, Batch, Quality Status, Include Draft.

## 4. Report 2: Production ERP Report (ref. DocType Work Order)

Source: submitted **Manufacture** Stock Entries (what was really consumed/produced), plus Work Order and Job Card for dates and status. Planned quantities are never used.
Run = Work Order + finished item + batch (an entry without a Work Order is its own run).

| Excel column | Source |
|---|---|
| PRODUCT CODE / NAME | finished row (`is_finished_item = 1`) |
| BATCH NO. | Serial and Batch Bundle of the finished row, else `batch_no` |
| OUTPUT | `transfer_qty` of finished rows (scrap / by-product not counted) |
| INPUT | `transfer_qty` of consumed rows (source warehouse, not finished, not scrap) of the same entry, converted to the finished item's UOM through UOM Conversion Factor, plus "Material Consumption for Manufacture" entries of the same Work Order. Split by output quantity when an entry has several finished rows or batches. Rows that cannot be converted (e.g. Nos into Kg) are not counted and are named in *Remarks*. |
| START DATE | Work Order `actual_start_date`; else earliest Job Card start; else first entry |
| COMPLETION DATE | Work Order `actual_end_date` when Completed; blank while In Process |
| YIELD % | Output / Input x 100 (blank when there is no input) |

Filters: Company, From/To Date (Manufacture entry posting date), Month + Year (replaces the dates), Finished / Semi Finished Goods (Stock Category Mapping, as in the Stock Summary report), Product, Production Status (Work Order status, or *No Work Order*).
Extra columns: UOM, Work Order, Production Status, Remarks.

## 5. CRM reports (ref. DocType Opportunity, Sales Invoice for D and E)

Common column sources (A to D):

| Excel column | Source |
|---|---|
| Create Date | `Opportunity.transaction_date` |
| Opportunity Number | `Opportunity.name` |
| Customer Name | `customer_name` (filter *Customer*: `opportunity_from = Customer` and `party_name`) |
| Location | `country` = company country -> Domestic, else Export; without country: territory below the company-country territory -> Domestic, else Export; blank if neither is set |
| Region | `territory` (filter includes child territories) |
| Marketing | `opportunity_owner` (full name). The sheet shows a team (West/North) here; ERPNext has no marketing-team field on Opportunity. |
| Opportunity Stage | `sales_stage` |
| Product Category | Item Group of the Opportunity Items, read from the **Item master** |
| Product | `custom_product_identification` |
| Target Date | `expected_closing` |
| Assign To / Activity Assigned To | ToDo (the *Assign To* feature), not cancelled |
| Remarks | CRM Notes of the opportunity |

| Report | Specific columns and sources |
|---|---|
| A. Opportunity Pipeline | as above. Filters: date range, Customer, Region, Marketing Person, Stage, Product Category, Assigned To. |
| B. Sample Tracking | Delivery Notes with `custom_is_sample` and `custom_opportunity`, one row per item: Date Dispatch = `posting_date`; Courier = `transporter_name` + LR No (else linked Shipment carrier + AWB); Development Code = item code; Quantity + UOM = item row; Delivery Date = `custom_delivery_date`. Only dispatched opportunities appear. Filters: date range, Opportunity, Customer, Region, Marketing Person, Development Code, Assigned Person. |
| C. Sample Feedback | Opportunities in stage Won / Lost / Re-Sample, one row per development code (items of sample dispatches and sample invoices). Commercial Code = Items with `custom_development_code` = that code (blank when none: nothing invented). Filters: date range, Opportunity, Customer, Region, Marketing Person, Feedback Status, Development Code. |
| D. Sample Invoice | Submitted Sales Invoices with `custom_is_sample` + `custom_opportunity`, one row per item: Invoice No/Date, Sample Sent Code = item, Quantity + UOM, **Rate KG** = net amount / quantity in kg (UOM Conversion Factor; blank if not convertible), Amount Without Tax = `net_amount`, Amount With Tax = item net amount x invoice grand total / net total. Document currency (Currency column). Filters: Invoice date range, Customer, Opportunity, Region, Invoice Number. |
| E. Sample Invoice vs Sales | Sample rows from D, plus the commercial lines of the same customer on the commercial codes of that sample (dated on or after the sample invoice). Each line is traced Quotation Item -> Sales Order Item (`quotation_item`) -> Sales Invoice Item (`so_detail`) and **only the most advanced document is shown**; each line attaches to one sample row only (the latest sample of that code sent before it). Samples without commercial documents keep a row with an empty right side. Extra columns: Document Type, Currency, Quantity Difference (KG), Rate Difference (same currency only). Filters: Invoice date range, Customer, Opportunity, Region. |

## 6. Gaps and limits to know about

1. **No live data on `dev.local`.** Verified with generated ERPNext documents only; check the first runs on the production site.
2. **Region** needs the client's North/South/East/West territories (and export territories) created under Territory. Only India / Rest Of The World exist today.
3. **Sample dispatch / invoice documents must carry the new fields** (`custom_is_sample`, `custom_opportunity`; the Delivery Note also `custom_delivery_date`). Documents created before this release are not linked and do not appear in B, D, E.
4. **Development -> commercial code link** exists only after R&D fills `Item.custom_development_code` on the commercial item.
5. **Marketing** shows the opportunity owner, not a team name.
6. **Quality Quantity** is the reference document's quantity, blank when the inspection's reference has no matching row. If the client means the sample size, that is `Quality Inspection.sample_size` and can be switched.
7. **Production Input** counts only quantities that convert to the finished item's UOM. Mixed units without a conversion factor are listed in Remarks.
8. Drafts: Quality Inspection offers *Include Draft*; every other report shows submitted documents only (Opportunity is not submittable: all non-cancelled are shown).
9. A restricted user sees an invoice only if the invoice's own Territory/Customer/Company permissions allow it, so sample invoices created by API should carry the customer's territory, as the form does.
10. Rate comparison in E is shown only when sample and commercial documents share a currency.

## 7. Deployment

```bash
cd ~/frappe-bench
bench --site <site> backup
bench --site <site> migrate          # syncs reports, custom fields, Sales Stage records
bench --site <site> clear-cache
bench restart                        # production only (supervisor)
```

Then: create the Territory tree, set `custom_development_code` on commercial items, and create
sample Delivery Notes / Invoices with *Is Sample* ticked and the Opportunity selected.

Tests (never run `bench run-tests` without `--app`):

```bash
bench --site <development-site> run-tests --app custom_leave_carry_forward
```
