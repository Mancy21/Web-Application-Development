(function () {
  "use strict";

  const VIEW_META = {
    dashboard: { title: "Dashboard", subtitle: "Live stock health, expiry alerts, and recent shelter operations", icon: "dashboard", group: "Overview", roles: ["admin", "staff", "shelter"] },
    inventory: { title: "Inventory & Alerts", subtitle: "Search batches by category, shelter suitability, condition, and expiry", icon: "inventory", group: "Overview", roles: ["admin", "staff", "shelter"] },
    intake: { title: "Donation Intake", subtitle: "Dynamic category forms, batch tagging, and donor receipts", icon: "intake", group: "Operations", roles: ["admin", "staff"] },
    dispatches: { title: "Dispatches & Handover", subtitle: "Outbound allocation, packing manifests, and proof of delivery", icon: "dispatches", group: "Operations", roles: ["admin", "staff", "shelter"] },
    shelters: { title: "Shelters & Wishlists", subtitle: "Old-age homes, partner shelters, and active monthly item requests", icon: "shelters", group: "Operations", roles: ["admin", "staff", "shelter"] },
    donors: { title: "Donors", subtitle: "Donor directory with role-restricted contact privacy", icon: "donors", group: "Compliance", roles: ["admin", "staff"] },
    reports: { title: "Impact Reports", subtitle: "CSV and PDF summaries per shelter and collection drive", icon: "reports", group: "Compliance", roles: ["admin", "staff"] },
    audit: { title: "Audit Log", subtitle: "Immutable read-only ledger (IN, OUT, DAMAGED, EXPIRED)", icon: "audit", group: "Admin", roles: ["admin"] },
    settings: { title: "Thresholds & Users", subtitle: "Low-stock rules and role-based user accounts", icon: "settings", group: "Admin", roles: ["admin"] }
  };

  let currentUser = null;
  let currentView = "dashboard";

  const authScreen = document.getElementById("authScreen");
  const appShell = document.getElementById("appShell");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebarBackdrop");
  const sidebarNav = document.getElementById("sidebarNav");
  const mobileBottomNav = document.getElementById("mobileBottomNav");
  const viewContainer = document.getElementById("viewContainer");

  function closeDrawer() {
    sidebar.classList.remove("open");
    backdrop.classList.remove("open");
  }

  function allowedViews() {
    if (!currentUser) return [];
    return Object.entries(VIEW_META).filter(([, m]) => m.roles.includes(currentUser.role));
  }

  function buildNavigation() {
    const groups = {};
    for (const [key, meta] of allowedViews()) {
      groups[meta.group] = groups[meta.group] || [];
      groups[meta.group].push([key, meta]);
    }
    sidebarNav.innerHTML = Object.entries(groups).map(([groupName, entries]) => `
      <div class="nav-group-label">${UI.esc(groupName)}</div>
      ${entries.map(([key, meta]) => `
        <button type="button" class="nav-item ${currentView === key ? "active" : ""}" data-nav="${key}">
          ${UI.ICONS[meta.icon]}
          <span>${UI.esc(meta.title)}</span>
        </button>
      `).join("")}
    `).join("");

    sidebarNav.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => {
        closeDrawer();
        navigate(btn.dataset.nav);
      });
    });

    // Compact bottom mobile navigation (up to 4 core tabs)
    const quickKeys = currentUser.role === "shelter"
      ? ["dashboard", "inventory", "dispatches", "shelters"]
      : ["dashboard", "intake", "inventory", "dispatches"];
    mobileBottomNav.innerHTML = quickKeys.map((k) => {
      const m = VIEW_META[k];
      return `<button type="button" class="mobile-tab ${currentView === k ? "active" : ""}" data-mnav="${k}">${UI.ICONS[m.icon]}<span>${UI.esc(m.title.split(" ")[0])}</span></button>`;
    }).join("");
    mobileBottomNav.querySelectorAll("[data-mnav]").forEach((b) => {
      b.addEventListener("click", () => navigate(b.dataset.mnav));
    });
  }

  async function navigate(viewKey, params = {}) {
    const meta = VIEW_META[viewKey];
    if (!meta || !meta.roles.includes(currentUser.role)) {
      viewKey = "dashboard";
    }
    currentView = viewKey;
    const activeMeta = VIEW_META[currentView];
    document.getElementById("pageTitle").textContent = activeMeta.title;
    document.getElementById("pageSubtitle").textContent = activeMeta.subtitle;

    const topActions = document.getElementById("topbarActions");
    if (currentUser.role !== "shelter" && currentView === "dashboard") {
      topActions.innerHTML = `<button type="button" class="btn btn-primary btn-sm" id="quickIntakeBtn">+ Log Donation</button>`;
      topActions.querySelector("#quickIntakeBtn").addEventListener("click", () => navigate("intake"));
    } else {
      topActions.innerHTML = "";
    }

    buildNavigation();
    viewContainer.innerHTML = `<div class="empty-state">Loading ${UI.esc(activeMeta.title)}...</div>`;
    try {
      await Views[currentView](viewContainer, currentUser, viewKey === "dashboard" ? navigate : params);
    } catch (err) {
      if (err.status === 401) {
        showAuth();
        return;
      }
      viewContainer.innerHTML = `<div class="inline-error">${UI.esc(err.message)}</div>`;
    }
  }

  function showApp(user) {
    currentUser = user;
    authScreen.hidden = true;
    appShell.hidden = false;
    document.getElementById("userName").textContent = user.full_name;
    document.getElementById("userRole").textContent = user.shelter_name
      ? `${UI.roleLabel(user.role)} · ${user.shelter_name}`
      : UI.roleLabel(user.role);
    document.getElementById("userAvatar").textContent = (user.full_name || "U")[0].toUpperCase();
    navigate("dashboard");
  }

  function showAuth() {
    currentUser = null;
    appShell.hidden = true;
    authScreen.hidden = false;
  }

  // Event bindings
  document.getElementById("mobileMenuBtn").addEventListener("click", () => {
    sidebar.classList.toggle("open");
    backdrop.classList.toggle("open");
  });
  backdrop.addEventListener("click", closeDrawer);
  document.getElementById("modalCloseBtn").addEventListener("click", UI.closeModal);
  document.getElementById("modalRoot").addEventListener("click", (e) => {
    if (e.target.id === "modalRoot") UI.closeModal();
  });

  document.getElementById("logoutBtn").addEventListener("click", async () => {
    try { await API.post("/api/auth/logout"); } catch (_) {}
    showAuth();
    UI.toast("Signed out.", "info");
  });

  document.querySelectorAll(".demo-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("loginEmail").value = btn.dataset.demoEmail;
      document.getElementById("loginPassword").value = btn.dataset.demoPass;
      document.getElementById("loginForm").requestSubmit();
    });
  });

  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = document.getElementById("loginError");
    const submitBtn = document.getElementById("loginSubmitBtn");
    errEl.hidden = true;
    submitBtn.disabled = true;
    submitBtn.textContent = "Signing in...";
    try {
      const res = await API.post("/api/auth/login", {
        email: document.getElementById("loginEmail").value.trim(),
        password: document.getElementById("loginPassword").value
      });
      UI.toast(`Welcome back, ${res.user.full_name}!`, "success");
      showApp(res.user);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.hidden = false;
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Sign In";
    }
  });

  // Check existing session on load
  (async function bootstrap() {
    try {
      const res = await API.get("/api/auth/me");
      showApp(res.user);
    } catch (_) {
      showAuth();
    }
  })();
})();
