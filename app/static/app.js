(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const DAY_NAMES = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];
  const DAY_SHORT = ["Dim.", "Lun.", "Mar.", "Mer.", "Jeu.", "Ven.", "Sam."];
  const MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];

  const S = {
    data: null,
    plan: null,
    offset: 0,
    selectedDay: null,
    userPickedDay: false,
    draft: null,
    saveTimer: null,
    pendingPatch: null,
    ringing: null,
    rung: new Set(loadJSON("reveil.rung", [])),
    snooze: loadJSON("reveil.snooze", null),
    audioCtx: null,
    master: null,
    loop: null,
    nodes: new Set(),
    fileAudio: null,
    patternTimer: null,
    live: false,
    fetching: false,
    lastChangeCount: 0,
    nowDay: null,
    wakeLock: null,
    notifShown: new Set(),
    twoFactor: null,
  };

  const PREVIEW_MS = { harpe: 4200, cloche: 4400, aube: 6500, reveil: 3000 };
  const LOOP_MS = { harpe: 5400, cloche: 6400, aube: 12000, reveil: 3600 };

  // ---------------------------------------------------------------- utils

  function loadJSON(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch { return fallback; }
  }
  function saveJSON(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* ignore */ }
  }
  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }
  const pad = (n) => String(n).padStart(2, "0");
  function ymd(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
  function toIso(d) {
    return `${ymd(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }
  function hhmm(value) {
    const d = value instanceof Date ? value : new Date(value);
    return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }
  function now() { return Date.now() + S.offset; }
  function minutesText(mins) {
    const n = Number(mins) || 0;
    if (n < 60) return `${n} min`;
    const h = Math.floor(n / 60), m = n % 60;
    return m ? `${h} h ${pad(m)}` : `${h} h`;
  }
  function dayLabel(dateKey, long = false) {
    const d = new Date(`${dateKey}T12:00:00`);
    const today = new Date(now());
    const diff = Math.round((new Date(`${dateKey}T12:00:00`) - new Date(`${ymd(today)}T12:00:00`)) / 86400000);
    if (diff === 0) return "Aujourd'hui";
    if (diff === 1) return "Demain";
    if (diff === -1) return "Hier";
    const name = DAY_NAMES[d.getDay()];
    const label = long ? `${name} ${d.getDate()} ${MONTHS[d.getMonth()]}` : `${name.charAt(0).toUpperCase()}${name.slice(1)} ${d.getDate()}/${pad(d.getMonth() + 1)}`;
    return label;
  }
  function shortDay(dateKey) {
    const d = new Date(`${dateKey}T12:00:00`);
    const today = new Date(now());
    const diff = Math.round((new Date(`${dateKey}T12:00:00`) - new Date(`${ymd(today)}T12:00:00`)) / 86400000);
    if (diff === 0) return "Auj.";
    if (diff === 1) return "Dem.";
    return DAY_SHORT[d.getDay()];
  }
  function countdownText(ms) {
    if (ms <= 0) return "maintenant";
    const total = Math.floor(ms / 1000);
    const d = Math.floor(total / 86400);
    const h = Math.floor((total % 86400) / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (d > 0) return `dans ${d} j ${h} h`;
    if (h > 0) return `dans ${h} h ${pad(m)} min`;
    if (m > 0) return `dans ${m} min ${pad(s)} s`;
    return `dans ${s} s`;
  }
  function toast(message) {
    const el = $("toast");
    el.textContent = message;
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 2800);
  }
  function colorFor(course) {
    if (/^#[0-9a-f]{3,8}$/i.test(course.color || "")) return course.color;
    const palette = ["#6366f1", "#f59e0b", "#0ea5e9", "#22c55e", "#ef4444", "#8b5cf6", "#ec4899", "#14b8a6", "#d946ef"];
    let hash = 0;
    for (const ch of course.subject || "") hash = (hash * 31 + ch.charCodeAt(0)) % 997;
    return palette[hash % palette.length];
  }

  // ------------------------------------------------------------- planning

  function effectiveSettings() {
    if (!S.data) return {};
    return S.draft ? { ...S.data.settings, ...S.draft } : S.data.settings;
  }

  function computePlan() {
    if (!S.data) return { next_alarm: null, days: [], reason: "" };
    const s = effectiveSettings();
    const prep = Math.max(0, Number(s.prep_minutes) || 0);
    const travel = Math.max(0, Number(s.travel_minutes) || 0);
    const margin = Math.max(0, Number(s.margin_minutes) || 0);
    const mode = s.mode || "first";
    const enabled = new Set((s.enabled_days || []).map(Number));
    const nowMs = now();
    const nowDate = new Date(nowMs);
    const todayMidday = new Date(nowDate.getFullYear(), nowDate.getMonth(), nowDate.getDate(), 12);

    const days = [];
    let nextAlarm = null;

    for (let offset = 0; offset < 15; offset += 1) {
      const day = new Date(todayMidday.getTime() + offset * 86400000);
      const key = ymd(day);
      const source = (S.data.days || []).find((d) => d.date === key);
      const all = (source ? source.courses : []).slice().sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
      const active = all.filter((c) => !c.cancelled && Date.parse(c.end) > nowMs);

      const entry = {
        date: key,
        enabled: enabled.has(day.getDay()),
        courses: all,
        alarm_at: null,
        departure_at: null,
        course_start: null,
        late: false,
      };

      if (!enabled.has(day.getDay())) { days.push(entry); continue; }

      if (mode === "custom") {
        const match = /^(\d{1,2}):(\d{2})$/.exec(s.custom_time || "07:00");
        const hour = match ? Number(match[1]) : 7;
        const minute = match ? Number(match[2]) : 0;
        const candidate = new Date(day.getFullYear(), day.getMonth(), day.getDate(), hour, minute, 0).getTime();
        if (candidate <= nowMs) { days.push(entry); continue; }
        const first = active[0] || null;
        entry.alarm_at = toIso(new Date(candidate));
        entry.course_start = first ? first.start : null;
        entry.departure_at = first ? toIso(new Date(Date.parse(first.start) - (travel + margin) * 60000)) : null;
      } else {
        if (!active.length) { days.push(entry); continue; }
        const first = active[0];
        const startMs = Date.parse(first.start);
        const candidate = startMs - (prep + travel + margin) * 60000;
        entry.course_start = first.start;
        entry.departure_at = toIso(new Date(startMs - (travel + margin) * 60000));
        entry.late = candidate <= nowMs && nowMs < startMs;
        if (candidate <= nowMs && nowMs >= startMs) { days.push(entry); continue; }
        entry.alarm_at = toIso(new Date(candidate));
      }

      days.push(entry);

      if (!nextAlarm && entry.alarm_at && !S.rung.has(entry.alarm_at)) {
        const first = (entry.courses || []).find((c) => !c.cancelled && Date.parse(c.end) > nowMs) || null;
        nextAlarm = {
          alarm_at: entry.alarm_at,
          departure_at: entry.departure_at,
          course_start: entry.course_start,
          late: entry.late,
          mode,
          prep_minutes: prep,
          travel_minutes: travel,
          margin_minutes: margin,
          first_course: first,
          day: key,
        };
      }
    }

    let reason = "Aucun cours à venir sur les 15 prochains jours.";
    if (nextAlarm && nextAlarm.first_course) {
      reason = `${nextAlarm.first_course.subject} à ${hhmm(nextAlarm.course_start)}`;
    } else if (nextAlarm) {
      reason = `Réveil à heure fixe (${s.custom_time || "07:00"}).`;
    }
    return { next_alarm: nextAlarm, days, reason };
  }

  function recomputePlan() { S.plan = computePlan(); }

  // --------------------------------------------------------------- réseau

  async function postJSON(path, body) {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    return response.json().catch(() => ({}));
  }

  async function fetchState() {
    try {
      const response = await fetch("/api/state", { cache: "no-store" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      applyState(await response.json());
      setLive(true);
    } catch (error) {
      setLive(false);
      showBanner(
        "Le serveur local ne répond pas. L'application est peut-être fermée."
      );
    }
  }

  function showBanner(message) {
    const banner = $("errorBanner");
    banner.innerHTML =
      `<b>${esc(message)}</b><br><span class="muted">` +
      "Ferme cette page, puis double-clique sur <b>run.bat</b> dans le dossier de l'application " +
      "(n'ouvre pas index.html directement, et ne lance pas un simple serveur de fichiers)." +
      `</span> <button class="btn btn-ghost btn-sm" id="retryBanner" type="button">Réessayer</button>`;
    banner.classList.remove("hidden");
    const retry = $("retryBanner");
    if (retry) {
      retry.addEventListener("click", () => {
        fetchState();
        connectSSE();
      });
    }
  }

  let eventSource = null;

  function connectSSE() {
    if (!("EventSource" in window)) return;
    if (eventSource) {
      try { eventSource.close(); } catch { /* ignore */ }
      eventSource = null;
    }
    const source = new EventSource("/api/events");
    eventSource = source;
    source.addEventListener("state", (event) => {
      try {
        applyState(JSON.parse(event.data));
        setLive(true);
      } catch { /* ignore */ }
    });
    source.onerror = () => setLive(false);
    source.onopen = () => setLive(true);
  }

  function setLive(online) {
    S.live = online;
    const badge = document.querySelector(".live");
    if (badge) badge.classList.toggle("off", !online);
    renderStatus();
    if (!online && S.data) showBanner("Connexion au serveur local interrompue.");
  }

  function applyState(incoming) {
    if (!incoming || typeof incoming !== "object") return;
    const previousCount = S.data ? (S.data.changes || []).length : 0;
    S.data = incoming;
    S.offset = Date.parse(incoming.now) - Date.now();

    if (S.draft) S.data.settings = { ...S.data.settings, ...S.draft };

    recomputePlan();

    const validDay = S.selectedDay && (incoming.days || []).some((d) => d.date === S.selectedDay);
    if (!validDay) {
      S.userPickedDay = false;
      S.selectedDay = (S.plan.next_alarm && S.plan.next_alarm.day) || ymd(new Date(now()));
    }
    S.nowDay = ymd(new Date(now()));

    renderAll();

    const changes = incoming.changes || [];
    if (changes.length > previousCount) {
      renderChanges(true);
      const latest = changes[0];
      if (previousCount > 0) toast(latest.text);
    }
  }

  // --------------------------------------------------------------- rendu

  function renderAll() {
    if (!S.data) return;
    renderStatus();
    renderHero();
    renderTabs();
    renderTimeline();
    renderChanges(false);
    renderAccount();
    fillSettings();
    updateWakeLock();
  }

  function renderStatus() {
    const chip = $("statusChip");
    const text = $("statusText");
    if (!S.data) { text.textContent = "Connexion…"; return; }
    const s = S.data;
    let tone = "muted";
    let label = "—";
    if (!S.live) { tone = "error"; label = "Hors ligne"; }
    else if (s.auth_blocked) { tone = "error"; label = "À reconnecter"; }
    else if (s.stale) { tone = "warn"; label = "Cache · " + hhmm(s.last_refresh || new Date()); }
    else if (s.last_error) { tone = "error"; label = "Erreur"; }
    else if (s.provider === "demo") { tone = "demo"; label = "Mode démo"; }
    else {
      const age = s.last_refresh ? (now() - Date.parse(s.last_refresh)) / 1000 : 99999;
      tone = age > 600 ? "warn" : "ok";
      label = age > 600 ? "À jour · " + hhmm(s.last_refresh) : "À jour";
    }
    chip.dataset.tone = tone;
    text.textContent = label;
    const banner = $("errorBanner");
    if (s.last_error) {
      banner.innerHTML = `<b>${esc(s.last_error)}</b>` + (s.stale ? " L'emploi du temps en cache est utilisé." : "");
      banner.classList.remove("hidden");
    } else if (S.live) {
      banner.classList.add("hidden");
    }
  }

  function renderHero() {
    const plan = S.plan;
    const next = plan && plan.next_alarm;
    const settings = effectiveSettings();
    const timeEl = $("alarmTime");
    const dayEl = $("alarmDay");
    const subEl = $("alarmSub");
    const stepsEl = $("steps");
    const noteEl = $("heroNote");

    stepsEl.innerHTML = "";
    $("lateBtn").classList.add("hidden");

    if (!next) {
      dayEl.textContent = "Aucun réveil";
      dayEl.classList.remove("late");
      timeEl.textContent = "—:—";
      timeEl.classList.add("empty");
      subEl.textContent = plan ? plan.reason : "Lecture de l'emploi du temps…";
      $("countdown").textContent = "Rien de prévu";
      $("countdown").classList.remove("soon");
      noteEl.textContent = "Ajoute un jour de réveil dans les réglages pour être prévenu.";
      updateTitle(null);
      return;
    }

    timeEl.classList.remove("empty");
    timeEl.textContent = hhmm(next.alarm_at);
    const alarmDayKey = ymd(new Date(next.alarm_at));
    dayEl.textContent = dayLabel(alarmDayKey, true);
    dayEl.classList.toggle("late", !!next.late);

    if (next.first_course) {
      const c = next.first_course;
      const bits = [c.teacher, c.room ? `salle ${c.room}` : ""].filter(Boolean);
      subEl.innerHTML = `<b>${esc(c.subject)}</b> à ${hhmm(next.course_start)}` +
        (bits.length ? ` · ${esc(bits.join(" · "))}` : "");
    } else {
      subEl.textContent = next.mode === "custom"
        ? "Heure de réveil fixe choisie dans les réglages."
        : plan.reason;
    }

    const steps = [
      { label: "Réveil", value: hhmm(next.alarm_at), cls: "wake" },
      { label: "Départ", value: next.departure_at ? hhmm(next.departure_at) : "—" },
      { label: "Cours", value: next.course_start ? hhmm(next.course_start) : "—" },
    ];
    stepsEl.innerHTML = steps
      .filter((step) => step.value !== "—")
      .map((step) => `<div class="step ${step.cls || ""}"><small>${step.label}</small><b>${step.value}</b></div>`)
      .join("");

    const remaining = Date.parse(next.alarm_at) - now();
    const countEl = $("countdown");
    if (S.snooze && S.snooze.until > now()) {
      countEl.textContent = `reporté à ${hhmm(new Date(S.snooze.until))}`;
      countEl.classList.add("soon");
      $("lateBtn").classList.add("hidden");
    } else if (remaining > 0) {
      countEl.textContent = countdownText(remaining);
      countEl.classList.toggle("soon", remaining < 3600000);
    } else {
      countEl.textContent = `réveil dépassé de ${minutesText(Math.max(1, Math.round(-remaining / 60000)))}`;
      countEl.classList.add("soon");
      if (!S.rung.has(next.alarm_at) && !S.ringing) $("lateBtn").classList.remove("hidden");
    }

    noteEl.textContent = `Préparation ${minutesText(settings.prep_minutes)} · trajet ${minutesText(settings.travel_minutes)} · marge ${minutesText(settings.margin_minutes)}` +
      (settings.music ? ` · son « ${musicName(settings.music)} »` : "");
    updateTitle(next);
  }

  function updateTitle(next) {
    document.title = next ? `${hhmm(next.alarm_at)} · Réveil` : "Réveil EcoleDirecte";
  }

  function renderTabs() {
    const container = $("dayTabs");
    const days = (S.plan && S.plan.days) || [];
    container.innerHTML = days.slice(0, 7).map((day) => {
      const count = (day.courses || []).filter((c) => !c.cancelled).length;
      const selected = day.date === S.selectedDay;
      return `<button class="tab" role="tab" data-day="${day.date}" aria-selected="${selected}">${shortDay(day.date)}` +
        (count ? `<span class="count">${count}</span>` : "") + "</button>";
    }).join("");
    container.querySelectorAll(".tab").forEach((button) => {
      button.addEventListener("click", () => {
        S.selectedDay = button.dataset.day;
        S.userPickedDay = true;
        renderTabs();
        renderTimeline();
      });
    });
  }

  function renderTimeline() {
    const container = $("timeline");
    const day = (S.plan && S.plan.days || []).find((d) => d.date === S.selectedDay);
    if (!day) {
      container.innerHTML = `<div class="empty"><b>Aucune donnée</b>Emploi du temps indisponible.</div>`;
      return;
    }
    const courses = (day.courses || []).slice().sort((a, b) => Date.parse(a.start) - Date.parse(b.start));
    const isToday = day.date === ymd(new Date(now()));
    const nowMs = now();

    let html = "";
    if (day.alarm_at) {
      html += `<div class="day-plan"><span>Réveil <b>${hhmm(day.alarm_at)}</b></span>` +
        (day.departure_at ? `<span>Départ <b>${hhmm(day.departure_at)}</b></span>` : "") +
        `<span>Fin des cours <b>${courses.length ? hhmm(courses[courses.length - 1].end) : "—"}</b></span></div>`;
    }

    if (!courses.length) {
      html += `<div class="empty"><b>Pas de cours</b>${day.enabled ? "Profite de ta journée." : "Jour désactivé dans les réglages."}</div>`;
      container.innerHTML = html;
      return;
    }

    let insertedNow = false;
    for (const course of courses) {
      const start = Date.parse(course.start);
      const end = Date.parse(course.end);
      if (isToday && !insertedNow && start > nowMs) {
        html += `<div class="now-line">maintenant ${hhmm(new Date(nowMs))}</div>`;
        insertedNow = true;
      }
      let stateClass = "";
      let badge = "";
      if (course.cancelled) { stateClass = "cancelled"; badge = "Annulé"; }
      else if (isToday && nowMs >= start && nowMs < end) { stateClass = "now"; badge = "En cours"; }
      else if (isToday && nowMs < start && start - nowMs < 45 * 60000) { stateClass = "next"; badge = "Bientôt"; }
      const meta = [course.teacher, course.room ? `salle ${course.room}` : ""].filter(Boolean).join(" · ");
      html += `<div class="course ${stateClass}">` +
        `<div class="time"><b>${hhmm(course.start)}</b>${hhmm(course.end)}</div>` +
        `<div class="stripe" style="background:${esc(colorFor(course))}"></div>` +
        `<div class="body"><div class="subject">${esc(course.subject)}</div>` +
        `<div class="meta">${esc(meta || "—")}</div></div>` +
        (badge ? `<span class="badge">${badge}</span>` : "<span></span>") +
        `</div>`;
    }
    if (isToday && !insertedNow) html += `<div class="now-line">maintenant ${hhmm(new Date(nowMs))}</div>`;
    container.innerHTML = html;
  }

  function renderChanges(fresh) {
    const container = $("changes");
    const changes = (S.data && S.data.changes) || [];
    if (!changes.length) {
      container.innerHTML = `<div class="empty" style="padding:14px 4px"><b>Aucun changement</b>Ton emploi du temps est stable.</div>`;
    } else {
      container.innerHTML = changes.slice(0, 8).map((change, index) => {
        const time = new Date(change.at);
        return `<div class="change ${fresh && index === 0 ? "fresh" : ""}"><time>${hhmm(time)}</time><span>${esc(change.text)}</span></div>`;
      }).join("");
    }
    $("perturbBtn").classList.toggle("hidden", !S.data || S.data.provider !== "demo");
  }

  function renderAccount() {
    const box = $("accountBox");
    if (!S.data) return;
    const account = S.data.account || {};
    if (S.data.provider === "demo") {
      box.innerHTML = `<b>Mode démo</b><div class="sub">Emploi du temps fictif pour tester l'application.</div>` +
        `<div class="mode">Connecte ton compte pour utiliser tes vrais cours.</div>` +
        `<button id="connectCta" class="btn btn-ghost btn-sm btn-block" type="button">Connecter mon compte</button>`;
      const cta = $("connectCta");
      if (cta) cta.addEventListener("click", () => openSettings(true));
    } else {
      box.innerHTML = `<b>${esc(account.name || "Élève")}</b>` +
        (account.class ? `<div class="sub">Classe ${esc(account.class)}</div>` : "") +
        `<div class="mode">Dernière vérification : ${S.data.last_refresh ? hhmm(S.data.last_refresh) : "—"}</div>` +
        (S.data.auth_blocked
          ? `<div class="mode" style="color:#ffb4b4">Connexion à renouveler.</div>
             <button id="reconnectCta" class="btn btn-ghost btn-sm btn-block" type="button">Reconnecter</button>`
          : "");
      const reconnect = $("reconnectCta");
      if (reconnect) reconnect.addEventListener("click", () => openSettings(true));
    }
  }

  function musicName(id) {
    const option = ((S.data && S.data.music) || []).find((m) => m.id === id);
    return option ? option.name : (id || "").replace("file:", "");
  }

  // -------------------------------------------------------------- réglages

  function paintRange(el) {
    const min = Number(el.min) || 0;
    const max = Number(el.max) || 100;
    const value = Number(el.value) || 0;
    el.style.setProperty("--fill", `${((value - min) / (max - min)) * 100}%`);
  }

  function setRange(id, value) {
    const el = $(id);
    if (document.activeElement !== el && value !== undefined && value !== null) el.value = value;
    paintRange(el);
  }

  function fillSettings() {
    if (!S.data) return;
    const s = effectiveSettings();

    setRange("prepRange", s.prep_minutes);
    setRange("travelRange", s.travel_minutes);
    setRange("marginRange", s.margin_minutes);
    $("prepValue").textContent = minutesText(s.prep_minutes);
    $("travelValue").textContent = minutesText(s.travel_minutes);
    $("marginValue").textContent = minutesText(s.margin_minutes);

    const setIfIdle = (id, value) => {
      const el = $(id);
      if (document.activeElement !== el) el.value = value;
    };
    setIfIdle("setPrep", s.prep_minutes);
    setIfIdle("setTravel", s.travel_minutes);
    setIfIdle("setMargin", s.margin_minutes);
    setIfIdle("setSnooze", s.snooze_minutes);
    setIfIdle("setCustomTime", s.custom_time || "07:00");
    setIfIdle("setRefresh", String(s.refresh_seconds || 60));
    if (document.activeElement !== $("setVolume")) {
      $("setVolume").value = Math.round((s.volume ?? 0.7) * 100);
    }
    $("volumeValue").textContent = `${$("setVolume").value} %`;
    paintRange($("setVolume"));
    $("setWakeLock").checked = !!s.wake_lock;
    $("customTimeField").style.display = s.mode === "custom" ? "" : "none";
    $("snoozeLabel").textContent = s.snooze_minutes || 5;

    document.querySelectorAll("#modeSwitch button").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.mode === s.mode));
    });
    document.querySelectorAll("#providerSwitch button").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.provider === s.provider));
    });
    const enabled = new Set((s.enabled_days || []).map(Number));
    document.querySelectorAll("#daysPicker button").forEach((button) => {
      button.setAttribute("aria-pressed", String(enabled.has(Number(button.dataset.day))));
    });

    const select = $("setMusic");
    const signature = ((S.data.music || []).map((m) => m.id).join("|")) + `:${s.music}`;
    if (select.dataset.signature !== signature) {
      select.dataset.signature = signature;
      select.innerHTML = (S.data.music || []).map((m) =>
        `<option value="${esc(m.id)}">${esc(m.name)}${m.kind === "file" ? " (fichier)" : ""}</option>`
      ).join("");
      select.value = s.music;
    } else if (document.activeElement !== select) {
      select.value = s.music;
    }

    $("refreshNote").textContent = S.data.last_refresh
      ? `Dernière vérification : ${hhmm(S.data.last_refresh)}. Les changements de cours sont détectés automatiquement.`
      : "En attente de la première vérification…";

    const canLogin = s.provider === "ecoledirecte";
    $("logoutBtn").classList.toggle("hidden", !canLogin);
    const idInput = $("loginId");
    if (document.activeElement !== idInput && !idInput.value && s.identifiant) idInput.value = s.identifiant;

    if (S.data.provider === "ecoledirecte" && S.data.account) {
      $("loginMessage").textContent = `Connecté en tant que ${S.data.account.name}${S.data.account.class ? ` (${S.data.account.class})` : ""}.`;
      $("loginMessage").className = "note ok";
    }

    if ("Notification" in window) {
      const permission = Notification.permission;
      $("notifBtn").textContent = permission === "granted" ? "Activées" : permission === "denied" ? "Bloquées" : "Autoriser";
      $("notifBtn").disabled = permission !== "default";
      $("notifHint").textContent = permission === "granted"
        ? "Une notification s'affichera au moment du réveil."
        : permission === "denied"
          ? "Notifications bloquées dans le navigateur : autorise-les dans les paramètres du site."
          : "Autorise les notifications pour être prévenu même ailleurs.";
    }

    renderArmButton();
  }

  function renderArmButton() {
    const ready = S.audioCtx && S.audioCtx.state === "running";
    const button = $("armBtn");
    button.querySelector("span").textContent = ready ? "Son activé" : "Activer le son";
    button.classList.toggle("btn-primary", !ready);
    button.classList.toggle("btn-ghost", ready);
  }

  function queueSave(patch, immediate = false) {
    if (!S.data) return;
    S.draft = { ...(S.draft || {}), ...patch };
    S.pendingPatch = { ...(S.pendingPatch || {}), ...patch };
    recomputePlan();
    renderHero();
    renderTimeline();
    fillSettings();
    clearTimeout(S.saveTimer);
    const flush = async () => {
      const body = S.pendingPatch || {};
      S.pendingPatch = null;
      try {
        const state = await postJSON("/api/settings", body);
        if (state && state.now) {
          if (!S.pendingPatch) S.draft = null;
          applyState(state);
        }
      } catch {
        toast("Impossible d'enregistrer les réglages.");
      }
    };
    if (immediate) flush();
    else S.saveTimer = setTimeout(flush, 280);
  }

  // ------------------------------------------------------------ alarme

  function updateCountdown() {
    if (!S.plan) return;
    const next = S.plan.next_alarm;
    const el = $("countdown");
    if (S.snooze && S.snooze.until > now()) {
      el.textContent = `reporté à ${hhmm(new Date(S.snooze.until))} · ${countdownText(S.snooze.until - now())}`;
      el.classList.add("soon");
      $("lateBtn").classList.add("hidden");
      return;
    }
    if (!next) return;
    const remaining = Date.parse(next.alarm_at) - now();
    if (remaining > 0) {
      el.textContent = countdownText(remaining);
      el.classList.toggle("soon", remaining < 3600000);
      $("lateBtn").classList.add("hidden");
    } else if (!S.rung.has(next.alarm_at)) {
      el.textContent = `réveil dépassé de ${minutesText(Math.max(1, Math.round(-remaining / 60000)))}`;
      el.classList.add("soon");
      if (!S.ringing) $("lateBtn").classList.remove("hidden");
    }
    if (S.ringing) {
      $("alarmClock").textContent = hhmm(new Date(now()));
    }
  }

  function checkAlarm() {
    if (!S.plan || !S.data) return;
    const nowMs = now();
    if (S.snooze && nowMs >= S.snooze.until) {
      const snoozed = S.snooze;
      S.snooze = null;
      saveJSON("reveil.snooze", null);
      ring("snooze", snoozed.key, snoozed.meta);
      return;
    }
    if (S.ringing) return;
    const next = S.plan.next_alarm;
    if (!next) return;
    if (S.rung.has(next.alarm_at)) return;
    const diff = nowMs - Date.parse(next.alarm_at);
    if (diff >= 0 && diff < 5 * 60000) ring("alarm", next.alarm_at);
  }

  function ring(kind, key, planOverride) {
    if (S.ringing) return;
    S.ringing = { kind, key: key || (S.plan && S.plan.next_alarm ? S.plan.next_alarm.alarm_at : null) };
    const overlay = $("alarmOverlay");
    const next = planOverride || (S.plan ? S.plan.next_alarm : null);
    const course = next && next.first_course;

    $("alarmBadge").textContent = kind === "test" ? "Test" : kind === "snooze" ? "Rappel" : "Réveil";
    $("alarmTitle").textContent = kind === "test"
      ? "Voilà à quoi ressemblera ton réveil"
      : kind === "snooze"
        ? "Deuxième réveil"
        : "C'est l'heure !";
    let meta = "";
    if (course) {
      const bits = [course.teacher, course.room ? `salle ${course.room}` : ""].filter(Boolean).join(" · ");
      meta = `${course.subject} à ${hhmm(next.course_start)}` + (bits ? ` · ${bits}` : "");
      meta += ` · réveil calculé avec ${minutesText(next.prep_minutes)} de préparation et ${minutesText(next.travel_minutes)} de trajet.`;
    } else {
      meta = "Bonne journée !";
    }
    $("alarmMeta").textContent = meta;
    $("alarmClock").textContent = hhmm(new Date(now()));
    overlay.classList.remove("hidden");
    document.title = "⏰ Réveil !";

    startAlarmSound();
    notify(kind, course, next);
    if (navigator.vibrate) {
      try { navigator.vibrate([500, 250, 500, 250, 500]); } catch { /* ignore */ }
    }
  }

  function stopAlarm() {
    if (!S.ringing) return;
    const { kind, key } = S.ringing;
    S.ringing = null;
    stopSound();
    $("alarmOverlay").classList.add("hidden");
    if (kind !== "test" && key) {
      S.rung.add(key);
      const keys = Array.from(S.rung).slice(-20);
      S.rung = new Set(keys);
      saveJSON("reveil.rung", keys);
    }
    S.snooze = null;
    saveJSON("reveil.snooze", null);
    updateTitle(S.plan ? S.plan.next_alarm : null);
    renderHero();
    if (navigator.vibrate) { try { navigator.vibrate(0); } catch { /* ignore */ } }
  }

  function snoozeAlarm() {
    if (!S.ringing) return;
    const minutes = Number(effectiveSettings().snooze_minutes) || 5;
    const key = S.ringing.key;
    if (S.ringing.kind !== "test" && key) {
      S.rung.add(key);
      saveJSON("reveil.rung", Array.from(S.rung).slice(-20));
    }
    S.snooze = { key, until: now() + minutes * 60000, meta: S.plan ? S.plan.next_alarm : null };
    saveJSON("reveil.snooze", S.snooze);
    S.ringing = null;
    stopSound();
    $("alarmOverlay").classList.add("hidden");
    toast(`Réveil reporté à ${hhmm(new Date(S.snooze.until))}.`);
    updateTitle(S.plan ? S.plan.next_alarm : null);
  }

  function notify(kind, course, plan) {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    try {
      const title = kind === "test" ? "Test du réveil" : "Réveil — " + (course ? course.subject : "cours");
      const body = course && plan
        ? `Cours à ${hhmm(plan.course_start)}${course.room ? ` · salle ${course.room}` : ""}.`
        : "C'est l'heure de se lever.";
      const notification = new Notification(title, { body, tag: "reveil-ecoledirecte", requireInteraction: true });
      notification.onclick = () => { window.focus(); notification.close(); };
    } catch { /* ignore */ }
  }

  // --------------------------------------------------------------- audio

  function ensureAudio() {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return null;
    if (!S.audioCtx) {
      S.audioCtx = new Ctx();
      S.master = S.audioCtx.createGain();
      S.master.gain.value = Number(effectiveSettings().volume ?? 0.7);
      S.master.connect(S.audioCtx.destination);
    }
    if (S.audioCtx.state === "suspended") {
      S.audioCtx.resume().then(renderArmButton).catch(() => {});
    }
    setTimeout(renderArmButton, 150);
    return S.audioCtx;
  }

  function updateMasterVolume() {
    if (S.master && S.audioCtx) {
      const volume = Number(effectiveSettings().volume ?? 0.7);
      S.master.gain.setTargetAtTime(volume, S.audioCtx.currentTime, 0.05);
    }
  }

  function tone(freq, at, duration, type = "sine", peak = 0.2) {
    if (!S.audioCtx || !S.master) return;
    const osc = S.audioCtx.createOscillator();
    const gain = S.audioCtx.createGain();
    osc.type = type;
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0, at);
    gain.gain.linearRampToValueAtTime(peak, at + 0.015);
    gain.gain.exponentialRampToValueAtTime(0.0001, at + duration);
    osc.connect(gain);
    gain.connect(S.master);
    osc.start(at);
    osc.stop(at + duration + 0.05);
    S.nodes.add(osc);
    osc.onended = () => {
      S.nodes.delete(osc);
      try { gain.disconnect(); } catch { /* ignore */ }
    };
  }

  const PRESETS = {
    harpe(t) {
      [523.25, 659.25, 783.99, 1046.5].forEach((freq, index) => {
        tone(freq, t + index * 0.15, 1.9, "triangle", 0.22);
      });
      tone(261.63, t, 2.8, "sine", 0.12);
    },
    cloche(t) {
      for (let i = 0; i < 3; i += 1) {
        tone(880, t + i * 0.85, 2.2, "sine", 0.3);
        tone(1760, t + i * 0.85, 1.1, "sine", 0.055);
      }
    },
    aube(t) {
      [261.63, 329.63, 392, 523.25].forEach((freq, index) => {
        tone(freq, t + index * 0.06, 7.5, "sine", 0.15);
      });
      tone(130.81, t, 8, "sine", 0.1);
    },
    reveil(t) {
      for (let round = 0; round < 2; round += 1) {
        for (let i = 0; i < 4; i += 1) {
          tone(1046.5, t + round * 1.4 + i * 0.16, 0.11, "square", 0.11);
        }
      }
    },
  };

  function musicOption(id) {
    return ((S.data && S.data.music) || []).find((m) => m.id === id);
  }

  function startAlarmSound() {
    stopSound();
    const settings = effectiveSettings();
    const music = settings.music || "harpe";
    const volume = Number(settings.volume ?? 0.7);

    if (music.startsWith("file:")) {
      const option = musicOption(music);
      if (option) {
        S.fileAudio = new Audio(option.url);
        S.fileAudio.loop = true;
        S.fileAudio.volume = volume;
        S.fileAudio.play().catch(() => {
          toast("Le navigateur bloque le son : clique sur la page.");
        });
        return;
      }
    }

    const preset = PRESETS[music] ? music : "harpe";
    const ctx = ensureAudio();
    if (!ctx) return;
    S.master.gain.value = volume;
    const play = () => PRESETS[preset](S.audioCtx.currentTime + 0.05);
    play();
    S.loop = setInterval(play, LOOP_MS[preset]);
  }

  function stopSound() {
    if (S.loop) { clearInterval(S.loop); S.loop = null; }
    if (S.patternTimer) { clearTimeout(S.patternTimer); S.patternTimer = null; }
    if (S.fileAudio) {
      try { S.fileAudio.pause(); S.fileAudio.src = ""; } catch { /* ignore */ }
      S.fileAudio = null;
    }
    for (const osc of Array.from(S.nodes)) {
      try { osc.stop(); } catch { /* ignore */ }
    }
    S.nodes.clear();
  }

  function previewMusic() {
    if (S.ringing) return;
    stopSound();
    unlockAudio();
    const music = $("setMusic").value;
    const volume = Number(effectiveSettings().volume ?? 0.7);
    if (music.startsWith("file:")) {
      const option = musicOption(music);
      if (!option) return;
      const audio = new Audio(option.url);
      audio.volume = volume;
      S.fileAudio = audio;
      audio.play().catch(() => toast("Fichier audio illisible."));
      S.patternTimer = setTimeout(stopSound, 6000);
      return;
    }
    const ctx = ensureAudio();
    if (!ctx) { toast("Audio non disponible dans ce navigateur."); return; }
    S.master.gain.value = volume;
    (PRESETS[music] || PRESETS.harpe)(ctx.currentTime + 0.05);
    S.patternTimer = setTimeout(stopSound, PREVIEW_MS[music] || 4000);
  }

  function unlockAudio() {
    const ctx = ensureAudio();
    if (!ctx) { toast("Ce navigateur ne supporte pas la lecture audio."); return; }
    if (ctx.state === "running") {
      renderArmButton();
      return;
    }
    ctx.resume().then(() => {
      renderArmButton();
      if (ctx.state === "running") toast("Son activé : le réveil pourra sonner.");
    }).catch(() => toast("Clique à nouveau pour autoriser le son."));
    setTimeout(renderArmButton, 300);
  }

  // ---------------------------------------------------------- wake lock

  async function updateWakeLock() {
    if (!("wakeLock" in navigator)) return;
    const wanted = !!(S.data && effectiveSettings().wake_lock);
    try {
      if (wanted && !S.wakeLock) {
        S.wakeLock = await navigator.wakeLock.request("screen");
        S.wakeLock.addEventListener("release", () => { S.wakeLock = null; });
      } else if (!wanted && S.wakeLock) {
        await S.wakeLock.release();
        S.wakeLock = null;
      }
    } catch { /* refusé ou non supporté */ }
  }

  // -------------------------------------------------------------- events

  function openSettings(focusAccount = false) {
    $("settingsOverlay").classList.remove("hidden");
    fillSettings();
    if (focusAccount) {
      $("loginBox").classList.remove("hidden");
      setTimeout(() => {
        $("loginBox").scrollIntoView({ block: "center", behavior: "smooth" });
        $("loginId").focus();
      }, 60);
    }
  }

  function bindUI() {
    $("refreshBtn").addEventListener("click", async () => {
      const button = $("refreshBtn");
      if (S.fetching) return;
      S.fetching = true;
      button.classList.add("spinning");
      try {
        const state = await postJSON("/api/refresh");
        if (state && state.now) applyState(state);
        toast("Emploi du temps vérifié.");
      } catch {
        toast("Échec de l'actualisation.");
      } finally {
        S.fetching = false;
        button.classList.remove("spinning");
      }
    });

    const openSettingsSheet = () => openSettings();
    $("settingsBtn").addEventListener("click", openSettingsSheet);
    $("moreSettings").addEventListener("click", openSettingsSheet);
    $("settingsClose").addEventListener("click", () => $("settingsOverlay").classList.add("hidden"));
    $("settingsOverlay").addEventListener("click", (event) => {
      if (event.target === $("settingsOverlay")) $("settingsOverlay").classList.add("hidden");
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        $("settingsOverlay").classList.add("hidden");
        if (S.ringing) stopAlarm();
      }
    });

    $("armBtn").addEventListener("click", unlockAudio);
    $("testBtn").addEventListener("click", () => {
      unlockAudio();
      ring("test", null);
    });
    $("lateBtn").addEventListener("click", () => {
      unlockAudio();
      ring("alarm", S.plan && S.plan.next_alarm ? S.plan.next_alarm.alarm_at : null);
    });
    $("stopBtn").addEventListener("click", stopAlarm);
    $("snoozeBtn").addEventListener("click", snoozeAlarm);

    const sliders = [
      ["prepRange", "prep_minutes", "prepValue"],
      ["travelRange", "travel_minutes", "travelValue"],
      ["marginRange", "margin_minutes", "marginValue"],
    ];
    for (const [id, key, labelId] of sliders) {
      const el = $(id);
      el.addEventListener("input", () => {
        $(labelId).textContent = minutesText(el.value);
        paintRange(el);
        S.draft = { ...(S.draft || {}), [key]: Number(el.value) };
        recomputePlan();
        renderHero();
        renderTimeline();
      });
      el.addEventListener("change", () => queueSave({ [key]: Number(el.value) }));
    }

    for (const [id, key] of [["setPrep", "prep_minutes"], ["setTravel", "travel_minutes"], ["setMargin", "margin_minutes"], ["setSnooze", "snooze_minutes"]]) {
      $(id).addEventListener("change", () => queueSave({ [key]: Number($(id).value) }, true));
    }
    $("setCustomTime").addEventListener("change", () => queueSave({ custom_time: $("setCustomTime").value }, true));

    document.querySelectorAll("#modeSwitch button").forEach((button) => {
      button.addEventListener("click", () => {
        queueSave({ mode: button.dataset.mode }, true);
      });
    });

    document.querySelectorAll("#daysPicker button").forEach((button) => {
      button.addEventListener("click", () => {
        const current = new Set((effectiveSettings().enabled_days || []).map(Number));
        const day = Number(button.dataset.day);
        if (current.has(day)) current.delete(day); else current.add(day);
        queueSave({ enabled_days: Array.from(current).sort() }, true);
      });
    });

    $("setMusic").addEventListener("change", () => {
      queueSave({ music: $("setMusic").value }, true);
      previewMusic();
    });
    $("previewBtn").addEventListener("click", previewMusic);
    $("setVolume").addEventListener("input", () => {
      $("volumeValue").textContent = `${$("setVolume").value} %`;
      paintRange($("setVolume"));
      S.draft = { ...(S.draft || {}), volume: Number($("setVolume").value) / 100 };
      updateMasterVolume();
    });
    $("setVolume").addEventListener("change", () => queueSave({ volume: Number($("setVolume").value) / 100 }));
    $("setRefresh").addEventListener("change", () => queueSave({ refresh_seconds: Number($("setRefresh").value) }, true));
    $("setWakeLock").addEventListener("change", () => queueSave({ wake_lock: $("setWakeLock").checked }, true));

    $("notifBtn").addEventListener("click", async () => {
      if (!("Notification" in window)) { toast("Notifications non supportées par ce navigateur."); return; }
      const permission = await Notification.requestPermission();
      fillSettings();
      toast(permission === "granted" ? "Notifications activées." : "Notifications non autorisées.");
    });

    $("perturbBtn").addEventListener("click", async () => {
      try {
        const result = await postJSON("/api/demo/perturb");
        if (result.state) applyState(result.state);
        toast(result.message || "Changement simulé.");
      } catch { toast("Impossible de simuler un changement."); }
    });

    document.querySelectorAll("#providerSwitch button").forEach((button) => {
      button.addEventListener("click", () => {
        if (button.dataset.provider === "demo") {
          postJSON("/api/settings", { provider: "demo" }).then((state) => {
            if (state && state.now) applyState(state);
            toast("Mode démo activé.");
          });
        } else {
          $("loginBox").classList.remove("hidden");
          $("loginId").focus();
          $("loginMessage").textContent = "Renseigne tes identifiants EcoleDirecte.";
          $("loginMessage").className = "note";
        }
      });
    });

    $("loginBtn").addEventListener("click", doLogin);
    $("loginPass").addEventListener("keydown", (event) => {
      if (event.key === "Enter") doLogin();
    });
    $("logoutBtn").addEventListener("click", async () => {
      const state = await postJSON("/api/logout");
      if (state && state.now) applyState(state);
      $("loginMessage").textContent = "Déconnecté. Mode démo actif.";
      $("loginMessage").className = "note";
      toast("Compte déconnecté.");
    });

    // Déverrouille l'audio au premier geste, sans gêner.
    document.addEventListener("pointerdown", () => {
      if (!S.audioCtx) ensureAudio();
    }, { passive: true });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        updateWakeLock();
        fetchState();
      }
    });
  }

  async function doLogin() {
    const identifiant = $("loginId").value.trim();
    const password = $("loginPass").value;
    const message = $("loginMessage");
    if (!identifiant || !password) {
      message.textContent = "Renseigne l'identifiant et le mot de passe.";
      message.className = "note error";
      return;
    }
    const button = $("loginBtn");
    button.disabled = true;
    button.textContent = "Connexion…";
    message.textContent = "Connexion à EcoleDirecte…";
    message.className = "note";
    try {
      const result = await postJSON("/api/login", { identifiant, password });
      if (result.ok && result.state) {
        applyState(result.state);
        $("loginPass").value = "";
        $("twoFactorBox").classList.add("hidden");
        message.textContent = "Connecté ! Ton emploi du temps réel est chargé.";
        message.className = "note ok";
        toast("Connecté à EcoleDirecte.");
      } else if (result.two_factor) {
        S.twoFactor = {
          identifiant,
          password,
          challenge_id: result.challenge_id,
        };
        renderTwoFactor(result.two_factor);
      } else {
        message.innerHTML = loginErrorHtml(result);
        message.className = "note error";
      }
    } catch {
      message.textContent = "Le serveur local ne répond pas.";
      message.className = "note error";
    } finally {
      button.disabled = false;
      button.textContent = "Connecter EcoleDirecte";
    }
  }

  function loginErrorHtml(result) {
    const base = esc(result.error || "Connexion impossible.");
    if (result.code === 505) {
      return `${base}<br><span class="muted">EcoleDirecte refuse la connexion. Vérifie l'identifiant exact (certains comptes utilisent l'adresse e-mail) et teste les mêmes codes sur <a href="https://www.ecoledirecte.com/login" target="_blank" rel="noopener">ecoledirecte.com</a>. Si le site demande un captcha ou une validation, fais-la d'abord dans le navigateur, puis réessaie. Si ton établissement passe par un ENT (Mon Bureau Numérique…), la connexion directe peut être refusée.</span>`;
    }
    return base;
  }

  function renderTwoFactor(challenge) {
    const box = $("twoFactorBox");
    const questions = (challenge && challenge.questions) || [];
    if (!questions.length) {
      box.innerHTML = `<div class="twofactor"><h4>Vérification supplémentaire</h4>
        <p class="q">EcoleDirecte demande une validation (QCM). Ouvre EcoleDirecte dans un navigateur, réponds à la question, puis réessaie.</p></div>`;
      box.classList.remove("hidden");
      return;
    }
    box.innerHTML = `<div class="twofactor"><h4>Vérification EcoleDirecte</h4>` +
      questions.map((question, qIndex) => `<div class="q">${esc(question.question || "Question")}</div>` +
        (question.propositions || []).map((proposition, pIndex) =>
          `<label><input type="radio" name="q${qIndex}" value="${esc(proposition.id)}" ${pIndex === 0 ? "checked" : ""}> ${esc(proposition.label)}</label>`
        ).join("")
      ).join("") +
      `<button class="btn btn-primary" id="twoFaBtn" type="button">Valider</button></div>`;
    box.classList.remove("hidden");
    $("twoFaBtn").addEventListener("click", async () => {
      const answers = questions.map((question, index) => {
        const checked = box.querySelector(`input[name="q${index}"]:checked`);
        return { question: question.id, answer: checked ? checked.value : null };
      });
      const button = $("twoFaBtn");
      button.disabled = true;
      button.textContent = "Vérification…";
      const result = await postJSON("/api/login", {
        identifiant: S.twoFactor.identifiant,
        password: S.twoFactor.password,
        answers,
        challenge_id: S.twoFactor.challenge_id,
      });
      if (result.ok && result.state) {
        applyState(result.state);
        box.classList.add("hidden");
        $("loginMessage").textContent = "Connecté !";
        $("loginMessage").className = "note ok";
        toast("Connecté à EcoleDirecte.");
      } else if (result.two_factor) {
        S.twoFactor.challenge_id = result.challenge_id;
        renderTwoFactor(result.two_factor);
        toast("Réponse refusée. Réessaie.");
      } else {
        button.disabled = false;
        button.textContent = "Valider";
        toast(result.error || "Réponse refusée.");
      }
    });
  }

  // ---------------------------------------------------------------- boot

  function tick() {
    if (!S.data) return;
    const todayKey = ymd(new Date(now()));
    if (todayKey !== S.nowDay) {
      S.nowDay = todayKey;
      recomputePlan();
      if (!S.userPickedDay) S.selectedDay = (S.plan.next_alarm && S.plan.next_alarm.day) || todayKey;
      renderAll();
      return;
    }
    updateCountdown();
    checkAlarm();
    if (Date.now() % 15000 < 550) {
      const previous = JSON.stringify(S.plan && S.plan.next_alarm);
      recomputePlan();
      if (JSON.stringify(S.plan.next_alarm) !== previous) renderHero();
      renderTimeline();
    }
  }

  function registerServiceWorker() {
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  function init() {
    if (S.snooze && (!S.snooze.until || S.snooze.until < Date.now() - 30 * 60000)) {
      S.snooze = null;
      saveJSON("reveil.snooze", null);
    }
    bindUI();
    renderStatus();
    fetchState();
    connectSSE();
    setInterval(tick, 500);
    setInterval(fetchState, 60000);
    setInterval(() => { if (S.plan) { recomputePlan(); renderTabs(); renderTimeline(); } }, 30000);
    registerServiceWorker();
    window.addEventListener("focus", updateWakeLock);
  }

  init();
})();
