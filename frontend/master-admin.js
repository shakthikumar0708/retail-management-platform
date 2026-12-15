(() => {
  const $ = (selector) => document.querySelector(selector);
  const screen = $("#master-admin-screen");
  if (!screen) return;
  let selectedBusiness = null;
  let businesses = [];
  let branches = [];
  let members = [];

  function message(text, kind = "info") {
    const node = $("#master-message");
    node.textContent = text || "";
    node.className = "message " + (text ? kind : "");
  }
  function cell(row, value, className = "") {
    const td = document.createElement("td");
    td.textContent = value == null || value === "" ? "—" : String(value);
    if (className) td.className = className;
    row.append(td);
    return td;
  }
  function actionButton(label, action, className = "secondary") {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    button.addEventListener("click", action);
    return button;
  }
  async function api(path, options) {
    if (!window.retailApi) throw new Error("The secure API client is not available.");
    return window.retailApi(path, options || {});
  }
  function showPage(name) {
    document.querySelectorAll(".master-page").forEach(page => page.classList.toggle("hidden", page.id !== "master-" + name));
    document.querySelectorAll("[data-master-page]").forEach(link => link.classList.toggle("active", link.dataset.masterPage === name));
    $("#master-page-title").textContent = name === "overview" ? "Master Admin Overview" : name === "businesses" ? "Business Management" : name === "accounts" ? "Accounts & Hierarchy" : name === "platform-admins" ? "Platform Masters" : "Premium & Subscriptions";
  }
  async function loadOverview() {
    const [stats, result] = await Promise.all([api("/master/overview"), api("/master/businesses")]);
    $("#master-stat-businesses").textContent = stats.businesses;
    $("#master-stat-branches").textContent = stats.branches;
    $("#master-stat-users").textContent = stats.users;
    $("#master-stat-invites").textContent = stats.pending_invitations;
    businesses = result.items || [];
    renderBusinessRows($("#master-overview-business-rows"), true);
    renderBusinessRows($("#master-business-rows"), false);
  }
  function renderBusinessRows(tbody, overview) {
    tbody.replaceChildren();
    if (!businesses.length) {
      const row = document.createElement("tr");
      cell(row, "No businesses created yet.", "empty");
      tbody.append(row);
      return;
    }
    businesses.forEach(item => {
      const row = document.createElement("tr");
      cell(row, item.name);
      if (overview) cell(row, item.operating_mode === "multi_branch" ? "Multi-branch" : "Single store");
      cell(row, item.branch_count);
      cell(row, item.user_count);
      cell(row, item.status);
      const action = document.createElement("td");
      action.append(actionButton("Manage", () => selectBusiness(item.id)));
      row.append(action);
      tbody.append(row);
    });
  }
  async function selectBusiness(id) {
    selectedBusiness = businesses.find(item => item.id === id);
    if (!selectedBusiness) return;
    showPage("businesses");
    $("#master-selected-name").textContent = selectedBusiness.name;
    $("#master-selected-meta").textContent = selectedBusiness.id + " · " + selectedBusiness.status;
    $("#master-business-detail").classList.remove("hidden");
    $("#master-invite-result").classList.add("hidden");
    try {
      const [branchResult, memberResult] = await Promise.all([
        api("/master/businesses/" + id + "/branches"),
        api("/master/businesses/" + id + "/members")
      ]);
      branches = branchResult.items || [];
      members = memberResult.items || [];
      renderBranches();
      renderMembers();
      populateInviteOptions();
    } catch (error) { message(error.message, "error"); }
  }
  function renderBranches() {
    const list = $("#master-branch-list");
    list.replaceChildren();
    branches.forEach(branch => {
      const chip = document.createElement("span");
      chip.className = "master-chip";
      chip.textContent = branch.name + " · " + branch.code;
      list.append(chip);
    });
    const select = $("#master-invite-branch");
    select.replaceChildren();
    branches.filter(b => b.status === "active").forEach(branch => {
      const option = document.createElement("option");
      option.value = branch.id;
      option.textContent = branch.name + " (" + branch.code + ")";
      select.append(option);
    });
  }
  function renderMembers() {
    const tbody = $("#master-member-rows");
    tbody.replaceChildren();
    const byId = new Map(members.map(member => [member.membership_id, member]));
    if (!members.length) {
      const row = document.createElement("tr");
      cell(row, "No active or invited users yet.", "empty");
      tbody.append(row);
      return;
    }
    members.forEach(member => {
      const row = document.createElement("tr");
      const person = document.createElement("td");
      const strong = document.createElement("strong"); strong.textContent = member.name;
      const small = document.createElement("small"); small.textContent = member.email + (member.mobile ? " · " + member.mobile : "");
      person.append(strong, small); row.append(person);
      cell(row, member.role.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()));
      const parent = byId.get(member.reports_to_membership_id);
      cell(row, parent ? parent.name : "—");
      cell(row, member.status === "active" ? member.account_status : member.status);
      const action = document.createElement("td");
      if (member.account_status !== "disabled") {
        action.append(actionButton("Suspend", async () => {
          if (!confirm("Suspend " + member.name + "'s login access?")) return;
          try {
            await api("/master/users/" + member.user_id + "/status", { method: "PATCH", body: JSON.stringify({ active: false }) });
            message("Account suspended and active sessions revoked.", "success");
            await selectBusiness(selectedBusiness.id);
            await loadOverview();
          } catch (error) { message(error.message, "error"); }
        }));
      } else {
        action.append(actionButton("Reactivate", async () => {
          try {
            await api("/master/users/" + member.user_id + "/status", { method: "PATCH", body: JSON.stringify({ active: true }) });
            message("Account reactivated.", "success");
            await selectBusiness(selectedBusiness.id);
            await loadOverview();
          } catch (error) { message(error.message, "error"); }
        }));
      }
      row.append(action);
      tbody.append(row);
    });
  }
  function populateInviteOptions() {
    const select = $("#master-reports-to");
    select.replaceChildren();
    const blank = document.createElement("option"); blank.value = ""; blank.textContent = "No reporting manager"; select.append(blank);
    members.filter(m => m.status === "active" && ["owner", "admin", "manager"].includes(m.role)).forEach(member => {
      const option = document.createElement("option");
      option.value = member.membership_id;
      option.textContent = member.name + " · " + member.role;
      select.append(option);
    });
  }
  function syncRoleFields() {
    const role = $("#master-invite-form [name=role]").value;
    const businessWide = ["owner", "admin"].includes(role);
    $("#master-branch-field").classList.toggle("hidden", businessWide);
    $("#master-reports-field").classList.toggle("hidden", businessWide);
    $("#master-invite-branch").required = !businessWide;
  }
  document.querySelectorAll("[data-master-page]").forEach(link => link.addEventListener("click", event => {
    event.preventDefault(); showPage(link.dataset.masterPage);
  }));
  document.querySelectorAll("[data-master-go]").forEach(button => button.addEventListener("click", () => showPage(button.dataset.masterGo)));
  $("#master-business-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      const created = await api("/master/businesses", { method: "POST", body: JSON.stringify(form) });
      event.currentTarget.reset();
      message("Business created. Now create its Business Owner invitation.", "success");
      await loadOverview();
      await selectBusiness(created.id);
    } catch (error) { message(error.message, "error"); }
  });
  $("#master-branch-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (!selectedBusiness) return;
    const form = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/master/businesses/" + selectedBusiness.id + "/branches", { method: "POST", body: JSON.stringify(form) });
      event.currentTarget.reset();
      message("Branch created.", "success");
      await selectBusiness(selectedBusiness.id);
      await loadOverview();
    } catch (error) { message(error.message, "error"); }
  });
  $("#master-invite-form [name=role]").addEventListener("change", syncRoleFields);
  $("#master-invite-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (!selectedBusiness) return;
    const form = Object.fromEntries(new FormData(event.currentTarget).entries());
    const role = form.role;
    const payload = { email: form.email, role, branch_ids: ["owner", "admin"].includes(role) ? [] : [form.branch_id] };
    if (form.reports_to_membership_id && !["owner", "admin"].includes(role)) payload.reports_to_membership_id = form.reports_to_membership_id;
    try {
      const result = await api("/master/businesses/" + selectedBusiness.id + "/invitations", { method: "POST", body: JSON.stringify(payload) });
      $("#master-invite-token").textContent = result.one_time_invitation_token;
      $("#master-invite-result").classList.remove("hidden");
      message("Invitation created. Copy the token and share it privately.", "success");
      event.currentTarget.reset(); syncRoleFields();
      await selectBusiness(selectedBusiness.id);
    } catch (error) { message(error.message, "error"); }
  });
  $("#master-copy-invite").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("#master-invite-token").textContent); message("Invitation token copied.", "success"); }
    catch { message("Clipboard unavailable. Select and copy the token manually.", "error"); }
  });

  async function loadSubscriptions() {
    const [planResult, subResult] = await Promise.all([api("/master/subscription-plans"), api("/master/subscriptions")]);
    const plans = planResult.items || [];
    const planCards = $("#master-plan-cards");
    planCards.replaceChildren();
    plans.forEach(plan => {
      const card = document.createElement("article"); card.className = "subscription-plan-card";
      const name = document.createElement("strong"); name.textContent = plan.name;
      const price = document.createElement("b"); price.textContent = "₹" + Number(plan.price_amount).toFixed(2) + " / " + plan.billing_interval;
      const details = document.createElement("small"); details.textContent = "Trial " + plan.trial_days + " days · Grace " + plan.grace_days + " days · " + (plan.active ? "Active" : "Inactive");
      card.append(name, price, details); planCards.append(card);
    });
    const planSelect = $("#subscription-plan"); planSelect.replaceChildren();
    plans.filter(p => p.active).forEach(p => { const o=document.createElement("option");o.value=p.id;o.textContent=p.name+" — ₹"+p.price_amount+"/"+p.billing_interval;planSelect.append(o); });
    const businessSelect = $("#subscription-business"); businessSelect.replaceChildren();
    businesses.filter(b => b.status === "active").forEach(b => { const o=document.createElement("option");o.value=b.id;o.textContent=b.name;businessSelect.append(o); });
    const tbody = $("#master-subscription-rows"); tbody.replaceChildren();
    (subResult.items || []).forEach(item => {
      const row=document.createElement("tr");
      [item.business_name, item.plan ? item.plan.name : "—", item.status, new Date(item.current_period_end).toLocaleDateString(), item.days_remaining].forEach(v=>cell(row,v));
      tbody.append(row);
    });
    if (!tbody.children.length) { const row=document.createElement("tr");cell(row,"No subscriptions assigned yet.","empty");tbody.append(row); }
  }
  $("#master-plan-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form=event.currentTarget; const values=Object.fromEntries(new FormData(form).entries());
    const payload={
      code: values.code, name: values.name, price_amount: values.price_amount,
      billing_interval: values.billing_interval, trial_days: Number(values.trial_days),
      grace_days: Number(values.grace_days),
      limits: {branches:Number(values.max_branches),users:Number(values.max_users)},
      features: {advanced_reports:form.elements.advanced_reports.checked,stock_transfers:form.elements.stock_transfers.checked}
    };
    try { await api("/master/subscription-plans",{method:"POST",body:JSON.stringify(payload)});form.reset();message("Premium plan created.","success");await loadSubscriptions(); }
    catch(error){message(error.message,"error");}
  });
  $("#master-subscription-form").addEventListener("submit", async event => {
    event.preventDefault();
    const values=Object.fromEntries(new FormData(event.currentTarget).entries());
    try { await api("/master/businesses/"+values.business_id+"/subscription",{method:"PUT",body:JSON.stringify({plan_id:values.plan_id,auto_renew:event.currentTarget.elements.auto_renew.checked})});message("Subscription assigned. Renewal date has been set.","success");await loadSubscriptions(); }
    catch(error){message(error.message,"error");}
  });

  async function loadPlatformAdmins() {
    const result = await api("/master/platform-admins");
    const tbody = $("#master-platform-admin-rows");
    tbody.replaceChildren();
    (result.items || []).forEach(item => {
      const row = document.createElement("tr");
      const person = document.createElement("td");
      const strong = document.createElement("strong"); strong.textContent = item.name;
      const small = document.createElement("small"); small.textContent = item.email;
      person.append(strong, small); row.append(person);
      cell(row, item.role === "super_admin" ? "Super Platform Master" : "Platform Master");
      cell(row, item.active ? "Active" : "Disabled");
      const action = document.createElement("td");
      if (item.role !== "super_admin") action.append(actionButton(item.active ? "Revoke access" : "Restore access", async () => {
        if (!confirm((item.active ? "Revoke" : "Restore") + " Platform Master access for " + item.email + "?")) return;
        try {
          await api("/master/platform-admins/" + item.user_id + "/status", {method:"PATCH",body:JSON.stringify({active:!item.active})});
          message("Platform Master access updated.","success");
          await loadPlatformAdmins();
        } catch(error) { message(error.message,"error"); }
      }));
      row.append(action); tbody.append(row);
    });
    if (!tbody.children.length) { const row=document.createElement("tr");cell(row,"No Platform Masters yet.","empty");tbody.append(row); }
  }
  $("#master-platform-admin-form").addEventListener("submit", async event => {
    event.preventDefault();
    const values=Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/master/platform-admins",{method:"POST",body:JSON.stringify({email:values.email})});
      event.currentTarget.reset();
      message("Platform Master access granted to the existing account.","success");
      await loadPlatformAdmins();
    } catch(error) { message(error.message,"error"); }
  });
\n  $("#master-logout").addEventListener("click", () => window.retailSignOut && window.retailSignOut());
  window.loadMasterAdmin = async function () {
    screen.classList.remove("hidden");
    showPage("overview");
    syncRoleFields();
    try {
      const identity = await api("/auth/me");
      const isSuper = identity.platform_admin_role === "super_admin";
      $("#master-platform-admins-nav").classList.toggle("hidden", !isSuper);
      await loadOverview(); await loadSubscriptions();
      if (isSuper) await loadPlatformAdmins();
    } catch (error) { message(error.message, "error"); }
  };
})();
