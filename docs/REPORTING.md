# Reporting rules and dashboard specification

## Filters

- Business and permitted branch (all branches for owner, assigned branches for manager).
- Date range: today, yesterday, this week, this month, last month, year, custom.
- Product name, product ID, SKU, barcode, category and brand.
- Cashier/employee, customer name/mobile/customer ID, invoice/order number.
- Channel (POS or online), order status, payment method and refund status.
- Supplier and purchase date for procurement reports.

## KPIs

Gross sales, discounts, taxes, refunds/returns, net sales, completed orders, units, average order value, cost of goods sold, gross profit, expenses/net profit (after expense module exists), inventory valuation, low-stock count and payment settlement totals.

Define formulas in one shared reporting service. Example convention:
- Gross merchandise value = sum of sale line price × quantity before discounts and returns.
- Net sales = completed sale totals less accepted refunds/returns; state clearly whether taxes are included.
- Gross profit = net sales excluding collected tax less cost of goods sold.
- Cancelled/draft sales are excluded from realized sales.
- A return is represented by a return/refund record linked to original sale, not by erasing the original invoice.

Confirm final accounting definitions with the business/accountant before tax filings.

## Historical correctness

Every sale line stores snapshots: product name, SKU, quantity, unit price, discount, tax rate and amount, cost, and branch. Never calculate last year's sales using today's catalogue price or current stock. Record timezone-aware event times and currency.

## Date comparisons

- Current period vs immediately preceding equal-length period.
- Month-to-date vs equivalent elapsed days in previous month by default.
- Year-to-date vs equivalent elapsed dates in prior year.
- When the prior period is zero, display “N/A” rather than divide by zero.
- Calculate date boundaries in the business timezone (default Asia/Kolkata), then query timestamps consistently.
- Make inclusive/exclusive boundary behavior explicit; recommended [start, end) ranges.

## Performance and access

Enforce tenant/branch permissions server-side. Apply filters in SQL, pagination, sensible date-range limits and indexes. Do not send a full transaction history to the browser for client-side filtering. Export CSV/XLSX/PDF only after applying the same permission rules. Log exports of sensitive customer-level reports.
