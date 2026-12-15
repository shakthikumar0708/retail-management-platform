# RetailOS Prototype

A standalone, responsive front-end prototype for the retail management platform.

## Open it
Open `prototype/index.html` directly in a browser, or serve the repository with any static file server. No build step is required.

## Included demo flows
- Overview dashboard with sample revenue, order, and inventory metrics
- Branch selector (Anna Nagar, Porur, Velachery)
- POS catalogue search/category filter, add-to-cart, editable quantity, GST estimate, and demo checkout
- Demo checkout decrements in-memory stock and adds a transaction
- Product catalogue with search, category filter, and add-product modal
- Inventory view with sample restocking
- Sales report with branch filter and illustrative MoM chart
- Customer/loyalty sample view
- Branch/team hierarchy and master-control hierarchy

## Important limitations
This is a **front-end prototype only**. Data is sample data held in browser memory and resets on refresh. It does not connect to the API or database, authenticate users, enforce tenant/branch permissions, issue GST invoices, collect payments, or provide production reporting. Do not enter real customer, payment, or business-sensitive information.

The existing backend and production frontend are not replaced. This prototype is isolated in its own folder and branch.
