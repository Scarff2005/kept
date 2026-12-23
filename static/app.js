(function () {
  "use strict";

  var state = {
    status: "open",
    project: "",
    tab: "list",
    items: [],
    projects: [],
    owners: [],
    loaded: false
  };

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  async function api(path, options) {
    var opts = Object.assign({ headers: { "Content-Type": "application/json" } }, options || {});
    var res;
    try {
      res = await fetch(path, opts);
    } catch (err) {
      throw new Error("Could not reach the local server. Is Kept still running?");
    }
    var data = null;
    try { data = await res.json(); } catch (err) { data = null; }
    if (!res.ok) {
      var detail = data && data.detail ? data.detail : "Request failed (" + res.status + ")";
      if (typeof detail !== "string") detail = "Some fields were not valid";
      throw new Error(detail);
    }
    return data;
  }

  function engineLabel(engine, model) {
    if (engine === "offline-heuristic" || engine === "offline-retrieval" || engine === "offline-fallback") {
      return "Offline engine";
    }
    return (engine || "model") + (model ? " / " + model : "");
  }

  function engineClass(engine) {
    if (!engine || engine.indexOf("offline") === 0) return "offline";
    if (engine === "pollinations" || engine === "openai") return "remote";
    return "";
  }

  function dueTag(item) {
    var cls = item.due_state || "unscheduled";
    return '<span class="pill due ' + esc(cls) + '">' + esc(item.due_label || "No date") + "</span>";
  }

  function itemHtml(item) {
    var doneClass = item.done ? " is-done" : "";
    var tickLabel = item.done ? "Mark as not done" : "Mark as done";
    return (
      '<article class="item' + doneClass + '" data-id="' + item.id + '">' +
        '<button class="tick" data-action="toggle" aria-label="' + tickLabel + '" title="' + tickLabel + '">' +
          '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12.5l5 5L20 6.5"/></svg>' +
        "</button>" +
        '<div class="item-body">' +
          '<p class="task">' + esc(item.task) + "</p>" +
          '<div class="meta">' +
            '<span class="pill owner">' + esc(item.owner || "Unassigned") + "</span>" +
            (item.project ? '<span class="pill project">' + esc(item.project) + "</span>" : "") +
            dueTag(item) +
            '<span class="prio ' + esc(item.priority || "medium") + '">' + esc(item.priority || "medium") + "</span>" +
          "</div>" +
        "</div>" +
        '<button class="icon-btn" data-action="delete" aria-label="Delete action item" title="Delete action item">&times;</button>' +
      "</article>"
    );
  }

  function emptyState(title, text) {
    return '<div class="empty"><strong>' + esc(title) + "</strong>" + esc(text) + "</div>";
  }

  // ---- health ----------------------------------------------------------
  async function loadHealth() {
    var pill = $("engine-pill");
    try {
      var health = await api("/api/health");
      if (health.engine === "offline-heuristic") {
        pill.textContent = "Offline engine (rule-based)";
        pill.className = "engine-pill offline";
        pill.title = "No model is configured or reachable. Kept still extracts with a deterministic fallback.";
      } else {
        pill.textContent = "Model: " + engineLabel(health.engine, health.model);
        pill.className = "engine-pill " + engineClass(health.engine);
        pill.title = "Configured provider: " + health.configured + ". Falls back to the offline engine if a call fails.";
      }
    } catch (err) {
      pill.textContent = "engine unavailable";
      pill.className = "engine-pill offline";
    }
  }

  // ---- stats -----------------------------------------------------------
  async function loadStats() {
    try {
      var s = await api("/api/stats");
      $("stat-open").textContent = s.items_open;
      $("stat-today").textContent = s.due_today;
      $("stat-overdue").textContent = s.overdue;
      $("stat-done").textContent = s.items_done;
    } catch (err) { /* stats are not critical */ }
  }

  // ---- action list -----------------------------------------------------
  async function loadItems() {
    var query = "/api/items?status=" + encodeURIComponent(state.status);
    if (state.project) query += "&project=" + encodeURIComponent(state.project);
    var data = await api(query);
    state.items = data.items || [];
    state.projects = data.projects || [];
    state.owners = data.owners || [];
    state.loaded = true;
    renderProjectOptions();
    renderItems();
  }

  function renderProjectOptions() {
    var select = $("project-filter");
    var current = state.project;
    var html = '<option value="">All projects</option>';
    state.projects.forEach(function (p) {
      html += '<option value="' + esc(p) + '"' + (p === current ? " selected" : "") + ">" + esc(p) + "</option>";
    });
    select.innerHTML = html;
    $("project-suggestions").innerHTML = state.projects.map(function (p) {
      return '<option value="' + esc(p) + '"></option>';
    }).join("");
  }

  function renderItems() {
    var el = $("items-list");
    if (!state.items.length) {
      if (state.status === "done") {
        el.innerHTML = emptyState("Nothing completed yet", "Tick something off and it lands here.");
      } else if (state.status === "all") {
        el.innerHTML = emptyState("No action items yet", "Paste a set of notes on the left and hit Organise notes.");
      } else {
        el.innerHTML = emptyState("The list is clear", "Paste notes on the left to pull out new action items.");
      }
      return;
    }
    el.innerHTML = state.items.map(itemHtml).join("");
  }

  async function handleItemClick(event) {
    var btn = event.target.closest("[data-action]");
    if (!btn) return;
    var holder = btn.closest(".item");
    if (!holder) return;
    var id = Number(holder.dataset.id);
    var item = findItem(id);
    var action = btn.dataset.action;
    try {
      if (action === "toggle") {
        if (!item) return;
        await api("/api/items/" + id, { method: "PATCH", body: JSON.stringify({ done: !item.done }) });
      } else if (action === "delete") {
        if (!window.confirm("Delete this action item?")) return;
        await api("/api/items/" + id, { method: "DELETE" });
      } else {
        return;
      }
      await refreshAll();
    } catch (err) {
      window.alert(err.message);
    }
  }

  var planCache = [];
  function findItem(id) {
    for (var i = 0; i < state.items.length; i++) if (state.items[i].id === id) return state.items[i];
    for (var j = 0; j < planCache.length; j++) if (planCache[j].id === id) return planCache[j];
    return null;
  }

  async function refreshAll() {
    await Promise.all([loadItems(), loadStats()]);
    if (state.tab === "plan") await loadPlan();
  }

  // ---- plan ------------------------------------------------------------
  async function loadPlan() {
    var el = $("plan-list");
    try {
      var data = await api("/api/plan");
      planCache = [];
      if (!data.groups || !data.groups.length) {
        el.innerHTML = emptyState("Nothing open", "Every action item is done or the tracker is empty.");
        return;
      }
      var html = "";
      data.groups.forEach(function (group) {
        group.items.forEach(function (item) { planCache.push(item); });
        html += '<section class="plan-group ' + esc(group.key) + '">' +
          '<h3 class="plan-head">' + esc(group.label) + ' <span class="count">' + group.items.length + "</span></h3>" +
          group.items.map(itemHtml).join("") +
          "</section>";
      });
      el.innerHTML = html;
    } catch (err) {
      el.innerHTML = emptyState("Could not load the plan", err.message);
    }
  }

  // ---- capture ---------------------------------------------------------
  function showCaptureError(message) {
    var banner = $("capture-error");
    if (!message) { banner.hidden = true; banner.textContent = ""; return; }
    banner.hidden = false;
    banner.textContent = message;
  }

  function renderResult(data) {
    var card = $("result-card");
    card.hidden = false;
    $("result-title").textContent = data.note.title;
    $("result-summary").textContent = data.summary || "";
    var engine = $("result-engine");
    engine.textContent = data.engine.indexOf("offline") === 0
      ? (data.engine === "offline-fallback" || data.fallback_reason ? "Offline fallback" : "Offline engine")
      : "Model: " + data.engine;
    engine.className = "engine-tag " + (data.engine.indexOf("offline") === 0 ? "offline" : "");

    var fallback = $("result-fallback");
    if (data.fallback_reason) {
      fallback.hidden = false;
      fallback.textContent = "The model call did not complete (" + data.fallback_reason + "). These items came from the offline extractor instead.";
    } else {
      fallback.hidden = true;
      fallback.textContent = "";
    }

    var itemsEl = $("result-items");
    if (data.action_items.length) {
      itemsEl.innerHTML = data.action_items.map(function (item) {
        var meta = [item.owner || "Unassigned"];
        if (item.project) meta.push(item.project);
        meta.push(item.due_label || "No date");
        if (item.priority !== "medium") meta.push(item.priority + " priority");
        if (item.due_text && !item.due_date) meta.push('"' + item.due_text + '"');
        return '<div class="result-item">' +
          '<span class="bullet"></span>' +
          '<div><p class="r-task">' + esc(item.task) + "</p>" +
          '<p class="r-meta">' + esc(meta.join(" · ")) + "</p></div>" +
          "</div>";
      }).join("");
    } else {
      itemsEl.innerHTML = '<p class="muted small">No new action items came out of this note.</p>';
    }

    var dupe = $("result-duplicates");
    if (data.duplicates && data.duplicates.length) {
      dupe.hidden = false;
      dupe.textContent = data.duplicates.length + " item" + (data.duplicates.length === 1 ? " was" : "s were") +
        " already in your tracker, so " + (data.duplicates.length === 1 ? "it was" : "they were") + " not added twice.";
    } else {
      dupe.hidden = true;
      dupe.textContent = "";
    }

    var extras = [];
    if (data.decisions && data.decisions.length) {
      extras.push('<div class="extra-block"><h4>Decisions</h4><ul>' +
        data.decisions.map(function (d) { return "<li>" + esc(d) + "</li>"; }).join("") + "</ul></div>");
    }
    if (data.open_questions && data.open_questions.length) {
      extras.push('<div class="extra-block"><h4>Open questions</h4><ul>' +
        data.open_questions.map(function (q) { return "<li>" + esc(q) + "</li>"; }).join("") + "</ul></div>");
    }
    $("result-extras").innerHTML = extras.join("");
  }

  async function handleCapture(event) {
    event.preventDefault();
    var textEl = $("note-text");
    var text = textEl.value.trim();
    if (!text) { showCaptureError("Paste some notes first."); textEl.focus(); return; }
    showCaptureError("");
    var button = $("organise-btn");
    var label = button.querySelector(".btn-label");
    var original = label.textContent;
    button.disabled = true;
    label.textContent = "Organising...";
    try {
      var data = await api("/api/notes", {
        method: "POST",
        body: JSON.stringify({
          text: text,
          title: $("note-title").value.trim() || null,
          project: $("note-project").value.trim() || null
        })
      });
      renderResult(data);
      textEl.value = "";
      $("note-title").value = "";
      await refreshAll();
      $("result-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (err) {
      showCaptureError(err.message);
    } finally {
      button.disabled = false;
      label.textContent = original;
    }
  }

  // ---- ask -------------------------------------------------------------
  async function handleAsk(event) {
    event.preventDefault();
    var input = $("ask-input");
    var question = input.value.trim();
    if (!question) return;
    var button = $("ask-btn");
    var box = $("ask-result");
    button.disabled = true;
    button.textContent = "Asking...";
    try {
      var data = await api("/api/ask", { method: "POST", body: JSON.stringify({ question: question }) });
      box.hidden = false;
      var meta = "";
      (data.sources || []).forEach(function (src) {
        meta += '<span class="pill project">' + esc(src) + "</span>";
      });
      meta += '<span class="engine-tag ' + (data.engine.indexOf("offline") === 0 || data.engine === "none" ? "offline" : "") + '">' +
        esc(data.engine === "none" ? "no match" : engineLabel(data.engine)) + "</span>";
      box.innerHTML = '<p class="ask-answer">' + esc(data.answer) + "</p>" +
        '<div class="ask-meta">' + meta + "</div>";
    } catch (err) {
      box.hidden = false;
      box.innerHTML = '<p class="ask-answer">' + esc(err.message) + "</p>";
    } finally {
      button.disabled = false;
      button.textContent = "Ask";
    }
  }

  // ---- wiring ----------------------------------------------------------
  function switchTab(tab) {
    state.tab = tab;
    document.querySelectorAll(".tab").forEach(function (btn) {
      var active = btn.dataset.tab === tab;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    $("pane-list").hidden = tab !== "list";
    $("pane-plan").hidden = tab !== "plan";
    $("pane-ask").hidden = tab !== "ask";
    if (tab === "plan") loadPlan();
  }

  document.querySelectorAll(".tab").forEach(function (btn) {
    btn.addEventListener("click", function () { switchTab(btn.dataset.tab); });
  });

  document.querySelectorAll("#status-chips .chip").forEach(function (chip) {
    chip.addEventListener("click", function () {
      state.status = chip.dataset.status;
      document.querySelectorAll("#status-chips .chip").forEach(function (c) {
        c.classList.toggle("active", c === chip);
      });
      loadItems().catch(function (err) { window.alert(err.message); });
    });
  });

  $("project-filter").addEventListener("change", function (e) {
    state.project = e.target.value;
    loadItems().catch(function (err) { window.alert(err.message); });
  });

  $("items-list").addEventListener("click", handleItemClick);
  $("plan-list").addEventListener("click", handleItemClick);
  $("capture-form").addEventListener("submit", handleCapture);
  $("ask-form").addEventListener("submit", handleAsk);

  loadHealth();
  loadItems().catch(function (err) { $("items-list").innerHTML = emptyState("Could not load items", err.message); });
  loadStats();
})();
