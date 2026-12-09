const API = "http://localhost:8000";
async function loadSummary() {
  try {
    const response = await fetch(API + "/api/v1/dashboard/summary");
    if (!response.ok) return;
    const data = await response.json();
    if (data.data_mode === "sample") {
      document.getElementById("salesValue").textContent =
        new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(data.gross_sales);
    }
  } catch {
    // Dashboard remains usable as a static UI preview when the API is not running.
  }
}
document.getElementById("newSale").addEventListener("click", () => {
  window.alert("POS billing is part of the next implementation milestone.");
});
document.getElementById("branchFilter").addEventListener("change", (event) => {
  const label = event.target.selectedOptions[0].text;
  window.alert("Selected view: " + label + ". Branch-scoped live data will be connected with authentication and RBAC.");
});
document.getElementById("periodFilter").addEventListener("change", (event) => {
  const label = event.target.selectedOptions[0].text;
  window.alert("Selected reporting period: " + label + ". This preview chart currently shows illustrative data.");
});
loadSummary();
