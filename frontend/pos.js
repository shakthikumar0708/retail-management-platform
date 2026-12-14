let posInventory = [];
let posCart = new Map();
let posCheckoutKey = null;
let posTransactions = [];
let activePosTransactionId = null;
let switchingPosTransaction = false;
let posLastSale = null;
let posMember = null;
let posMemberSearchTimer = null;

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


function newPosTransactionState() {
  return {
    id: "bill-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8),
    label: "New bill",
    branchId: $("#pos-branch")?.value || "",
    cart: [],
    member: null,
    checkoutKey: null,
    customerName: "",
    customerMobile: "",
    redeemPoints: 0,
    paymentMethod: "cash",
    paymentAmount: "0",
    paymentReference: "",
    createdAt: Date.now(),
  };
}

function activePosTransaction() {
  return posTransactions.find(item => item.id === activePosTransactionId) || null;
}

function saveActivePosTransaction() {
  if (switchingPosTransaction) return;
  const tx = activePosTransaction();
  if (!tx) return;
  tx.cart = Array.from(posCart.entries());
  tx.member = posMember ? { ...posMember } : null;
  tx.checkoutKey = posCheckoutKey;
  tx.branchId = $("#pos-branch").value || tx.branchId;
  tx.customerName = $("#pos-customer-name").value || "";
  tx.customerMobile = $("#pos-customer-mobile").value || "";
  tx.redeemPoints = Number($("#pos-redeem-points").value || 0);
  tx.paymentMethod = $("#pos-payment-method").value || "cash";
  tx.paymentAmount = $("#pos-payment-amount").value || "0.00";
  tx.paymentReference = $("#pos-payment-reference").value || "";
  const memberLabel = tx.member?.full_name || tx.customerName.trim();
  const tabIndex = posTransactions.findIndex(item => item.id === tx.id) + 1;
  tx.label = memberLabel ? memberLabel : "Bill " + tabIndex;
  renderPosTransactionTabs();
}

function posTransactionItemCount(tx) {
  return (tx.cart || []).reduce((sum, [, quantity]) => sum + Number(quantity || 0), 0);
}

function renderPosTransactionTabs() {
  const host = $("#pos-tabs-list");
  if (!host) return;
  host.replaceChildren();
  posTransactions.forEach((tx, index) => {
    const tab = document.createElement("div");
    tab.className = "pos-transaction-tab" + (tx.id === activePosTransactionId ? " active" : "");
    tab.setAttribute("role", "presentation");
    const select = document.createElement("button");
    select.type = "button";
    select.className = "pos-tab-select";
    select.setAttribute("role", "tab");
    select.setAttribute("aria-selected", tx.id === activePosTransactionId ? "true" : "false");
    const label = document.createElement("strong");
    label.textContent = tx.label || "Bill " + (index + 1);
    const count = document.createElement("small");
    count.textContent = posTransactionItemCount(tx) + " items";
    select.append(label, count);
    select.addEventListener("click", () => switchPosTransaction(tx.id));
    const close = document.createElement("button");
    close.type = "button";
    close.className = "pos-tab-close";
    close.setAttribute("aria-label", "Close " + (tx.label || "bill"));
    close.textContent = "×";
    close.addEventListener("click", event => {
      event.stopPropagation();
      closePosTransaction(tx.id);
    });
    tab.append(select, close);
    host.append(tab);
  });
  const add = $("#pos-add-transaction");
  if (add) add.disabled = posTransactions.length >= 10;
  const note = $("#pos-open-bill-count");
  if (note) note.textContent = posTransactions.length + " open bill" + (posTransactions.length === 1 ? "" : "s");
}

function resetPosFieldsForTransaction(tx) {
  $("#pos-product-search").value = "";
  $("#pos-membership-card").value = tx.member
    ? tx.member.full_name + " · " + tx.member.mobile
    : "";
  $("#pos-customer-name").value = tx.member?.full_name || tx.customerName || "";
  $("#pos-customer-mobile").value = tx.member?.mobile || tx.customerMobile || "";
  $("#pos-redeem-points").value = String(tx.member ? tx.redeemPoints || 0 : 0);
  $("#pos-redeem-points").disabled = !tx.member;
  $("#pos-redeem-points").max = String(tx.member?.points_balance || 0);
  $("#pos-payment-method").value = tx.paymentMethod || "cash";
  $("#pos-payment-amount").value = tx.paymentAmount || "0";
  $("#pos-payment-reference").value = tx.paymentReference || "";
  $("#pos-member-suggestions").classList.add("hidden");
  $("#pos-member-suggestions").replaceChildren();
  const info = $("#pos-member-info");
  if (tx.member) {
    info.textContent = tx.member.full_name + " · " + tx.member.mobile + " · Card " + tx.member.card_code + " · " + tx.member.points_balance + " points available";
    info.classList.remove("hidden");
  } else {
    info.textContent = "";
    info.classList.add("hidden");
  }
  $("#pos-points-earning-preview").classList.toggle("hidden", !tx.member);
}

async function switchPosTransaction(transactionId) {
  saveActivePosTransaction();
  const tx = posTransactions.find(item => item.id === transactionId);
  if (!tx) return;
  switchingPosTransaction = true;
  activePosTransactionId = tx.id;
  posCart = new Map(tx.cart || []);
  posCheckoutKey = tx.checkoutKey || null;
  posMember = tx.member ? { ...tx.member } : null;
  const branchSelect = $("#pos-branch");
  if (tx.branchId && Array.from(branchSelect.options).some(option => option.value === tx.branchId)) {
    branchSelect.value = tx.branchId;
  }
  resetPosFieldsForTransaction(tx);
  switchingPosTransaction = false;
  renderPosTransactionTabs();
  await loadPosStock();
  updatePosCart();
}

function createPosTransaction() {
  saveActivePosTransaction();
  if (posTransactions.length >= 10) {
    posMessage("#pos-message", "You can keep up to 10 open bills at a time. Complete or close one first.", "error");
    return;
  }
  const tx = newPosTransactionState();
  posTransactions.push(tx);
  switchPosTransaction(tx.id);
  posMessage("#pos-message", "New bill opened. Your previous bill is saved in its tab.", "success");
  $("#pos-product-search").focus();
}

function closePosTransaction(transactionId) {
  const tx = posTransactions.find(item => item.id === transactionId);
  if (!tx) return;
  const hasContent = posTransactionItemCount(tx) > 0 || tx.member || tx.customerName || tx.customerMobile;
  if (hasContent && !window.confirm("Discard " + tx.label + "? Its unsaved bill items will be removed.")) return;
  const wasActive = tx.id === activePosTransactionId;
  saveActivePosTransaction();
  posTransactions = posTransactions.filter(item => item.id !== transactionId);
  if (wasActive) {
    activePosTransactionId = null;
    if (!posTransactions.length) {
      const fresh = newPosTransactionState();
      posTransactions.push(fresh);
    }
    switchPosTransaction(posTransactions[0].id);
  } else {
    renderPosTransactionTabs();
  }
}

async function removeCompletedPosTransaction() {
  const completedId = activePosTransactionId;
  posTransactions = posTransactions.filter(item => item.id !== completedId);
  activePosTransactionId = null;
  if (posTransactions.length) {
    await switchPosTransaction(posTransactions[0].id);
  } else {
    posCart = new Map();
    posCheckoutKey = null;
    posMember = null;
    resetPosFieldsForTransaction(newPosTransactionState());
    updatePosCart();
    renderPosTransactionTabs();
  }
}

function ensurePosTransaction() {
  if (!activePosTransactionId || !activePosTransaction()) {
    const tx = newPosTransactionState();
    posTransactions.push(tx);
    activePosTransactionId = tx.id;
    posCart = new Map();
    posCheckoutKey = null;
    posMember = null;
    resetPosFieldsForTransaction(tx);
  }
  renderPosTransactionTabs();
}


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
  const beforeDiscount = posRound(subtotal + tax);
  const redeemPoints = Number($("#pos-redeem-points")?.value || 0);
  const discount = posMember ? posRound(redeemPoints * 0.10) : 0;
  const unroundedTotal = Math.max(0, posRound(beforeDiscount - discount));
  const total = unroundedTotal > 0 ? Math.ceil(unroundedTotal - 1e-9) : 0;
  return {
    subtotal,
    tax,
    beforeDiscount,
    redeemPoints,
    discount,
    unroundedTotal,
    roundOff: posRound(total - unroundedTotal),
    total
  };
}

function updatePosCart() {
  const tbody = $("#pos-cart-rows");
  if (!tbody) return;
  tbody.replaceChildren();
  const lines = Array.from(posCart.entries());
  const itemCount = lines.reduce((sum, [, quantity]) => sum + Number(quantity), 0);
  $("#pos-cart-count").textContent = itemCount + " units";
  $("#pos-top-cart-count").textContent = String(itemCount);
  if (!lines.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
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
      const sku = document.createElement("td");
      sku.textContent = product.sku;
      sku.className = "cart-sku";
      const price = document.createElement("td");
      price.textContent = rupees(product.unit_price);
      const qtyCell = document.createElement("td");
      const qty = document.createElement("input");
      qty.type = "text";
      qty.inputMode = "numeric";
      qty.pattern = "[0-9]*";
      qty.maxLength = 8;
      qty.max = String(posStockFor(productId));
      qty.value = String(quantity);
      qty.className = "cart-quantity";
      qty.setAttribute("aria-label", "Quantity for " + product.name);
      qty.addEventListener("change", () => {
        const rawQuantity = qty.value.trim();
        if (!/^\d+$/.test(rawQuantity)) {
          qty.value = String(quantity);
          posMessage("#pos-message", "Enter a whole quantity using digits only (1, 2, 3…).", "error");
          return;
        }
        const next = Number(rawQuantity);
        if (!Number.isFinite(next) || next < 0) {
          qty.value = String(quantity);
          return;
        } else if (!Number.isInteger(next)) {
          qty.value = String(quantity);
          posMessage("#pos-message", "Enter whole product quantities only (1, 2, 3…). Decimals are not allowed.", "error");
          return;
        } else if (next === 0) {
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
      const lineSubtotal = posRound(Number(product.unit_price) * quantity);
      const lineTax = posRound(lineSubtotal * Number(product.tax_rate || 0) / 100);
      const tax = document.createElement("td");
      tax.className = "cart-tax";
      tax.textContent = rupees(lineTax) + (Number(product.tax_rate || 0) ? " · " + product.tax_rate + "%" : "");
      const total = document.createElement("td");
      total.className = "cart-line-total";
      total.textContent = rupees(posRound(lineSubtotal + lineTax));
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
      row.append(name, sku, price, qtyCell, tax, total, action);
      tbody.append(row);
    });
  }
  const totals = currentPosTotals();
  $("#pos-summary-items").textContent = lines.reduce((sum, [, quantity]) => sum + quantity, 0) + " units";
  $("#pos-subtotal").textContent = rupees(totals.subtotal);
  $("#pos-tax").textContent = rupees(totals.tax);
  $("#pos-grand-total").textContent = rupees(totals.total);
  $("#pos-checkout-amount").textContent = rupees(totals.total);
  $("#pos-round-off-row").classList.toggle("hidden", totals.roundOff <= 0);
  $("#pos-round-off").textContent = rupees(totals.roundOff);
  const pointsPreview = $("#pos-points-earning-preview");
  if (posMember) {
    const estimatedPoints = Math.round(totals.total * 0.02);
    pointsPreview.textContent = "This bill earns about " + estimatedPoints + " points (2% of rounded bill).";
    pointsPreview.classList.remove("hidden");
  } else {
    pointsPreview.textContent = "";
    pointsPreview.classList.add("hidden");
  }
  $("#pos-loyalty-discount-row").classList.toggle("hidden", totals.discount <= 0);
  $("#pos-loyalty-discount").textContent = "−" + rupees(totals.discount);
  if (posMember) {
    $("#pos-points-hint").textContent = "Available: " + posMember.points_balance + " points · 100 points = ₹10 off.";
    $("#pos-redeem-points").max = String(posMember.points_balance);
  } else {
    $("#pos-points-hint").textContent = "Find a membership card to use points. 100 points = ₹10 off.";
  }
  $("#pos-payment-amount").value = String(totals.total);
  updatePaymentSummary();
  saveActivePosTransaction();
}

function updatePaymentSummary() {
  const totals = currentPosTotals();
  const total = totals.total;
  const receivedText = $("#pos-payment-amount").value.trim();
  const received = Number(receivedText || 0);
  const receivedIsWholeRupees = /^\d+$/.test(receivedText);
  const method = $("#pos-payment-method").value;
  const balance = posRound(total - received);
  if (received < total) {
    $("#pos-balance-label").textContent = "Balance due";
    $("#pos-balance-amount").textContent = rupees(balance);
  } else if (method === "cash") {
    $("#pos-balance-label").textContent = "Change to return";
    $("#pos-balance-amount").textContent = rupees(Math.max(0, posRound(received - total)));
  } else {
    $("#pos-balance-label").textContent = received === total ? "Balance due" : "Amount mismatch";
    $("#pos-balance-amount").textContent = rupees(0);
  }

  const lines = Array.from(posCart.entries());
  const stockValid = lines.length > 0 && lines.every(([id, qty]) => qty > 0 && Number.isInteger(qty) && qty <= posStockFor(id));
  const redeemText = $("#pos-redeem-points").value.trim();
  const redeemIsWholePoints = /^\d+$/.test(redeemText);
  const pointsValid = redeemIsWholePoints && (totals.redeemPoints === 0 || (
    posMember && totals.redeemPoints <= posMember.points_balance && totals.discount < totals.beforeDiscount
  ));
  const paymentValid = receivedIsWholeRupees && Number.isInteger(received) && received >= total && (method === "cash" || received === total);
  const roleValid = ["owner", "manager", "cashier"].includes(activeRole);
  $("#pos-checkout").disabled = !stockValid || !pointsValid || !paymentValid || total <= 0 || !roleValid;
  saveActivePosTransaction();
}

function normalizePosMobile(value) {
  let digits = String(value || "").replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
  else if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
  return digits;
}

function renderPosMemberSuggestions(items) {
  const host = $("#pos-member-suggestions");
  host.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "member-suggestion-empty";
    empty.textContent = "No matching customer. Check the name, mobile or card number.";
    host.append(empty);
    host.classList.remove("hidden");
    return;
  }
  items.forEach(customer => {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "member-suggestion";
    option.setAttribute("role", "option");
    const identity = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = customer.full_name;
    const details = document.createElement("small");
    details.textContent = customer.mobile + " · " + customer.card_code;
    identity.append(name, details);
    const points = document.createElement("b");
    points.textContent = customer.points_balance + " pts";
    option.append(identity, points);
    option.addEventListener("click", () => selectPosMember(customer));
    host.append(option);
  });
  host.classList.remove("hidden");
}

function selectPosMember(customer) {
  posMember = customer;
  $("#pos-membership-card").value = customer.full_name + " · " + customer.mobile;
  $("#pos-customer-name").value = customer.full_name;
  $("#pos-customer-mobile").value = customer.mobile;
  $("#pos-redeem-points").disabled = false;
  $("#pos-redeem-points").value = "0";
  $("#pos-redeem-points").max = String(customer.points_balance);
  $("#pos-member-suggestions").classList.add("hidden");
  $("#pos-member-suggestions").replaceChildren();
  const info = $("#pos-member-info");
  info.textContent = customer.full_name + " · " + customer.mobile + " · Card " + customer.card_code + " · " + customer.points_balance + " points available";
  info.classList.remove("hidden");
  updatePosCart();
  posMessage("#pos-message", "Customer added to this bill. Loyalty points will update after checkout.", "success");
}

async function searchPosMembers(autoSelectExact = false) {
  const term = $("#pos-membership-card").value.trim();
  if (term.length < 2) {
    $("#pos-member-suggestions").classList.add("hidden");
    return;
  }
  try {
    const result = await api(
      "/businesses/" + activeBusiness.id + "/customers?search=" + encodeURIComponent(term) + "&limit=8"
    );
    const matches = result.items || [];
    const normalizedTerm = normalizePosMobile(term);
    const exactCardOrMobile = matches.find(customer =>
      customer.card_code.toUpperCase() === term.toUpperCase()
      || (customer.card_aliases || []).some(code => code.toUpperCase() === term.toUpperCase())
      || (normalizedTerm.length >= 7 && normalizePosMobile(customer.mobile) === normalizedTerm)
    );
    const exactName = matches.length === 1 && matches[0].full_name.toLowerCase() === term.toLowerCase()
      ? matches[0]
      : null;
    const exact = exactCardOrMobile || exactName;
    if (autoSelectExact && exact) {
      selectPosMember(exact);
      return;
    }
    renderPosMemberSuggestions(matches);
  } catch (error) {
    posMessage("#pos-message", error.message, "error");
  }
}

async function lookupMembershipCard() {
  const term = $("#pos-membership-card").value.trim();
  if (!term) {
    posMessage("#pos-message", "Search by customer name, mobile number or membership card.", "error");
    return;
  }
  await searchPosMembers(true);
}

function clearMembershipCard() {
  posMember = null;
  if (posMemberSearchTimer) window.clearTimeout(posMemberSearchTimer);
  posMemberSearchTimer = null;
  $("#pos-membership-card").value = "";
  $("#pos-member-suggestions").classList.add("hidden");
  $("#pos-member-suggestions").replaceChildren();
  $("#pos-points-earning-preview").classList.add("hidden");
  $("#pos-customer-name").value = "";
  $("#pos-customer-mobile").value = "";
  $("#pos-redeem-points").value = "0";
  $("#pos-redeem-points").disabled = true;
  $("#pos-member-info").textContent = "";
  $("#pos-member-info").classList.add("hidden");
  updatePosCart();
  posMessage("#pos-message", "Membership card cleared.", "info");
}

window.resetPosForBusiness = function() {
  posTransactions = [];
  activePosTransactionId = null;
  posCart = new Map();
  posCheckoutKey = null;
  posMember = null;
  posInventory = [];
  ensurePosTransaction();
  resetPosFieldsForTransaction(activePosTransaction());
  $("#pos-payment-reference").value = "";
  $("#pos-payment-method").value = "cash";
  $("#pos-payment-amount").value = "0";
  $("#pos-product-search").value = "";
  renderPosProducts();
  updatePosCart();
};

function startNewPosTransaction() {
  ensurePosTransaction();
  const current = activePosTransaction();
  const hasContent = current && (posCart.size > 0 || posMember || $("#pos-customer-name").value.trim() || $("#pos-customer-mobile").value.trim());
  if (hasContent) {
    createPosTransaction();
    return;
  }
  posCart.clear();
  posCheckoutKey = null;
  clearMembershipCard();
  $("#pos-payment-reference").value = "";
  $("#pos-payment-method").value = "cash";
  $("#pos-payment-amount").value = "0.00";
  $("#pos-product-search").value = "";
  renderPosProducts();
  updatePosCart();
  $("#pos-product-search").focus();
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
  const paymentText = $("#pos-payment-amount").value.trim();
  const paymentAmount = Number(paymentText || 0);
  const paymentMethod = $("#pos-payment-method").value;
  if (!/^\d+$/.test(paymentText) || !Number.isInteger(paymentAmount) || paymentAmount < 0) {
    posMessage("#pos-message", "Enter the amount received in whole rupees. Paise/decimal values are not accepted.", "error");
    return;
  }
  if (paymentAmount < totals.total) {
    posMessage("#pos-message", "Amount received is less than the bill. Balance due: " + rupees(totals.total - paymentAmount), "error");
    return;
  }
  if (paymentMethod !== "cash" && paymentAmount !== totals.total) {
    posMessage("#pos-message", "UPI and card payments must match the exact bill total.", "error");
    return;
  }
  if (!/^\d+$/.test($("#pos-redeem-points").value.trim()) || (totals.redeemPoints && (!posMember || totals.redeemPoints > posMember.points_balance || totals.discount >= totals.beforeDiscount))) {
    posMessage("#pos-message", "Check the member's available points and enter fewer redemption points.", "error");
    return;
  }
  const branchId = $("#pos-branch").value;
  const payload = {
    branch_id: branchId,
    idempotency_key: posCheckoutKey || newPosIdempotencyKey(),
    items: Array.from(posCart.entries()).map(([product_id, quantity]) => ({ product_id, quantity: Number(quantity) })),
    payments: [{
      method: paymentMethod,
      amount: paymentAmount.toFixed(2),
      ...(($("#pos-payment-reference").value || "").trim() ? { reference: $("#pos-payment-reference").value.trim() } : {})
    }],
    ...(posMember ? { membership_card_code: posMember.card_code } : {}),
    redeem_points: totals.redeemPoints,
    ...(!posMember && ($("#pos-customer-name").value || "").trim() ? { customer_name: $("#pos-customer-name").value.trim() } : {}),
    ...(!posMember && ($("#pos-customer-mobile").value || "").trim() ? { customer_mobile: $("#pos-customer-mobile").value.trim() } : {})
  };
  posCheckoutKey = payload.idempotency_key;
  const button = $("#pos-checkout");
  button.disabled = true;
  button.querySelector(".checkout-label").textContent = "Saving sale…";
  try {
    const sale = await api("/businesses/" + activeBusiness.id + "/sales", { method: "POST", body: JSON.stringify(payload) });
    posLastSale = sale;
    await removeCompletedPosTransaction();
    renderReceipt(sale);
    const refreshTasks = [loadPosStock(), loadInventory(), loadSalesHistory()];
    if (["owner", "manager"].includes(activeRole)) refreshTasks.push(loadSalesReport());
    await Promise.all(refreshTasks);
    const loyaltyMessage = sale.membership_card_code
      ? " " + sale.loyalty_points_earned + " points earned; member balance is now " + (sale.customer_points_balance ?? "updated") + "."
      : "";
    const receiptStatus = $("#receipt-status");
    if (receiptStatus) {
      receiptStatus.textContent = "Sale completed. Invoice " + sale.invoice_number + " was saved." + loyaltyMessage;
      receiptStatus.className = "message success";
    }
  } catch (error) {
    posMessage("#pos-message", error.message, "error");
    await loadPosStock();
  } finally {
    button.querySelector(".checkout-label").textContent = "Checkout";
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
  if (sale.membership_card_code) customer.textContent += " · Member card: " + sale.membership_card_code;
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
    [item.product_name, String(Number(item.quantity)), rupees(item.unit_price), rupees(item.tax_amount), rupees(item.line_total)].forEach(value => {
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
    ["Membership discount", "−" + rupees(sale.discount_amount)],
    ...(Number(sale.round_off_amount || 0) > 0 ? [["Round off", rupees(sale.round_off_amount)]] : []),
    ["Amount to pay", rupees(sale.grand_total)],
    ["Amount received", rupees(sale.amount_received)],
    ["Change to return", rupees(sale.change_due)],
    ...(sale.loyalty_points_redeemed ? [["Points redeemed", String(sale.loyalty_points_redeemed)]] : []),
    ...(sale.loyalty_points_earned ? [["Points earned (2% of bill)", String(sale.loyalty_points_earned)]] : []),
    ...(sale.membership_card_code ? [["Points balance", String(sale.customer_points_balance ?? 0)]] : [])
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
  const pending = $("#receipt-pending-drafts");
  if (pending) {
    const count = posTransactions.length;
    pending.textContent = count
      ? count + " other open bill" + (count === 1 ? " is" : "s are") + " saved in Sales & POS. Select New sale to continue billing."
      : "This completed bill is saved in Sales History.";
  }
  if (window.location.hash !== "#receipt-view") window.location.hash = "#receipt-view";
  window.scrollTo(0, 0);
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

function populateReportFilterOptions(report = null) {
  const productSelect = $("#report-product");
  const categorySelect = $("#report-category");
  const employeeSelect = $("#report-employee");
  const oldProduct = productSelect.value;
  const oldCategory = categorySelect.value;
  const oldEmployee = employeeSelect.value;

  productSelect.replaceChildren(new Option("All products", ""));
  products.filter(product => product.active)
    .sort((a, b) => a.name.localeCompare(b.name))
    .forEach(product => productSelect.add(new Option(product.name + " · " + product.sku, product.id)));
  if (Array.from(productSelect.options).some(option => option.value === oldProduct)) productSelect.value = oldProduct;

  const categories = [...new Set(products.filter(product => product.active && product.category)
    .map(product => product.category.trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  categorySelect.replaceChildren(new Option("All categories", ""));
  categories.forEach(category => categorySelect.add(new Option(category, category)));
  if (categories.includes(oldCategory)) categorySelect.value = oldCategory;

  if (!oldEmployee || !Array.from(employeeSelect.options).some(option => option.value === oldEmployee)) {
    employeeSelect.replaceChildren(new Option("All employees", ""));
    (report?.by_employee || []).forEach(employee => {
      employeeSelect.add(new Option(employee.employee_name, employee.employee_id));
    });
  } else if (report?.by_employee?.length) {
    const existing = new Set(Array.from(employeeSelect.options).map(option => option.value));
    report.by_employee.forEach(employee => {
      if (!existing.has(employee.employee_id)) {
        employeeSelect.add(new Option(employee.employee_name, employee.employee_id));
      }
    });
  }
  if (Array.from(employeeSelect.options).some(option => option.value === oldEmployee)) employeeSelect.value = oldEmployee;
}

function sortedReportItems(items) {
  const sort = $("#report-sort").value;
  const result = [...(items || [])];
  if (sort === "sales_asc") result.sort((a, b) => Number(a.sales || a.amount || 0) - Number(b.sales || b.amount || 0));
  else if (sort === "units_desc") result.sort((a, b) => Number(b.units_sold || 0) - Number(a.units_sold || 0));
  else if (sort === "orders_desc") result.sort((a, b) => Number(b.orders || 0) - Number(a.orders || 0));
  else if (sort === "name_asc") result.sort((a, b) => String(a.product_name || a.category || a.branch_name || a.employee_name || a.method || "").localeCompare(String(b.product_name || b.category || b.branch_name || b.employee_name || b.method || "")));
  else result.sort((a, b) => Number(b.sales || b.amount || 0) - Number(a.sales || a.amount || 0));
  return result;
}

function renderReportBars(selector, items, labelKey, amountKey, metaBuilder) {
  const host = $(selector);
  host.replaceChildren();
  if (!items || !items.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No results for the selected filters.";
    host.append(empty);
    return;
  }
  const max = Math.max(...items.map(item => Number(item[amountKey] || 0)), 1);
  items.slice(0, 12).forEach(item => {
    const row = document.createElement("div");
    row.className = "report-bar-row";
    const head = document.createElement("div");
    head.className = "report-bar-head";
    const label = document.createElement("strong");
    label.textContent = item[labelKey] || "Unspecified";
    const value = document.createElement("b");
    value.textContent = rupees(item[amountKey]);
    head.append(label, value);
    const meta = document.createElement("small");
    meta.textContent = metaBuilder ? metaBuilder(item) : "";
    const track = document.createElement("div");
    track.className = "report-bar-track";
    const bar = document.createElement("span");
    bar.style.width = Math.max(2, Number(item[amountKey] || 0) / max * 100) + "%";
    track.append(bar);
    row.append(head, meta, track);
    host.append(row);
  });
}

function setReportRows(selector, rows, headersCount, emptyMessage, rowBuilder) {
  const tbody = $(selector);
  tbody.replaceChildren();
  if (!rows.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = headersCount;
    td.className = "empty";
    td.textContent = emptyMessage;
    tr.append(td);
    tbody.append(tr);
    return;
  }
  rows.forEach(item => {
    const tr = document.createElement("tr");
    rowBuilder(item).forEach((value, index) => {
      const td = document.createElement("td");
      td.textContent = String(value ?? "");
      if (index === headersCount - 1) td.className = "align-right";
      tr.append(td);
    });
    tbody.append(tr);
  });
}

function renderReportDailyChart(items) {
  const host = $("#report-daily-chart");
  host.replaceChildren();
  if (!items || !items.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No daily sales for the selected filters.";
    host.append(empty);
    return;
  }
  const max = Math.max(...items.map(item => Number(item.sales)), 1);
  const chart = document.createElement("div");
  chart.className = "sales-bar-chart report-sales-bars";
  items.forEach(item => {
    const column = document.createElement("div");
    column.className = "sales-bar-column";
    const value = document.createElement("span");
    value.className = "sales-bar-value";
    value.textContent = Number(item.sales) ? rupees(item.sales) : "";
    const track = document.createElement("div");
    track.className = "sales-bar-track";
    const bar = document.createElement("div");
    bar.className = "sales-bar";
    bar.style.height = Math.max(3, Number(item.sales) / max * 100) + "%";
    track.append(bar);
    const label = document.createElement("small");
    label.textContent = new Date(item.date + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short" });
    column.title = item.date + " · " + rupees(item.sales) + " · " + item.orders + " orders";
    column.append(value, track, label);
    chart.append(column);
  });
  host.append(chart);
}

function renderReportComparison(comparison) {
  const host = $("#report-comparison");
  host.replaceChildren();
  const label = document.createElement("span");
  label.textContent = "Compared with " + comparison.from_date + " to " + comparison.to_date;
  const value = document.createElement("strong");
  value.textContent = rupees(comparison.sales) + " · " + comparison.order_count + " orders";
  const change = document.createElement("b");
  if (comparison.sales_change_percent === null) {
    change.textContent = "No previous-period sales";
    change.className = "neutral";
  } else {
    const percent = Number(comparison.sales_change_percent);
    change.textContent = (percent > 0 ? "↑ " : percent < 0 ? "↓ " : "") + Math.abs(percent).toFixed(1) + "%";
    change.className = percent > 0 ? "positive" : percent < 0 ? "negative" : "neutral";
  }
  host.append(label, value, change);
}

async function loadSalesReport() {
  if (!activeBusiness) return;
  const params = new URLSearchParams();
  if ($("#report-from").value) params.set("from_date", $("#report-from").value);
  if ($("#report-to").value) params.set("to_date", $("#report-to").value);
  if ($("#report-branch").value) params.set("branch_id", $("#report-branch").value);
  if ($("#report-product").value) params.set("product_id", $("#report-product").value);
  if ($("#report-category").value) params.set("category", $("#report-category").value);
  if ($("#report-employee").value) params.set("employee_id", $("#report-employee").value);
  if ($("#report-payment").value) params.set("payment_method", $("#report-payment").value);
  if ($("#report-customer").value.trim()) params.set("customer_search", $("#report-customer").value.trim());

  try {
    const report = await api("/businesses/" + activeBusiness.id + "/reports/sales?" + params.toString());
    populateReportFilterOptions(report);
    $("#report-orders").textContent = String(report.order_count);
    $("#report-subtotal").textContent = rupees(report.subtotal);
    $("#report-tax").textContent = rupees(report.tax_total);
    $("#report-discount").textContent = rupees(report.discount_total);
    $("#report-total").textContent = rupees(report.gross_sales);
    $("#report-average").textContent = rupees(report.average_order_value);
    $("#report-received").textContent = rupees(report.amount_received);
    $("#report-points").textContent = Number(report.loyalty_points_earned || 0).toLocaleString("en-IN") + " / " + Number(report.loyalty_points_redeemed || 0).toLocaleString("en-IN");
    renderReportComparison(report.comparison);

    renderReportBars("#report-branches", sortedReportItems(report.by_branch), "branch_name", "sales", item => item.orders + " orders");
    renderReportBars("#report-payments", sortedReportItems(report.by_payment_method), "method", "amount", () => "Payment received");
    $("#report-payments").querySelectorAll(".report-bar-head strong").forEach(node => { node.textContent = node.textContent.toUpperCase(); });
    renderReportBars("#report-categories", sortedReportItems(report.by_category), "category", "sales", item => item.units_sold + " units · " + item.orders + " orders");
    renderReportBars("#report-employees", sortedReportItems(report.by_employee), "employee_name", "sales", item => item.orders + " orders");

    const productRows = sortedReportItems(report.by_product);
    setReportRows("#report-products", productRows, 5, "No product sales for these filters.", item => [
      item.product_name,
      item.sku,
      Number(item.units_sold).toLocaleString("en-IN", { maximumFractionDigits: 0 }),
      item.orders,
      rupees(item.sales),
    ]);
    const customerRows = sortedReportItems(report.by_customer);
    setReportRows("#report-customers", customerRows, 4, "No customer sales for these filters.", item => [
      item.customer_name,
      item.customer_mobile || "—",
      item.orders,
      rupees(item.sales),
    ]);
    renderReportDailyChart(report.daily);
    setReportRows("#report-daily", report.daily, 3, "No daily sales for these filters.", item => [
      item.date,
      item.orders,
      rupees(item.sales),
    ]);
    posMessage("#reports-message", "Report updated using saved transaction data.", "success");
  } catch (error) {
    posMessage("#reports-message", error.message, "error");
  }
}

window.initPosWorkspace = async function() {
  if (!activeBusiness) return;
  $("#pos-store-name").textContent = activeBusiness.name;
  $("#pos-cashier-name").textContent = currentUser ? currentUser.full_name : "—";
  populateBranchFilters();
  ensurePosTransaction();
  const currentTx = activePosTransaction();
  if (currentTx?.branchId && Array.from($("#pos-branch").options).some(option => option.value === currentTx.branchId)) {
    $("#pos-branch").value = currentTx.branchId;
  }
  if (currentTx) resetPosFieldsForTransaction(currentTx);
  const today = posToday();
  ["#sales-from", "#sales-to", "#report-from", "#report-to"].forEach(selector => {
    if (!$(selector).value) $(selector).value = today;
  });
  await loadPosStock();
  const tasks = [loadSalesHistory()];
  if (["owner", "manager"].includes(activeRole)) tasks.push(loadSalesReport());
  await Promise.all(tasks);
};
window.refreshSalesViews = async function() {
  const tasks = [loadSalesHistory()];
  if (["owner", "manager"].includes(activeRole)) tasks.push(loadSalesReport());
  await Promise.all(tasks);
};
window.refreshPosData = async function() {
  await loadPosStock();
  const tasks = [loadSalesHistory()];
  if (["owner", "manager"].includes(activeRole)) tasks.push(loadSalesReport());
  await Promise.all(tasks);
};

$("#pos-branch").addEventListener("change", async () => {
  const tx = activePosTransaction();
  if (tx) tx.branchId = $("#pos-branch").value;
  await loadPosStock();
  saveActivePosTransaction();
  posMessage("#pos-message", "Selling branch updated for this bill. Its products were kept.", "info");
});
$("#pos-product-search").addEventListener("input", renderPosProducts);
$("#pos-product-search").addEventListener("keydown", event => {
  if (event.key !== "Enter") return;
  event.preventDefault();
  const term = $("#pos-product-search").value.trim().toLowerCase();
  if (!term) return;
  const exact = products.find(product => product.active && [
    product.sku, product.barcode || "", product.name
  ].some(value => value.toLowerCase() === term));
  if (exact) {
    addPosProduct(exact);
    $("#pos-product-search").value = "";
    renderPosProducts();
  } else {
    const matches = products.filter(product => product.active && [
      product.sku, product.barcode || "", product.name
    ].some(value => value.toLowerCase().includes(term)));
    if (matches.length === 1) {
      addPosProduct(matches[0]);
      $("#pos-product-search").value = "";
      renderPosProducts();
    } else {
      posMessage("#pos-message", matches.length ? "More than one product matches. Select the correct product below." : "No product matched that barcode or SKU.", matches.length ? "info" : "error");
    }
  }
});
$("#pos-focus-search").addEventListener("click", () => $("#pos-product-search").focus());
$("#pos-focus-cart").addEventListener("click", () => {
  const summary = $(".pos-summary-card");
  if (!summary) return;
  summary.scrollIntoView({ behavior: "smooth", block: "start" });
  window.setTimeout(() => $("#pos-checkout").focus({ preventScroll: true }), 350);
});
$("#pos-new-transaction").addEventListener("click", startNewPosTransaction);
$("#pos-add-transaction").addEventListener("click", createPosTransaction);
$("#receipt-new-sale").addEventListener("click", () => {
  ensurePosTransaction();
  if (activePosTransaction()) switchPosTransaction(activePosTransactionId);
  window.location.hash = "#pos";
  $("#pos-product-search").focus();
});
$("#receipt-back-to-sales").addEventListener("click", () => {
  window.location.hash = "#sales-history";
});
$("#pos-lookup-member").addEventListener("click", lookupMembershipCard);
$("#pos-membership-card").addEventListener("input", () => {
  if (posMember) {
    posMember = null;
    $("#pos-redeem-points").value = "0";
    $("#pos-redeem-points").disabled = true;
    $("#pos-member-info").classList.add("hidden");
    $("#pos-points-earning-preview").classList.add("hidden");
    updatePosCart();
  }
  if (posMemberSearchTimer) window.clearTimeout(posMemberSearchTimer);
  posMemberSearchTimer = window.setTimeout(() => searchPosMembers(false), 220);
});
$("#pos-membership-card").addEventListener("keydown", event => {
  if (event.key === "Enter") {
    event.preventDefault();
    lookupMembershipCard();
  }
});
$("#pos-clear-member").addEventListener("click", clearMembershipCard);
["#pos-customer-name", "#pos-customer-mobile", "#pos-payment-reference"].forEach(selector => {
  $(selector).addEventListener("input", saveActivePosTransaction);
});
$("#pos-redeem-points").addEventListener("input", updatePosCart);
$("#pos-payment-amount").addEventListener("input", updatePaymentSummary);
$("#pos-payment-method").addEventListener("change", updatePaymentSummary);
$("#pos-checkout").addEventListener("click", completePosSale);
$("#sales-refresh").addEventListener("click", loadSalesHistory);
$("#reports-refresh").addEventListener("click", loadSalesReport);
$("#report-clear-filters").addEventListener("click", () => {
  ["#report-branch", "#report-product", "#report-category", "#report-employee", "#report-payment", "#report-customer"].forEach(selector => {
    $(selector).value = "";
  });
  $("#report-sort").value = "sales_desc";
  const today = posToday();
  $("#report-from").value = today;
  $("#report-to").value = today;
  loadSalesReport();
});
["#report-branch", "#report-product", "#report-category", "#report-employee", "#report-payment", "#report-sort"].forEach(selector => {
  $(selector).addEventListener("change", loadSalesReport);
});
["#report-from", "#report-to"].forEach(selector => {
  $(selector).addEventListener("change", loadSalesReport);
});
let reportCustomerTimer = null;
$("#report-customer").addEventListener("input", () => {
  if (reportCustomerTimer) window.clearTimeout(reportCustomerTimer);
  reportCustomerTimer = window.setTimeout(loadSalesReport, 300);
});
$("#pos-print-receipt").addEventListener("click", () => window.print());
