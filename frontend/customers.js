let createdMembershipCard = null;
let customerSearchTimer = null;
let customerDuplicateTimer = null;

function customerMessage(selector, message, kind = "info") {
  const node = $(selector);
  if (node) showMessage(node, message, kind);
}

function normalizeCustomerMobile(value) {
  let digits = String(value || "").replace(/\D/g, "");
  if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
  else if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
  return digits;
}

async function findCustomers(search, limit = 10) {
  const term = String(search || "").trim();
  if (term.length < 2 || !activeBusiness) return [];
  const result = await api(
    "/businesses/" + activeBusiness.id + "/customers?search=" + encodeURIComponent(term) + "&limit=" + limit
  );
  return result.items || [];
}

function renderDuplicateMatch(customer) {
  const host = $("#customer-duplicate-match");
  host.replaceChildren();
  if (!customer) {
    host.classList.add("hidden");
    return;
  }
  const title = document.createElement("strong");
  title.textContent = "This mobile number is already registered.";
  const details = document.createElement("p");
  details.textContent = customer.full_name + " · " + customer.mobile + " · Card " + customer.card_code + " · " + customer.points_balance + " points";
  const action = document.createElement("button");
  action.type = "button";
  action.className = "secondary";
  action.textContent = "View member points";
  action.addEventListener("click", () => loadCustomerPoints(customer.id));
  host.append(title, details, action);
  host.classList.remove("hidden");
}

async function checkDuplicateMobile() {
  const mobile = $("#customer-form").elements.namedItem("mobile").value;
  const normalized = normalizeCustomerMobile(mobile);
  if (normalized.length < 7) {
    renderDuplicateMatch(null);
    return;
  }
  try {
    const matches = await findCustomers(mobile, 10);
    const existing = matches.find(item => normalizeCustomerMobile(item.mobile) === normalized);
    renderDuplicateMatch(existing || null);
  } catch {
    // Submission still has a server-side duplicate check.
  }
}

async function loadCustomers() {
  if (!activeBusiness) return;
  const params = new URLSearchParams();
  const search = ($("#customer-search").value || "").trim();
  if (search) params.set("search", search);
  params.set("limit", "200");
  try {
    const result = await api("/businesses/" + activeBusiness.id + "/customers?" + params.toString());
    const tbody = $("#customer-rows");
    tbody.replaceChildren();
    if (!result.items.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 6;
      cell.className = "empty";
      cell.textContent = "No customer memberships found. Create the first membership card above.";
      row.append(cell);
      tbody.append(row);
    } else {
      result.items.forEach(customer => {
        const row = document.createElement("tr");
        [
          customer.full_name,
          customer.mobile,
          customer.card_code + (customer.card_aliases?.length ? " · +" + customer.card_aliases.length + " old card(s)" : ""),
          String(customer.points_balance),
          customer.status.toUpperCase(),
        ].forEach((value, index) => {
          const cell = document.createElement("td");
          cell.textContent = value;
          if (index === 2) cell.className = "membership-code-cell";
          if (index === 3) cell.className = "points-cell";
          row.append(cell);
        });
        const actionCell = document.createElement("td");
        const view = document.createElement("button");
        view.type = "button";
        view.className = "secondary customer-points-action";
        view.textContent = "View points";
        view.addEventListener("click", () => loadCustomerPoints(customer.id));
        actionCell.append(view);
        row.append(actionCell);
        tbody.append(row);
      });
    }
    customerMessage("#customers-message", "Showing " + result.items.length + " customer(s).", "success");
  } catch (error) {
    customerMessage("#customers-message", error.message, "error");
  }
}

function showCreatedMembershipCard(customer) {
  createdMembershipCard = customer;
  const host = $("#customer-card-created");
  host.replaceChildren();
  const name = document.createElement("span");
  name.textContent = customer.full_name + " · " + customer.mobile;
  const card = document.createElement("strong");
  card.className = "membership-card-code";
  card.textContent = customer.card_code;
  const points = document.createElement("small");
  points.textContent = "Starting points: " + customer.points_balance;
  host.append(name, card, points);
  $("#customer-created").classList.remove("hidden");
}

async function loadCustomerPoints(customerId) {
  if (!activeBusiness || !customerId) return;
  try {
    const result = await api(
      "/businesses/" + activeBusiness.id + "/customers/" + customerId + "/points?limit=100"
    );
    const customer = result.customer;
    $("#points-current-balance").textContent = customer.points_balance + " available points";
    const summary = $("#points-member-summary");
    summary.replaceChildren();
    const name = document.createElement("strong");
    name.textContent = customer.full_name;
    const details = document.createElement("span");
    details.textContent = customer.mobile + " · " + customer.card_code;
    summary.append(name, details);
    summary.classList.remove("empty");

    const tbody = $("#customer-points-rows");
    tbody.replaceChildren();
    if (!result.items.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 4;
      cell.className = "empty";
      cell.textContent = "No points transactions yet. Points are added after a completed member sale.";
      row.append(cell);
      tbody.append(row);
    } else {
      result.items.forEach(entry => {
        const row = document.createElement("tr");
        const date = entry.created_at ? new Date(entry.created_at).toLocaleString("en-IN") : "—";
        const type = entry.entry_type.replaceAll("_", " ").toUpperCase();
        [date, type, entry.description, (entry.points_delta > 0 ? "+" : "") + entry.points_delta].forEach((value, index) => {
          const cell = document.createElement("td");
          cell.textContent = value;
          if (index === 3) cell.className = entry.points_delta > 0 ? "points-cell" : "points-negative-cell";
          row.append(cell);
        });
        tbody.append(row);
      });
    }
    customerMessage("#customer-points-message", "Points statement loaded.", "success");
    $("#customer-points-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    customerMessage("#customer-points-message", error.message, "error");
  }
}

$("#customer-form").addEventListener("submit", async event => {
  event.preventDefault();
  const formElement = event.currentTarget;
  const form = Object.fromEntries(new FormData(formElement).entries());
  const button = formElement.querySelector('button[type="submit"]');
  button.disabled = true;
  renderDuplicateMatch(null);
  try {
    const customer = await api("/businesses/" + activeBusiness.id + "/customers", {
      method: "POST",
      body: JSON.stringify(form),
    });
    formElement.reset();
    $("#customer-created").classList.remove("hidden");
    showCreatedMembershipCard(customer);
    customerMessage("#customer-form-message", "Membership card created successfully.", "success");
    await loadCustomers();
  } catch (error) {
    customerMessage("#customer-form-message", error.message, "error");
    if (error.message.includes("already has a membership card")) {
      await checkDuplicateMobile();
    }
  } finally {
    button.disabled = false;
  }
});

$("#customer-form").elements.namedItem("mobile").addEventListener("input", () => {
  if (customerDuplicateTimer) window.clearTimeout(customerDuplicateTimer);
  customerDuplicateTimer = window.setTimeout(checkDuplicateMobile, 350);
});
$("#customer-form").elements.namedItem("mobile").addEventListener("blur", checkDuplicateMobile);

$("#copy-customer-card").addEventListener("click", async () => {
  if (!createdMembershipCard) return;
  try {
    await navigator.clipboard.writeText(createdMembershipCard.card_code);
    customerMessage("#customer-form-message", "Card number copied.", "success");
  } catch {
    customerMessage("#customer-form-message", "Select and copy the card number manually.", "error");
  }
});

$("#customer-search").addEventListener("input", () => {
  if (customerSearchTimer) window.clearTimeout(customerSearchTimer);
  customerSearchTimer = window.setTimeout(loadCustomers, 220);
});
$("#customer-refresh").addEventListener("click", loadCustomers);

window.initCustomerPage = async function() {
  await loadCustomers();
};
window.refreshCustomerData = loadCustomers;
