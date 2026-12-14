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
  if (period === "7") start.setDate(end.getDate() - 6);
  else if (period === "30") start.setDate(end.getDate() - 29);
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
  if (!select) return;
  const previous = select.value;
  select.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = activeRole === "owner" ? "All my branches" : "All assigned branches";
  select.append(all);
  branches.filter(branch => branch.status === "active").forEach(branch => {
    const option = document.createElement("option");
    option.value = branch.id;
    option.textContent = branch.name + " (" + branch.code + ")";
    select.append(option);
  });
  if (Array.from(select.options).some(option => option.value === previous)) select.value = previous;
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

function renderDashboardBranches(items) {
  const host = $("#dashboard-branches");
  host.replaceChildren();
  if (!items || !items.length) {
    dashboardEmpty(host, "Branch sales will appear here after your first transaction.");
    return;
  }
  const max = Math.max(...items.map(item => Number(item.sales)), 1);
  items.forEach(item => {
    const row = document.createElement("div");
    row.className = "branch-performance";
    const top = document.createElement("div");
    top.className = "branch-performance-top";
    const name = document.createElement("strong");
    name.textContent = item.branch_name;
    const sales = document.createElement("b");
    sales.textContent = dashboardMoney(item.sales);
    top.append(name, sales);
    const meta = document.createElement("small");
    meta.textContent = item.orders + " orders";
    const track = document.createElement("div");
    track.className = "branch-performance-track";
    const bar = document.createElement("span");
    bar.style.width = Math.max(2, Number(item.sales) / max * 100) + "%";
    track.append(bar);
    row.append(top, meta, track);
    host.append(row);
  });
}

function renderDashboardPayments(items) {
  const host = $("#dashboard-payments");
  host.replaceChildren();
  if (!items || !items.length) {
    dashboardEmpty(host, "Payment totals will appear after your first sale.");
    return;
  }
  const max = Math.max(...items.map(item => Number(item.amount)), 1);
  items.forEach(item => {
    const row = document.createElement("div");
    row.className = "payment-performance";
    const line = document.createElement("div");
    line.className = "payment-performance-line";
    const method = document.createElement("strong");
    method.textContent = item.method.toUpperCase();
    const amount = document.createElement("b");
    amount.textContent = dashboardMoney(item.amount);
    line.append(method, amount);
    const track = document.createElement("div");
    track.className = "branch-performance-track";
    const bar = document.createElement("span");
    bar.style.width = Math.max(2, Number(item.amount) / max * 100) + "%";
    track.append(bar);
    row.append(line, track);
    host.append(row);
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

async function loadDashboard() {
  if (!activeBusiness || !["owner", "manager"].includes(activeRole)) return;
  const range = dashboardRange();
  const branchId = $("#dashboard-branch").value;
  const params = new URLSearchParams({ from_date: range.from, to_date: range.to });
  if (branchId) params.set("branch_id", branchId);
  $("#dashboard-sales-caption").textContent = range.from === range.to ? "Today's completed sales" : range.from + " to " + range.to;

  try {
    const [report, sales, inventory] = await Promise.all([
      api("/businesses/" + activeBusiness.id + "/reports/sales?" + params.toString()),
      api("/businesses/" + activeBusiness.id + "/sales?" + params.toString() + "&limit=8"),
      api("/businesses/" + activeBusiness.id + "/inventory" + (branchId ? "?branch_id=" + encodeURIComponent(branchId) : "")),
    ]);
    $("#dashboard-sales").textContent = dashboardMoney(report.gross_sales);
    $("#dashboard-orders").textContent = String(report.order_count);
    $("#dashboard-average").textContent = dashboardMoney(report.average_order_value);
    const lowStock = inventory.items.filter(item => Number(item.quantity) <= Number(item.reorder_level));
    $("#dashboard-low-stock").textContent = String(lowStock.length);
    renderDashboardChart(report.daily);
    renderDashboardBranches(report.by_branch);
    renderDashboardPayments(report.by_payment_method);
    renderDashboardRecent(sales.items);
    const lowStockKpi = $("#dashboard-low-stock").closest(".dashboard-kpi");
    lowStockKpi.classList.toggle("kpi-warning", lowStock.length > 0);
    showMessage($("#dashboard-message"), "Overview updated just now.", "success");
  } catch (error) {
    showMessage($("#dashboard-message"), error.message, "error");
  }
}

window.initDashboardPage = async function() {
  if (!activeBusiness || !["owner", "manager"].includes(activeRole)) return;
  populateDashboardBranches();
  await loadDashboard();
};

window.refreshDashboardData = loadDashboard;

$("#dashboard-period").addEventListener("change", loadDashboard);
$("#dashboard-branch").addEventListener("change", loadDashboard);
$("#dashboard-refresh").addEventListener("click", loadDashboard);
