(function () {
  "use strict";

  const ICONS = {
    dashboard: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/></svg>',
    inventory: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5"/><path d="M12 22V12"/></svg>',
    intake: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v8"/><path d="M8 12h8"/></svg>',
    shelters: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 10v10h14V10"/><path d="M9 20v-6h6v6"/></svg>',
    dispatches: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2"/><path d="M15 18H9"/><path d="M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.62L18.3 8.38A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/></svg>',
    reports: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="M7 16v-5"/><path d="M12 16V8"/><path d="M17 16v-3"/></svg>',
    donors: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    audit: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></svg>',
    settings: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.86 1 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>'
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(val) {
    const n = Number(val);
    if (Number.isNaN(n)) return "0";
    return Number.isInteger(n) ? String(n) : n.toFixed(2).replace(/\.?0+$/, "");
  }

  function todayIso() {
    const d = new Date();
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function currentMonthIso() {
    return todayIso().slice(0, 7);
  }

  function roleLabel(role) {
    return { admin: "Admin", staff: "Volunteer / Staff", shelter: "Shelter Representative" }[role] || role;
  }

  function statusBadge(status) {
    const map = {
      pending_approval: ["badge-warn", "Pending Approval"],
      approved: ["badge-info", "Approved"],
      packed: ["badge-purple", "Packed (Deducted)"],
      delivered: ["badge-primary", "Delivered"],
      confirmed: ["badge-success", "Confirmed"],
      rejected: ["badge-danger", "Rejected"],
      cancelled: ["badge-neutral", "Cancelled"],
      open: ["badge-warn", "Open"],
      partially_fulfilled: ["badge-info", "Partial"],
      fulfilled: ["badge-success", "Fulfilled"],
      new: ["badge-success", "New"],
      good: ["badge-primary", "Good"],
      fair: ["badge-neutral", "Fair"],
      needs_washing: ["badge-warn", "Needs Washing"],
      damaged: ["badge-danger", "Damaged"],
      expired: ["badge-danger", "Expired"],
      low: ["badge-neutral", "Low"],
      medium: ["badge-info", "Medium"],
      high: ["badge-warn", "High"],
      urgent: ["badge-danger", "Urgent"]
    };
    const [cls, label] = map[status] || ["badge-neutral", status];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  function categoryBadge(cat) {
    const map = {
      groceries: ["badge-success", "Groceries"],
      clothes: ["badge-info", "Clothes"],
      books: ["badge-purple", "Books"]
    };
    const [cls, label] = map[cat] || ["badge-neutral", cat];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  function expiryBadge(item) {
    if (item.category !== "groceries" || !item.expiry_date) return "";
    const d = item.days_until_expiry;
    if (item.expiry_status === "expired") {
      return `<span class="badge badge-danger">Expired (${esc(item.expiry_date)})</span>`;
    }
    if (item.expiry_status === "urgent_14") {
      return `<span class="badge badge-danger">Exp in ${d}d (${esc(item.expiry_date)})</span>`;
    }
    if (item.expiry_status === "warning_30") {
      return `<span class="badge badge-warn">Exp in ${d}d (${esc(item.expiry_date)})</span>`;
    }
    return `<span class="badge badge-neutral">Exp ${esc(item.expiry_date)}</span>`;
  }

  function toast(message, kind = "info") {
    const root = document.getElementById("toastRoot");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = message;
    root.appendChild(el);
    setTimeout(() => el.remove(), 3600);
  }

  function openModal({ title, bodyHtml, footerHtml = "", wide = false, onOpen }) {
    const root = document.getElementById("modalRoot");
    const dialog = document.getElementById("modalDialog");
    dialog.classList.toggle("wide", Boolean(wide));
    document.getElementById("modalTitle").textContent = title;
    document.getElementById("modalBody").innerHTML = bodyHtml;
    const footer = document.getElementById("modalFooter");
    if (footerHtml) {
      footer.innerHTML = footerHtml;
      footer.hidden = false;
    } else {
      footer.innerHTML = "";
      footer.hidden = true;
    }
    root.hidden = false;
    if (typeof onOpen === "function") onOpen(dialog);
  }

  function closeModal() {
    document.getElementById("modalRoot").hidden = true;
    document.getElementById("modalBody").innerHTML = "";
    document.getElementById("modalFooter").innerHTML = "";
  }

  function initSignaturePad(canvas) {
    if (!canvas) return { getData: () => "", clear: () => {} };
    const ctx = canvas.getContext("2d");
    const ratio = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(300, rect.width) * ratio;
    canvas.height = 130 * ratio;
    ctx.scale(ratio, ratio);
    ctx.strokeStyle = "#162421";
    ctx.lineWidth = 2.2;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";

    let drawing = false;
    let hasInk = false;

    const getPos = (e) => {
      const r = canvas.getBoundingClientRect();
      const pt = e.touches ? e.touches[0] : e;
      return { x: pt.clientX - r.left, y: pt.clientY - r.top };
    };

    const start = (e) => {
      e.preventDefault();
      drawing = true;
      const p = getPos(e);
      ctx.beginPath();
      ctx.moveTo(p.x, p.y);
    };
    const move = (e) => {
      if (!drawing) return;
      e.preventDefault();
      hasInk = true;
      const p = getPos(e);
      ctx.lineTo(p.x, p.y);
      ctx.stroke();
    };
    const end = () => { drawing = false; };

    canvas.addEventListener("mousedown", start);
    canvas.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
    canvas.addEventListener("touchstart", start, { passive: false });
    canvas.addEventListener("touchmove", move, { passive: false });
    window.addEventListener("touchend", end);

    return {
      clear: () => {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        hasInk = false;
      },
      getData: () => (hasInk ? canvas.toDataURL("image/png") : "")
    };
  }

  window.UI = {
    ICONS,
    esc,
    fmtNum,
    todayIso,
    currentMonthIso,
    roleLabel,
    statusBadge,
    categoryBadge,
    expiryBadge,
    toast,
    openModal,
    closeModal,
    initSignaturePad
  };
})();
