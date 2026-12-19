(function () {
  "use strict";
  const { esc, fmtNum, todayIso, currentMonthIso, roleLabel, statusBadge, categoryBadge, expiryBadge, toast, openModal, closeModal, initSignaturePad } = UI;

  function itemDetailsLine(it) {
    if (it.category === "groceries") {
      const parts = [];
      if (it.is_staple) parts.push("Staple");
      if (it.expiry_date) parts.push(`Exp: ${it.expiry_date}`);
      return parts.join(" · ");
    }
    if (it.category === "clothes") {
      const parts = [it.clothing_size, it.clothing_gender, it.wash_status].filter(Boolean);
      if (it.senior_friendly) parts.push("Senior-friendly");
      return parts.join(" · ");
    }
    if (it.category === "books") {
      const parts = [it.book_language, it.book_genre].filter(Boolean);
      if (it.large_print) parts.push("Large Print");
      return parts.join(" · ");
    }
    return "";
  }

  /* =====================================================================
   * 1. DASHBOARD
   * ===================================================================== */
  async function renderDashboard(container, user, navigate) {
    const data = await API.get("/api/dashboard");
    const k = data.kpis;
    const isShelter = user.role === "shelter";

    const kpiHtml = isShelter
      ? `
        <div class="kpi-card primary"><div class="kpi-label">Available Batches</div><div class="kpi-value">${fmtNum(k.available_batches)}</div><div class="kpi-foot">Ready for shelter allocation</div></div>
        <div class="kpi-card info"><div class="kpi-label">Active Dispatches</div><div class="kpi-value">${fmtNum(k.active_dispatches)}</div><div class="kpi-foot">Assigned to your shelter</div></div>
        <div class="kpi-card warn"><div class="kpi-label">Open Wishlists</div><div class="kpi-value">${fmtNum(k.open_wishlists)}</div><div class="kpi-foot">Monthly requests active</div></div>
        <div class="kpi-card primary"><div class="kpi-label">Senior-Friendly Stock</div><div class="kpi-value">${fmtNum(k.senior_friendly_batches)}</div><div class="kpi-foot">Large-print books &amp; senior wear</div></div>
      `
      : `
        <div class="kpi-card primary"><div class="kpi-label">Active Stock Batches</div><div class="kpi-value">${fmtNum(k.total_batches)}</div><div class="kpi-foot">${fmtNum(k.total_units_available)} total units on shelves</div></div>
        <div class="kpi-card danger"><div class="kpi-label">Expiring Within 30d</div><div class="kpi-value">${fmtNum(k.expiring_soon)}</div><div class="kpi-foot">Includes 14-day urgent groceries</div></div>
        <div class="kpi-card warn"><div class="kpi-label">Low-Stock Staples</div><div class="kpi-value">${fmtNum(k.low_stock_count)}</div><div class="kpi-foot">Below minimum threshold</div></div>
        <div class="kpi-card info"><div class="kpi-label">Pending Approvals</div><div class="kpi-value">${fmtNum(k.pending_approvals)}</div><div class="kpi-foot">${fmtNum(k.open_wishlists)} open wishlist requests</div></div>
      `;

    const catTotal = Math.max(1, (data.category_summary.groceries.units || 0) + (data.category_summary.clothes.units || 0) + (data.category_summary.books.units || 0));
    const catBars = [
      ["Groceries", data.category_summary.groceries, "#166534"],
      ["Clothes", data.category_summary.clothes, "#1d5b8c"],
      ["Books", data.category_summary.books, "#6941c6"]
    ].map(([label, stat, color]) => `
      <div class="bar-row">
        <div class="bar-meta"><strong>${label}</strong><span>${fmtNum(stat.units)} units (${stat.batches} batches)</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, (stat.units / catTotal) * 100).toFixed(1)}%; background:${color}"></div></div>
      </div>
    `).join("");

    const alertHtml = isShelter ? "" : (() => {
      const rows = [];
      for (const it of data.alerts.expiring_14) {
        rows.push(`<div class="alert-item urgent"><div><strong>${esc(it.name)}</strong><div class="cell-sub">${esc(it.batch_code)} · ${fmtNum(it.quantity_available)} ${esc(it.unit)} · ${esc(it.storage_location)}</div></div><span class="badge badge-danger">${it.days_until_expiry < 0 ? "Expired" : `Exp ${it.days_until_expiry}d`}</span></div>`);
      }
      for (const it of data.alerts.expiring_30) {
        rows.push(`<div class="alert-item warn"><div><strong>${esc(it.name)}</strong><div class="cell-sub">${esc(it.batch_code)} · ${fmtNum(it.quantity_available)} ${esc(it.unit)}</div></div><span class="badge badge-warn">Exp ${it.days_until_expiry}d</span></div>`);
      }
      for (const it of data.alerts.low_stock) {
        rows.push(`<div class="alert-item warn"><div><strong>${esc(it.name)}</strong> (Low Staple)<div class="cell-sub">Usable: ${fmtNum(it.aggregate_available)} / Min: ${fmtNum(it.effective_threshold)} ${esc(it.unit)}</div></div><span class="badge badge-warn">Low Stock</span></div>`);
      }
      for (const it of data.alerts.needs_wash) {
        rows.push(`<div class="alert-item"><div><strong>${esc(it.name)}</strong><div class="cell-sub">${esc(it.batch_code)} · Blocked from dispatch</div></div><span class="badge badge-neutral">Needs Washing</span></div>`);
      }
      return rows.length ? `<div class="alert-list">${rows.join("")}</div>` : `<div class="empty-state"><strong>All Clear</strong>No urgent expiry, low-stock, or laundry alerts.</div>`;
    })();

    const recentDispatchesRows = data.recent_dispatches.map((d) => `
      <tr>
        <td><span class="mono cell-title">${esc(d.manifest_number)}</span></td>
        <td>${esc(d.shelter_name)}</td>
        <td>${statusBadge(d.status)}</td>
        <td>${esc(d.delivery_date || d.created_at.slice(0, 10))}</td>
      </tr>
    `).join("");

    const txCard = user.role === "admin" ? `
      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Latest Audit Activity</h3><p class="card-subtitle">Immutable stock ledger (read-only)</p></div>
          <button type="button" class="btn btn-sm" id="dashGoAudit">View All</button>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Type</th><th>Item</th><th>Change</th><th>Actor</th></tr></thead>
            <tbody>
              ${data.recent_transactions.map((t) => `
                <tr>
                  <td><span class="badge ${t.tx_type === "IN" ? "badge-success" : t.tx_type === "OUT" ? "badge-info" : "badge-danger"}">${esc(t.tx_type)}</span></td>
                  <td><div class="cell-title">${esc(t.item_name)}</div><div class="cell-sub mono">${esc(t.batch_code)}</div></td>
                  <td><strong>${t.quantity_change > 0 ? "+" : ""}${fmtNum(t.quantity_change)}</strong> ${esc(t.unit)}</td>
                  <td>${esc(t.actor_name)}</td>
                </tr>
              `).join("") || `<tr><td colspan="4" class="empty-state">No transactions yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    ` : "";

    container.innerHTML = `
      <div class="stack">
        <div class="kpi-grid">${kpiHtml}</div>

        <div class="grid-2">
          <div class="card">
            <div class="card-header">
              <div><h3 class="card-title">Stock by Category</h3><p class="card-subtitle">Live available units across shelves</p></div>
              <button type="button" class="btn btn-sm" id="dashGoInv">Browse Stock</button>
            </div>
            <div class="card-body">${catBars}</div>
          </div>

          ${isShelter ? `
            <div class="card">
              <div class="card-header">
                <div><h3 class="card-title">Shelter Quick Actions</h3><p class="card-subtitle">${esc(user.shelter_name || "Your shelter")}</p></div>
              </div>
              <div class="card-body stack">
                <p style="margin:0;color:var(--text-muted)">Submit monthly item wishlists and confirm receipt as deliveries arrive from volunteers.</p>
                <div class="row-actions">
                  <button type="button" class="btn btn-primary" id="dashGoWishlists">Manage Wishlists</button>
                  <button type="button" class="btn" id="dashGoDispatches">View My Deliveries</button>
                </div>
              </div>
            </div>
          ` : `
            <div class="card">
              <div class="card-header">
                <div><h3 class="card-title">Active Stock &amp; Expiry Alerts</h3><p class="card-subtitle">14/30-day groceries, low staples &amp; wash holds</p></div>
                <button type="button" class="btn btn-sm" id="dashGoAlerts">Filter Alerts</button>
              </div>
              <div class="card-body">${alertHtml}</div>
            </div>
          `}
        </div>

        <div class="grid-2">
          <div class="card">
            <div class="card-header">
              <div><h3 class="card-title">Recent Dispatches</h3><p class="card-subtitle">Stock deducts only when packed or delivered</p></div>
              <button type="button" class="btn btn-sm" id="dashGoDispatch">Open Dispatches</button>
            </div>
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Manifest</th><th>Shelter</th><th>Status</th><th>Date</th></tr></thead>
                <tbody>${recentDispatchesRows || `<tr><td colspan="4" class="empty-state">No dispatches yet.</td></tr>`}</tbody>
              </table>
            </div>
          </div>
          ${txCard}
        </div>
      </div>
    `;

    container.querySelector("#dashGoInv")?.addEventListener("click", () => navigate("inventory"));
    container.querySelector("#dashGoAlerts")?.addEventListener("click", () => navigate("inventory", { alert: "expiring_30" }));
    container.querySelector("#dashGoDispatch")?.addEventListener("click", () => navigate("dispatches"));
    container.querySelector("#dashGoDispatches")?.addEventListener("click", () => navigate("dispatches"));
    container.querySelector("#dashGoWishlists")?.addEventListener("click", () => navigate("shelters", { tab: "wishlists" }));
    container.querySelector("#dashGoAudit")?.addEventListener("click", () => navigate("audit"));
  }

  /* =====================================================================
   * 2. INVENTORY & ALERTS
   * ===================================================================== */
  async function renderInventory(container, user, params = {}) {
    const canEdit = user.role === "admin" || user.role === "staff";
    const state = {
      q: "",
      category: params.category || "",
      suitability: params.suitability || "",
      condition: params.condition || "",
      alert: params.alert || "",
      include_empty: false
    };

    container.innerHTML = `
      <div class="card">
        <div class="toolbar">
          <input type="search" id="invSearch" placeholder="Search item, batch code, shelf, language..." />
          <select id="invCategory">
            <option value="">All Categories</option>
            <option value="groceries">Groceries</option>
            <option value="clothes">Clothes</option>
            <option value="books">Books</option>
          </select>
          <select id="invSuitability">
            <option value="">Any Suitability</option>
            <option value="dispatch_ready">Dispatch Ready</option>
            <option value="senior_friendly">Senior-Friendly</option>
            <option value="large_print">Large-Print Books</option>
            <option value="regional_language">Regional-Language Books</option>
            <option value="wash_ready">Washed &amp; Ready Clothes</option>
            <option value="staple">Staple Groceries</option>
          </select>
          <select id="invCondition">
            <option value="">Any Condition</option>
            <option value="new">New</option>
            <option value="good">Good</option>
            <option value="fair">Fair</option>
            <option value="needs_washing">Needs Washing</option>
            <option value="damaged">Damaged</option>
            <option value="expired">Expired</option>
          </select>
          ${canEdit ? `
            <select id="invAlert">
              <option value="">All Alert States</option>
              <option value="expiring_14">Expiring ≤ 14 Days</option>
              <option value="expiring_30">Expiring ≤ 30 Days</option>
              <option value="expired">Expired</option>
              <option value="low_stock">Low-Stock Staples</option>
              <option value="needs_washing">Needs Washing</option>
            </select>
          ` : ""}
        </div>
        <div id="invTableWrap" class="table-wrap"></div>
      </div>
    `;

    const els = {
      q: container.querySelector("#invSearch"),
      cat: container.querySelector("#invCategory"),
      suit: container.querySelector("#invSuitability"),
      cond: container.querySelector("#invCondition"),
      alert: container.querySelector("#invAlert"),
      wrap: container.querySelector("#invTableWrap")
    };
    els.cat.value = state.category;
    els.suit.value = state.suitability;
    els.cond.value = state.condition;
    if (els.alert) els.alert.value = state.alert;

    async function load() {
      const qs = new URLSearchParams();
      if (state.q) qs.set("q", state.q);
      if (state.category) qs.set("category", state.category);
      if (state.suitability) qs.set("suitability", state.suitability);
      if (state.condition) qs.set("condition", state.condition);
      if (state.alert) qs.set("alert", state.alert);
      const res = await API.get(`/api/inventory?${qs.toString()}`);

      if (!res.items.length) {
        els.wrap.innerHTML = `<div class="empty-state"><strong>No matching inventory items</strong>Try clearing one of your filters or log a new donation.</div>`;
        return;
      }

      els.wrap.innerHTML = `
        <table class="data-table">
          <thead>
            <tr>
              <th>Item &amp; Batch</th>
              <th>Category &amp; Details</th>
              <th>Available</th>
              <th>Storage Location</th>
              <th>Status / Alerts</th>
              ${canEdit ? "<th>Actions</th>" : ""}
            </tr>
          </thead>
          <tbody>
            ${res.items.map((it) => `
              <tr>
                <td>
                  <div class="cell-title">${esc(it.name)}</div>
                  <div class="cell-sub mono">${esc(it.batch_code)}</div>
                </td>
                <td>
                  ${categoryBadge(it.category)}
                  <div class="cell-sub">${esc(itemDetailsLine(it))}</div>
                </td>
                <td>
                  <strong>${fmtNum(it.quantity_available)}</strong> ${esc(it.unit)}
                  ${it.is_low_stock ? `<div class="cell-sub"><span class="badge badge-warn">Low (&lt; ${fmtNum(it.effective_threshold)})</span></div>` : ""}
                </td>
                <td>${esc(it.storage_location)}</td>
                <td>
                  <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start">
                    ${statusBadge(it.condition)}
                    ${expiryBadge(it)}
                    ${!it.dispatch_eligible ? `<span class="badge badge-danger" title="${esc(it.dispatch_block_reason || "")}">Blocked</span>` : ""}
                  </div>
                </td>
                ${canEdit ? `
                  <td>
                    <div class="row-actions">
                      <button type="button" class="btn btn-sm" data-act="edit" data-id="${it.id}">Update</button>
                      <button type="button" class="btn btn-sm btn-ghost" data-act="writeoff" data-id="${it.id}">Write-Off</button>
                    </div>
                  </td>
                ` : ""}
              </tr>
            `).join("")}
          </tbody>
        </table>
      `;

      els.wrap.querySelectorAll("button[data-act]").forEach((btn) => {
        const item = res.items.find((x) => x.id === Number(btn.dataset.id));
        if (btn.dataset.act === "edit") {
          btn.addEventListener("click", () => openEditItemModal(item, user, load));
        } else if (btn.dataset.act === "writeoff") {
          btn.addEventListener("click", () => openWriteoffModal(item, load));
        }
      });
    }

    let t;
    els.q.addEventListener("input", () => {
      clearTimeout(t);
      t = setTimeout(() => { state.q = els.q.value.trim(); load(); }, 200);
    });
    els.cat.addEventListener("change", () => { state.category = els.cat.value; load(); });
    els.suit.addEventListener("change", () => { state.suitability = els.suit.value; load(); });
    els.cond.addEventListener("change", () => { state.condition = els.cond.value; load(); });
    els.alert?.addEventListener("change", () => { state.alert = els.alert.value; load(); });

    await load();
  }

  function openEditItemModal(item, user, onSaved) {
    const washField = item.category === "clothes" ? `
      <div class="field">
        <label for="edWash">Wash Status</label>
        <select id="edWash">
          <option value="Washed & Ready" ${item.wash_status === "Washed & Ready" ? "selected" : ""}>Washed &amp; Ready</option>
          <option value="Needs Washing" ${item.wash_status === "Needs Washing" ? "selected" : ""}>Needs Washing</option>
        </select>
      </div>
    ` : "";
    const thresholdField = user.role === "admin" ? `
      <div class="field">
        <label for="edThresh">Batch Low-Stock Threshold (${esc(item.unit)})</label>
        <input id="edThresh" type="number" min="0" step="0.5" value="${esc(item.min_threshold)}" />
      </div>
    ` : "";

    openModal({
      title: `Update ${item.name}`,
      bodyHtml: `
        <form id="editItemForm" class="form-grid">
          <div class="field">
            <label for="edCondition">Condition</label>
            <select id="edCondition">
              <option value="new" ${item.condition === "new" ? "selected" : ""}>New</option>
              <option value="good" ${item.condition === "good" ? "selected" : ""}>Good</option>
              <option value="fair" ${item.condition === "fair" ? "selected" : ""}>Fair</option>
              <option value="needs_washing" ${item.condition === "needs_washing" ? "selected" : ""}>Needs Washing</option>
            </select>
          </div>
          ${washField}
          <div class="field col-span-full">
            <label for="edLoc">Storage Location</label>
            <input id="edLoc" required value="${esc(item.storage_location)}" />
          </div>
          ${thresholdField}
          <div class="field col-span-full">
            <label for="edNotes">Notes</label>
            <textarea id="edNotes">${esc(item.notes)}</textarea>
          </div>
          <div id="edErr" class="inline-error col-span-full" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="edSaveBtn">Save Changes</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#edSaveBtn").addEventListener("click", async () => {
          const payload = {
            condition: dlg.querySelector("#edCondition").value,
            storage_location: dlg.querySelector("#edLoc").value,
            notes: dlg.querySelector("#edNotes").value
          };
          if (item.category === "clothes") payload.wash_status = dlg.querySelector("#edWash").value;
          if (user.role === "admin") payload.min_threshold = Number(dlg.querySelector("#edThresh").value || 0);
          try {
            await API.patch(`/api/inventory/${item.id}/condition`, payload);
            toast("Item updated.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#edErr");
            e.textContent = err.message;
            e.hidden = false;
          }
        });
      }
    });
  }

  function openWriteoffModal(item, onSaved) {
    openModal({
      title: `Audit Write-Off · ${item.batch_code}`,
      bodyHtml: `
        <p style="margin-top:0;color:var(--text-muted)">Deducts damaged or expired units from <strong>${esc(item.name)}</strong> (${fmtNum(item.quantity_available)} ${esc(item.unit)} available) and records an immutable ledger entry.</p>
        <form class="form-grid">
          <div class="field">
            <label for="woType">Adjustment Type</label>
            <select id="woType">
              <option value="DAMAGED">DAMAGED</option>
              <option value="EXPIRED">EXPIRED</option>
            </select>
          </div>
          <div class="field">
            <label for="woQty">Quantity (${esc(item.unit)})</label>
            <input id="woQty" type="number" min="0.1" max="${esc(item.quantity_available)}" step="0.5" value="1" />
          </div>
          <div class="field col-span-full">
            <label for="woReason">Reason (required for audit log)</label>
            <input id="woReason" required placeholder="e.g., Torn packaging / passed expiry date" />
          </div>
          <div id="woErr" class="inline-error col-span-full" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-danger" id="woSubmitBtn">Record Write-Off</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#woSubmitBtn").addEventListener("click", async () => {
          try {
            await API.post(`/api/inventory/${item.id}/writeoff`, {
              tx_type: dlg.querySelector("#woType").value,
              quantity: Number(dlg.querySelector("#woQty").value),
              reason: dlg.querySelector("#woReason").value
            });
            toast("Write-off logged in immutable audit trail.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#woErr");
            e.textContent = err.message;
            e.hidden = false;
          }
        });
      }
    });
  }

  /* =====================================================================
   * 3. DONATION INTAKE (Dynamic Category Forms + Receipt Generation)
   * ===================================================================== */
  async function renderIntake(container, user) {
    let lines = [createEmptyLine("groceries")];

    function createEmptyLine(category) {
      return {
        category,
        name: "",
        quantity: 1,
        unit: category === "groceries" ? "kg" : (category === "clothes" ? "pieces" : "books"),
        storage_location: category === "groceries" ? "Rack A - Grocery" : (category === "clothes" ? "Rack B - Clothing" : "Shelf C - Books"),
        batch_code: "",
        condition: "good",
        min_threshold: 0,
        expiry_date: "",
        is_staple: false,
        clothing_size: "M",
        clothing_gender: "Unisex",
        wash_status: "Washed & Ready",
        senior_friendly: false,
        book_language: "English",
        book_genre: "Fiction",
        large_print: false,
        notes: ""
      };
    }

    const recentResp = await API.get("/api/donations");

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Log Incoming Donation</h3><p class="card-subtitle">Dynamic forms validate expiry dates, wash status, batch tags, and positive quantities</p></div>
          </div>
          <div class="card-body">
            <form id="intakeForm" class="stack">
              <div class="form-grid">
                <div class="field col-span-full">
                  <label class="checkbox-row">
                    <input type="checkbox" id="donorAnon" />
                    <span>Anonymous Walk-In Donor (no contact details required)</span>
                  </label>
                </div>
                <div class="field" id="donorNameWrap">
                  <label for="donorName">Donor Name *</label>
                  <input id="donorName" placeholder="Full name or organization" required />
                </div>
                <div class="field">
                  <label for="donationDate">Donation Date *</label>
                  <input id="donationDate" type="date" value="${todayIso()}" required />
                </div>
                <div class="field" id="donorPhoneWrap">
                  <label for="donorPhone">Phone Number</label>
                  <input id="donorPhone" type="tel" placeholder="+91 98000 00000" />
                </div>
                <div class="field" id="donorEmailWrap">
                  <label for="donorEmail">Email Address</label>
                  <input id="donorEmail" type="email" placeholder="donor@example.com" />
                </div>
                <div class="field">
                  <label for="collectionDrive">Collection Drive</label>
                  <input id="collectionDrive" value="General Walk-In" placeholder="e.g., Winter Pantry Drive" />
                </div>
                <div class="field">
                  <label for="donationNotes">Notes</label>
                  <input id="donationNotes" placeholder="Optional drop-off notes" />
                </div>
              </div>

              <div>
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;gap:8px;flex-wrap:wrap">
                  <strong style="font-size:14px">Donated Items (${lines.length})</strong>
                  <div class="row-actions">
                    <button type="button" class="btn btn-sm" id="addGroceryBtn">+ Groceries</button>
                    <button type="button" class="btn btn-sm" id="addClothesBtn">+ Clothes</button>
                    <button type="button" class="btn btn-sm" id="addBooksBtn">+ Books</button>
                  </div>
                </div>
                <div id="linesContainer"></div>
              </div>

              <div id="intakeError" class="inline-error" hidden></div>
              <div style="display:flex;justify-content:flex-end;gap:10px">
                <button type="submit" class="btn btn-primary" id="submitIntakeBtn">Save Donation &amp; Issue Receipt</button>
              </div>
            </form>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Recent Donation Receipts</h3><p class="card-subtitle">Donor phone/email are restricted to Admins</p></div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Receipt</th><th>Donor</th><th>Drive</th><th>Date</th><th>Items</th><th>Actions</th></tr></thead>
              <tbody>
                ${recentResp.donations.map((d) => `
                  <tr>
                    <td><span class="mono cell-title">${esc(d.receipt_number)}</span></td>
                    <td>${esc(d.donor_name)}${d.donor_is_anonymous ? ` <span class="badge badge-neutral">Anon</span>` : ""}</td>
                    <td>${esc(d.collection_drive)}</td>
                    <td>${esc(d.donation_date)}</td>
                    <td>${d.item_lines} line(s) · ${fmtNum(d.total_quantity)} units</td>
                    <td><button type="button" class="btn btn-sm" data-receipt-id="${d.id}">View / PDF</button></td>
                  </tr>
                `).join("") || `<tr><td colspan="6" class="empty-state">No donations logged yet.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    const anonBox = container.querySelector("#donorAnon");
    const linesWrap = container.querySelector("#linesContainer");

    function syncAnonUI() {
      const anon = anonBox.checked;
      container.querySelector("#donorPhoneWrap").hidden = anon;
      container.querySelector("#donorEmailWrap").hidden = anon;
      const nameInput = container.querySelector("#donorName");
      nameInput.required = !anon;
      if (anon && !nameInput.value.trim()) nameInput.value = "Anonymous Walk-In";
      if (!anon && nameInput.value === "Anonymous Walk-In") nameInput.value = "";
    }
    anonBox.addEventListener("change", syncAnonUI);

    function renderLines() {
      linesWrap.innerHTML = lines.map((ln, idx) => {
        let dynFields = "";
        if (ln.category === "groceries") {
          dynFields = `
            <div class="field">
              <label>Unit *</label>
              <select data-idx="${idx}" data-field="unit">
                ${["kg", "liters", "packs", "cans", "boxes", "bottles", "units"].map((u) => `<option value="${u}" ${ln.unit === u ? "selected" : ""}>${u}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Expiry Date * (cannot be past)</label>
              <input type="date" min="${todayIso()}" value="${esc(ln.expiry_date)}" data-idx="${idx}" data-field="expiry_date" required />
            </div>
            <div class="field" style="justify-content:flex-end">
              <label class="checkbox-row"><input type="checkbox" ${ln.is_staple ? "checked" : ""} data-idx="${idx}" data-field="is_staple" /><span>Essential staple item</span></label>
            </div>
          `;
        } else if (ln.category === "clothes") {
          dynFields = `
            <div class="field">
              <label>Size *</label>
              <select data-idx="${idx}" data-field="clothing_size">
                ${["XS", "S", "M", "L", "XL", "XXL", "Kids", "Free Size"].map((s) => `<option value="${s}" ${ln.clothing_size === s ? "selected" : ""}>${s}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Gender *</label>
              <select data-idx="${idx}" data-field="clothing_gender">
                ${["Men", "Women", "Unisex", "Kids"].map((g) => `<option value="${g}" ${ln.clothing_gender === g ? "selected" : ""}>${g}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Wash Status *</label>
              <select data-idx="${idx}" data-field="wash_status">
                <option value="Washed & Ready" ${ln.wash_status === "Washed & Ready" ? "selected" : ""}>Washed &amp; Ready</option>
                <option value="Needs Washing" ${ln.wash_status === "Needs Washing" ? "selected" : ""}>Needs Washing (Hold)</option>
              </select>
            </div>
            <div class="field">
              <label class="checkbox-row"><input type="checkbox" ${ln.senior_friendly ? "checked" : ""} data-idx="${idx}" data-field="senior_friendly" /><span>Senior-friendly wear</span></label>
            </div>
          `;
        } else {
          dynFields = `
            <div class="field">
              <label>Language *</label>
              <input value="${esc(ln.book_language)}" data-idx="${idx}" data-field="book_language" placeholder="English, Hindi, Marathi..." required />
            </div>
            <div class="field">
              <label>Genre *</label>
              <input value="${esc(ln.book_genre)}" data-idx="${idx}" data-field="book_genre" placeholder="Fiction, Devotional, Children..." required />
            </div>
            <div class="field" style="justify-content:flex-end">
              <label class="checkbox-row"><input type="checkbox" ${ln.large_print ? "checked" : ""} data-idx="${idx}" data-field="large_print" /><span>Large-print (senior-friendly)</span></label>
            </div>
          `;
        }

        return `
          <div class="line-item-card">
            <div class="line-item-header">
              <div class="category-pills">
                ${["groceries", "clothes", "books"].map((c) => `<button type="button" class="pill-btn ${ln.category === c ? "active" : ""}" data-cat-idx="${idx}" data-cat="${c}">${c[0].toUpperCase() + c.slice(1)}</button>`).join("")}
              </div>
              ${lines.length > 1 ? `<button type="button" class="btn btn-sm btn-ghost" data-remove-idx="${idx}">Remove</button>` : ""}
            </div>
            <div class="form-grid-3">
              <div class="field col-span-2">
                <label>Item Name *</label>
                <input value="${esc(ln.name)}" data-idx="${idx}" data-field="name" placeholder="e.g., Basmati Rice / Warm Shawl / Marathi Stories" required />
              </div>
              <div class="field">
                <label>Quantity *</label>
                <input type="number" min="0.1" step="0.5" value="${esc(ln.quantity)}" data-idx="${idx}" data-field="quantity" required />
              </div>
              ${dynFields}
              <div class="field">
                <label>Storage Location *</label>
                <input value="${esc(ln.storage_location)}" data-idx="${idx}" data-field="storage_location" required />
              </div>
              <div class="field">
                <label>Batch Code (auto if blank)</label>
                <input value="${esc(ln.batch_code)}" data-idx="${idx}" data-field="batch_code" placeholder="Auto-generated" />
              </div>
              <div class="field">
                <label>Condition</label>
                <select data-idx="${idx}" data-field="condition">
                  <option value="new" ${ln.condition === "new" ? "selected" : ""}>New</option>
                  <option value="good" ${ln.condition === "good" ? "selected" : ""}>Good</option>
                  <option value="fair" ${ln.condition === "fair" ? "selected" : ""}>Fair</option>
                  ${ln.category === "clothes" ? `<option value="needs_washing" ${ln.condition === "needs_washing" ? "selected" : ""}>Needs Washing</option>` : ""}
                </select>
              </div>
            </div>
          </div>
        `;
      }).join("");

      linesWrap.querySelectorAll("[data-cat-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const i = Number(btn.dataset.catIdx);
          const keepName = lines[i].name;
          const keepQty = lines[i].quantity;
          lines[i] = createEmptyLine(btn.dataset.cat);
          lines[i].name = keepName;
          lines[i].quantity = keepQty;
          renderLines();
        });
      });
      linesWrap.querySelectorAll("[data-remove-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          lines.splice(Number(btn.dataset.removeIdx), 1);
          renderLines();
        });
      });
      linesWrap.querySelectorAll("[data-field]").forEach((el) => {
        const handler = () => {
          const i = Number(el.dataset.idx);
          const f = el.dataset.field;
          lines[i][f] = el.type === "checkbox" ? el.checked : (el.type === "number" ? Number(el.value) : el.value);
          if (f === "wash_status" && el.value === "Needs Washing") lines[i].condition = "needs_washing";
        };
        el.addEventListener("input", handler);
        el.addEventListener("change", handler);
      });
    }

    container.querySelector("#addGroceryBtn").addEventListener("click", () => { lines.push(createEmptyLine("groceries")); renderLines(); });
    container.querySelector("#addClothesBtn").addEventListener("click", () => { lines.push(createEmptyLine("clothes")); renderLines(); });
    container.querySelector("#addBooksBtn").addEventListener("click", () => { lines.push(createEmptyLine("books")); renderLines(); });

    container.querySelectorAll("[data-receipt-id]").forEach((btn) => {
      btn.addEventListener("click", () => openReceiptModal(Number(btn.dataset.receiptId)));
    });

    container.querySelector("#intakeForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = container.querySelector("#intakeError");
      errBox.hidden = true;
      const payload = {
        donor: {
          is_anonymous: anonBox.checked,
          name: container.querySelector("#donorName").value.trim(),
          phone: container.querySelector("#donorPhone").value.trim(),
          email: container.querySelector("#donorEmail").value.trim()
        },
        donation_date: container.querySelector("#donationDate").value,
        collection_drive: container.querySelector("#collectionDrive").value.trim(),
        notes: container.querySelector("#donationNotes").value.trim(),
        items: lines
      };
      try {
        const res = await API.post("/api/donations", payload);
        toast(`Donation logged · Receipt ${res.donation.receipt_number}`, "success");
        await renderIntake(container, user);
        showReceiptData(res);
      } catch (err) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      }
    });

    renderLines();
  }

  async function openReceiptModal(donationId) {
    const res = await API.get(`/api/donations/${donationId}`);
    showReceiptData(res);
  }

  function showReceiptData(res) {
    const d = res.donation;
    openModal({
      title: `Donor Receipt · ${d.receipt_number}`,
      wide: true,
      bodyHtml: `
        <div class="receipt-box">
          <div class="receipt-head">
            <div>
              <h3 style="margin:0;color:var(--primary)">Donation Acknowledgment Receipt</h3>
              <div class="cell-sub">Issued ${esc(d.donation_date)} · Drive: ${esc(d.collection_drive)}</div>
            </div>
            <span class="badge badge-primary mono">${esc(d.receipt_number)}</span>
          </div>
          <div class="form-grid" style="margin-bottom:14px">
            <div><div class="cell-sub">Donor</div><strong>${esc(d.donor_name)}</strong></div>
            <div><div class="cell-sub">Logged By</div><strong>${esc(d.logged_by_name || "Staff")}</strong></div>
            <div><div class="cell-sub">Phone</div><span>${esc(d.donor_phone || "—")}</span></div>
            <div><div class="cell-sub">Email</div><span>${esc(d.donor_email || "—")}</span></div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Batch</th><th>Item</th><th>Category</th><th>Qty</th><th>Location</th></tr></thead>
              <tbody>
                ${res.items.map((it) => `
                  <tr>
                    <td class="mono">${esc(it.batch_code)}</td>
                    <td><strong>${esc(it.name)}</strong><div class="cell-sub">${esc(itemDetailsLine(it))}</div></td>
                    <td>${categoryBadge(it.category)}</td>
                    <td>${fmtNum(it.quantity_received)} ${esc(it.unit)}</td>
                    <td>${esc(it.storage_location)}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
          ${d.notes ? `<p class="cell-sub" style="margin-top:12px"><strong>Notes:</strong> ${esc(d.notes)}</p>` : ""}
        </div>
      `,
      footerHtml: `
        <button type="button" class="btn" onclick="window.print()">Print</button>
        <button type="button" class="btn btn-primary" id="dlReceiptPdfBtn">Download PDF</button>
      `,
      onOpen: (dlg) => {
        dlg.querySelector("#dlReceiptPdfBtn").addEventListener("click", () => {
          API.download(`/api/donations/${d.id}/receipt.pdf`, `${d.receipt_number}.pdf`).catch((e) => toast(e.message, "error"));
        });
      }
    });
  }

  /* =====================================================================
   * 4. SHELTERS & WISHLISTS
   * ===================================================================== */
  async function renderShelters(container, user, params = {}) {
    let tab = params.tab || "shelters";
    const isAdmin = user.role === "admin";
    const [shRes, wlRes] = await Promise.all([API.get("/api/shelters"), API.get("/api/wishlists")]);
    const shelters = shRes.shelters;
    const wishlists = wlRes.wishlists;

    function draw() {
      container.innerHTML = `
        <div class="stack">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
            <div class="tabs">
              <button type="button" class="tab-btn ${tab === "shelters" ? "active" : ""}" data-tab="shelters">Shelter Profiles (${shelters.length})</button>
              <button type="button" class="tab-btn ${tab === "wishlists" ? "active" : ""}" data-tab="wishlists">Monthly Wishlists (${wishlists.length})</button>
            </div>
            <div class="row-actions">
              ${isAdmin ? `<button type="button" class="btn btn-sm" id="addShelterBtn">+ Add Shelter</button>` : ""}
              <button type="button" class="btn btn-sm btn-primary" id="addWishlistBtn">+ Submit Wishlist Item</button>
            </div>
          </div>

          ${tab === "shelters" ? `
            <div class="grid-3">
              ${shelters.map((s) => `
                <div class="card">
                  <div class="card-header">
                    <div><h3 class="card-title">${esc(s.name)}</h3><p class="card-subtitle">${esc(s.shelter_type)} · ${s.resident_count} residents</p></div>
                    ${s.active ? `<span class="badge badge-success">Active</span>` : `<span class="badge badge-neutral">Inactive</span>`}
                  </div>
                  <div class="card-body stack" style="gap:8px;font-size:13px">
                    <div><strong>Address:</strong> ${esc(s.address)}</div>
                    <div><strong>Contact:</strong> ${esc(s.contact_person)} ${s.phone ? `· ${esc(s.phone)}` : ""}</div>
                    <div><strong>Languages:</strong> ${esc(s.preferred_languages)}</div>
                    ${s.dietary_notes ? `<div class="cell-sub"><strong>Notes:</strong> ${esc(s.dietary_notes)}</div>` : ""}
                    <div style="display:flex;gap:8px;margin-top:4px">
                      <span class="badge badge-warn">${s.open_wishlists} open wishlist(s)</span>
                      <span class="badge badge-info">${s.total_dispatches} dispatch(es)</span>
                    </div>
                  </div>
                </div>
              `).join("")}
            </div>
          ` : `
            <div class="card">
              <div class="table-wrap">
                <table class="data-table">
                  <thead><tr><th>Shelter</th><th>Needed Item</th><th>Category</th><th>Qty</th><th>Priority</th><th>Month</th><th>Status</th><th>Action</th></tr></thead>
                  <tbody>
                    ${wishlists.map((w) => `
                      <tr>
                        <td><div class="cell-title">${esc(w.shelter_name)}</div></td>
                        <td><div class="cell-title">${esc(w.item_description)}</div>${w.notes ? `<div class="cell-sub">${esc(w.notes)}</div>` : ""}</td>
                        <td>${categoryBadge(w.category)}</td>
                        <td>${fmtNum(w.quantity_needed)} ${esc(w.unit)}</td>
                        <td>${statusBadge(w.priority)}</td>
                        <td class="mono">${esc(w.target_month)}</td>
                        <td>${statusBadge(w.status)}</td>
                        <td>
                          <select data-wl-id="${w.id}" style="min-height:30px;padding:3px 6px;border-radius:6px;border:1px solid var(--border-strong);font-size:12px">
                            ${["open", "partially_fulfilled", "fulfilled", "cancelled"].map((st) => `<option value="${st}" ${w.status === st ? "selected" : ""}>${st.replace("_", " ")}</option>`).join("")}
                          </select>
                        </td>
                      </tr>
                    `).join("") || `<tr><td colspan="8" class="empty-state">No wishlist requests yet.</td></tr>`}
                  </tbody>
                </table>
              </div>
            </div>
          `}
        </div>
      `;

      container.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.tab; draw(); }));
      container.querySelector("#addShelterBtn")?.addEventListener("click", () => openAddShelterModal(() => renderShelters(container, user, { tab: "shelters" })));
      container.querySelector("#addWishlistBtn")?.addEventListener("click", () => openAddWishlistModal(user, shelters, () => renderShelters(container, user, { tab: "wishlists" })));
      container.querySelectorAll("select[data-wl-id]").forEach((sel) => {
        sel.addEventListener("change", async () => {
          try {
            await API.patch(`/api/wishlists/${sel.dataset.wlId}`, { status: sel.value });
            toast("Wishlist status updated.", "success");
          } catch (err) {
            toast(err.message, "error");
          }
        });
      });
    }
    draw();
  }

  function openAddShelterModal(onSaved) {
    openModal({
      title: "Add Shelter / Old-Age Home Partner",
      bodyHtml: `
        <form class="form-grid">
          <div class="field col-span-full"><label>Name *</label><input id="shName" required /></div>
          <div class="field"><label>Type</label><select id="shType"><option>Old-Age Home</option><option>Family Shelter</option><option>Community Shelter</option><option>Children's Home</option></select></div>
          <div class="field"><label>Resident Count</label><input id="shRes" type="number" min="0" value="30" /></div>
          <div class="field col-span-full"><label>Address *</label><input id="shAddr" required /></div>
          <div class="field"><label>Contact Person *</label><input id="shContact" required /></div>
          <div class="field"><label>Phone</label><input id="shPhone" /></div>
          <div class="field"><label>Email</label><input id="shEmail" type="email" /></div>
          <div class="field"><label>Preferred Languages</label><input id="shLang" value="English, Hindi" /></div>
          <div class="field col-span-full"><label>Dietary / Suitability Notes</label><textarea id="shNotes"></textarea></div>
          <div id="shErr" class="inline-error col-span-full" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="shSaveBtn">Create Shelter</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#shSaveBtn").addEventListener("click", async () => {
          try {
            await API.post("/api/shelters", {
              name: dlg.querySelector("#shName").value,
              shelter_type: dlg.querySelector("#shType").value,
              resident_count: Number(dlg.querySelector("#shRes").value || 0),
              address: dlg.querySelector("#shAddr").value,
              contact_person: dlg.querySelector("#shContact").value,
              phone: dlg.querySelector("#shPhone").value,
              email: dlg.querySelector("#shEmail").value,
              preferred_languages: dlg.querySelector("#shLang").value,
              dietary_notes: dlg.querySelector("#shNotes").value
            });
            toast("Shelter partner added.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#shErr"); e.textContent = err.message; e.hidden = false;
          }
        });
      }
    });
  }

  function openAddWishlistModal(user, shelters, onSaved) {
    const shelterField = user.role === "shelter" ? "" : `
      <div class="field col-span-full">
        <label>Shelter *</label>
        <select id="wlShelter">${shelters.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select>
      </div>
    `;
    openModal({
      title: "Submit Monthly Wishlist Request",
      bodyHtml: `
        <form class="form-grid">
          ${shelterField}
          <div class="field"><label>Category *</label><select id="wlCat"><option value="groceries">Groceries</option><option value="clothes">Clothes</option><option value="books">Books</option></select></div>
          <div class="field"><label>Priority</label><select id="wlPrio"><option value="urgent">Urgent</option><option value="high">High</option><option value="medium" selected>Medium</option><option value="low">Low</option></select></div>
          <div class="field col-span-full"><label>Item Description *</label><input id="wlDesc" required placeholder="e.g., Large-print Marathi stories / Low-sugar biscuits" /></div>
          <div class="field"><label>Quantity Needed *</label><input id="wlQty" type="number" min="1" step="0.5" value="10" /></div>
          <div class="field"><label>Unit</label><input id="wlUnit" value="kg" placeholder="kg, liters, pieces, books" /></div>
          <div class="field"><label>Target Month *</label><input id="wlMonth" type="month" value="${currentMonthIso()}" /></div>
          <div class="field col-span-full"><label>Notes</label><input id="wlNotes" placeholder="Optional size, language, or dietary preference" /></div>
          <div id="wlErr" class="inline-error col-span-full" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="wlSaveBtn">Submit Request</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#wlSaveBtn").addEventListener("click", async () => {
          try {
            await API.post("/api/wishlists", {
              shelter_id: user.role === "shelter" ? user.shelter_id : Number(dlg.querySelector("#wlShelter").value),
              category: dlg.querySelector("#wlCat").value,
              priority: dlg.querySelector("#wlPrio").value,
              item_description: dlg.querySelector("#wlDesc").value,
              quantity_needed: Number(dlg.querySelector("#wlQty").value),
              unit: dlg.querySelector("#wlUnit").value,
              target_month: dlg.querySelector("#wlMonth").value,
              notes: dlg.querySelector("#wlNotes").value
            });
            toast("Wishlist request submitted.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#wlErr"); e.textContent = err.message; e.hidden = false;
          }
        });
      }
    });
  }

  /* =====================================================================
   * 5. OUTBOUND DISPATCHES, PACKING, HANDOVER & CONFIRMATION
   * ===================================================================== */
  async function renderDispatches(container, user) {
    const res = await API.get("/api/dispatches");
    const isAdmin = user.role === "admin";
    const isStaff = user.role === "staff" || isAdmin;

    container.innerHTML = `
      <div class="stack">
        ${isStaff ? `
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px">
            <div class="cell-sub">Stock is deducted atomically only when a dispatch is marked <strong>Packed</strong> or <strong>Delivered</strong>.</div>
            <button type="button" class="btn btn-primary" id="newDispatchBtn">+ New Dispatch Allocation</button>
          </div>
        ` : `<div class="cell-sub">Review deliveries addressed to your shelter and confirm receipt once items arrive.</div>`}

        <div class="card">
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Manifest</th><th>Shelter</th><th>Items</th><th>Status</th><th>Stock</th><th>Delivery</th><th>Actions</th></tr></thead>
              <tbody>
                ${res.dispatches.map((d) => `
                  <tr>
                    <td><span class="mono cell-title">${esc(d.manifest_number)}</span><div class="cell-sub">${esc(d.created_at.slice(0, 10))}</div></td>
                    <td><div class="cell-title">${esc(d.shelter_name)}</div><div class="cell-sub">${esc(d.shelter_type)}</div></td>
                    <td>${d.item_lines} line(s)<div class="cell-sub">${fmtNum(d.total_units)} units</div></td>
                    <td>${statusBadge(d.status)}</td>
                    <td>${d.stock_deducted ? `<span class="badge badge-success">Deducted</span>` : `<span class="badge badge-neutral">Reserved</span>`}</td>
                    <td>${esc(d.delivery_date || "Pending")}${d.recipient_name ? `<div class="cell-sub">Sign: ${esc(d.recipient_name)}</div>` : ""}</td>
                    <td>
                      <div class="row-actions">
                        <button type="button" class="btn btn-sm" data-view-dsp="${d.id}">Manifest</button>
                        ${isAdmin && d.status === "pending_approval" ? `<button type="button" class="btn btn-sm btn-primary" data-approve-dsp="${d.id}">Approve</button>` : ""}
                        ${isStaff && d.status === "approved" ? `<button type="button" class="btn btn-sm btn-primary" data-pack-dsp="${d.id}">Pack</button>` : ""}
                        ${isStaff && (d.status === "packed" || d.status === "approved") ? `<button type="button" class="btn btn-sm btn-success" data-deliver-dsp="${d.id}">Handover</button>` : ""}
                        ${(user.role === "shelter" || isAdmin) && d.status === "delivered" ? `<button type="button" class="btn btn-sm btn-primary" data-confirm-dsp="${d.id}">Confirm Receipt</button>` : ""}
                      </div>
                    </td>
                  </tr>
                `).join("") || `<tr><td colspan="7" class="empty-state">No dispatches created yet.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    container.querySelector("#newDispatchBtn")?.addEventListener("click", () => openNewDispatchModal(user, () => renderDispatches(container, user)));
    container.querySelectorAll("[data-view-dsp]").forEach((b) => b.addEventListener("click", () => openManifestModal(Number(b.dataset.viewDsp), user, () => renderDispatches(container, user))));
    container.querySelectorAll("[data-approve-dsp]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await API.post(`/api/dispatches/${b.dataset.approveDsp}/approve`, {});
        toast("Dispatch approved. Ready for packing.", "success");
        renderDispatches(container, user);
      } catch (err) { toast(err.message, "error"); }
    }));
    container.querySelectorAll("[data-pack-dsp]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await API.post(`/api/dispatches/${b.dataset.packDsp}/pack`, { volunteer_name: user.full_name });
        toast("Marked as Packed — inventory stock deducted & logged.", "success");
        renderDispatches(container, user);
      } catch (err) { toast(err.message, "error"); }
    }));
    container.querySelectorAll("[data-deliver-dsp]").forEach((b) => b.addEventListener("click", () => openHandoverModal(Number(b.dataset.deliverDsp), user, () => renderDispatches(container, user))));
    container.querySelectorAll("[data-confirm-dsp]").forEach((b) => b.addEventListener("click", () => openConfirmModal(Number(b.dataset.confirmDsp), user, () => renderDispatches(container, user))));
  }

  async function openNewDispatchModal(user, onSaved) {
    const [shRes, invRes] = await Promise.all([
      API.get("/api/shelters"),
      API.get("/api/inventory?suitability=dispatch_ready")
    ]);
    const usable = invRes.items;
    if (!usable.length) {
      toast("No dispatch-ready stock currently available.", "warn");
      return;
    }

    openModal({
      title: "Allocate Outbound Dispatch",
      wide: true,
      bodyHtml: `
        <form class="stack">
          <div class="form-grid">
            <div class="field">
              <label>Destination Shelter *</label>
              <select id="dspShelter">${shRes.shelters.filter((s) => s.active).map((s) => `<option value="${s.id}">${esc(s.name)} (${esc(s.shelter_type)})</option>`).join("")}</select>
            </div>
            <div class="field">
              <label>Notes</label>
              <input id="dspNotes" placeholder="Optional run notes or vehicle details" />
            </div>
          </div>
          ${user.role === "admin" ? `<label class="checkbox-row"><input type="checkbox" id="dspAutoApprove" checked /><span>Approve immediately (skip pending queue)</span></label>` : ""}
          <div>
            <strong style="font-size:13px">Select Dispatch-Ready Batches</strong>
            <p class="cell-sub" style="margin:2px 0 8px">Expired groceries, damaged items, and unwashed clothing are automatically excluded.</p>
            <div class="table-wrap" style="max-height:290px;overflow-y:auto;border:1px solid var(--border);border-radius:8px">
              <table class="data-table">
                <thead><tr><th>Pick</th><th>Item &amp; Batch</th><th>Available</th><th>Qty to Send</th></tr></thead>
                <tbody>
                  ${usable.map((it) => `
                    <tr>
                      <td><input type="checkbox" class="dsp-chk" data-id="${it.id}" style="width:17px;height:17px;accent-color:var(--primary)" /></td>
                      <td><strong>${esc(it.name)}</strong><div class="cell-sub mono">${esc(it.batch_code)} · ${esc(it.storage_location)}</div>${it.expiry_status === "urgent_14" ? `<span class="badge badge-danger">Use First (${it.days_until_expiry}d)</span>` : ""}</td>
                      <td>${fmtNum(it.quantity_available)} ${esc(it.unit)}</td>
                      <td><input type="number" class="dsp-qty" data-id="${it.id}" min="0.5" max="${it.quantity_available}" step="0.5" value="${Math.min(5, it.quantity_available)}" style="width:90px;min-height:32px;padding:4px 8px;border:1px solid var(--border-strong);border-radius:6px" /></td>
                    </tr>
                  `).join("")}
                </tbody>
              </table>
            </div>
          </div>
          <div id="dspErr" class="inline-error" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="dspCreateBtn">Create Dispatch</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#dspCreateBtn").addEventListener("click", async () => {
          const items = [];
          dlg.querySelectorAll(".dsp-chk:checked").forEach((chk) => {
            const id = Number(chk.dataset.id);
            const qty = Number(dlg.querySelector(`.dsp-qty[data-id="${id}"]`).value);
            items.push({ inventory_item_id: id, quantity: qty });
          });
          try {
            const res = await API.post("/api/dispatches", {
              shelter_id: Number(dlg.querySelector("#dspShelter").value),
              notes: dlg.querySelector("#dspNotes").value,
              auto_approve: Boolean(dlg.querySelector("#dspAutoApprove")?.checked),
              items
            });
            toast(`Dispatch ${res.dispatch.manifest_number} created.`, "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#dspErr"); e.textContent = err.message; e.hidden = false;
          }
        });
      }
    });
  }

  async function openManifestModal(dspId, user, onChange) {
    const res = await API.get(`/api/dispatches/${dspId}`);
    const d = res.dispatch;
    const isSigImg = d.recipient_signature && d.recipient_signature.startsWith("data:image/");

    openModal({
      title: `Delivery Manifest · ${d.manifest_number}`,
      wide: true,
      bodyHtml: `
        <div class="receipt-box">
          <div class="receipt-head">
            <div>
              <h3 style="margin:0;color:var(--primary)">${esc(d.shelter_name)}</h3>
              <div class="cell-sub">${esc(d.shelter_address)} · Contact: ${esc(d.shelter_contact)}</div>
            </div>
            ${statusBadge(d.status)}
          </div>
          <div class="form-grid" style="margin-bottom:14px">
            <div><div class="cell-sub">Requested By</div><strong>${esc(d.requested_by_name || "—")}</strong></div>
            <div><div class="cell-sub">Approved By</div><strong>${esc(d.approved_by_name || "Pending")}</strong></div>
            <div><div class="cell-sub">Volunteer</div><strong>${esc(d.volunteer_name || "—")}</strong></div>
            <div><div class="cell-sub">Delivery Date</div><strong>${esc(d.delivery_date || "Pending")}</strong></div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Batch</th><th>Item</th><th>Qty</th><th>Pick Location</th></tr></thead>
              <tbody>
                ${d.items.map((it) => `
                  <tr>
                    <td class="mono">${esc(it.batch_code)}</td>
                    <td><strong>${esc(it.name)}</strong><div class="cell-sub">${esc(itemDetailsLine(it))}</div></td>
                    <td>${fmtNum(it.quantity)} ${esc(it.unit)}</td>
                    <td>${esc(it.storage_location)}</td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
          ${d.recipient_name ? `
            <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--border)">
              <div class="cell-sub">Recipient Handover Sign-Off: <strong>${esc(d.recipient_name)}</strong></div>
              ${isSigImg ? `<img src="${esc(d.recipient_signature)}" alt="Recipient signature" style="max-height:70px;margin-top:6px;border:1px solid var(--border);border-radius:6px;padding:4px;background:#fff" />` : ""}
              ${d.handover_notes ? `<div class="cell-sub" style="margin-top:4px">${esc(d.handover_notes)}</div>` : ""}
            </div>
          ` : ""}
          ${d.confirmation_notes ? `<p class="cell-sub" style="margin-top:10px"><strong>Shelter Confirmation (${esc(d.confirmed_by_name || "")}):</strong> ${esc(d.confirmation_notes)}</p>` : ""}
        </div>
      `,
      footerHtml: `
        ${user.role === "admin" && d.status === "pending_approval" ? `<button type="button" class="btn btn-danger" id="mfRejectBtn">Reject</button>` : ""}
        ${(user.role === "admin" || user.role === "staff") && !d.stock_deducted && !["cancelled", "rejected"].includes(d.status) ? `<button type="button" class="btn btn-ghost" id="mfCancelBtn">Cancel</button>` : ""}
        <button type="button" class="btn" onclick="window.print()">Print Slip</button>
        <button type="button" class="btn btn-primary" id="mfPdfBtn">Download PDF</button>
      `,
      onOpen: (dlg) => {
        dlg.querySelector("#mfPdfBtn").addEventListener("click", () => {
          API.download(`/api/dispatches/${d.id}/manifest.pdf`, `${d.manifest_number}.pdf`).catch((e) => toast(e.message, "error"));
        });
        dlg.querySelector("#mfRejectBtn")?.addEventListener("click", async () => {
          try {
            await API.post(`/api/dispatches/${d.id}/reject`, { notes: "Rejected by Admin" });
            toast("Dispatch rejected.", "warn");
            closeModal();
            onChange();
          } catch (e) { toast(e.message, "error"); }
        });
        dlg.querySelector("#mfCancelBtn")?.addEventListener("click", async () => {
          try {
            await API.post(`/api/dispatches/${d.id}/cancel`, {});
            toast("Dispatch cancelled. Stock remains untouched.", "info");
            closeModal();
            onChange();
          } catch (e) { toast(e.message, "error"); }
        });
      }
    });
  }

  function openHandoverModal(dspId, user, onSaved) {
    let sigPad;
    openModal({
      title: "Record Shelter Handover & Sign-Off",
      bodyHtml: `
        <form class="form-grid">
          <div class="field"><label>Delivery Date *</label><input id="hvDate" type="date" value="${todayIso()}" required /></div>
          <div class="field"><label>Volunteer / Staff Name *</label><input id="hvVol" value="${esc(user.full_name)}" required /></div>
          <div class="field col-span-full"><label>Recipient Name *</label><input id="hvRecip" placeholder="Full name of shelter representative" required /></div>
          <div class="field col-span-full">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <label>Digital Signature (draw with finger or mouse)</label>
              <button type="button" class="btn btn-sm btn-ghost" id="hvClearSig">Clear</button>
            </div>
            <div class="sig-wrap"><canvas id="hvCanvas" class="sig-canvas"></canvas></div>
          </div>
          <div class="field col-span-full"><label>Handover Notes</label><textarea id="hvNotes" placeholder="Box count, condition on arrival, drop-off location..."></textarea></div>
          <div id="hvErr" class="inline-error col-span-full" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="hvSaveBtn">Complete Handover</button>`,
      onOpen: (dlg) => {
        sigPad = initSignaturePad(dlg.querySelector("#hvCanvas"));
        dlg.querySelector("#hvClearSig").addEventListener("click", () => sigPad.clear());
        dlg.querySelector("#hvSaveBtn").addEventListener("click", async () => {
          try {
            await API.post(`/api/dispatches/${dspId}/deliver`, {
              delivery_date: dlg.querySelector("#hvDate").value,
              volunteer_name: dlg.querySelector("#hvVol").value,
              recipient_name: dlg.querySelector("#hvRecip").value,
              recipient_signature: sigPad.getData() || dlg.querySelector("#hvRecip").value,
              handover_notes: dlg.querySelector("#hvNotes").value
            });
            toast("Handover recorded! Awaiting shelter confirmation.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#hvErr"); e.textContent = err.message; e.hidden = false;
          }
        });
      }
    });
  }

  function openConfirmModal(dspId, user, onSaved) {
    openModal({
      title: "Confirm Receipt of Delivered Package",
      bodyHtml: `
        <form class="stack">
          <div class="field"><label>Confirmed By (Name)</label><input id="cfName" value="${esc(user.full_name)}" /></div>
          <div class="field"><label>Confirmation Notes</label><textarea id="cfNotes" placeholder="e.g., All boxes received in good condition and counted."></textarea></div>
          <div id="cfErr" class="inline-error" hidden></div>
        </form>
      `,
      footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-success" id="cfSaveBtn">Confirm Package Received</button>`,
      onOpen: (dlg) => {
        dlg.querySelector("#cfSaveBtn").addEventListener("click", async () => {
          try {
            await API.post(`/api/dispatches/${dspId}/confirm`, {
              recipient_name: dlg.querySelector("#cfName").value,
              confirmation_notes: dlg.querySelector("#cfNotes").value
            });
            toast("Delivery receipt confirmed.", "success");
            closeModal();
            onSaved();
          } catch (err) {
            const e = dlg.querySelector("#cfErr"); e.textContent = err.message; e.hidden = false;
          }
        });
      }
    });
  }

  /* =====================================================================
   * 6. DONORS DIRECTORY (PII protected for non-admins)
   * ===================================================================== */
  async function renderDonors(container, user) {
    const res = await API.get("/api/donors");
    container.innerHTML = `
      <div class="card">
        <div class="card-header">
          <div><h3 class="card-title">Donors Directory</h3><p class="card-subtitle">${user.role === "admin" ? "Full contact details visible (Admin)" : "Contact phone/email restricted to authorized Admins"}</p></div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Donor</th><th>Phone</th><th>Email</th><th>Donations</th><th>Total Units</th><th>Last Date</th></tr></thead>
            <tbody>
              ${res.donors.map((d) => `
                <tr>
                  <td><strong>${esc(d.name)}</strong> ${d.is_anonymous ? `<span class="badge badge-neutral">Walk-In</span>` : ""}</td>
                  <td>${d.pii_masked && d.phone ? `<span class="badge badge-neutral">Restricted</span>` : esc(d.phone || "—")}</td>
                  <td>${d.pii_masked && d.email ? `<span class="badge badge-neutral">Restricted</span>` : esc(d.email || "—")}</td>
                  <td>${d.donation_count}</td>
                  <td>${fmtNum(d.total_units_donated)}</td>
                  <td>${esc(d.last_donation_date || "—")}</td>
                </tr>
              `).join("") || `<tr><td colspan="6" class="empty-state">No donors recorded yet.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;
  }

  /* =====================================================================
   * 7. IMPACT REPORTS (CSV & PDF Exports)
   * ===================================================================== */
  async function renderReports(container) {
    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="toolbar">
            <label style="font-size:12px;font-weight:600;color:var(--text-muted)">From</label>
            <input type="date" id="repFrom" />
            <label style="font-size:12px;font-weight:600;color:var(--text-muted)">To</label>
            <input type="date" id="repTo" />
            <button type="button" class="btn btn-sm" id="repApplyBtn">Apply Filter</button>
            <div style="margin-left:auto;display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-sm" id="repCsvBtn">Export CSV</button>
              <button type="button" class="btn btn-sm btn-primary" id="repPdfBtn">Export PDF</button>
            </div>
          </div>
          <div id="repContent" class="card-body"></div>
        </div>
      </div>
    `;

    const fromEl = container.querySelector("#repFrom");
    const toEl = container.querySelector("#repTo");
    const content = container.querySelector("#repContent");

    function buildQs() {
      const qs = new URLSearchParams();
      if (fromEl.value) qs.set("from", fromEl.value);
      if (toEl.value) qs.set("to", toEl.value);
      return qs.toString() ? `?${qs.toString()}` : "";
    }

    async function load() {
      const r = await API.get(`/api/reports/impact${buildQs()}`);
      content.innerHTML = `
        <div class="stack">
          <div class="kpi-grid" style="grid-template-columns:repeat(3,minmax(0,1fr))">
            <div class="kpi-card primary"><div class="kpi-label">Total Collected</div><div class="kpi-value">${fmtNum(r.totals.collected)}</div><div class="kpi-foot">Incoming donated units</div></div>
            <div class="kpi-card info"><div class="kpi-label">Total Distributed</div><div class="kpi-value">${fmtNum(r.totals.distributed)}</div><div class="kpi-foot">Packed &amp; delivered units</div></div>
            <div class="kpi-card danger"><div class="kpi-label">Damaged / Expired</div><div class="kpi-value">${fmtNum(r.totals.damaged_or_expired)}</div><div class="kpi-foot">Verified audit write-offs</div></div>
          </div>

          <div class="grid-2">
            <div>
              <h4 style="margin:0 0 10px">Distributed per Shelter</h4>
              <div class="table-wrap" style="border:1px solid var(--border);border-radius:8px">
                <table class="data-table">
                  <thead><tr><th>Shelter</th><th>Runs</th><th>Units Delivered</th></tr></thead>
                  <tbody>${r.by_shelter.map((s) => `<tr><td><strong>${esc(s.shelter_name)}</strong><div class="cell-sub">${esc(s.shelter_type)}</div></td><td>${s.dispatch_count}</td><td>${fmtNum(s.total_units_delivered)}</td></tr>`).join("")}</tbody>
                </table>
              </div>
            </div>
            <div>
              <h4 style="margin:0 0 10px">Collected per Drive</h4>
              <div class="table-wrap" style="border:1px solid var(--border);border-radius:8px">
                <table class="data-table">
                  <thead><tr><th>Collection Drive</th><th>Donations</th><th>Units</th></tr></thead>
                  <tbody>${r.by_drive.map((d) => `<tr><td><strong>${esc(d.collection_drive)}</strong></td><td>${d.donation_count}</td><td>${fmtNum(d.total_units)}</td></tr>`).join("") || `<tr><td colspan="3" class="empty-state">No data in range.</td></tr>`}</tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      `;
    }

    container.querySelector("#repApplyBtn").addEventListener("click", load);
    container.querySelector("#repCsvBtn").addEventListener("click", () => API.download(`/api/reports/impact.csv${buildQs()}`, "impact-report.csv").catch((e) => toast(e.message, "error")));
    container.querySelector("#repPdfBtn").addEventListener("click", () => API.download(`/api/reports/impact.pdf${buildQs()}`, "impact-report.pdf").catch((e) => toast(e.message, "error")));
    await load();
  }

  /* =====================================================================
   * 8. IMMUTABLE AUDIT LOG (Admin Only)
   * ===================================================================== */
  async function renderAudit(container) {
    container.innerHTML = `
      <div class="card">
        <div class="toolbar">
          <input type="search" id="audSearch" placeholder="Search batch, item, actor, manifest, reason..." />
          <select id="audType">
            <option value="">All Types</option>
            <option value="IN">IN (Intake)</option>
            <option value="OUT">OUT (Dispatch)</option>
            <option value="DAMAGED">DAMAGED</option>
            <option value="EXPIRED">EXPIRED</option>
          </select>
          <span class="badge badge-primary">Read-Only Immutable Log</span>
        </div>
        <div id="audWrap" class="table-wrap"></div>
      </div>
    `;
    const qEl = container.querySelector("#audSearch");
    const tEl = container.querySelector("#audType");
    const wrap = container.querySelector("#audWrap");

    async function load() {
      const qs = new URLSearchParams();
      if (qEl.value.trim()) qs.set("q", qEl.value.trim());
      if (tEl.value) qs.set("tx_type", tEl.value);
      const res = await API.get(`/api/transactions?${qs.toString()}`);
      wrap.innerHTML = `
        <table class="data-table">
          <thead><tr><th>Timestamp</th><th>Type</th><th>Item &amp; Batch</th><th>Delta</th><th>Balance After</th><th>Ref / Reason</th><th>Actor</th></tr></thead>
          <tbody>
            ${res.transactions.map((tx) => `
              <tr>
                <td class="mono">${esc(tx.created_at.replace("T", " ").slice(0, 19))}</td>
                <td><span class="badge ${tx.tx_type === "IN" ? "badge-success" : tx.tx_type === "OUT" ? "badge-info" : "badge-danger"}">${esc(tx.tx_type)}</span></td>
                <td><strong>${esc(tx.item_name)}</strong><div class="cell-sub mono">${esc(tx.batch_code)}</div></td>
                <td><strong>${tx.quantity_change > 0 ? "+" : ""}${fmtNum(tx.quantity_change)}</strong> ${esc(tx.unit)}</td>
                <td>${fmtNum(tx.quantity_after)} ${esc(tx.unit)}</td>
                <td><span class="mono">${esc(tx.reference_code)}</span><div class="cell-sub">${esc(tx.reason)}</div></td>
                <td>${esc(tx.actor_name)}</td>
              </tr>
            `).join("") || `<tr><td colspan="7" class="empty-state">No audit records match your filter.</td></tr>`}
          </tbody>
        </table>
      `;
    }
    let timer;
    qEl.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 200); });
    tEl.addEventListener("change", load);
    await load();
  }

  /* =====================================================================
   * 9. ADMIN SETTINGS (Low-Stock Thresholds & Users)
   * ===================================================================== */
  async function renderSettings(container) {
    const [thRes, usrRes, shRes] = await Promise.all([
      API.get("/api/thresholds"),
      API.get("/api/users"),
      API.get("/api/shelters")
    ]);

    container.innerHTML = `
      <div class="stack">
        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">Staple Low-Stock Thresholds</h3><p class="card-subtitle">Automatically flag staple items whenever usable stock drops below minimum</p></div>
          </div>
          <div class="card-body stack">
            <form id="thForm" class="form-grid-3" style="align-items:end">
              <div class="field"><label>Category</label><select id="thCat"><option value="groceries">Groceries</option><option value="clothes">Clothes</option><option value="books">Books</option></select></div>
              <div class="field"><label>Item Name *</label><input id="thName" placeholder="e.g., Basmati Rice" required /></div>
              <div class="field"><label>Min Quantity &amp; Unit *</label><div style="display:flex;gap:6px"><input id="thQty" type="number" min="1" step="0.5" value="20" required /><input id="thUnit" value="kg" style="width:85px" /></div></div>
              <div class="col-span-full"><button type="submit" class="btn btn-primary btn-sm">Save Threshold Rule</button></div>
            </form>
            <div class="table-wrap">
              <table class="data-table">
                <thead><tr><th>Category</th><th>Item Name</th><th>Minimum Stock</th><th>Updated By</th><th></th></tr></thead>
                <tbody>
                  ${thRes.thresholds.map((t) => `
                    <tr>
                      <td>${categoryBadge(t.category)}</td>
                      <td><strong>${esc(t.item_name)}</strong></td>
                      <td>${fmtNum(t.min_quantity)} ${esc(t.unit)}</td>
                      <td>${esc(t.updated_by_name || "Admin")}</td>
                      <td><button type="button" class="btn btn-sm btn-ghost" data-del-th="${t.id}">Remove</button></td>
                    </tr>
                  `).join("") || `<tr><td colspan="5" class="empty-state">No threshold rules set.</td></tr>`}
                </tbody>
              </table>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-header">
            <div><h3 class="card-title">User Accounts &amp; Roles</h3><p class="card-subtitle">Passwords are hashed using salted PBKDF2-HMAC-SHA256</p></div>
            <button type="button" class="btn btn-sm btn-primary" id="addUserBtn">+ Add User</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Shelter</th><th>Status</th><th></th></tr></thead>
              <tbody>
                ${usrRes.users.map((u) => `
                  <tr>
                    <td><strong>${esc(u.full_name)}</strong></td>
                    <td>${esc(u.email)}</td>
                    <td><span class="badge badge-info">${esc(roleLabel(u.role))}</span></td>
                    <td>${esc(u.shelter_name || "—")}</td>
                    <td>${u.active ? `<span class="badge badge-success">Active</span>` : `<span class="badge badge-danger">Disabled</span>`}</td>
                    <td><button type="button" class="btn btn-sm btn-ghost" data-toggle-usr="${u.id}" data-active="${u.active}">${u.active ? "Disable" : "Enable"}</button></td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    container.querySelector("#thForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await API.post("/api/thresholds", {
          category: container.querySelector("#thCat").value,
          item_name: container.querySelector("#thName").value,
          min_quantity: Number(container.querySelector("#thQty").value),
          unit: container.querySelector("#thUnit").value
        });
        toast("Threshold rule saved.", "success");
        renderSettings(container);
      } catch (err) { toast(err.message, "error"); }
    });

    container.querySelectorAll("[data-del-th]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await API.del(`/api/thresholds/${b.dataset.delTh}`);
          toast("Threshold removed.", "info");
          renderSettings(container);
        } catch (err) { toast(err.message, "error"); }
      });
    });

    container.querySelectorAll("[data-toggle-usr]").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await API.patch(`/api/users/${b.dataset.toggleUsr}`, { active: b.dataset.active !== "1" });
          toast("User status updated.", "success");
          renderSettings(container);
        } catch (err) { toast(err.message, "error"); }
      });
    });

    container.querySelector("#addUserBtn").addEventListener("click", () => {
      openModal({
        title: "Create User Account",
        bodyHtml: `
          <form class="form-grid">
            <div class="field col-span-full"><label>Full Name *</label><input id="uName" required /></div>
            <div class="field"><label>Email *</label><input id="uEmail" type="email" required /></div>
            <div class="field"><label>Password * (min 6 chars)</label><input id="uPass" type="password" required /></div>
            <div class="field"><label>Role *</label><select id="uRole"><option value="staff">Volunteer / Staff</option><option value="admin">Admin</option><option value="shelter">Shelter Representative</option></select></div>
            <div class="field" id="uShelterWrap" hidden><label>Assigned Shelter *</label><select id="uShelter">${shRes.shelters.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select></div>
            <div id="uErr" class="inline-error col-span-full" hidden></div>
          </form>
        `,
        footerHtml: `<button type="button" class="btn" onclick="UI.closeModal()">Cancel</button><button type="button" class="btn btn-primary" id="uSaveBtn">Create User</button>`,
        onOpen: (dlg) => {
          const roleEl = dlg.querySelector("#uRole");
          const sw = dlg.querySelector("#uShelterWrap");
          roleEl.addEventListener("change", () => { sw.hidden = roleEl.value !== "shelter"; });
          dlg.querySelector("#uSaveBtn").addEventListener("click", async () => {
            try {
              await API.post("/api/users", {
                full_name: dlg.querySelector("#uName").value,
                email: dlg.querySelector("#uEmail").value,
                password: dlg.querySelector("#uPass").value,
                role: roleEl.value,
                shelter_id: roleEl.value === "shelter" ? Number(dlg.querySelector("#uShelter").value) : null
              });
              toast("User created.", "success");
              closeModal();
              renderSettings(container);
            } catch (err) {
              const e = dlg.querySelector("#uErr"); e.textContent = err.message; e.hidden = false;
            }
          });
        }
      });
    });
  }

  window.Views = {
    dashboard: renderDashboard,
    inventory: renderInventory,
    intake: renderIntake,
    shelters: renderShelters,
    dispatches: renderDispatches,
    donors: renderDonors,
    reports: renderReports,
    audit: renderAudit,
    settings: renderSettings
  };
})();
