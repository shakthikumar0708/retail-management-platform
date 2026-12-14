const dashboardMoney = value => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 2
}).format(Number(value || 0));

function dashboardDate(value) {
  const d = new Date(value);
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
}

function dashboardRange() {
  const period = $("#dashboard-period").value;
  const end = new Date();
  const start = new Date(end);
  const days = { "7": 6, "30": 29, "90": 89, "365": 364 }[period];
  if (days !== undefined) start.setDate(end.getDate() - days);
  return { from: dashboardDate(start), to: dashboardDate(end) };
}

function dashboardEmpty(host, message, className = "empty") {
  host.replaceChildren();
  const p = document.createElement("p");
  p.className = className;
  p.textContent = message;
  host.append(p);
}

function populateDashboardBranches() {
  const select = $("#dashboard-branch");
  const previous = select.value;
  select.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = activeRole === "owner" ? "All my stores" : "All assigned stores";
  select.append(all);
  branches.filter(branch => branch.status === "active").forEach(branch => {
    const option = document.createElement("option");
    option.value = branch.id;
    option.textContent = branch.name + " (" + branch.code + ")";
    select.append(option);
  });
  if (Array.from(select.options).some(option => option.value === previous)) select.value = previous;
}

function populateDashboardProducts() {
  const categorySelect = $("#dashboard-category");
  const productSelect = $("#dashboard-product");
  const oldCategory = categorySelect.value;
  const oldProduct = productSelect.value;
  const categories = [...new Set(products.filter(item => item.active && item.category).map(item => item.category.trim()).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
  categorySelect.replaceChildren(new Option("All categories", ""));
  categories.forEach(category => categorySelect.add(new Option(category, category)));
  if (categories.includes(oldCategory)) categorySelect.value = oldCategory;

  productSelect.replaceChildren(new Option("All products", ""));
  products.filter(item => item.active && (!categorySelect.value || item.category === categorySelect.value))
    .sort((a, b) => a.name.localeCompare(b.name))
    .forEach(product => productSelect.add(new Option(product.name + " · " + product.sku, product.id)));
  if (Array.from(productSelect.options).some(option => option.value === oldProduct)) productSelect.value = oldProduct;
}

function renderDashboardChart(daily) {
  const host = $("#dashboard-chart");
  host.replaceChildren();
  const values = daily || [];
  if (!values.length || values.every(item => Number(item.sales) === 0)) {
    dashboardEmpty(host, "No sales in this period. Completed transactions will appear here.");
    return;
  }
  const max = Math.max(...values.map(item => Number(item.sales)), 1);
  const chart = document.createElement("div");
  chart.className = "sales-bar-chart";
  values.forEach(item => {
    const column = document.createElement("div");
    column.className = "sales-bar-column";
    const value = document.createElement("span");
    value.className = "sales-bar-value";
    value.textContent = Number(item.sales) ? dashboardMoney(item.sales) : "";
    const track = document.createElement("div");
    track.className = "sales-bar-track";
    const bar = document.createElement("div");
    bar.className = "sales-bar";
    bar.style.height = Math.max(3, Number(item.sales) / max * 100) + "%";
    track.append(bar);
    const label = document.createElement("small");
    const date = new Date(item.date + "T00:00:00");
    label.textContent = date.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
    column.title = date.toLocaleDateString("en-IN") + " · " + dashboardMoney(item.sales) + " · " + item.orders + " orders";
    column.append(value, track, label);
    chart.append(column);
  });
  host.append(chart);
}

function renderDashboardMetricBars(selector, items, labelKey, valueKey, metaBuilder) {
  const host = $(selector);
  host.replaceChildren();
  if (!items || !items.length) {
    dashboardEmpty(host, "No sales in this selection.");
    return;
  }
  const max = Math.max(...items.map(item => Number(item[valueKey] || 0)), 1);
  items.slice(0, 10).forEach(item => {
    const row = document.createElement("div");
    row.className = "dashboard-metric-row";
    const head = document.createElement("div");
    head.className = "dashboard-metric-head";
    const label = document.createElement("strong");
    label.textContent = item[labelKey] || "Unspecified";
    const amount = document.createElement("b");
    amount.textContent = dashboardMoney(item[valueKey]);
    head.append(label, amount);
    const meta = document.createElement("small");
    meta.textContent = metaBuilder ? metaBuilder(item) : "";
    const track = document.createElement("div");
    track.className = "branch-performance-track";
    const bar = document.createElement("span");
    bar.style.width = Math.max(2, Number(item[valueKey] || 0) / max * 100) + "%";
    track.append(bar);
    row.append(head, meta, track);
    host.append(row);
  });
}

function renderDashboardBranches(items) {
  renderDashboardMetricBars(
    "#dashboard-branches",
    items,
    "branch_name",
    "sales",
    item => item.orders + " orders"
  );
}

function renderDashboardPayments(items) {
  renderDashboardMetricBars(
    "#dashboard-payments",
    items,
    "method",
    "amount",
    () => "Payment received"
  );
  $("#dashboard-payments").querySelectorAll(".dashboard-metric-head strong").forEach(node => {
    node.textContent = node.textContent.toUpperCase();
  });
}

function renderDashboardRecent(items) {
  const tbody = $("#dashboard-recent");
  tbody.replaceChildren();
  if (!items || !items.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty";
    cell.textContent = "No transactions yet. Your completed sales will appear here.";
    row.append(cell);
    tbody.append(row);
    return;
  }
  items.slice(0, 8).forEach(sale => {
    const row = document.createElement("tr");
    const date = sale.created_at ? new Date(sale.created_at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" }) : "—";
    [sale.invoice_number, sale.branch_name, date, dashboardMoney(sale.grand_total)].forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 3) cell.className = "align-right dashboard-sales-value";
      row.append(cell);
    });
    tbody.append(row);
  });
}

function renderDashboardComparison(comparison) {
  const host = $("#dashboard-sales-change");
  if (!comparison || comparison.sales_change_percent === null) {
    host.textContent = "No sales in previous period to compare";
    host.className = "dashboard-change neutral";
    return;
  }
  const percent = Number(comparison.sales_change_percent);
  const direction = percent > 0 ? "↑ " : percent < 0 ? "↓ " : "";
  host.textContent = direction + Math.abs(percent).toFixed(1) + "% vs previous period";
  host.className = "dashboard-change " + (percent > 0 ? "positive" : percent < 0 ? "negative" : "neutral");
}

async function loadDashboard() {
  if (!activeBusiness || !["owner", "manager"].includes(activeRole)) return;
  const range = dashboardRange();
  const branchId = $("#dashboard-branch").value;
  const category = $("#dashboard-category").value;
  const productId = $("#dashboard-product").value;
  const params = new URLSearchParams({ from_date: range.from, to_date: range.to });
  if (branchId) params.set("branch_id", branchId);
  if (category) params.set("category", category);
  if (productId) params.set("product_id", productId);
  $("#dashboard-sales-caption").textContent = range.from === range.to ? "Today's completed sales" : range.from + " to " + range.to;

  try {
    const salesParams = new URLSearchParams({ from_date: range.from, to_date: range.to });
    if (branchId) salesParams.set("branch_id", branchId);
    const [report, sales, inventory] = await Promise.all([
      api("/businesses/" + activeBusiness.id + "/reports/sales?" + params.toString()),
      api("/businesses/" + activeBusiness.id + "/sales?" + salesParams.toString() + "&limit=8"),
      api("/businesses/" + activeBusiness.id + "/inventory" + (branchId ? "?branch_id=" + encodeURIComponent(branchId) : "")),
    ]);
    $("#dashboard-sales").textContent = dashboardMoney(report.gross_sales);
    $("#dashboard-orders").textContent = String(report.order_count);
    $("#dashboard-average").textContent = dashboardMoney(report.average_order_value);
    renderDashboardComparison(report.comparison);

    const lowStock = inventory.items.filter(item =>
      Number(item.quantity) <= Number(item.reorder_level)
      && (!category || item.product.category === category)
      && (!productId || item.product.id === productId)
    );
    $("#dashboard-low-stock").textContent = String(lowStock.length);
    const lowStockKpi = $("#dashboard-low-stock").closest(".dashboard-kpi");
    lowStockKpi.classList.toggle("kpi-warning", lowStock.length > 0);

    renderDashboardChart(report.daily);
    renderDashboardBranches(report.by_branch);
    renderDashboardMetricBars("#dashboard-categories", report.by_category, "category", "sales", item => item.units_sold + " units · " + item.orders + " orders");
    renderDashboardMetricBars("#dashboard-products", report.by_product, "product_name", "sales", item => item.units_sold + " units · " + item.sku);
    renderDashboardMetricBars("#dashboard-employees", report.by_employee, "employee_name", "sales", item => item.orders + " orders");
    renderDashboardPayments(report.by_payment_method);
    renderDashboardRecent(sales.items);
    showMessage($("#dashboard-message"), "Overview updated just now.", "success");
  } catch (error) {
    showMessage($("#dashboard-message"), error.message, "error");
  }
}

window.initDashboardPage = async function() {
  if (!activeBusiness || !["owner", "manager"].includes(activeRole)) return;
  populateDashboardBranches();
  populateDashboardProducts();
  await loadDashboard();
};

window.refreshDashboardData = loadDashboard;

$("#dashboard-period").addEventListener("change", loadDashboard);
$("#dashboard-branch").addEventListener("change", loadDashboard);
$("#dashboard-category").addEventListener("change", () => {
  const category = $("#dashboard-category").value;
  const productSelect = $("#dashboard-product");
  const previous = productSelect.value;
  productSelect.replaceChildren(new Option("All products", ""));
  products.filter(item => item.active && (!category || item.category === category))
    .sort((a, b) => a.name.localeCompare(b.name))
    .forEach(product => productSelect.add(new Option(product.name + " · " + product.sku, product.id)));
  if (Array.from(productSelect.options).some(option => option.value === previous)) productSelect.value = previous;
  else productSelect.value = "";
  loadDashboard();
});
$("#dashboard-product").addEventListener("change", loadDashboard);
$("#dashboard-refresh").addEventListener("click", loadDashboard);
