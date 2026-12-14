const API = "/api/v1";
let accessToken = null;
let currentUser = null;
let businesses = [];
let activeBusiness = null;
let activeRole = null;
let branches = [];
let products = [];

const $ = (selector) => document.querySelector(selector);
const authScreen = $("#auth-screen");
const workspace = $("#workspace");

function showMessage(target, message, kind = "info") {
  target.textContent = message || "";
  target.className = "message " + (message ? kind : "");
}

function formObject(form) {
  return Object.fromEntries(new FormData(form).entries());
}

async function api(path, options = {}) {
  const headers = { "Accept": "application/json", ...(options.headers || {}) };
  if (accessToken) headers.Authorization = "Bearer " + accessToken;
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = await fetch(API + path, { ...options, headers });
  const text = await response.text();
  let body = {};
  try { body = text ? JSON.parse(text) : {}; } catch { body = { detail: "Unexpected server response." }; }
  if (!response.ok) throw new Error(body.detail || "Request failed (" + response.status + ").");
  return body;
}

function setSession(token, user) {
  accessToken = token;
  currentUser = user;
}

const WORKSPACE_PAGES = {
  "pos": { title: "Sales & POS", breadcrumb: "WORKSPACE / SALES & POS" },
  "sales-history": { title: "Sales History", breadcrumb: "WORKSPACE / TRANSACTIONS / SALES HISTORY" },
  "reports": { title: "Sales Reports", breadcrumb: "WORKSPACE / REPORTS" },
  "catalogue": { title: "Products", breadcrumb: "WORKSPACE / CATALOGUE / PRODUCTS" },
  "inventory": { title: "Inventory", breadcrumb: "WORKSPACE / STOCK CONTROL / INVENTORY" },
  "branches": { title: "Branches", breadcrumb: "WORKSPACE / STORE NETWORK / BRANCHES" },
  "customers": { title: "Customers & Membership Cards", breadcrumb: "WORKSPACE / CUSTOMER LOYALTY / MEMBERS" },
  "team": { title: "Team Access", breadcrumb: "WORKSPACE / PEOPLE / TEAM ACCESS" }
};

function activateWorkspacePage() {
  const pageId = window.location.hash.replace(/^#/, "");
  const requestedPage = WORKSPACE_PAGES[pageId] ? pageId : "pos";
  const activePage = requestedPage === "reports" && !["owner", "manager"].includes(activeRole) ? "pos" : (requestedPage === "customers" && !["owner", "manager", "cashier"].includes(activeRole) ? "pos" : requestedPage);
  if (window.location.hash !== "#" + activePage) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search + "#" + activePage);
  }

  document.querySelectorAll(".main-panel > .section").forEach(section => {
    section.classList.toggle("hidden", section.id !== activePage);
  });

  document.querySelectorAll(".sidebar nav a").forEach(link => {
    const isActive = link.getAttribute("href") === "#" + activePage;
    link.classList.toggle("active", isActive);
    if (isActive) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });

  const page = WORKSPACE_PAGES[activePage];
  $("#page-title").textContent = page.title;
  $("#page-breadcrumb").textContent = page.breadcrumb;
  window.scrollTo(0, 0);
}

window.addEventListener("popstate", activateWorkspacePage);
document.querySelectorAll(".sidebar nav a").forEach(link => {
  link.addEventListener("click", event => {
    event.preventDefault();
    const pageId = link.getAttribute("href").slice(1);
    window.history.pushState(null, "", "#" + pageId);
    activateWorkspacePage();
  });
});

function showWorkspace() {
  authScreen.classList.add("hidden");
  workspace.classList.remove("hidden");
  activateWorkspacePage();
}

function showAuth() {
  workspace.classList.add("hidden");
  authScreen.classList.remove("hidden");
}

function setRoleVisibility() {
  document.querySelectorAll(".owner-only").forEach(el => el.classList.toggle("hidden", activeRole !== "owner"));
  document.querySelectorAll(".manager-only").forEach(el => el.classList.toggle("hidden", !["owner", "manager"].includes(activeRole)));
  document.querySelectorAll(".sales-writer").forEach(el => el.classList.toggle("hidden", !["owner", "manager", "cashier"].includes(activeRole)));
  document.querySelectorAll(".reports-authorized, .reports-nav-item").forEach(el => el.classList.toggle("hidden", !["owner", "manager"].includes(activeRole)));
  document.querySelectorAll(".customers-authorized, .customers-nav-item").forEach(el => el.classList.toggle("hidden", !["owner", "manager", "cashier"].includes(activeRole)));
}

async function loadWorkspace() {
  const me = await api("/auth/me");
  currentUser = me.user;
  businesses = me.businesses;
  $("#user-name").textContent = currentUser.full_name;
  $("#user-email").textContent = currentUser.email;
  $("#user-avatar").textContent = currentUser.full_name.split(/\s+/).map(x => x[0]).join("").slice(0, 2).toUpperCase();
  const select = $("#business-select");
  select.replaceChildren();
  businesses.forEach(b => {
    const option = document.createElement("option");
    option.value = b.id;
    option.textContent = b.name;
    select.append(option);
  });
  if (!businesses.length) {
    showMessage($("#workspace-message"), "This account has no active business membership.", "error");
    showWorkspace();
    return;
  }
  await selectBusiness(businesses[0].id);
  showWorkspace();
}

async function selectBusiness(businessId) {
  const item = businesses.find(b => b.id === businessId);
  if (!item) return;
  if (activeBusiness && activeBusiness.id !== item.id && window.resetPosForBusiness) {
    window.resetPosForBusiness();
  }
  activeBusiness = item;
  activeRole = item.role;
  branches = item.branches;
  $("#business-title").textContent = item.name;
  $("#role-label").textContent = activeRole.toUpperCase();
  $("#mode-pill").textContent = item.operating_mode === "multi_branch" ? "Multi-branch" : "Single store";
  setRoleVisibility();
  renderBranches();
  await Promise.all([loadProducts(), loadInventory()]);
  if (window.initPosWorkspace) await window.initPosWorkspace();
  if (window.initCustomerPage) await window.initCustomerPage();
}

function renderBranches() {
  const host = $("#branch-list");
  host.replaceChildren();
  branches.forEach(branch => {
    const card = document.createElement("article");
    card.className = "branch-card";
    const title = document.createElement("strong");
    title.textContent = branch.name;
    const code = document.createElement("span");
    code.textContent = branch.code;
    const state = document.createElement("small");
    state.textContent = branch.status.replaceAll("_", " ");
    card.append(title, code, state);
    host.append(card);
  });
  const branchSelect = $("#inventory-branch");
  const inviteSelect = $("#invite-branches");
  branchSelect.replaceChildren();
  inviteSelect.replaceChildren();
  branches.filter(b => b.status === "active").forEach(branch => {
    for (const select of [branchSelect, inviteSelect]) {
      const option = document.createElement("option");
      option.value = branch.id;
      option.textContent = branch.name + " (" + branch.code + ")";
      select.append(option);
    }
  });
  inviteSelect.size = Math.min(3, Math.max(2, branches.length));
}

async function loadProducts() {
  if (!activeBusiness) return;
  try {
    const query = $("#product-search").value.trim();
    const result = await api("/businesses/" + activeBusiness.id + "/products?limit=100" + (query ? "&search=" + encodeURIComponent(query) : ""));
    products = result.items;
    renderProducts();
    const select = $("#inventory-product");
    select.replaceChildren();
    products.filter(p => p.active).forEach(p => {
      const option = document.createElement("option");
      option.value = p.id;
      option.textContent = p.name + " · " + p.sku;
      select.append(option);
    });
  } catch (error) {
    showMessage($("#workspace-message"), error.message, "error");
  }
}

function renderProducts() {
  const tbody = $("#product-rows");
  tbody.replaceChildren();
  $("#product-count").textContent = products.length + " products";
  if (!products.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 6;
    cell.className = "empty";
    cell.textContent = "No products yet. Owners can add the first product above.";
    row.append(cell); tbody.append(row); return;
  }
  products.forEach(p => {
    const row = document.createElement("tr");
    const values = [p.name, p.sku, p.barcode || "—", "₹" + p.unit_price, p.tax_rate + "%", p.active ? "Active" : "Archived"];
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 0) cell.className = "product-name";
      if (index === 5) cell.className = p.active ? "active-cell" : "inactive-cell";
      row.append(cell);
    });
    tbody.append(row);
  });
}

async function loadInventory() {
  if (!activeBusiness) return;
  try {
    const result = await api("/businesses/" + activeBusiness.id + "/inventory");
    const tbody = $("#inventory-rows");
    tbody.replaceChildren();
    if (!result.items.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td"); cell.colSpan = 5; cell.className = "empty";
      cell.textContent = "No stock records yet. Add stock for a product and branch.";
      row.append(cell); tbody.append(row); return;
    }
    result.items.forEach(item => {
      const row = document.createElement("tr");
      [item.product.name, branches.find(b => b.id === item.branch_id)?.name || "Assigned branch", item.product.sku, item.quantity, item.reorder_level]
        .forEach(value => { const cell = document.createElement("td"); cell.textContent = value; row.append(cell); });
      tbody.append(row);
    });
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
}

async function authenticate(path, payload) {
  const result = await api(path, { method: "POST", body: JSON.stringify(payload) });
  setSession(result.access_token, result.user);
  await loadWorkspace();
}

$("#show-login").addEventListener("click", () => {
  ["show-login", "show-register", "show-invite"].forEach(id => $("#"+id).classList.toggle("active", id === "show-login"));
  $("#login-form").classList.remove("hidden");
  $("#register-form").classList.add("hidden");
  $("#invite-accept-form").classList.add("hidden");
  showMessage($("#auth-message"), "");
});
$("#show-register").addEventListener("click", () => {
  ["show-login", "show-register", "show-invite"].forEach(id => $("#"+id).classList.toggle("active", id === "show-register"));
  $("#register-form").classList.remove("hidden");
  $("#login-form").classList.add("hidden");
  $("#invite-accept-form").classList.add("hidden");
  showMessage($("#auth-message"), "");
});

$("#show-invite").addEventListener("click", () => {
  ["show-login", "show-register", "show-invite"].forEach(id => $("#"+id).classList.toggle("active", id === "show-invite"));
  $("#login-form").classList.add("hidden");
  $("#register-form").classList.add("hidden");
  $("#invite-accept-form").classList.remove("hidden");
  showMessage($("#auth-message"), "");
});

$("#login-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  try {
    showMessage($("#auth-message"), "Signing in…");
    await authenticate("/auth/login", form);
  } catch (error) { showMessage($("#auth-message"), error.message, "error"); }
});

$("#register-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  if (!form.mobile) delete form.mobile;
  try {
    showMessage($("#auth-message"), "Creating your secure workspace…");
    await authenticate("/auth/register", form);
  } catch (error) { showMessage($("#auth-message"), error.message, "error"); }
});

$("#invite-accept-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  if (!form.mobile) delete form.mobile;
  try {
    showMessage($("#auth-message"), "Validating your invitation…");
    await authenticate("/auth/accept-invitation", form);
  } catch (error) { showMessage($("#auth-message"), error.message, "error"); }
});

$("#business-select").addEventListener("change", async event => {
  try { await selectBusiness(event.target.value); showMessage($("#workspace-message"), "Business switched.", "success"); }
  catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#product-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  if (!form.barcode) delete form.barcode;
  if (!form.category) delete form.category;
  try {
    await api("/businesses/" + activeBusiness.id + "/products", { method: "POST", body: JSON.stringify({ ...form, unit_price: Number(form.unit_price), tax_rate: Number(form.tax_rate) }) });
    event.currentTarget.reset();
    showMessage($("#workspace-message"), "Product saved.", "success");
    await loadProducts();
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#branch-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/businesses/" + activeBusiness.id + "/branches", { method: "POST", body: JSON.stringify(formObject(event.currentTarget)) });
    event.currentTarget.reset();
    const me = await api("/auth/me");
    businesses = me.businesses;
    await selectBusiness(activeBusiness.id);
    $("#mode-pill").textContent = activeBusiness.operating_mode === "multi_branch" ? "Multi-branch" : "Single store";
    showMessage($("#workspace-message"), "Branch created. Business view is now updated.", "success");
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#inventory-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  try {
    await api("/businesses/" + activeBusiness.id + "/inventory", { method: "PUT", body: JSON.stringify({ ...form, quantity: Number(form.quantity), reorder_level: Number(form.reorder_level) }) });
    showMessage($("#workspace-message"), "Branch stock updated.", "success");
    await loadInventory();
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#invite-form").addEventListener("submit", async event => {
  event.preventDefault();
  const selected = Array.from($("#invite-branches").selectedOptions).map(o => o.value);
  if (!selected.length) { showMessage($("#workspace-message"), "Select at least one branch for this team member.", "error"); return; }
  try {
    const form = formObject(event.currentTarget);
    const result = await api("/businesses/" + activeBusiness.id + "/members/invitations", {
      method: "POST", body: JSON.stringify({ email: form.email, role: form.role, branch_ids: selected })
    });
    $("#invite-token").textContent = result.one_time_invitation_token;
    $("#invite-result").classList.remove("hidden");
    showMessage($("#workspace-message"), "Invitation created. Copy the one-time token and share it privately.", "success");
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#copy-invite").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("#invite-token").textContent); showMessage($("#workspace-message"), "Invitation token copied.", "success"); }
  catch { showMessage($("#workspace-message"), "Clipboard access is unavailable. Select and copy the token manually.", "error"); }
});
$("#product-search").addEventListener("input", () => loadProducts());
$("#refresh-products").addEventListener("click", () => loadProducts());
$("#refresh-inventory").addEventListener("click", () => loadInventory());

$("#logout").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* Clear local session even if the server is unreachable. */ }
  accessToken = null; currentUser = null; businesses = []; activeBusiness = null; branches = []; products = [];
  $("#invite-result").classList.add("hidden");
  showAuth();
  showMessage($("#auth-message"), "You have signed out.", "success");
});

// Access token deliberately remains in memory only. Reloading the page requires a fresh sign-in.
