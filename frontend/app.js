const API = "/api/v1";
let accessToken = null;
let accessTokenExpiresAt = 0;
let refreshTimer = null;
let refreshInFlight = null;
let workspaceRefreshInFlight = false;
let currentUser = null;
let businesses = [];
let activeBusiness = null;
let activeRole = null;
let branches = [];
let products = [];
let inventoryItems = [];
let activeProductCategory = "All";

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

async function requestApi(path, options = {}, token = accessToken) {
  const headers = { "Accept": "application/json", ...(options.headers || {}) };
  if (token) headers.Authorization = "Bearer " + token;
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = await fetch(API + path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  const responseText = await response.text();
  let body = {};
  try {
    body = responseText ? JSON.parse(responseText) : {};
  } catch {
    body = { detail: "Unexpected server response." };
  }
  return { response, body };
}

function clearSession() {
  accessToken = null;
  accessTokenExpiresAt = 0;
  if (refreshTimer) window.clearTimeout(refreshTimer);
  refreshTimer = null;
  currentUser = null;
  businesses = [];
  activeBusiness = null;
  activeRole = null;
  branches = [];
  products = [];
}

function setSession(token, user, expiresAt) {
  accessToken = token;
  currentUser = user;
  accessTokenExpiresAt = Number(expiresAt || 0);
  if (refreshTimer) window.clearTimeout(refreshTimer);
  refreshTimer = null;

  if (accessTokenExpiresAt) {
    // Refresh a few minutes before the short-lived API token expires.
    const delay = Math.max(10000, accessTokenExpiresAt * 1000 - Date.now() - 3 * 60 * 1000);
    refreshTimer = window.setTimeout(async () => {
      try {
        await refreshSession();
      } catch {
        clearSession();
        showAuth();
        showMessage($("#auth-message"), "Your session has expired. Please sign in again.", "error");
      }
    }, delay);
  }
}

async function refreshSession() {
  if (refreshInFlight) return refreshInFlight;
  refreshInFlight = (async () => {
    const { response, body } = await requestApi("/auth/refresh", { method: "POST" }, null);
    if (!response.ok || !body.access_token) {
      throw new Error(body.detail || "Your session has expired. Please sign in again.");
    }
    setSession(body.access_token, body.user, body.expires_at);
    return body;
  })().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

async function api(path, options = {}) {
  let result = await requestApi(path, options, accessToken);
  const isAuthEndpoint = [
    "/auth/login", "/auth/accept-invitation", "/auth/refresh",
  ].some(endpoint => path.startsWith(endpoint));

  if (result.response.status === 401 && !isAuthEndpoint) {
    try {
      await refreshSession();
      result = await requestApi(path, options, accessToken);
    } catch (error) {
      clearSession();
      showAuth();
      showMessage($("#auth-message"), "Your session has expired. Please sign in again.", "error");
      throw error;
    }
  }

  if (!result.response.ok) {
    throw new Error(result.body.detail || "Request failed (" + result.response.status + ").");
  }
  return result.body;
}

const WORKSPACE_PAGES = {
  "overview": { title: "Overview", breadcrumb: "WORKSPACE / BUSINESS OVERVIEW" },
  "pos": { title: "Sales & POS", breadcrumb: "WORKSPACE / SALES & POS" },
  "receipt-view": { title: "Bill Details", breadcrumb: "WORKSPACE / TRANSACTIONS / BILL DETAILS" },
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
  const activePage = (["overview", "reports"].includes(requestedPage) && !["owner", "admin", "manager"].includes(activeRole)) ? "pos" : (requestedPage === "customers" && !["owner", "admin", "manager", "cashier"].includes(activeRole) ? "pos" : requestedPage);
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
window.addEventListener("hashchange", activateWorkspacePage);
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
  if (document.querySelector("#master-admin-screen")) document.querySelector("#master-admin-screen").classList.add("hidden");
  workspace.classList.remove("hidden");
  activateWorkspacePage();
}

function showAuth() {
  workspace.classList.add("hidden");
  if (document.querySelector("#master-admin-screen")) document.querySelector("#master-admin-screen").classList.add("hidden");
  authScreen.classList.remove("hidden");
}

function setRoleVisibility() {
  document.querySelectorAll(".owner-only").forEach(el => el.classList.toggle("hidden", !["owner", "admin"].includes(activeRole)));
  document.querySelectorAll(".manager-only").forEach(el => el.classList.toggle("hidden", !["owner", "admin", "manager"].includes(activeRole)));
  document.querySelectorAll(".sales-writer").forEach(el => el.classList.toggle("hidden", !["owner", "admin", "manager", "cashier"].includes(activeRole)));
  document.querySelectorAll(".reports-authorized, .reports-nav-item").forEach(el => el.classList.toggle("hidden", !["owner", "admin", "manager"].includes(activeRole)));
  document.querySelectorAll(".customers-authorized, .customers-nav-item").forEach(el => el.classList.toggle("hidden", !["owner", "admin", "manager", "cashier"].includes(activeRole)));
  document.querySelectorAll(".team-authorized, .team-nav-item").forEach(el => el.classList.toggle("hidden", !["owner", "admin", "manager"].includes(activeRole)));
  const roleSelect = $("#invite-role");
  if (roleSelect) {
    roleSelect.replaceChildren();
    const roles = activeRole === "manager" ? ["cashier", "staff"] : ["manager", "cashier", "staff"];
    roles.forEach(role => {
      const option = document.createElement("option");
      option.value = role;
      option.textContent = role === "manager" ? "Branch Manager" : role === "cashier" ? "Cashier" : "Staff";
      roleSelect.append(option);
    });
  }
}

async function loadWorkspace() {
  const me = await api("/auth/me");
  currentUser = me.user;
  if (me.access_mode === "platform_admin") {
    authScreen.classList.add("hidden");
    workspace.classList.add("hidden");
    if (window.loadMasterAdmin) await window.loadMasterAdmin(me);
    return;
  }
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
  if (window.initDashboardPage) await window.initDashboardPage();
  if (["owner", "admin", "manager"].includes(activeRole)) await loadTeam();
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
    const idText = document.createElement("small");
    idText.className = "branch-id";
    idText.textContent = "Branch ID: " + branch.id;
    const copyId = document.createElement("button");
    copyId.type = "button";
    copyId.className = "secondary branch-copy-id";
    copyId.textContent = "Copy Branch ID";
    copyId.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(branch.id);
        showMessage($("#workspace-message"), "Branch ID copied. Share it only with the assigned employee.", "success");
      } catch {
        showMessage($("#workspace-message"), "Select and copy the Branch ID manually.", "error");
      }
    });
    card.append(title, code, state, idText, copyId);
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
  inviteSelect.size = 1;
  inviteSelect.multiple = false;
  inviteSelect.required = true;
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
  const grid = $("#product-card-grid");
  if (!grid) return;
  const categories = ["All", ...new Set(products.map(p => p.category).filter(Boolean).sort())];
  if (!categories.includes(activeProductCategory)) activeProductCategory = "All";
  const filters = $("#category-filters");
  filters.replaceChildren();
  categories.forEach(category => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "category-filter" + (activeProductCategory === category ? " active" : "");
    button.textContent = category;
    button.addEventListener("click", () => { activeProductCategory = category; renderProducts(); });
    filters.append(button);
  });
  const visible = activeProductCategory === "All" ? products : products.filter(p => p.category === activeProductCategory);
  $("#product-count").textContent = visible.length + " products";
  $("#catalogue-total").textContent = products.length;
  $("#catalogue-categories").textContent = new Set(products.map(p => p.category).filter(Boolean)).size;
  $("#catalogue-low-stock").textContent = inventoryItems.filter(item => Number(item.quantity) <= Number(item.reorder_level)).length;
  grid.replaceChildren();
  if (!visible.length) {
    const empty = document.createElement("div"); empty.className = "panel empty"; empty.textContent = "No products found in this category."; grid.append(empty); return;
  }
  visible.forEach(p => {
    const card = document.createElement("article"); card.className = "product-card";
    const media = document.createElement("div"); media.className = "product-card-media";
    if (p.image_url && /^https:\/\//i.test(p.image_url)) {
      const image = document.createElement("img"); image.src = p.image_url; image.alt = p.name; image.loading = "lazy";
      image.onerror = () => { image.remove(); media.classList.add("image-fallback"); media.textContent = "🛒"; };
      media.append(image);
    } else { media.classList.add("image-fallback"); media.textContent = "🛒"; }
    const body = document.createElement("div"); body.className = "product-card-body";
    const category = document.createElement("span"); category.className = "product-category"; category.textContent = p.category || "Uncategorised";
    const name = document.createElement("strong"); name.textContent = p.name;
    const sku = document.createElement("small"); sku.textContent = p.sku;
    const price = document.createElement("b"); price.textContent = "₹" + Number(p.unit_price).toFixed(2);
    const state = document.createElement("span"); state.className = "product-state " + (p.active ? "active" : "inactive"); state.textContent = p.active ? "Active" : "Archived";
    body.append(category,name,sku,price,state); card.append(media,body); grid.append(card);
  });
}
async function loadInventory() {
  if (!activeBusiness) return;
  try {
    const result = await api("/businesses/" + activeBusiness.id + "/inventory");
    inventoryItems = result.items || [];
    const tbody = $("#inventory-rows");
    tbody.replaceChildren();
    if (!inventoryItems.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td"); cell.colSpan = 6; cell.className = "empty";
      cell.textContent = "No stock records yet. Add stock for a product and branch.";
      row.append(cell); tbody.append(row); return;
    }
    inventoryItems.forEach(item => {
      const row = document.createElement("tr");
      const productCell = document.createElement("td");
      const productWrap = document.createElement("div"); productWrap.className = "inventory-product-cell";
      if (item.product.image_url && /^https:\/\//i.test(item.product.image_url)) {
        const image = document.createElement("img"); image.src = item.product.image_url; image.alt = ""; image.loading = "lazy";
        image.onerror = () => image.remove(); productWrap.append(image);
      }
      const name = document.createElement("strong"); name.textContent = item.product.name;
      productWrap.append(name); productCell.append(productWrap); row.append(productCell);
      [branches.find(b => b.id === item.branch_id)?.name || "Assigned branch", item.product.sku, item.quantity, item.reorder_level]
        .forEach(value => { const cell = document.createElement("td"); cell.textContent = value; row.append(cell); });
      const statusCell = document.createElement("td");
      const low = Number(item.quantity) <= Number(item.reorder_level);
      const status = document.createElement("span"); status.className = "stock-status " + (low ? "low" : "healthy");
      status.textContent = low ? "Low stock" : "In stock"; statusCell.append(status); row.append(statusCell);
      tbody.append(row);
    });
    $("#catalogue-low-stock").textContent = inventoryItems.filter(item => Number(item.quantity) <= Number(item.reorder_level)).length;
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
}

async function authenticate(path, payload) {
  const result = await api(path, { method: "POST", body: JSON.stringify(payload) });
  setSession(result.access_token, result.user, result.expires_at);
  await loadWorkspace();
}

$("#show-login").addEventListener("click", () => {
  ["show-login", "show-invite"].forEach(id => $("#"+id).classList.toggle("active", id === "show-login"));
  $("#login-form").classList.remove("hidden");
  $("#invite-accept-form").classList.add("hidden");
  showMessage($("#auth-message"), "");
});

$("#show-invite").addEventListener("click", () => {
  ["show-login", "show-invite"].forEach(id => $("#"+id).classList.toggle("active", id === "show-invite"));
  $("#login-form").classList.add("hidden");
  $("#invite-accept-form").classList.remove("hidden");
  showMessage($("#auth-message"), "");
});

$("#login-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  try {
    showMessage($("#auth-message"), "Checking your account and opening your workspace…");
    await authenticate("/auth/login", form);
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
  if (!form.image_url) delete form.image_url;
  try {
    await api("/businesses/" + activeBusiness.id + "/products", { method: "POST", body: JSON.stringify({ ...form, unit_price: Number(form.unit_price), tax_rate: Number(form.tax_rate) }) });
    event.currentTarget.reset();
    showMessage($("#workspace-message"), "Product saved.", "success");
    await Promise.all([loadProducts(), window.refreshPosData ? window.refreshPosData() : Promise.resolve()]);
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

$("#inventory-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = formObject(event.currentTarget);
  try {
    await api("/businesses/" + activeBusiness.id + "/inventory", { method: "PUT", body: JSON.stringify({ ...form, quantity: Number(form.quantity), reorder_level: Number(form.reorder_level) }) });
    showMessage($("#workspace-message"), "Branch stock updated.", "success");
    await Promise.all([loadInventory(), window.refreshPosData ? window.refreshPosData() : Promise.resolve()]);
  } catch (error) { showMessage($("#workspace-message"), error.message, "error"); }
});

async function loadTeam() {
  if (!activeBusiness || !["owner", "admin", "manager"].includes(activeRole)) return;
  try {
    const [result, invitationResult] = await Promise.all([
      api("/businesses/" + activeBusiness.id + "/members"),
      api("/businesses/" + activeBusiness.id + "/members/invitations")
    ]);
    const tbody = $("#team-member-rows");
    tbody.replaceChildren();
    const branchNames = new Map(branches.map(branch => [branch.id, branch.name]));
    (result.items || []).forEach(member => {
      const row = document.createElement("tr");
      const person = document.createElement("td");
      const name = document.createElement("strong"); name.textContent = member.name;
      const email = document.createElement("small"); email.textContent = member.email;
      person.append(name, email); row.append(person);
      const role = document.createElement("td"); role.textContent = member.role.replaceAll("_", " ").replace(/\\b\\w/g, x => x.toUpperCase()); row.append(role);
      const parent = (result.items || []).find(item => item.membership_id === member.reports_to_membership_id);
      const reports = document.createElement("td"); reports.textContent = parent ? parent.name : "—"; row.append(reports);
      const branch = document.createElement("td"); branch.textContent = (member.branch_ids || []).map(id => branchNames.get(id) || "Assigned branch").join(", ") || "All branches"; row.append(branch);
      const status = document.createElement("td"); status.textContent = member.status === "active" ? member.account_status : member.status; row.append(status);
      const actions = document.createElement("td");
      if (["owner", "admin"].includes(activeRole) && !["owner", "admin"].includes(member.role)) {
        const edit = document.createElement("button"); edit.type = "button"; edit.className = "secondary"; edit.textContent = "Edit role";
        edit.addEventListener("click", async () => {
          const roleChoice = prompt("Enter role: manager, cashier or staff", member.role);
          if (!roleChoice) return;
          const nextRole = roleChoice.trim().toLowerCase();
          if (!["manager", "cashier", "staff"].includes(nextRole)) { showMessage($("#team-message"), "Choose manager, cashier or staff.", "error"); return; }
          const parents = (result.items || []).filter(x => ["owner", "admin", "manager"].includes(x.role) && x.status === "active");
          const parentList = parents.map((x, i) => (i + 1) + ". " + x.name + " (" + x.role + ")").join("\\n");
          const parentNumber = prompt("Choose reporting manager number:\\n" + parentList, String(Math.max(1, parents.findIndex(x => x.membership_id === member.reports_to_membership_id) + 1)));
          const parent = parents[Number(parentNumber) - 1];
          if (!parent) { showMessage($("#team-message"), "Select a valid reporting manager.", "error"); return; }
          try {
            await api("/businesses/" + activeBusiness.id + "/members/" + member.membership_id + "/role", {method:"PATCH", body:JSON.stringify({role:nextRole, reports_to_membership_id:parent.membership_id})});
            showMessage($("#team-message"), "Team role updated.", "success"); await loadTeam();
          } catch(error) { showMessage($("#team-message"), error.message, "error"); }
        });
        actions.append(edit);
        const branchesButton = document.createElement("button"); branchesButton.type = "button"; branchesButton.className = "secondary"; branchesButton.textContent = "Branches";
        branchesButton.addEventListener("click", async () => {
          const choices = branches.filter(x => x.status === "active");
          const list = choices.map((x,i)=>(i+1)+". "+x.name).join("\\n");
          const answer = prompt("Enter branch numbers separated by commas:\\n"+list, choices.map((x,i)=>(member.branch_ids||[]).includes(x.id)?i+1:null).filter(Boolean).join(","));
          if (answer === null) return;
          const selected = answer.split(",").map(x=>Number(x.trim())).filter(Number.isInteger).map(n=>choices[n-1]).filter(Boolean);
          if (!selected.length) { showMessage($("#team-message"), "Select at least one valid branch.", "error"); return; }
          try {
            await api("/businesses/" + activeBusiness.id + "/members/" + member.membership_id + "/branches", {method:"PUT", body:JSON.stringify({branch_ids:selected.map(x=>x.id)})});
            showMessage($("#team-message"), "Branch access updated.", "success"); await loadTeam();
          } catch(error) { showMessage($("#team-message"), error.message, "error"); }
        });
        actions.append(branchesButton);
        const toggle = document.createElement("button"); toggle.type = "button"; toggle.className = "secondary"; toggle.textContent = member.status === "active" ? "Deactivate" : "Reactivate";
        toggle.addEventListener("click", async () => {
          const active = member.status !== "active";
          if (!confirm((active ? "Reactivate " : "Deactivate ") + member.name + "?")) return;
          try {
            await api("/businesses/" + activeBusiness.id + "/members/" + member.membership_id + "/status", {method:"PATCH", body:JSON.stringify({active})});
            showMessage($("#team-message"), "Team member status updated.", "success"); await loadTeam();
          } catch(error) { showMessage($("#team-message"), error.message, "error"); }
        });
        actions.append(toggle);
      }
      row.append(actions);
      tbody.append(row);
    });
    if (!tbody.children.length) {
      const row = document.createElement("tr"); const cell = document.createElement("td");
      cell.colSpan = 6; cell.className = "empty"; cell.textContent = "No team members found."; row.append(cell); tbody.append(row);
    }
    const inviteRows = $("#team-invitation-rows");
    inviteRows.replaceChildren();
    (invitationResult.items || []).forEach(invite => {
      const row = document.createElement("tr");
      const emailCell = document.createElement("td"); emailCell.textContent = invite.email; row.append(emailCell);
      const roleCell = document.createElement("td"); roleCell.textContent = invite.role; row.append(roleCell);
      const expiryCell = document.createElement("td"); expiryCell.textContent = new Date(invite.expires_at).toLocaleString(); row.append(expiryCell);
      const actionCell = document.createElement("td");
      const cancel = document.createElement("button"); cancel.type="button"; cancel.className="secondary"; cancel.textContent="Cancel";
      cancel.addEventListener("click", async () => {
        if (!confirm("Cancel invitation for " + invite.email + "?")) return;
        try {
          await api("/businesses/" + activeBusiness.id + "/members/invitations/" + invite.invitation_id, {method:"DELETE"});
          showMessage($("#team-message"), "Invitation cancelled.", "success"); await loadTeam();
        } catch(error) { showMessage($("#team-message"), error.message, "error"); }
      });
      actionCell.append(cancel); row.append(actionCell); inviteRows.append(row);
    });
    if (!inviteRows.children.length) {
      const row=document.createElement("tr"), cell=document.createElement("td"); cell.colSpan=4; cell.className="empty"; cell.textContent="No pending invitations."; row.append(cell); inviteRows.append(row);
    }
  } catch (error) {
    showMessage($("#team-message"), error.message, "error");
  }
}

$("#invite-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const form = formObject(event.currentTarget);
    const result = await api("/businesses/" + activeBusiness.id + "/members/invitations", {
      method: "POST",
      body: JSON.stringify({ email: form.email, role: form.role, branch_ids: [form.branch_id] })
    });
    $("#invite-token").textContent = result.one_time_invitation_token;
    $("#invite-result").classList.remove("hidden");
    showMessage($("#team-message"), "Invitation created. Copy the one-time token and share it privately.", "success");
    event.currentTarget.reset();
    await loadTeam();
  } catch (error) { showMessage($("#team-message"), error.message, "error"); }
});

$("#team-refresh").addEventListener("click", () => loadTeam());
$("#team-invites-refresh").addEventListener("click", () => loadTeam());
$("#copy-invite").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("#invite-token").textContent); showMessage($("#workspace-message"), "Invitation token copied.", "success"); }
  catch { showMessage($("#workspace-message"), "Clipboard access is unavailable. Select and copy the token manually.", "error"); }
});
$("#product-search").addEventListener("input", () => loadProducts());
$("#refresh-products").addEventListener("click", () => loadProducts());
$("#refresh-inventory").addEventListener("click", () => loadInventory());

$("#logout").addEventListener("click", async () => {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* Clear local session even if the server is unreachable. */ }
  clearSession();
  $("#invite-result").classList.add("hidden");
  showAuth();
  showMessage($("#auth-message"), "You have signed out.", "success");
});

async function restoreSessionOnLoad() {
  try {
    await refreshSession();
    await loadWorkspace();
  } catch {
    clearSession();
    showAuth();
  }
}

async function refreshWorkspaceData() {
  if (!accessToken || !activeBusiness || document.hidden || workspaceRefreshInFlight) return;
  workspaceRefreshInFlight = true;
  try {
    await Promise.all([loadProducts(), loadInventory()]);
    if (window.refreshPosData) await window.refreshPosData();
    if (window.refreshCustomerData && window.location.hash === "#customers") {
      await window.refreshCustomerData();
    }
    if (window.refreshDashboardData && window.location.hash === "#overview") {
      await window.refreshDashboardData();
    }
  } catch (error) {
    showMessage($("#workspace-message"), error.message, "error");
  } finally {
    workspaceRefreshInFlight = false;
  }
}

window.refreshWorkspaceData = refreshWorkspaceData;

// Poll data in the background while the workspace is open. No full-page reload is performed.
window.setInterval(refreshWorkspaceData, 30000);
document.addEventListener("visibilitychange", () => {
  if (document.hidden || !accessToken) return;
  if (accessTokenExpiresAt && accessTokenExpiresAt * 1000 - Date.now() < 3 * 60 * 1000) {
    refreshSession().catch(() => {
      clearSession();
      showAuth();
    });
  }
  refreshWorkspaceData();
});

restoreSessionOnLoad();


// Shared authenticated API for the separate Master Admin control center.
window.retailApi = api;
window.retailSignOut = async function () {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* clear local state even if offline */ }
  clearSession();
  showAuth();
  showMessage($("#auth-message"), "You have signed out.", "success");
};
