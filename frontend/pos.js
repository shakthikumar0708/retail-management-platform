let posInventory = [];
let posCart = new Map();
let posCheckoutKey = null;
let posLastSale = null;

const rupees = value => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(Number(value || 0));
const posRound = value => Math.round((Number(value) + Number.EPSILON) * 100) / 100;
const posToday = () => {
  const d = new Date();
  return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
};
const posMessage = (selector, message, kind = "info") => {
  const node = $(selector);
  if (node) showMessage(node, message, kind);
};

function populateBranchFilters() {
  const branchSelects = ["#pos-branch", "#sales-branch", "#report-branch"];
  branchSelects.forEach(selector => {
    const select = $(selector);
    if (!select) return;
    const previous = select.value;
    select.replaceChildren();
    if (selector !== "#pos-branch") {
      const all = document.createElement("option");
      all.value = "";
      all.textContent = "All accessible branches";
      select.append(all);
    }
    branches.filter(branch => branch.status === "active").forEach(branch => {
      const option = document.createElement("option");
      option.value = branch.id;
      option.textContent = branch.name + " (" + branch.code + ")";
      select.append(option);
    });
    if (Array.from(select.options).some(option => option.value === previous)) select.value = previous;
  });
}

async function loadPosStock() {
  if (!activeBusiness) return;
  const branchId = $("#pos-branch").value;
  if (!branchId) {
    posInventory = [];
    renderPosProducts();
    updatePosCart();
    return;
  }
  try {
    const result = await api("/businesses/" + activeBusiness.id + "/inventory?branch_id=" + encodeURIComponent(branchId));
    posInventory = result.items;
    renderPosProducts();
    updatePosCart();
  } catch (error) {
    posMessage("#pos-message", error.message, "error");
  }
}

function posStockFor(productId) {
  const row = posInventory.find(item => item.product.id === productId);
  return row ? Number(row.quantity) : 0;
}

function renderPosProducts() {
  const host = $("#pos-product-list");
  if (!host) return;
  host.replaceChildren();
  const term = ($("#pos-product-search").value || "").trim().toLowerCase();
  const availableProducts = products.filter(product =>
    product.active && (!term || [product.name, product.sku, product.barcode || ""].some(value => value.toLowerCase().includes(term)))
  );
  if (!availableProducts.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No matching active products. Add products in the Products section.";
    host.append(empty);
    return;
  }
  availableProducts.forEach(product => {
    const stock = posStockFor(product.id);
    const card = document.createElement("article");
    card.className = "pos-product";
    const name = document.createElement("strong");
    name.textContent = product.name;
    const sku = document.createElement("small");
    sku.textContent = "SKU " + product.sku;
    const price = document.createElement("b");
    price.textContent = rupees(product.unit_price);
    const stockText = document.createElement("span");
    stockText.className = stock > 0 ? "stock-ok" : "stock-zero";
    stockText.textContent = "Available: " + stock;
    const add = document.createElement("button");
    add.type = "button";
    add.className = "secondary";
    add.textContent = "Add to bill";
    add.disabled = stock <= 0 || !["owner", "manager", "cashier"].includes(activeRole);
    add.addEventListener("click", () => addPosProduct(product));
    card.append(name, sku, price, stockText, add);
    host.append(card);
  });
}

function addPosProduct(product) {
  const currentQty = posCart.get(product.id) || 0;
  const available = posStockFor(product.id);
  if (currentQty + 1 > available) {
    posMessage("#pos-message", "There is not enough stock for " + product.name + ".", "error");
    return;
  }
  posCart.set(product.id, currentQty + 1);
  posCheckoutKey = null;
  renderPosProducts();
  updatePosCart();
  posMessage("#pos-message", "");
}

function currentPosTotals() {
  let subtotal = 0;
  let tax = 0;
  for (const [productId, quantity] of posCart.entries()) {
    const product = products.find(item => item.id === productId);
    if (!product) continue;
    const lineSubtotal = posRound(Number(product.unit_price) * quantity);
    const lineTax = posRound(lineSubtotal * Number(product.tax_rate || 0) / 100);
    subtotal = posRound(subtotal + lineSubtotal);
    tax = posRound(tax + lineTax);
  }
  return { subtotal, tax, total: posRound(subtotal + tax) };
}

function updatePosCart() {
  const tbody = $("#pos-cart-rows");
  if (!tbody) return;
  tbody.replaceChildren();
  const lines = Array.from(posCart.entries());
  $("#pos-cart-count").textContent = lines.reduce((sum, [, quantity]) => sum + quantity, 0) + " units";
  if (!lines.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.className = "empty";
    cell.textContent = "Add a product to begin.";
    row.append(cell);
    tbody.append(row);
  } else {
    lines.forEach(([productId, quantity]) => {
      const product = products.find(item => item.id === productId);
      if (!product) return;
      const row = document.createElement("tr");
      const name = document.createElement("td");
      name.textContent = product.name;
      const price = document.createElement("td");
      price.textContent = rupees(product.unit_price);
      const qtyCell = document.createElement("td");
      const qty = document.createElement("input");
      qty.type = "number";
      qty.min = "0.001";
      qty.step = "0.001";
      qty.max = String(posStockFor(productId));
      qty.value = String(quantity);
      qty.className = "cart-quantity";
      qty.setAttribute("aria-label", "Quantity for " + product.name);
      qty.addEventListener("change", () => {
        const next = Number(qty.value);
        if (!Number.isFinite(next) || next <= 0) {
          posCart.delete(productId);
        } else if (next > posStockFor(productId)) {
          qty.value = String(quantity);
          posMessage("#pos-message", "Only " + posStockFor(productId) + " units are available.", "error");
          return;
        } else {
          posCart.set(productId, next);
        }
        posCheckoutKey = null;
        renderPosProducts();
        updatePosCart();
      });
      qtyCell.append(qty);
      const total = document.createElement("td");
      total.textContent = rupees(posRound(posRound(Number(product.unit_price) * quantity) + posRound(posRound(Number(product.unit_price) * quantity) * Number(product.tax_rate || 0) / 100)));
      const action = document.createElement("td");
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "remove-item";
      remove.textContent = "Remove";
      remove.addEventListener("click", () => {
        posCart.delete(productId);
        posCheckoutKey = null;
        renderPosProducts();
        updatePosCart();
      });
      action.append(remove);
      row.append(name, price, qtyCell, total, action);
      tbody.append(row);
    });
  }
  const totals = currentPosTotals();
  $("#pos-subtotal").textContent = rupees(totals.subtotal);
  $("#pos-tax").textContent = rupees(totals.tax);
  $("#pos-grand-total").textContent = rupees(totals.total);
  $("#pos-payment-amount").value = totals.total.toFixed(2);
  const valid = lines.length > 0 && lines.every(([id, qty]) => qty > 0 && qty <= posStockFor(id));
  $("#pos-checkout").disabled = !valid || totals.total <= 0 || !["owner", "manager", "cashier"].includes(activeRole);
}

function newPosIdempotencyKey() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") return window.crypto.randomUUID();
  const bytes = new Uint8Array(16);
  window.crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, value => value.toString(16).padStart(2, "0")).join("");
  return hex.slice(0, 8) + "-" + hex.slice(8, 12) + "-" + hex.slice(12, 16) + "-" + hex.slice(16, 20) + "-" + hex.slice(20);
}

async function completePosSale() {
  if (!activeBusiness || !posCart.size) return;
  const totals = currentPosTotals();
  const paymentAmount = Number($("#pos-payment-amount").value);
  if (posRound(paymentAmount) !== totals.total) {
    posMessage("#pos-message", "Payment amount must match the amount to pay.", "error");
    return;
  }
  const branchId = $("#pos-branch").value;
  const payload = {
    branch_id: branchId,
    idempotency_key: posCheckoutKey || newPosIdempotencyKey(),
    items: Array.from(posCart.entries()).map(([product_id, quantity]) => ({ product_id, quantity: Number(quantity.toFixed(3)) })),
    payments: [{
      method: $("#pos-payment-method").value,
      amount: totals.total.toFixed(2),
      ...(($("#pos-payment-reference").value || "").trim() ? { reference: $("#pos-payment-reference").value.trim() } : {})
    }],
    ...(($("#pos-customer-name").value || "").trim() ? { customer_name: $("#pos-customer-name").value.trim() } : {}),
    ...(($("#pos-customer-mobile").value || "").trim() ? { customer_mobile: $("#pos-customer-mobile").value.trim() } : {})
  };
  posCheckoutKey = payload.idempotency_key;
  const button = $("#pos-checkout");
  button.disabled = true;
  button.textContent = "Saving sale…";
  try {
    const sale = await api("/businesses/" + activeBusiness.id + "/sales", { method: "POST", body: JSON.stringify(payload) });
    posLastSale = sale;
    renderReceipt(sale);
    posCart.clear();
    posCheckoutKey = null;
    $("#pos-customer-name").value = "";
    $("#pos-customer-mobile").value = "";
    $("#pos-payment-reference").value = "";
    $("#pos-payment-method").value = "cash";
    updatePosCart();
    await Promise.all([loadPosStock(), loadInventory(), loadSalesHistory(), loadSalesReport()]);
    posMessage("#pos-message", "Sale completed. Invoice " + sale.invoice_number + " was saved.", "success");
  } catch (error) {
    posMessage("#pos-message", error.message, "error");
    await loadPosStock();
  } finally {
    button.textContent = "Complete sale";
    updatePosCart();
  }
}

function renderReceipt(sale) {
  const receipt = $("#pos-receipt");
  const details = $("#pos-receipt-details");
  details.replaceChildren();
  const heading = document.createElement("div");
  heading.className = "receipt-meta";
  heading.textContent = sale.invoice_number + " · " + new Date(sale.created_at).toLocaleString("en-IN") + " · " + sale.branch_name;
  const customer = document.createElement("p");
  customer.textContent = sale.customer_name ? "Customer: " + sale.customer_name + (sale.customer_mobile ? " · " + sale.customer_mobile : "") : "Walk-in customer";
  const table = document.createElement("table");
  const header = document.createElement("thead");
  const headerRow = document.createElement("tr");
  ["Item", "Qty", "Price", "Tax", "Total"].forEach(label => {
    const cell = document.createElement("th"); cell.textContent = label; headerRow.append(cell);
  });
  header.append(headerRow);
  const body = document.createElement("tbody");
  sale.items.forEach(item => {
    const row = document.createElement("tr");
    [item.product_name, item.quantity, rupees(item.unit_price), rupees(item.tax_amount), rupees(item.line_total)].forEach(value => {
      const cell = document.createElement("td"); cell.textContent = value; row.append(cell);
    });
    body.append(row);
  });
  table.append(header, body);
  const totals = document.createElement("div");
  totals.className = "receipt-totals";
  [
    ["Subtotal", rupees(sale.subtotal)],
    ["Tax", rupees(sale.tax_total)],
    ["Paid", rupees(sale.grand_total)]
  ].forEach(([label, value]) => {
    const line = document.createElement("p");
    const left = document.createElement("span"); left.textContent = label;
    const right = document.createElement("strong"); right.textContent = value;
    line.append(left, right); totals.append(line);
  });
  const payment = document.createElement("p");
  payment.className = "receipt-payment";
  payment.textContent = "Payment: " + sale.payments.map(p => p.method.toUpperCase() + " " + rupees(p.amount)).join(" · ");
  details.append(heading, customer, table, totals, payment);
  receipt.classList.remove("hidden");
  receipt.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadSalesHistory() {
  if (!activeBusiness) return;
  const tbody = $("#sales-history-rows");
  if (!tbody) return;
  const params = new URLSearchParams();
  if ($("#sales-from").value) params.set("from_date", $("#sales-from").value);
  if ($("#sales-to").value) params.set("to_date", $("#sales-to").value);
  if ($("#sales-branch").value) params.set("branch_id", $("#sales-branch").value);
  if ($("#sales-search").value.trim()) params.set("search", $("#sales-search").value.trim());
  params.set("limit", "100");
  try {
    const result = await api("/businesses/" + activeBusiness.id + "/sales?" + params.toString());
    tbody.replaceChildren();
    if (!result.items.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td"); cell.colSpan = 7; cell.className = "empty";
      cell.textContent = "No completed sales found for these filters.";
      row.append(cell); tbody.append(row);
      return;
    }
    result.items.forEach(sale => {
      const row = document.createElement("tr");
      const dateText = sale.created_at ? new Date(sale.created_at).toLocaleString("en-IN") : "";
      [sale.invoice_number, dateText, sale.branch_name, sale.customer_name || "Walk-in", rupees(sale.grand_total), sale.status.toUpperCase()].forEach(value => {
        const cell = document.createElement("td"); cell.textContent = value; row.append(cell);
      });
      const actionCell = document.createElement("td");
      const open = document.createElement("button");
      open.type = "button"; open.className = "secondary"; open.textContent = "View receipt";
      open.addEventListener("click", () => openSaleReceipt(sale.id));
      actionCell.append(open); row.append(actionCell); tbody.append(row);
    });
    posMessage("#sales-history-message", "Showing " + result.items.length + " sale(s).", "success");
  } catch (error) {
    posMessage("#sales-history-message", error.message, "error");
  }
}

async function openSaleReceipt(saleId) {
  try {
    const sale = await api("/businesses/" + activeBusiness.id + "/sales/" + saleId);
    posLastSale = sale;
    renderReceipt(sale);
    location.hash = "#pos";
  } catch (error) {
    posMessage("#sales-history-message", error.message, "error");
  }
}

function setReportRows(selector, headers, rows) {
  const tbody = $(selector);
  tbody.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td"); td.colSpan = headers.length; td.className = "empty"; td.textContent = "No sales in this period.";
    tr.append(td); tbody.append(tr); return;
  }
  rows.forEach(rowValues => {
    const tr = document.createElement("tr");
    rowValues.forEach(value => { const td = document.createElement("td"); td.textContent = value; tr.append(td); });
    tbody.append(tr);
  });
}

async function loadSalesReport() {
  if (!activeBusiness) return;
  const params = new URLSearchParams();
  if ($("#report-from").value) params.set("from_date", $("#report-from").value);
  if ($("#report-to").value) params.set("to_date", $("#report-to").value);
  if ($("#report-branch").value) params.set("branch_id", $("#report-branch").value);
  try {
    const report = await api("/businesses/" + activeBusiness.id + "/reports/sales?" + params.toString());
    $("#report-orders").textContent = String(report.order_count);
    $("#report-subtotal").textContent = rupees(report.subtotal);
    $("#report-tax").textContent = rupees(report.tax_total);
    $("#report-total").textContent = rupees(report.gross_sales);
    $("#report-average").textContent = rupees(report.average_order_value);
    const branchHost = $("#report-branches");
    branchHost.replaceChildren();
    if (!report.by_branch.length) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "No sales in this period."; branchHost.append(p);
    } else report.by_branch.forEach(item => {
      const p = document.createElement("p");
      const label = document.createElement("span"); label.textContent = item.branch_name + " · " + item.orders + " orders";
      const strong = document.createElement("strong"); strong.textContent = rupees(item.sales);
      p.append(label, strong); branchHost.append(p);
    });
    const paymentHost = $("#report-payments");
    paymentHost.replaceChildren();
    if (!report.by_payment_method.length) {
      const p = document.createElement("p"); p.className = "empty"; p.textContent = "No payments in this period."; paymentHost.append(p);
    } else report.by_payment_method.forEach(item => {
      const p = document.createElement("p");
      const label = document.createElement("span"); label.textContent = item.method.toUpperCase();
      const strong = document.createElement("strong"); strong.textContent = rupees(item.amount);
      p.append(label, strong); paymentHost.append(p);
    });
    setReportRows("#report-daily", ["DATE", "ORDERS", "SALES"], report.daily.map(item => [item.date, String(item.orders), rupees(item.sales)]));
    posMessage("#reports-message", "Report updated.", "success");
  } catch (error) {
    posMessage("#reports-message", error.message, "error");
  }
}

window.initPosWorkspace = async function() {
  if (!activeBusiness) return;
  populateBranchFilters();
  const today = posToday();
  ["#sales-from", "#sales-to", "#report-from", "#report-to"].forEach(selector => {
    if (!$(selector).value) $(selector).value = today;
  });
  await loadPosStock();
  await Promise.all([loadSalesHistory(), loadSalesReport()]);
};
window.refreshSalesViews = async function() {
  await Promise.all([loadSalesHistory(), loadSalesReport()]);
};

$("#pos-branch").addEventListener("change", async () => {
  posCart.clear();
  posCheckoutKey = null;
  await loadPosStock();
  posMessage("#pos-message", "Selling branch changed. The cart was cleared.", "info");
});
$("#pos-product-search").addEventListener("input", renderPosProducts);
$("#pos-checkout").addEventListener("click", completePosSale);
$("#sales-refresh").addEventListener("click", loadSalesHistory);
$("#reports-refresh").addEventListener("click", loadSalesReport);
$("#pos-print-receipt").addEventListener("click", () => window.print());
document.querySelectorAll(".sidebar nav a").forEach(link => {
  link.addEventListener("click", () => {
    document.querySelectorAll(".sidebar nav a").forEach(item => item.classList.remove("active"));
    link.classList.add("active");
  });
});
