(() => {
  "use strict";

  const csrfToken = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const toast = document.getElementById("app-toast");

  function showToast(message, type = "info") {
    if (!toast) return;
    toast.textContent = message;
    toast.dataset.type = type;
    toast.classList.add("show");
    window.clearTimeout(showToast.timer);
    showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 4200);
  }
  window.filterManagerToast = showToast;
  window.filterManagerCsrf = csrfToken;

  // Register the service worker at root scope for push notifications and PWA use.
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/service-worker.js", { scope: "/" }).catch((error) => {
        console.warn("Service worker registration failed:", error);
      });
    });
  }

  const menuToggle = document.getElementById("menu-toggle");
  const sidebar = document.getElementById("sidebar");
  if (menuToggle && sidebar) {
    menuToggle.addEventListener("click", () => {
      const isOpen = sidebar.classList.toggle("open");
      menuToggle.setAttribute("aria-expanded", String(isOpen));
      document.body.classList.toggle("menu-open", isOpen);
    });
    document.addEventListener("click", (event) => {
      if (!sidebar.classList.contains("open")) return;
      if (sidebar.contains(event.target) || menuToggle.contains(event.target)) return;
      sidebar.classList.remove("open");
      document.body.classList.remove("menu-open");
      menuToggle.setAttribute("aria-expanded", "false");
    });
  }

  document.querySelectorAll(".flash-close").forEach((button) => {
    button.addEventListener("click", () => button.closest(".flash")?.remove());
  });

  document.querySelectorAll("[data-progress]").forEach((bar) => {
    const value = Math.max(0, Math.min(100, Number(bar.dataset.progress || 0)));
    requestAnimationFrame(() => {
      bar.style.width = `${value}%`;
    });
  });

  function openDialog(dialog, trigger) {
    if (!dialog) return;

    if (dialog.id === "replacement-dialog") {
      const select = dialog.querySelector("#replacement-filter-id");
      const recommended = dialog.querySelector("#replacement-recommended");
      if (trigger?.dataset.filterId && select) {
        select.value = trigger.dataset.filterId;
      }
      if (recommended) {
        recommended.value = trigger?.dataset.recommended || "";
      }
    }

    if (dialog.id === "history-edit-dialog" && trigger) {
      const form = dialog.querySelector("#history-edit-form");
      const template = form?.dataset.actionTemplate || "";
      if (form && trigger.dataset.recordId) {
        form.action = template.replace("__ID__", trigger.dataset.recordId);
      }
      const filter = dialog.querySelector("#edit-filter-id");
      const replaced = dialog.querySelector("#edit-replaced-on");
      const recommended = dialog.querySelector("#edit-recommended-on");
      const notes = dialog.querySelector("#edit-notes");
      if (filter) filter.value = trigger.dataset.filterId || "";
      if (replaced) replaced.value = trigger.dataset.replacedOn || "";
      if (recommended) recommended.value = trigger.dataset.recommendedOn || "";
      if (notes) notes.value = trigger.dataset.notes || "";
    }

    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
    dialog.querySelector("input, select, textarea, button")?.focus();
  }

  document.querySelectorAll("[data-open-dialog]").forEach((button) => {
    button.addEventListener("click", () => {
      const dialog = document.getElementById(button.dataset.openDialog);
      openDialog(dialog, button);
    });
  });

  document.querySelectorAll("[data-close-dialog]").forEach((button) => {
    button.addEventListener("click", () => button.closest("dialog")?.close());
  });

  document.querySelectorAll("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      const rect = dialog.getBoundingClientRect();
      const inside =
        event.clientX >= rect.left &&
        event.clientX <= rect.right &&
        event.clientY >= rect.top &&
        event.clientY <= rect.bottom;
      if (!inside) dialog.close();
    });
  });

  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm || "確定執行此操作？")) {
        event.preventDefault();
      }
    });
  });

  // Auto-suggest the original recommended date when adding a record.
  const replacementSelect = document.getElementById("replacement-filter-id");
  const replacementDate = document.getElementById("replacement-date");
  const replacementRecommended = document.getElementById("replacement-recommended");
  async function refreshSuggestion() {
    if (!replacementSelect || !replacementDate || !replacementRecommended) return;
    if (!replacementSelect.value || !replacementDate.value) return;
    const selected = replacementSelect.selectedOptions[0];
    const directSuggestion = selected?.dataset.nextDue || "";
    if (directSuggestion && replacementDate.value >= directSuggestion) {
      replacementRecommended.value = directSuggestion;
      return;
    }
    try {
      const params = new URLSearchParams({
        filter_id: replacementSelect.value,
        replaced_on: replacementDate.value,
      });
      const response = await fetch(`/api/replacement-suggestion?${params.toString()}`);
      const payload = await response.json();
      if (response.ok && payload.recommended_on) {
        replacementRecommended.value = payload.recommended_on;
      }
    } catch (error) {
      console.warn("Could not load date suggestion:", error);
    }
  }
  replacementSelect?.addEventListener("change", refreshSuggestion);
  replacementDate?.addEventListener("change", refreshSuggestion);

  // Client-side search/filter for the history table.
  const historySearch = document.getElementById("history-search");
  const historyFilter = document.getElementById("history-filter");
  const historyRows = [...document.querySelectorAll("[data-history-row]")];
  const historyEmpty = document.getElementById("history-empty");
  function filterHistory() {
    if (!historyRows.length) return;
    const query = (historySearch?.value || "").trim().toLowerCase();
    const code = historyFilter?.value || "";
    let visible = 0;
    historyRows.forEach((row) => {
      const matchesQuery = !query || (row.dataset.searchText || "").toLowerCase().includes(query);
      const matchesCode = !code || row.dataset.filterCode === code;
      const show = matchesQuery && matchesCode;
      row.hidden = !show;
      if (show) visible += 1;
    });
    if (historyEmpty) historyEmpty.hidden = visible !== 0;
  }
  historySearch?.addEventListener("input", filterHistory);
  historyFilter?.addEventListener("change", filterHistory);

  if (historyFilter) {
    const requestedFilter = new URLSearchParams(window.location.search).get("filter");
    if (requestedFilter && [...historyFilter.options].some((option) => option.value === requestedFilter)) {
      historyFilter.value = requestedFilter;
      filterHistory();
    }
  }

  // Keep dialog forms from accidental double submission.
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      // Confirmation handlers are registered first. Do not lock the form when
      // the user cancels a destructive action.
      if (event.defaultPrevented) return;
      const submit = form.querySelector('button[type="submit"]');
      if (!submit) return;
      submit.disabled = true;
      submit.dataset.originalText = submit.textContent;
      submit.textContent = "處理中…";
    });
  });
})();
