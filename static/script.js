/* Servitech parts portal: page behaviour.
 *
 * 1. Shared helpers (toasts, URLs, posting forms)
 * 2. Catalogue / reagents: "Add to Basket"
 * 3. Stock take quantity cards (engineer page and leader edit page)
 * 4. Stock take "All Parts / Stocktake" view toggle
 * 5. Engineer page: keep the line count in step with the server
 */
(function () {
  "use strict";

  const MAX_STOCKTAKE_QTY = 99999;

  // ---------------------------------------------------------------------------
  // 1. Shared helpers
  // ---------------------------------------------------------------------------

  // Part codes contain "/" (e.g. 2KE/ABL/001): encode each segment, keep the slashes.
  function encodePart(partNumber) {
    return String(partNumber).split("/").map(encodeURIComponent).join("/");
  }

  function makeToast(containerId, messageId) {
    const box = document.getElementById(containerId);
    const msg = document.getElementById(messageId);
    let timer = null;

    function hide() {
      if (!box) return;
      box.hidden = true;
      box.style.display = "none";
    }

    if (box) {
      box.querySelectorAll("[data-toast-close], .btn-close").forEach(function (btn) {
        btn.addEventListener("click", hide);
      });
    }

    return function show(text, kind) {
      if (!box || !msg) return;
      const inner = box.querySelector(".toast");
      if (inner) {
        inner.classList.toggle("text-bg-success", kind !== "error");
        inner.classList.toggle("text-bg-danger", kind === "error");
      }
      msg.textContent = text;
      box.hidden = false;
      box.style.display = "block";
      clearTimeout(timer);
      timer = setTimeout(hide, kind === "error" ? 5000 : 1800);
    };
  }

  async function readJson(res) {
    try {
      return await res.json();
    } catch (e) {
      return null;
    }
  }

  async function postQuantity(url, qty) {
    let res;
    try {
      res = await fetch(url, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/x-www-form-urlencoded",
          "X-Requested-With": "XMLHttpRequest"
        },
        body: new URLSearchParams({ quantity: String(qty) })
      });
    } catch (e) {
      throw new Error("No connection. Check your signal and try again.");
    }
    const data = await readJson(res);
    if (!res.ok || !data || data.ok !== true) {
      throw new Error((data && data.error) || "Couldn't save. Please try again.");
    }
    return data;
  }

  // ---------------------------------------------------------------------------
  // 2. Catalogue / reagents: "Add to Basket"
  // ---------------------------------------------------------------------------
  (function initAddToBasket() {
    if (!document.querySelector(".js-add-to-basket")) return;

    const showToast = makeToast("toast", "toastMsg");
    const countBadge = document.getElementById("basketCount");

    // The basket lives in the session cookie, so two requests at once can overwrite
    // each other. Send them one at a time: every tap still counts.
    let queue = Promise.resolve();

    async function addOne(partNumber) {
      let res;
      try {
        res = await fetch("/add_to_basket/" + encodePart(partNumber), {
          credentials: "same-origin",
          cache: "no-store",
          headers: { "X-Requested-With": "XMLHttpRequest" }
        });
      } catch (e) {
        showToast("No connection. Check your signal and try again.", "error");
        return;
      }
      const data = await readJson(res);
      if (!res.ok || !data || data.ok !== true) {
        showToast((data && data.error) || "Couldn't add to basket. Please try again.", "error");
        return;
      }
      if (countBadge && typeof data.basket_count === "number") {
        countBadge.textContent = String(data.basket_count);
        countBadge.hidden = data.basket_count < 1;
      }
      const qtyNote = data.quantity > 1 ? " (qty " + data.quantity + ")" : "";
      showToast("Added " + partNumber + " to basket" + qtyNote);
    }

    document.addEventListener("click", function (e) {
      const btn = e.target.closest(".js-add-to-basket");
      if (!btn) return;
      e.preventDefault();
      const partNumber = btn.dataset.part;
      if (!partNumber) return;
      queue = queue.then(function () { return addOne(partNumber); });
    });
  })();

  // ---------------------------------------------------------------------------
  // 3. Stock take quantity cards
  // ---------------------------------------------------------------------------

  // Remembers the last quantity the server confirmed for each card.
  const confirmedQty = new WeakMap();

  function cardQty(card, inputSelector) {
    if (confirmedQty.has(card)) return confirmedQty.get(card);
    const input = card.querySelector(inputSelector);
    return input ? Math.max(0, parseInt(input.value || "0", 10) || 0) : 0;
  }

  /*
   * Each card keeps the quantity the user wants and the one the server confirmed.
   * Only one save per card is in flight; extra taps while it is saving are merged and
   * the latest value is sent next. (The old code ignored taps while a save was running,
   * so quick + + + taps were lost, and replies could arrive out of order.)
   */
  function bindQuantityCards(opts) {
    const pending = new Set();

    opts.cards.forEach(function (card) {
      const part = card.getAttribute("data-part");
      const minus = card.querySelector(opts.minus);
      const plus = card.querySelector(opts.plus);
      const input = card.querySelector(opts.input);
      const status = card.querySelector(opts.status);
      if (!part || !minus || !plus || !input) return;

      const state = {
        confirmed: Math.max(0, parseInt(input.value || "0", 10) || 0),
        wanted: null,
        saving: false
      };
      state.wanted = state.confirmed;
      confirmedQty.set(card, state.confirmed);

      let statusTimer = null;
      function setStatus(text, kind) {
        if (!status) return;
        clearTimeout(statusTimer);
        status.textContent = text || "";
        status.classList.toggle("text-danger", kind === "bad");
        status.classList.toggle("text-success", kind === "ok");
        status.classList.toggle("text-muted", !kind);
        if (kind === "ok") statusTimer = setTimeout(function () { setStatus(""); }, 1200);
      }

      async function pump() {
        if (state.saving) return;
        while (state.wanted !== state.confirmed) {
          const sending = state.wanted;
          state.saving = true;
          pending.add(card);
          try {
            const data = await postQuantity(opts.urlFor(part), sending);
            state.confirmed = Math.max(0, parseInt(data.quantity, 10) || 0);
            confirmedQty.set(card, state.confirmed);
            opts.onSaved(card, data);
          } catch (err) {
            state.saving = false;
            pending.delete(card);
            state.wanted = state.confirmed;
            input.value = String(state.confirmed);
            setStatus(err.message, "bad");
            opts.toast("Not saved: " + part + ". " + err.message, "error");
            return;
          }
          state.saving = false;
        }
        pending.delete(card);
        setStatus("Saved ✔", "ok");
        opts.toast("Saved " + part + " = " + state.confirmed);
        opts.afterSettled();
      }

      function want(next) {
        state.wanted = Math.min(MAX_STOCKTAKE_QTY, Math.max(0, next));
        input.value = String(state.wanted);
        if (state.wanted !== state.confirmed) setStatus("Saving…");
        pump();
      }

      plus.addEventListener("click", function () { want(state.wanted + 1); });
      minus.addEventListener("click", function () { want(state.wanted - 1); });

      input.addEventListener("change", function () {
        const raw = input.value.trim();
        if (!/^\d+$/.test(raw)) {
          input.value = String(state.wanted);
          setStatus("Enter a whole number", "bad");
          return;
        }
        const next = parseInt(raw, 10);
        if (next > MAX_STOCKTAKE_QTY) {
          input.value = String(state.wanted);
          setStatus("That number is too large", "bad");
          return;
        }
        want(next);
      });

      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          e.preventDefault();
          input.blur();
        }
      });
    });

    // Warn before leaving while a quantity is still being saved.
    window.addEventListener("beforeunload", function (e) {
      if (pending.size) {
        e.preventDefault();
        e.returnValue = "";
      }
    });
  }

  // Keeps the "Current Stocktake" table under the cards in step with the cards.
  function upsertTableRow(opts) {
    const tbody = document.getElementById(opts.tbodyId);
    if (!tbody) return;

    const rows = Array.from(tbody.querySelectorAll("tr[data-row-part]"));
    let row = rows.find(function (r) { return r.getAttribute("data-row-part") === opts.part; });

    if (opts.qty <= 0) {
      if (row) row.remove();
    } else if (row) {
      const qtyEl = row.querySelector(".st-row-qty");
      if (qtyEl) qtyEl.textContent = String(opts.qty);
    } else {
      row = document.createElement("tr");
      row.setAttribute("data-row-part", opts.part);

      const codeCell = document.createElement("td");
      const code = document.createElement(opts.boldCode ? "strong" : "span");
      code.textContent = opts.part;
      codeCell.appendChild(code);

      const descCell = document.createElement("td");
      if (opts.mutedDesc) descCell.className = "text-muted";
      descCell.textContent = opts.desc || "";

      const colourCell = document.createElement("td");
      const pill = document.createElement("span");
      const colour = (opts.colour || "").trim();
      pill.className = "colour-pill " + (colour ? "colour-" + colour.toLowerCase() : "colour-none");
      pill.textContent = colour || "No colour";
      colourCell.appendChild(pill);

      const qtyCell = document.createElement("td");
      qtyCell.className = "text-end";
      const qtyEl = document.createElement(opts.boldCode ? "strong" : "span");
      qtyEl.className = "st-row-qty";
      qtyEl.textContent = String(opts.qty);
      qtyCell.appendChild(qtyEl);

      const actionCell = document.createElement("td");
      actionCell.className = "text-end";
      const dash = document.createElement("span");
      dash.className = "text-muted";
      dash.textContent = "-";
      actionCell.appendChild(dash);

      [codeCell, descCell, colourCell, qtyCell, actionCell].forEach(function (c) { row.appendChild(c); });

      // Catalogue lines are listed A-Z before any manual entries.
      const after = rows.find(function (r) { return r.getAttribute("data-row-part") > opts.part; });
      if (after) {
        tbody.insertBefore(row, after);
      } else if (rows.length) {
        rows[rows.length - 1].after(row);
      } else {
        tbody.insertBefore(row, tbody.firstChild);
      }
    }

    const empty = document.getElementById(opts.emptyId);
    if (empty) {
      const hasLines = tbody.querySelector("tr[data-row-part]") || tbody.querySelector(".manual-entry-badge");
      empty.hidden = !!hasLines;
    }
  }

  // ---------------------------------------------------------------------------
  // 4. "All Parts / Stocktake" view toggle
  // ---------------------------------------------------------------------------
  function bindViewToggle(opts) {
    const allBtn = document.getElementById(opts.allBtnId);
    const mineBtn = document.getElementById(opts.mineBtnId);
    const empty = document.getElementById(opts.emptyId);
    if (!allBtn || !mineBtn) return function () {};

    function storedView() {
      try { return localStorage.getItem(opts.storageKey) || opts.defaultView; } catch (e) { return opts.defaultView; }
    }

    function apply(view) {
      const mine = view === "mine";
      allBtn.classList.toggle("active", !mine);
      mineBtn.classList.toggle("active", mine);
      allBtn.setAttribute("aria-pressed", String(!mine));
      mineBtn.setAttribute("aria-pressed", String(mine));

      let selected = 0;
      opts.cards.forEach(function (card) {
        const qty = cardQty(card, opts.inputSelector);
        if (qty > 0) selected++;
        card.parentElement.style.display = (!mine || qty > 0) ? "" : "none";
      });
      if (empty) empty.style.display = (mine && selected === 0) ? "" : "none";
      try { localStorage.setItem(opts.storageKey, view); } catch (e) {}
    }

    allBtn.addEventListener("click", function () { apply("all"); });
    mineBtn.addEventListener("click", function () { apply("mine"); });
    apply(storedView());

    return function refresh() { apply(storedView()); };
  }

  function setText(id, value) {
    const el = document.getElementById(id);
    if (el && value !== undefined && value !== null) el.textContent = String(value);
  }

  // ---------------------------------------------------------------------------
  // Engineer stock take page
  // ---------------------------------------------------------------------------
  (function initEngineerStocktake() {
    const body = document.body;
    const engineer = body.dataset.engineer || "";
    const setUrlTemplate = body.dataset.setUrlTemplate || "";
    if (!engineer || !setUrlTemplate) return;

    const submitted = (body.dataset.submitted || "0") === "1";
    const cards = Array.from(document.querySelectorAll(".stocktake-part-card"));
    const showToast = makeToast("stToast", "stToastMsg");

    const refreshView = bindViewToggle({
      allBtnId: "viewAllBtn",
      mineBtnId: "viewMineBtn",
      emptyId: "mineEmpty",
      cards: cards,
      inputSelector: ".st-qty",
      storageKey: "st_view_" + engineer,
      defaultView: "all"
    });

    function showCounts(data) {
      // The badge shows the number of lines (parts) in the stocktake, as the table does.
      setText("mineCountBadge", data.items_count);
      setText("stLinesCount", data.items_count);
      setText("stTotalQty", data.total_qty);
    }

    if (!submitted) {
      bindQuantityCards({
        cards: cards,
        minus: ".st-minus",
        plus: ".st-plus",
        input: ".st-qty",
        status: ".st-status",
        urlFor: function (part) { return setUrlTemplate.replace("__PN__", encodePart(part)); },
        toast: showToast,
        onSaved: function (card, data) {
          showCounts(data);
          upsertTableRow({
            tbodyId: "stRowsBody",
            emptyId: "stRowsEmpty",
            part: card.getAttribute("data-part"),
            desc: card.getAttribute("data-desc"),
            colour: card.getAttribute("data-colour"),
            qty: Math.max(0, parseInt(data.quantity, 10) || 0),
            boldCode: true,
            mutedDesc: true
          });
        },
        afterSettled: refreshView
      });
    }

    // 5. Poll the line count (another phone or the stock take lead may change it).
    const countsUrl = body.dataset.countsUrl;
    if (!countsUrl) return;

    async function refreshCounts() {
      if (document.hidden) return;
      try {
        const res = await fetch(countsUrl, { cache: "no-store", credentials: "same-origin" });
        const data = await readJson(res);
        if (res.ok && data && data.ok === true) showCounts(data);
      } catch (e) {
        // Offline for a moment: try again next time.
      }
    }

    setInterval(refreshCounts, 10000);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) refreshCounts();
    });
  })();

  // ---------------------------------------------------------------------------
  // Stock take lead: edit an engineer's stocktake
  // ---------------------------------------------------------------------------
  (function initLeaderStocktake() {
    const body = document.body;
    const stocktakeId = body.dataset.stocktakeId;
    const setUrlTemplate = body.dataset.leaderSetUrlTemplate;
    if (!stocktakeId || !setUrlTemplate) return;

    const cards = Array.from(document.querySelectorAll(".leader-part-card"));
    const showToast = makeToast("leadToast", "leadToastMsg");

    const refreshView = bindViewToggle({
      allBtnId: "leadViewAllBtn",
      mineBtnId: "leadViewMineBtn",
      emptyId: "leadMineEmpty",
      cards: cards,
      inputSelector: ".lead-qty",
      storageKey: "lead_view_" + stocktakeId,
      defaultView: "mine"
    });

    bindQuantityCards({
      cards: cards,
      minus: ".lead-minus",
      plus: ".lead-plus",
      input: ".lead-qty",
      status: ".lead-status",
      urlFor: function (part) { return setUrlTemplate.replace("__PN__", encodePart(part)); },
      toast: showToast,
      onSaved: function (card, data) {
        setText("leadMineCountBadge", data.items_count);
        upsertTableRow({
          tbodyId: "leadRowsBody",
          emptyId: "leadRowsEmpty",
          part: card.getAttribute("data-part"),
          desc: card.getAttribute("data-desc"),
          colour: card.getAttribute("data-colour"),
          qty: Math.max(0, parseInt(data.quantity, 10) || 0),
          boldCode: false,
          mutedDesc: false
        });
      },
      afterSettled: refreshView
    });
  })();
})();
