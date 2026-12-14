let createdMembershipCard = null;

function customerMessage(selector, message, kind = "info") {
  const node = $(selector);
  if (node) showMessage(node, message, kind);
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
      cell.colSpan = 5;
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
          customer.card_code,
          String(customer.points_balance),
          customer.status.toUpperCase(),
        ].forEach((value, index) => {
          const cell = document.createElement("td");
          cell.textContent = value;
          if (index === 2) cell.className = "membership-code-cell";
          if (index === 3) cell.className = "points-cell";
          row.append(cell);
        });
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

$("#customer-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = Object.fromEntries(new FormData(event.currentTarget).entries());
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const customer = await api("/businesses/" + activeBusiness.id + "/customers", {
      method: "POST",
      body: JSON.stringify(form),
    });
    event.currentTarget.reset();
    showCreatedMembershipCard(customer);
    customerMessage("#customer-form-message", "Membership card created successfully.", "success");
    await loadCustomers();
  } catch (error) {
    customerMessage("#customer-form-message", error.message, "error");
  } finally {
    button.disabled = false;
  }
});

$("#copy-customer-card").addEventListener("click", async () => {
  if (!createdMembershipCard) return;
  try {
    await navigator.clipboard.writeText(createdMembershipCard.card_code);
    customerMessage("#customer-form-message", "Card number copied.", "success");
  } catch {
    customerMessage("#customer-form-message", "Select and copy the card number manually.", "error");
  }
});

$("#customer-search").addEventListener("input", loadCustomers);
$("#customer-refresh").addEventListener("click", loadCustomers);

window.initCustomerPage = async function() {
  await loadCustomers();
};
window.refreshCustomerData = loadCustomers;
