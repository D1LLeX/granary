// Granary's screen. No build step and no libraries, so it loads quickly on a Pi and works offline.
const $ = (s, el = document) => el.querySelector(s);
const view = $("#view"), dialog = $("#dialog");

// Builds elements. Text is always inserted as text, never as HTML: product names come from the internet.
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "value") el.value = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(Infinity).filter((x) => x != null && x !== false));
  return el;
}
const btn = (text, onclick, cls = "", props = {}) => h("button", { type: "button", class: `btn ${cls}`, onclick: guard(onclick), ...props }, text);
const field = (label, input, cls = "") => h("label", { class: cls }, label, input);
const num = (n, d = 0) => (n ?? 0).toLocaleString(undefined, { maximumFractionDigits: d });
const showDate = (iso) => iso ? new Date(iso + "T00:00").toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "No date";
const CATS = { food: "Food", water: "Water", medicine: "Medicine", ammo: "Ammunition", other: "Other" };
const PACKAGING = { "": "Not set", original: "Original packaging", mylar: "Mylar", mylar_o2: "Mylar with O2 absorber", vacuum: "Vacuum sealed", can: "Sealed can", other: "Other airtight container" };
const hasShelfLife = (p) => ["food", "other"].includes(p.category) && !p.rotate_days;
const dateName = (p) => p.rotate_days ? "Rotate by" : p.category === "medicine" ? "Expires" : "Best by";
const years = (months) => months ? Math.round(months / 12 * 100) / 100 : null;
const months = (y) => Number(y) > 0 ? Math.max(1, Math.round(Number(y) * 12)) : null;
const nextDate = (p) => p.next_due ? (p.next_is_shelf_life ? "Good to " : "") + showDate(p.next_due) : "";
const servingText = (p) => p.serving && `Serving size: ${p.serving}${p.kcal != null ? `, ${num(p.kcal)} kcal` : ""}`;
const tagList = (tags) => tags.length > 0 && h("span", { class: "tags" }, tags.map((t) => h("span", { class: `tag ${t === "Expired" ? "bad" : "soon"}` }, t)));
// Collapsible group. `info` shows what's inside while it's closed. Stays open or closed when the screen redraws.
const opened = {};
function section(key, title, info, open, ...kids) {
  const say = () => typeof info === "function" ? info() : info, hint = h("span", { class: "dim" }, say());
  const d = h("details", { onchange: () => { hint.textContent = say(); }, open: opened[key] ?? open }, h("summary", {}, h("b", {}, title), hint), h("div", { class: "inside" }, ...kids));
  $("summary", d).addEventListener("click", () => { opened[key] = !d.open; });
  return d;
}
const list = (...parts) => parts.filter(Boolean).join(" · ");
const datesInfo = (kind, due, ends) => list(due && `${kind} ${showDate(due)}`, ends && `Good to ${showDate(ends)}`) || "Not set";

// When to alert and tag, for one kind of date. Used in Settings and on each item.
const KINDS = { best_by: "Best by date", shelf_life: "End of shelf life", expires: "Medicine expiration", rotate: "Rotation" };
const warnText = (w) => w.alert ? `Alert ${w.days.join(", ")} days before` : "No alerts";
function warnFields(kind, w) {
  const on = h("input", { type: "checkbox", checked: w.alert }), days = h("input", { value: w.days.join(", ") }), soon = h("input", { type: "number", min: 0, value: w.soon });
  return {
    el: h("div", {}, h("label", { class: "check" }, on, "Send alerts"), h("div", { class: "fields" }, field("Alert this many days before (0 = on the day)", days),
      field(kind === "rotate" ? "Show on Supplies this many days before" : "Tag as approaching this many days before", soon))),
    read: () => {
      const list = days.value.split(/[\s,]+/).filter(Boolean).map(Number);
      if (!list.length || list.some((n) => !Number.isInteger(n) || n < 0)) throw new Error(`${KINDS[kind]}: enter days as whole numbers, such as 60, 30, 7, 0`);
      if (soon.value === "") throw new Error(`${KINDS[kind]}: enter how many days before`);
      return { alert: on.checked, days: list, soon: Number(soon.value) };
    },
  };
}
// A number with a unit beside it, so it can be typed as the label shows it. Stored in grams or gallons.
const MEASURES = { weight: { lb: 453.59237, oz: 28.349523, g: 1, kg: 1000 }, volume: { gal: 1, qt: 0.25, "fl oz": 1 / 128, L: 0.26417205, ml: 0.00026417205 } };
const SIZE_UNIT = { weight: [["kg", /\d\s*(kg|kilogram)/i], ["lb", /\d\s*(lb|pound)/i], ["oz", /\d\s*(oz|ounce)/i], ["g", /\d\s*(g|gram)s?\b/i]],
  volume: [["fl oz", /\d\s*(fl\.?\s*)?(oz|ounce)/i], ["gal", /\d\s*gal/i], ["qt", /\d\s*(qt|quart)/i], ["ml", /\d\s*(ml|milliliter)/i], ["L", /\d\s*(l|liter|litre)s?\b/i]] };
function measure(kind, label, base, unit, size) {
  const by = MEASURES[kind];
  unit ||= SIZE_UNIT[kind].find(([, re]) => re.test(size ?? ""))?.[0] ?? Object.keys(by)[0];
  const shown = () => { const n = base / by[units.value], places = n < 1 ? 1000 : 100; return base ? Math.round(n * places) / places : ""; };
  let typed = false;  // until then, changing the unit converts the saved amount instead of reinterpreting it
  const amount = h("input", { type: "number", min: 0, step: "any", inputmode: "decimal", "aria-label": label, oninput: () => { typed = true; } });
  const units = h("select", { "aria-label": `${label}: unit`, onchange: () => { if (!typed) amount.value = shown(); } }, Object.keys(by).map((u) => h("option", { value: u, selected: u === unit }, u)));
  units.value = unit;
  amount.value = shown();
  return { el: h("div", {}, h("label", {}, label), h("div", { class: "measure" }, amount, units)), unit: () => units.value,
    get: () => typed ? (Number(amount.value) > 0 ? Number(amount.value) * by[units.value] : null) : base || null };
}
const lotText = (p, l) => list(l.due_on && `${dateName(p)} ${showDate(l.due_on)}`, l.ends_on && `Good to ${showDate(l.ends_on)}`, !l.due_on && !l.ends_on && "No date", l.packaging && PACKAGING[l.packaging], l.location);
// One item in a list. With more than one batch, a button opens them underneath.
const unfolded = new Set();
function itemRow(p, details, open, openLot = open) {
  const main = h("button", { class: "item", onclick: guard(() => open(p)) },
    h("span", {}, p.name, details.filter(Boolean).map((t) => h("small", {}, t)), tagList(p.tags)), h("span", {}, h("b", {}, num(p.qty, 2)), h("small", {}, nextDate(p))));
  if (p.lots.length < 2) return h("li", {}, main);
  const batches = h("ul", { class: "batches", hidden: !unfolded.has(p.id) }, p.lots.map((l) => h("li", {}, h("button", { class: "item", onclick: guard(() => openLot(p, l)) },
    h("span", {}, lotText(p, l), tagList(l.tags)), h("b", {}, num(l.qty, 2))))));
  const label = () => `${batches.hidden ? "▸" : "▾"} ${p.lots.length} batches`;
  const toggle = h("button", { type: "button", class: "btn", "aria-expanded": String(!batches.hidden), "aria-label": `Batches of ${p.name}`, onclick: () => {
    batches.hidden = !batches.hidden;
    if (batches.hidden) unfolded.delete(p.id); else unfolded.add(p.id);
    toggle.textContent = label(); toggle.setAttribute("aria-expanded", String(!batches.hidden));
  } }, label());
  return h("li", {}, h("div", { class: "foldable" }, main, toggle), batches);
}
const packSelect = (value) => h("select", {}, Object.entries(PACKAGING).map(([k, t]) => h("option", { value: k, selected: k === (value ?? "") }, t)));

// "2.92 (about 146 servings)" once a package has been opened.
function stockText(p) {
  const opened = Math.abs(p.qty - Math.round(p.qty)) > 0.004;
  const unit = ["servings", "gal", "rounds", "lb"].find((u) => p.units?.[u]);
  return num(p.qty, 2) + (opened && unit ? ` (about ${num(p.qty * p.units[unit], unit === "gal" || unit === "lb" ? 1 : 0)} ${UNITS[unit][0]})` : "");
}
// Label, then the quick amounts on the touch buttons.
const UNITS = { cups: ["cups", [0.25, 0.5, 1]], servings: ["servings", [1, 2, 5]], lb: ["lb", [0.25, 0.5, 1]], oz: ["oz", [1, 4, 8]],
  gal: ["gallons", [0.25, 0.5, 1]], rounds: ["rounds", [1, 10, 50]], each: ["whole packages", [1, 2, 5]] };

let toastTimer;
function toast(text) {
  $("#toast").textContent = text;
  $("#toast").classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").classList.remove("show"), 4000);
}
function guard(fn) {
  return async (e) => { try { await fn(e); } catch (err) { toast(err.message); } };
}
async function api(path, method = "GET", body) {
  let r;
  try {
    r = await fetch("/api/" + path, {
      method, headers: { "X-Granary": "1", ...(body && { "Content-Type": "application/json" }) },
      body: body && JSON.stringify(body),
    });
  } catch { throw new Error("Can't reach the Granary server"); }
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? `Check "${d[0].loc.at(-1)}": ${d[0].msg}` : d || `Error ${r.status}`);
  }
  return data;
}

let audio;
function beep(ok) {
  try {
    audio ??= new AudioContext();
    const o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = ok ? 880 : 220;
    g.gain.value = 0.15;
    o.connect(g).connect(audio.destination);
    o.start();
    o.stop(audio.currentTime + (ok ? 0.09 : 0.4));
  } catch { /* no sound available */ }
}

// --- Supplies ----------------------------------------------------------------
function dueText(d) {
  if (d.days_left < 0) return ["bad", `${-d.days_left} day${d.days_left === -1 ? "" : "s"} past`];
  if (d.days_left === 0) return ["bad", "today"];
  return [d.days_left <= 7 ? "bad" : "soon", `${d.days_left} day${d.days_left === 1 ? "" : "s"}`];
}
async function home() {
  const s = await api("summary");
  const goal = (x) => x.goal_days > 0 && x.days != null && h("p", { class: x.days >= x.goal_days ? "" : "soon" },
    x.days >= x.goal_days ? `Goal of ${num(x.goal_days)} days met` : `${num(Math.floor(100 * x.days / x.goal_days))}% of your ${num(x.goal_days)}-day goal`);
  const big = (label, days, detail, x) => h("div", { class: "panel" }, h("h2", {}, label),
    h("strong", {}, days == null ? "–" : num(days, days < 10 ? 1 : 0)), h("span", {}, "days"), h("p", { class: "dim" }, detail), goal(x));
  const row = (id, name, small, right, cls) => h("li", {}, h("button", { class: "item", onclick: guard(() => openItem(id)) },
    h("span", {}, name, h("small", {}, small)), h("span", { class: cls }, right)));
  const f = s.food;
  return [
    s.problems.map((e) => h("p", { class: "panel bad" }, e)),
    h("div", { class: "days" },
      big("Food", f.days, f.daily_kcal ? `${num(f.kcal)} kcal at ${num(f.daily_kcal)} a day for ${s.people} ${s.people === 1 ? "person" : "people"}` : "Set your household in Settings", f),
      big("Water", s.water.days, s.water.daily_gallons ? `${num(s.water.gallons, 1)} gal at ${num(s.water.daily_gallons, 1)} gal a day` : "Set your household in Settings", s.water)),
    h("div", { class: "panel" }, h("h2", {}, "In storage"), h("div", { class: "stats" },
      ["protein", "carbs", "fat"].map((k) => h("div", {}, h("b", {}, num(f[k]) + " g"), k[0].toUpperCase() + k.slice(1),
        f.days >= 1 && h("small", { class: "dim" }, ` (${num(f[k] / f.days)} g a day)`))),
      Object.entries(s.ammo).map(([cal, n]) => h("div", {}, h("b", {}, num(n)), cal + " rounds")),
      s.counts.medicine > 0 && h("div", {}, h("b", {}, num(s.counts.medicine)), "Medicines")),
      f.kcal_past_due > 0 && h("p", { class: "soon" }, `${num(f.kcal_past_due)} kcal of the food total is past its shelf life, or past its best by date with no shelf life set.`)),
    h("div", { class: "panel" }, h("h2", {}, "Use or rotate soon"),
      s.due.length ? h("ul", { class: "list" }, s.due.map((d) => {
        const [urgent, text] = dueText(d), cls = d.kind === "best_by" && d.ends_on ? "soon" : urgent;
        return row(d.product_id, `${num(d.qty, 2)} × ${d.name}`, [{ rotate: "Rotate by", expires: "Expires", best_by: "Best by", shelf_life: "Shelf life ends" }[d.kind], showDate(d.due_on), d.kind === "best_by" && d.ends_on && `· good to ${showDate(d.ends_on)}`, d.location && `· ${d.location}`].filter(Boolean).join(" "), text, cls);
      })) : h("p", { class: "dim" }, "Nothing is coming due.")),
    s.low.length > 0 && h("div", { class: "panel" }, h("h2", {}, "Running low"), h("ul", { class: "list" },
      s.low.map((p) => row(p.id, p.name, `Keep at least ${num(p.min_qty, 1)}`, `${num(p.qty, 2)} left`, "soon"))), h("a", { class: "btn", href: "#shopping" }, "Shopping list")),
    s.incomplete.length > 0 && h("div", { class: "panel" }, h("h2", {}, "Not counted in the totals"),
      h("p", { class: "dim" }, "These need calories, gallons or rounds filled in."), h("ul", { class: "list" },
        s.incomplete.map((p) => row(p.id, p.name, CATS[p.category], "Add details")))),
  ];
}

// --- Scan --------------------------------------------------------------------
let mode = "in", place = Number(localStorage.place) || null, last = null, busy = false, queue = [];

function setMode(m) { mode = m; last = null; if (location.hash === "#scan") render(); else location.hash = "#scan"; }

async function onScan(code, extra = {}) {
  if (dialog.open) { beep(false); toast("Close this window before scanning"); return; }
  queue.push([code, extra]);  // fast scanning: handle one at a time, in order
  if (busy) return;
  busy = true;
  while (queue.length) { const next = queue.shift(); await handleScan(...next); }
  busy = false;
}
async function loadPlaces() {
  const places = await api("locations");
  if (!places.some((l) => l.id === place)) place = places[0]?.id ?? null;
  return places;
}
async function handleScan(code, extra) {
  try {
    if (place == null) await loadPlaces();  // first scan may come from another tab
    // Scanning another of the same item keeps the date just chosen for it.
    const same = mode === "in" && last?.status === "in" && last.code === code;
    const r = await api("scan", "POST", { code, mode, location_id: place, due_on: same && last.dateChosen ? last.due_on : null, ...(same && { packaging: last.packaging, shelf_months: last.shelf_months }), ...extra });
    if (r.status === "control") {
      if (r.action !== "undo") { beep(true); return setMode(r.action); }
      if (!last?.txn) throw new Error("Nothing to undo");
      return await undoLast();
    }
    if (r.status === "ask") { beep(true); last = null; if (location.hash !== "#scan") location.hash = "#scan"; else render(); return askAmount(r.product); }
    // Compare later scans with the raw code, which may differ from the stored form.
    last = { ...r, code, stored: r.code, dateChosen: same && last.dateChosen };
    beep(r.status !== "unknown");
  } catch (e) {
    beep(false);
    last = { status: "err", message: e.message };
  }
  if (location.hash === "#scan") render(); else location.hash = "#scan";
}
async function undoLast() {
  const r = await api(`txns/${last.txn}/undo`, "POST");
  beep(true);
  last = { status: "undone", product: r.product };
  if (location.hash === "#scan") render(); else location.hash = "#scan";
}
const setDate = (due_on) => revise({ due_on });
async function revise(changes) {
  Object.assign(last, await api(`txns/${last.txn}/date`, "POST", changes), "due_on" in changes && { dateChosen: true });
  last.product = await api("products/" + last.product.id);
  render();
}

function datePicker() {
  const now = new Date(), y0 = now.getFullYear();
  let year = last.due_on ? Math.max(y0, Number(last.due_on.slice(0, 4))) : null;
  const box = h("div");
  const draw = () => {
    const years = [...new Set([...Array(7).keys()].map((i) => y0 + i).concat(year ?? y0))].sort();
    box.replaceChildren(
      h("div", { class: "row" }, years.map((y) => btn(String(y), () => { year = y; draw(); }, "", { "aria-pressed": String(y === year) }))),
      year ? h("div", { class: "months" }, [...Array(12).keys()].map((m) => {
        const end = new Date(year, m + 1, 0).getDate();  // month-only dates mean the end of the month
        const iso = `${year}-${String(m + 1).padStart(2, "0")}-${end}`;
        return btn(new Date(year, m, 1).toLocaleDateString(undefined, { month: "short" }), () => setDate(iso), "", { "aria-pressed": String(!!last.due_on && last.due_on.slice(0, 7) === iso.slice(0, 7)) });
      })) : "",
      h("div", { class: "row" }, field("Exact date", h("input", { type: "date", value: last.due_on ?? "", onchange: guard((e) => setDate(e.target.value || null)) })),
        last.due_on && btn("No date", () => setDate(null))));
    [...box.children].slice(1).forEach((el) => { el.style.marginTop = ".6rem"; });
  };
  draw();
  return box;
}

function shelfLife() {
  const other = h("input", { type: "number", min: 0, step: "any", inputmode: "decimal", value: years(last.shelf_months) ?? "", onchange: guard((e) => revise({ shelf_months: months(e.target.value) })) });
  return [h("h2", {}, "Approximate shelf life ", h("span", { class: "soon" }, last.ends_on ? `Good to ${showDate(last.ends_on)}` : "Not set")),
    h("div", { class: "row" }, [1, 2, 5, 10, 25].map((y) => btn(`${y} year${y > 1 ? "s" : ""}`, () => revise({ shelf_months: y * 12 }), "", { "aria-pressed": String(last.shelf_months === y * 12) })),
      field("Years", other), last.shelf_months && btn("Not set", () => revise({ shelf_months: null })))];
}
const packButtons = () => h("div", { class: "row" }, Object.entries(PACKAGING).slice(1).map(([k, t]) => btn(t, () => revise({ packaging: last.packaging === k ? "" : k }), "", { "aria-pressed": String(last.packaging === k) })));
const datedAs = (t) => [t.due_on ? "dated " : t.ends_on ? "good to " : "with ", h("b", {}, t.due_on || t.ends_on ? showDate(t.due_on ?? t.ends_on) : "no date"),
  t.due_on && t.ends_on && `, good to ${showDate(t.ends_on)}`, t.packaging && `, ${PACKAGING[t.packaging]},`, t.location && ` from ${t.location}`];

// Put it back, then ask how much and which batch.
async function retake() {
  const { product } = await api(`txns/${last.txn}/undo`, "POST");
  last = null;
  await render();
  await askAmount(product);
}
function resultCard() {
  if (!last) return h("div", { class: "panel result" }, h("h1", {}, mode === "in" ? "Scan items going in" : "Scan items coming out"),
    h("p", { class: "dim" }, "Use the barcode reader, or type a barcode below."));
  const p = last.product, stock = p && h("p", { class: "dim" }, `${stockText(p)} now in storage`);
  if (last.status === "err") return h("div", { class: "panel result err" }, h("h1", {}, last.message));
  if (last.status === "undone") return h("div", { class: "panel result" }, h("h1", {}, `Undone: ${p.name}`), stock);
  if (last.status === "unknown") {
    const why = { offline: "The online lookup couldn't be reached.", lookup_off: "Online lookup is turned off.", not_found: mode === "in" ? "It isn't in the online databases." : "It was never checked in." }[last.reason];
    return h("div", { class: "panel result err" }, h("h1", {}, "New barcode"), h("p", {}, `${last.stored}. ${why}`),
      mode === "in" && h("div", { class: "row" }, btn("Add as new item", () => editItem({ category: "food" }, last.stored, last.due_on), "main"),
        btn("Belongs to an item I have", () => linkCode(last.stored, last.due_on)), last.reason === "offline" && btn("Try again", () => onScan(last.code))));
  }
  const name = h("h1", {}, [p.brand, p.name].filter(Boolean).join(" "));
  if (last.status === "out") return h("div", { class: "panel result out" }, name,
    last.used && h("p", {}, `Used ${last.used}.`), servingText(p) && h("p", { class: "dim" }, servingText(p)),
    last.taken.map((t) => h("p", {}, last.used ? "Use the one " : `Take ${num(t.qty, 2)} `, datedAs(t))), stock,
    h("div", { class: "row" }, btn("Undo", undoLast), last.used ? btn("Use more", () => askAmount(last.product)) : btn("Take another", () => onScan(last.code)),
      !last.used && btn("I only used part", retake), last.product.lots.some((l) => !last.taken.some((t) => t.id === l.id)) && btn("Take a different date", retake)));
  const facts = [p.kcal != null && p.servings && `${num(p.kcal * p.servings)} kcal`, ...["protein", "carbs", "fat"].map((k) => p[k] != null && p.servings && `${num(p[k] * p.servings)} g ${k}`),
    p.gallons && `${num(p.gallons, 2)} gal`, p.rounds && `${num(p.rounds)} rounds`].filter(Boolean);
  return h("div", { class: "panel result in" }, name,
    h("p", {}, `Added ${num(last.qty, 1)}. `, facts.length ? `Each has ${facts.join(", ")}.` : h("span", { class: "soon" }, p.category === "food" ? "No nutrition facts found; add them so it counts." : "")), stock,
    h("div", { class: "row" }, btn("Undo", undoLast), [1, 5, 10].map((n) => btn(`Add ${n} more`, () => onScan(last.code, { qty: n }))), btn("Edit item", () => openItem(p.id))),
    section("scan-dates", hasShelfLife(p) ? "Best by and shelf life" : dateName(p), datesInfo(dateName(p), last.due_on, last.ends_on), true,
      h("h2", {}, dateName(p), " ", h("span", { class: "soon" }, showDate(last.due_on))), datePicker(), hasShelfLife(p) && shelfLife()),
    hasShelfLife(p) && section("scan-storage", "Packaging", PACKAGING[last.packaging], false, packButtons()));
}

// Check out part of a package. Works by touch alone: the buttons add up.
async function askAmount(p, lot) {
  p = await api("products/" + p.id);
  const from = h("select", { onchange: () => preview() }, h("option", { value: "" }, "Whichever runs out of time first"), p.lots.map((l) => h("option", { value: l.id, selected: l.id === lot?.id }, `${lotText(p, l)} (${num(l.qty, 2)})`)));
  const picked = () => p.lots.find((l) => String(l.id) === from.value), have = () => picked()?.qty ?? p.qty;
  const offer = { food: ["cups", "servings", "lb", "oz", "each"], water: ["gal", "each"], ammo: ["rounds", "each"], medicine: ["servings", "each"], other: ["lb", "oz", "gal", "each"] }[p.category]
    .filter((u) => p.units[u] || p.category !== "other");
  let unit = offer.find((u) => p.units[u]) ?? "each";
  const amount = h("input", { type: "number", min: 0, step: "any", inputmode: "decimal", "aria-label": "Amount", oninput: () => preview() });
  const units = h("div", { class: "row" }), quick = h("div", { class: "row" }), after = h("p", { class: "dim" }), missing = h("div", { class: "fields" });
  let facts = {};
  const preview = () => {
    const per = p.units[unit], n = Number(amount.value);
    const left = per && have() * per - n, what = (picked() ?? p.lots[0])?.qty % 1;  // what's left of the package in use
    empty.hidden = !(what > 0.004 && what < 0.996);
    after.textContent = !per || !n ? "" : left < -0.005 ? `Only ${num(have() * per, 2)} ${UNITS[unit][0]} left${picked() ? " in that batch" : ""}.` : `Leaves ${num(Math.max(0, left), 2)} ${UNITS[unit][0]}${unit === "each" ? "" : `, or ${num(Math.max(0, left / per), 2)} packages`}.`;
  };
  const draw = () => {
    units.replaceChildren(...offer.map((u) => btn(UNITS[u][0], () => { unit = u; amount.value = ""; draw(); }, "", { "aria-pressed": String(u === unit) })));
    quick.replaceChildren(...UNITS[unit][1].map((n) => btn(`+ ${{ 0.25: "¼", 0.5: "½" }[n] ?? n}`, () => { amount.value = Math.round((Number(amount.value) + n) * 1000) / 1000; preview(); })), btn("Clear", () => { amount.value = ""; preview(); }));
    facts = {};
    const need = (key, label) => { facts[key] = h("input", { type: "number", min: 0, step: "any", inputmode: "decimal" }); return field(label, facts[key]); };
    const needSize = (key, kind, label) => { const m = facts[key] = measure(kind, label, null, "", p.size); m.unitKey = `${kind}_unit`; return m.el; };
    missing.replaceChildren(...(p.units[unit] ? [] : [
      ["cups", "servings"].includes(unit) && !p.servings && need("servings", p.category === "medicine" ? "Tablets or doses in a package" : "Servings in a package"),
      unit === "cups" && !p.serving_cups && need("serving_cups", "Cups in one serving (¼ cup = 0.25)"),
      ["lb", "oz"].includes(unit) && needSize("net_g", "weight", "Net weight of a package"),
      unit === "rounds" && need("rounds", "Rounds in a box"), unit === "gal" && needSize("gallons", "volume", "Amount in a container")].filter(Boolean)));
    preview();
  };
  const use = async (n, u) => {
    if (!(n > 0)) throw new Error("Enter how much you used");
    if (Object.keys(facts).length && u !== "each") {  // learn it once, from the label
      const add = {};
      for (const k in facts) {
        const v = facts[k].get ? facts[k].get() : Number(facts[k].value);
        if (!(v > 0)) throw new Error("Fill in the missing detail from the label");
        add[k] = v;
        if (facts[k].get) add[facts[k].unitKey] = facts[k].unit();
      }
      p = await api("products/" + p.id, "PUT", { ...p, bulk: !!p.bulk, ...add });
    }
    last = { ...await api(`products/${p.id}/use`, "POST", { amount: n, unit: u, lot_id: picked()?.id ?? null }), code: null };
    beep(true);
    mode = "out";
    dialog.close();
    scrollTo(0, 0);  // the result and Undo are at the top
    if (location.hash === "#scan") render(); else location.hash = "#scan";
  };
  const empty = btn("The open package is empty", () => use((picked() ?? p.lots[0]).qty % 1, "each"));
  draw();
  show(h("h1", {}, "How much did you use?"), h("p", {}, [p.brand, p.name].filter(Boolean).join(" "), h("span", { class: "dim" }, ` · ${stockText(p)} in storage`)), servingText(p) && h("p", {}, servingText(p)),
    p.lots.length > 1 && field("Take from", from), units, missing, h("div", { class: "amount" }, amount, quick), after,
    h("div", { class: "row" }, btn("Check out", () => use(Number(amount.value), unit), "main"), empty, btn("Cancel", close)));
}

let find = "";
// Add another of an item already entered. A different date makes a new batch under the same item.
async function addStock(p) {
  const { codes } = await api("products/" + p.id);
  mode = "in"; last = null;
  await onScan((codes.find((c) => c.qty === 1) ?? codes[0]).code);
  scrollTo(0, 0);
}
async function pickList(adding) {
  const all = (await api("products")).filter((p) => adding || p.qty > 0), rows = h("ul", { class: "list" });
  const draw = () => {
    const words = find.toLowerCase().split(/\s+/), shown = all.filter((p) => words.every((w) => `${p.brand} ${p.name} ${p.caliber}`.toLowerCase().includes(w)));
    rows.replaceChildren(...(shown.length ? shown.map((p) => itemRow(p, [list(p.brand, p.size || p.caliber), !adding && servingText(p)], adding ? addStock : (p) => askAmount(p), adding ? addStock : askAmount))
      : [h("li", { class: "dim" }, all.length ? "No matching items." : "Nothing is in storage.")]));
  };
  draw();
  const search = field("Search", h("input", { type: "search", value: find, oninput: (e) => { find = e.target.value; draw(); } }));
  if (adding) return all.length > 0 && h("div", { class: "panel" }, section("scan-have", "Add more of something you have", "Same item, new date", false, search, rows));
  return h("div", { class: "panel" }, h("h2", {}, "Or choose from the list"), search, rows);
}

async function scan() {
  const places = await loadPlaces();
  const chooser = await pickList(mode === "in");
  const input = h("input", { placeholder: "Type a barcode", "aria-label": "Barcode", autocomplete: "off", onkeydown: (e) => { if (e.key === "Enter" && input.value.trim()) { e.preventDefault(); onScan(input.value.trim()); input.value = ""; } } });
  return [
    h("div", { class: "modes" }, [["in", "Check in"], ["out", "Check out"]].map(([m, t]) => h("button", { class: m, "aria-pressed": String(mode === m), onclick: () => setMode(m) }, t))),
    resultCard(),
    h("div", { class: "panel fields" }, field("No reader handy?", input),
      mode === "in" && places.length > 0 && field("Putting items in", h("select", { onchange: (e) => { place = Number(e.target.value); localStorage.place = place; } },
        places.map((l) => h("option", { value: l.id, selected: l.id === place }, l.name)))),
      mode === "in" && btn("Add an item with no barcode", () => editItem({ category: "food" }, null))),
    chooser,
  ];
}

// Barcode readers act as keyboards that type very fast and press Enter.
let buf = "", lastKey = 0;
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, textarea, select")) {
    // A stray scan must not submit a form.
    if (e.key === "Enter" && dialog.open && e.target.matches("input")) e.preventDefault();
    return;
  }
  const now = e.timeStamp;  // when the key was pressed, even if the page was busy
  if (now - lastKey > 100) buf = "";
  lastKey = now;
  if (e.key === "Enter") {
    if (buf.length >= 4) { e.preventDefault(); onScan(buf); }
    buf = "";
  } else if (e.key.length === 1 && !e.altKey && !e.metaKey) {
    buf += e.ctrlKey && e.key === "]" ? "\x1d" : e.key;  // GS separator in 2D medicine codes
  }
}, true);

// --- Items -------------------------------------------------------------------
let filter = "all", search = "", tag = "";
async function items() {
  const all = await api("products");
  const rows = h("ul", { class: "list panel" }), tags = [...new Set(all.flatMap((p) => p.tags))].sort();
  if (!tags.includes(tag)) tag = "";
  const draw = () => {
    const words = search.toLowerCase().split(/\s+/);
    const shown = all.filter((p) => (filter === "all" || p.category === filter) && (!tag || p.tags.includes(tag)) && words.every((w) => `${p.brand} ${p.name} ${p.caliber}`.toLowerCase().includes(w)));
    rows.replaceChildren(...(shown.length ? shown.map((p) => itemRow(p, [list(p.brand, p.size || p.caliber)], (p) => openItem(p.id))) : [h("li", { class: "dim" }, all.length ? "No matching items." : "Nothing here yet. Scan something in to start.")]));
  };
  draw();
  return [
    h("div", { class: "row" }, Object.entries({ all: "All", ...CATS }).map(([k, t]) => btn(t, () => { filter = k; render(); }, "", { "aria-pressed": String(filter === k) }))),
    tags.length > 0 && h("div", { class: "row" }, tags.map((t) => btn(`${t} (${all.filter((p) => p.tags.includes(t)).length})`, () => { tag = tag === t ? "" : t; render(); }, "", { "aria-pressed": String(tag === t) }))),
    h("div", { class: "fields" }, field("Search", h("input", { type: "search", value: search, oninput: (e) => { search = e.target.value; draw(); } }))),
    rows, h("div", { class: "row" }, btn("Add item", () => editItem({ category: filter === "all" ? "food" : filter }, null), "main"), h("a", { class: "btn", href: "/api/export.csv" }, "Export spreadsheet")),
  ];
}

function show(...kids) {
  dialog.replaceChildren(...kids.flat(Infinity).filter(Boolean));
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
const close = () => { dialog.close(); render(); };
dialog.addEventListener("cancel", (e) => { e.preventDefault(); close(); });

async function openItem(id) {
  const [p, places] = await Promise.all([api("products/" + id), api("locations")]);
  const lots = p.lots.map((l) => {
    const qty = h("input", { type: "number", min: 0, step: "any", value: l.qty }), due = h("input", { type: "date", value: l.due_on ?? "" });
    const loc = h("select", {}, h("option", { value: "" }, "Not set"), places.map((x) => h("option", { value: x.id, selected: x.id === l.location_id }, x.name)));
    const pack = packSelect(l.packaging), life = h("input", { type: "number", min: 0, step: "any", inputmode: "decimal", value: years(l.shelf_months) ?? "" }), from = h("input", { type: "date", value: l.packed_on ?? l.added_on });
    return h("li", { class: "lot" }, tagList(l.tags), field("Quantity", qty),
      section(`dates-${l.id}`, hasShelfLife(p) ? "Best by and shelf life" : dateName(p), datesInfo(dateName(p), l.due_on, l.ends_on), false, h("div", { class: "fields" }, field(dateName(p), due),
        hasShelfLife(p) && [field("Shelf life (years)", life), field("Counted from", from)])),
      section(`storage-${l.id}`, "Storage", list(l.location ?? "Place not set", l.packaging && PACKAGING[l.packaging]), false, h("div", { class: "fields" }, field("Stored in", loc), hasShelfLife(p) && field("Packaging", pack))),
      h("div", { class: "row" }, btn("Save", async () => {
        if (qty.value === "") throw new Error("Enter a quantity");
        await api("lots/" + l.id, "PUT", { qty: Number(qty.value), due_on: due.value || null, location_id: Number(loc.value) || null,
          ...(hasShelfLife(p) && { packaging: pack.value, shelf_months: months(life.value), packed_on: from.value || null }) }); toast("Saved"); await openItem(id);
      }), p.rotate_days && btn("Rotated today", async () => { const r = await api(`lots/${l.id}/rotate`, "POST"); toast(`Next rotation ${showDate(r.due_on)}`); await openItem(id); })));
  });
  show(h("h1", {}, p.name), h("p", { class: "dim" }, [p.brand, p.size, CATS[p.category]].filter(Boolean).join(" · ")),
    p.kcal != null && h("p", {}, `Per serving${p.serving ? ` of ${p.serving}` : ""}: ${num(p.kcal)} kcal, ${num(p.protein, 1)} g protein, ${num(p.carbs, 1)} g carbs, ${num(p.fat, 1)} g fat. ${p.servings ? num(p.servings, 1) + " servings each." : ""}`),
    p.notes && h("p", {}, p.notes),
    h("h2", {}, `In storage: ${stockText(p)}`), lots.length ? h("ul", { class: "list" }, lots) : h("p", { class: "dim" }, "None right now."),
    h("p", { class: "dim" }, "Barcodes: " + p.codes.map((c) => c.code + (c.qty !== 1 ? ` (${num(c.qty, 1)} per scan)` : "")).join(", ")),
    h("div", { class: "row" }, btn("Done", close, "main"), btn("Edit details", () => editItem(p)), h("a", { class: "btn", href: "/labels/" + p.id }, "Print label"),
      p.qty > 0 && btn("Use some", () => askAmount(p)),
      p.codes[0] && btn("Add stock", () => { dialog.close(); return addStock(p); }),
      btn("Delete", async () => { if (confirm(`Delete ${p.name} and its history?`)) { await api("products/" + p.id, "DELETE"); last = null; close(); } }, "danger")));
}

const FIELDS = {  // the essentials, then what's tucked away
  food: [[["serving_size", "Serving size, such as 1/4 cup (45 g)", "text"], ["servings", "Servings per package"], ["kcal", "Calories per serving"]],
    [["protein", "Protein per serving (g)"], ["carbs", "Carbs per serving (g)"], ["fat", "Fat per serving (g)"], ["serving_cups", "Cups per serving (¼ = 0.25)"], "weight"]],
  water: [["volume"], []],
  medicine: [[["servings", "Tablets or doses per package"]], []],
  ammo: [[["caliber", "Caliber", "text"], ["rounds", "Rounds per box"]], []],
  other: [[], ["weight", "volume"]],
};
async function editItem(p, code, due_on) {
  const [s, places] = await Promise.all([api("settings"), loadPlaces()]);
  // Keep typed values when the category changes.
  const measures = { weight: measure("weight", "Net weight", p.net_g, p.weight_unit, p.size), volume: measure("volume", "Amount per container", p.gallons, p.volume_unit, p.size) };
  const v = { ...p, shelf_years: years(p.shelf_months), due_on };
  if (!p.id) for (const k in opened) if (k.startsWith("form-")) delete opened[k];  // a new item starts tidy
  const pack = packSelect(p.packaging), bulk = h("input", { type: "checkbox", checked: !!p.bulk });
  const where = h("select", {}, places.map((l) => h("option", { value: l.id, selected: l.id === place }, l.name)));
  const inputs = {};
  const input = (k, label, type = "number", cls = "") => field(label, inputs[k] = h("input", { type, value: v[k] ?? "", ...(type === "number" && { min: 0, step: "any", inputmode: "decimal" }) }), cls);
  const warn = Object.fromEntries(Object.keys(KINDS).map((k) => {
    const own = p.warn?.[k], fields = warnFields(k, own ?? s.warn[k]);
    const usual = h("input", { type: "checkbox", checked: !own, onchange: () => { fields.el.hidden = usual.checked; } });
    fields.el.hidden = !own;
    return [k, { usual, read: fields.read, el: h("div", { class: "group" }, h("h2", {}, KINDS[k]), h("label", { class: "check" }, usual, "Use my default: ", warnText(s.warn[k]).toLowerCase()), fields.el) }];
  }));
  const val = (k) => inputs[k]?.value ?? v[k];
  const draw = () => {
    for (const k in inputs) { v[k] = inputs[k].value; delete inputs[k]; }
    const cat = v.category, keeps = ["food", "other"].includes(cat), dated = keeps || cat === "medicine", [main, extra] = FIELDS[cat];
    const one = (f) => measures[f]?.el ?? input(...f);
    const kinds = () => Number(inputs.rotate_days?.value) ? ["rotate"] : cat === "medicine" ? ["expires"] : keeps ? ["best_by", "shelf_life"] : ["best_by"];
    const showKinds = () => { for (const k in warn) warn[k].el.hidden = !kinds().includes(k); };
    show(h("h1", {}, p.id ? "Edit item" : "New item"), code && h("p", { class: "dim" }, "Barcode " + code), !p.id && !code && h("p", { class: "dim" }, "Granary will make a barcode and QR label for it."),
      h("div", { class: "fields" }, field("Type", h("select", { onchange: (e) => {
        // Suggest twice a year for stored water, and take the suggestion back if it isn't water.
        const was = v.category, r = inputs.rotate_days;
        v.category = e.target.value;
        if (!p.id && v.category === "water" && !r.value) r.value = 180;
        else if (!p.id && was === "water" && r.value === "180") r.value = "";
        draw();
      } }, Object.entries(CATS).map(([k, t]) => h("option", { value: k, selected: k === cat }, t)))),
      input("name", "Name", "text", "wide"), input("brand", "Brand", "text"), input("size", "Package size", "text"), main.map(one)),
      cat === "other" && h("p", { class: "dim" }, "For fuel, batteries, bleach and anything else. To be reminded to swap or refresh it, fill in \"Rotate every\" under Dates."),
      extra.length > 0 && section("form-more", cat === "food" ? "Nutrition and measuring" : "Measuring", cat === "food" ? "Protein, carbs, fat, cups, weight" : "Weight, volume", false, h("div", { class: "fields" }, extra.map(one))),
      section("form-dates", keeps ? "Best by and shelf life" : cat === "medicine" ? "Expiration" : "Dates and rotation",
        () => list(!p.id && dated && val("due_on") && showDate(val("due_on")), dated && Number(val("shelf_years")) > 0 && `${val("shelf_years")} year${Number(val("shelf_years")) === 1 ? "" : "s"}`, Number(val("rotate_days")) > 0 && `Rotate every ${val("rotate_days")} days`) || "Not set", !!due_on,
        h("div", { class: "fields" }, !p.id && dated && input("due_on", cat === "medicine" ? "Expires" : "Best by", "date"),
          dated && input("shelf_years", cat === "medicine" ? "Usual time until it expires (years)" : "Approximate shelf life (years)"), input("rotate_days", "Rotate every (days)")),
        p.id && keeps && h("p", { class: "dim" }, "Best by dates belong to each batch: see In storage. Changing the shelf life here also updates stock that still has the old one.")),
      (keeps || !p.id) && section("form-storage", "Storage", () => list(!p.id && where.selectedOptions[0]?.text, keeps && pack.value && PACKAGING[pack.value]) || "Not set", false,
        h("div", { class: "fields" }, !p.id && places.length > 0 && field("Stored in", where), keeps && field("Packaging", pack)),
        p.id && h("p", { class: "dim" }, "Changing the packaging here also updates stock that still has the old one.")),
      section("form-alerts", "Alerts and tags", () => Object.values(warn).some((w) => !w.usual.checked) ? "This item has its own settings" : "Using your defaults", false, Object.values(warn).map((w) => w.el)),
      section("form-other", "Stock level and notes", () => list(Number(val("min_qty")) > 0 && `Keep at least ${val("min_qty")}`, bulk.checked && "Bulk", val("notes") && "Has notes"), false,
        h("div", { class: "fields" }, input("min_qty", "Warn when fewer than"), input("notes", "Notes", "text", "wide")),
        h("label", { class: "check" }, bulk, "Bulk item: ask how much was used when it's scanned out")),
      h("div", { class: "row" }, btn(p.id ? "Save" : "Save and check in 1", save, "main"), btn("Cancel", p.id ? () => openItem(p.id) : close)));
    inputs.rotate_days.addEventListener("input", showKinds);
    showKinds();
  };
  if (!p.id && v.category === "water") v.rotate_days = 180;
  const save = async () => {
    for (const k in inputs) v[k] = inputs[k].value;
    const body = { category: v.category, bulk: bulk.checked, packaging: pack.value, shelf_months: months(v.shelf_years), warn: {},
      net_g: measures.weight.get(), weight_unit: measures.weight.unit(), gallons: measures.volume.get(), volume_unit: measures.volume.unit() };
    for (const k in warn) if (!warn[k].usual.checked) body.warn[k] = warn[k].read();
    for (const k of ["name", "brand", "size", "serving_size", "notes", "caliber"]) body[k] = v[k] ?? "";
    for (const k of ["servings", "serving_cups", "kcal", "protein", "carbs", "fat", "rounds", "rotate_days", "min_qty"]) body[k] = v[k] === "" || v[k] == null ? null : Number(v[k]);
    if (!body.name.trim()) throw new Error("Give the item a name");
    if (p.id) { await api("products/" + p.id, "PUT", body); toast("Saved"); return openItem(p.id); }
    const made = await api("products", "POST", { ...body, code }), due = inputs.due_on?.value;
    if (where.value) { place = Number(where.value); localStorage.place = place; }
    dialog.close();
    mode = "in"; last = null;
    await onScan(made.codes[0].code, due ? { due_on: due } : {});
    if (due && last?.status === "in") last.dateChosen = true;  // keep it for the next one scanned
  };
  draw();
}
async function linkCode(code, due_on) {
  const all = await api("products");
  const which = h("select", {}, all.map((p) => h("option", { value: p.id }, [p.brand, p.name, p.size].filter(Boolean).join(" ")))), qty = h("input", { type: "number", min: 1, step: "any", value: 1 });
  show(h("h1", {}, "Add barcode to an item"), h("p", { class: "dim" }, `Barcode ${code}. For a case, enter how many items are in it.`),
    h("div", { class: "fields" }, field("Item", which), field("Items per scan", qty)),
    h("div", { class: "row" }, btn("Save and check in", async () => {
      if (!which.value) throw new Error("Add an item first");
      await api(`products/${which.value}/codes`, "POST", { code, qty: Number(qty.value) });
      dialog.close(); await onScan(code, due_on ? { due_on } : {});
    }, "main"), btn("Cancel", close)));
}

// --- Shopping ----------------------------------------------------------------
async function shopping() {
  const s = await api("shopping");
  const items = h("ul", { class: "list" }, s.items.map((p) => h("li", {}, h("button", { class: "item", onclick: guard(() => openItem(p.id)) },
    h("span", {}, p.name, h("small", {}, [p.brand, p.size, `have ${num(p.have, 2)} of ${num(p.min_qty, 1)}`].filter(Boolean).join(" · "))), h("span", { class: "soon" }, `Buy ${num(p.need, 1)}`)))));
  return [
    s.goals.map((g) => h("div", { class: "panel" }, h("h2", {}, `${g.kind === "food" ? "Food" : "Water"} for ${num(g.goal_days)} days`),
      h("p", {}, "You need ", h("b", { class: "soon" }, `${num(Math.ceil(g.short))} more ${g.unit}`), `. You have ${num(g.have_days, 1)} days now.`),
      g.examples.length > 0 && h("p", { class: "dim" }, (g.examples.length > 1 ? "Any one of these would cover it: " : "That's about ") + g.examples.map((e) => `${num(e.count)} × ${e.name}`).join(", ") + "."))),
    h("div", { class: "panel" }, h("h2", {}, "Below your minimum"), s.items.length ? items
      : h("p", { class: "dim" }, "Nothing. To add items here, edit one and fill in \"Warn when fewer than\".")),
    !s.has_goals && h("div", { class: "panel" }, h("p", { class: "dim" }, "Set a goal, such as 90 days of food, and this page works out what you still need.")),
    h("div", { class: "row" }, (s.items.length > 0 || s.goals.length > 0) && [btn("Send to me", async () => { await api("shopping/send", "POST"); toast("Sent"); }, "main"), btn("Print", () => print())],
      h("a", { class: "btn", href: "#settings" }, "Change goals")),
  ];
}

// --- Updates -----------------------------------------------------------------
async function waitForUpdate(say, from) {
  say(h("p", {}, "Updating. This usually takes a minute or two, and Granary will be unavailable for a few seconds. This page reloads when it's done."));
  for (const end = Date.now() + 30 * 60000; Date.now() < end;) {
    await new Promise((r) => setTimeout(r, 3000));
    let u;
    try { u = await api("update"); } catch { continue; }  // restarting
    if (u.version !== from || u.state === "ok") return location.reload();
    if (u.state === "failed") break;
  }
  say(h("p", { class: "bad" }, "The update didn't finish. Your inventory is safe, and was backed up first. To see why, run this on the machine Granary is on: "), h("p", {}, h("code", {}, "sudo journalctl -u granary-update -n 50")));
}
function updatePanel(now) {
  const out = h("div", { class: "inside" }), say = (...kids) => out.replaceChildren(...kids.flat(Infinity).filter(Boolean));
  const check = btn("Check for updates", async () => {
    say(h("p", { class: "dim" }, "Checking…"));
    let u;
    try { u = await api("update/check", "POST"); } catch (e) { return say(h("p", { class: "bad" }, e.message)); }
    if (!u.newer) return say(h("p", {}, "You have the latest version."));
    say(h("p", {}, h("b", { class: "soon" }, `Version ${u.latest} is available.`)), u.notes && h("p", { class: "notes" }, u.notes),
      u.can_update ? [h("p", { class: "dim" }, "Your inventory is backed up first."), btn("Update now", async () => { await api("update", "POST"); await waitForUpdate(say, u.version); }, "main")]
        : [h("p", {}, "This copy can't update itself. If you installed it with the one-line command, run that command again once, and the button will work from then on. Otherwise, update it where you installed it, such as the TrueNAS Apps page."),
          h("p", {}, h("code", {}, "curl -fsSL https://raw.githubusercontent.com/D1LLeX/granary/main/install.sh | sudo bash"))]);
  });
  if (now.state === "running") waitForUpdate(say, now.version);
  return h("div", { class: "panel" }, h("h2", {}, "Updates"), h("p", { class: "dim" }, `You have Granary ${now.version}.`), h("div", { class: "row" }, check), out);
}

// --- Settings ----------------------------------------------------------------
async function settings() {
  const [s, places, log, bk, up] = await Promise.all([api("settings"), api("locations"), api("history"), api("backups"), api("update")]);
  const goalFood = h("input", { type: "number", min: 0, value: s.goal_food_days || "" }), goalWater = h("input", { type: "number", min: 0, value: s.goal_water_days || "" });
  const pick = h("select", {}, bk.files.map((f) => h("option", { value: f.name }, `${f.modified}${f.name.includes("before-restore") ? " (before a restore)" : ""} · ${f.name}`)));
  const save = async (values) => { await api("settings", "PUT", values); toast("Saved"); await render(); };
  const groups = s.household.map((g) => ({ g, count: h("input", { type: "number", min: 0, value: g.count }), kcal: h("input", { type: "number", min: 0, step: 50, value: g.kcal }), label: h("input", { value: g.label }) }));
  const water = h("input", { type: "number", min: 0, step: "0.25", value: s.water_gal_per_person });
  const read = () => groups.map((x) => ({ label: x.label.value, count: Number(x.count.value), kcal: Number(x.kcal.value) }));
  const alertsOn = h("input", { type: "checkbox", checked: s.alerts_on, onchange: guard(() => save({ alerts_on: alertsOn.checked })) }), warn = Object.fromEntries(Object.keys(KINDS).map((k) => [k, warnFields(k, s.warn[k])])), time = h("input", { type: "time", value: s.alert_time });
  const newPlace = h("input", { placeholder: "Basement shelf B" });
  const online = h("input", { type: "checkbox", checked: s.online_lookup, onchange: guard(() => save({ online_lookup: online.checked })) });
  const cid = h("input", { value: s.gmail_client_id }), secret = h("input", { type: "password", autocomplete: "off" }), to = h("input", { type: "email", value: s.gmail_to }), pasted = h("input", { placeholder: s.redirect_uri + "?state=…" });
  const url = h("input", { value: s.ntfy_url }), topic = h("input", { value: s.ntfy_topic }), token = h("input", { type: "password", autocomplete: "off", placeholder: s.ntfy_token_set ? "Saved" : "" });
  const test = (ch) => btn("Send a test", async () => { await api("alerts/test/" + ch, "POST"); toast("Test sent"); });
  const step2 = h("div", { hidden: true }, h("p", {}, "Sign in on the Google page that opened. If it ends on a page that won't load, that's expected: copy that page's whole address and paste it here."),
    h("div", { class: "fields" }, field("Address from the browser", pasted, "wide")), btn("Finish", async () => { await api("gmail/finish", "POST", { url: pasted.value }); toast("Gmail connected"); await render(); }, "main"));
  return [
    h("div", { class: "panel" }, h("h2", {}, "Household"), groups.map((x) => h("div", { class: "fields" }, field("Group", x.label), field("People", x.count), field("Calories a day, each", x.kcal))),
      h("div", { class: "fields" }, field("Gallons of water a day, each", water)),
      h("div", { class: "row" }, btn("Save", () => save({ household: read(), water_gal_per_person: Number(water.value) }), "main"), btn("Add group", () => save({ household: [...read(), { label: "Teens", count: 1, kcal: 2000 }] })),
        groups.length > 1 && btn("Remove last group", () => save({ household: read().slice(0, -1) })))),
    h("div", { class: "panel" }, h("h2", {}, "Goals"), h("div", { class: "fields" }, field("Days of food to store", goalFood), field("Days of water to store", goalWater)),
      btn("Save", () => save({ goal_food_days: Number(goalFood.value), goal_water_days: Number(goalWater.value) }), "main")),
    h("div", { class: "panel" }, h("h2", {}, "Backups"), h("p", { class: bk.error ? "bad" : "dim" }, bk.error || (bk.last ? `Last backup ${bk.last}. ` : "No backup yet. ") + "One is made every night."),
      h("p", { class: "dim" }, "Backups leave out your Gmail and ntfy sign-ins, so they're safe to store on a shared drive."),
      h("div", { class: "row" }, btn("Back up now", async () => { await api("backups", "POST"); toast("Backed up"); await render(); }, "main"), h("a", { class: "btn", href: "/api/backup" }, "Download a copy")),
      bk.files.length > 0 && [h("div", { class: "fields" }, field("Go back to a backup", pick)), btn("Restore", async () => {
        if (!confirm(`Replace the inventory and settings with ${pick.value}? The current inventory is backed up first.`)) return;
        await api("backups/restore", "POST", { name: pick.value }); last = null; toast("Restored"); await render();
      }, "danger")]),
    h("div", { class: "panel" }, h("h2", {}, "Alerts and tags"), h("label", { class: "check" }, alertsOn, "Send alerts by Gmail or ntfy"),
      h("p", { class: "dim" }, "Turning this off stops every alert. Tags still show in Granary. These are the defaults; an item can have its own settings under Edit details."),
      Object.keys(KINDS).map((k) => section(`warn-${k}`, KINDS[k], warnText(s.warn[k]), false, warn[k].el)),
      h("div", { class: "fields" }, field("Send at", time)),
      btn("Save", () => save({ alert_time: time.value, warn: Object.fromEntries(Object.keys(KINDS).map((k) => [k, warn[k].read()])) }), "main")),
    h("div", { class: "panel" }, h("h2", {}, "Gmail"), s.gmail_connected ? [h("p", {}, "Connected. Granary can send mail but can't read any."),
      h("div", { class: "fields" }, field("Send alerts to", to)), h("div", { class: "row" }, btn("Save", () => save({ gmail_to: to.value }), "main"), test("gmail"), btn("Disconnect", async () => { await api("gmail/disconnect", "POST"); await render(); }, "danger"))]
      : [h("p", { class: "dim" }, "You need a free Google client first. ", h("a", { href: "https://github.com/D1LLeX/granary/blob/main/docs/gmail.md", target: "_blank", rel: "noopener" }, "Follow the Gmail guide"), "."),
        h("div", { class: "fields" }, field("Client ID", cid), field("Client secret", secret), field("Send alerts to", to)),
        btn("Connect Gmail", async () => {
          const tab = window.open("", "_blank");
          try {
            if (to.value) await api("settings", "PUT", { gmail_to: to.value });
            const r = await api("gmail/start", "POST", { client_id: cid.value, client_secret: secret.value });
            if (tab) tab.location = r.url; else location.href = r.url;
            step2.hidden = false;
          } catch (e) { tab?.close(); throw e; }
        }, "main"), step2]),
    h("div", { class: "panel" }, h("h2", {}, "ntfy"), h("p", { class: "dim" }, "Anyone who knows a topic name on the public ntfy.sh server can read it. Use a long random one, or your own server."),
      h("div", { class: "fields" }, field("Server", url), field("Topic", topic), field("Access token (optional)", token)),
      h("div", { class: "row" }, btn("Save", () => save({ ntfy_url: url.value, ntfy_topic: topic.value, ...(token.value && { ntfy_token: token.value }) }), "main"), s.ntfy_topic && test("ntfy"))),
    h("div", { class: "panel" }, h("h2", {}, "Storage places"), h("ul", { class: "list" }, places.map((l) => h("li", { class: "item" }, l.name, btn("Remove", async () => { await api("locations/" + l.id, "DELETE"); await render(); })))),
      h("div", { class: "fields" }, field("New place", newPlace)), btn("Add place", async () => { await api("locations", "POST", { name: newPlace.value }); await render(); })),
    h("div", { class: "panel" }, h("h2", {}, "Barcodes"), h("label", { class: "check" }, online, "Look up new barcodes online"), h("p", { class: "dim" }, "Sends only the barcode number, to Open Food Facts and the FDA."),
      h("p", { class: "row" }, h("a", { class: "btn", href: "/labels/cards" }, "Print check-in and check-out cards"))),
    h("div", { class: "panel" }, h("h2", {}, "Recent activity"), h("ul", { class: "list" }, log.map((e) => h("li", { class: "item" }, h("span", {}, e.name, h("small", {}, `${e.ts}${e.undone ? " · undone" : ""}`)),
      h("span", {}, { in: "In", out: "Out", adjust: "Adjusted", rotate: "Rotated" }[e.action], e.delta ? ` ${num(Math.abs(e.delta), 2)}` : ""))))),
    updatePanel(up),
  ];
}

// --- Navigation --------------------------------------------------------------
const pages = { "#home": home, "#scan": scan, "#items": items, "#shopping": shopping, "#settings": settings };
let drawing = 0;
async function render() {
  const mine = ++drawing, hash = pages[location.hash] ? location.hash : "#home";
  document.querySelectorAll("nav a:not(.home)").forEach((a) => a.toggleAttribute("aria-current", a.getAttribute("href") === hash));
  let content;
  try { content = await pages[hash](); } catch (e) { content = [h("p", { class: "panel bad" }, e.message), btn("Try again", render)]; }
  if (mine === drawing) view.replaceChildren(...content.flat(Infinity).filter(Boolean));
}
addEventListener("hashchange", () => { scrollTo(0, 0); render(); });
setInterval(() => { if (!dialog.open && (location.hash || "#home") === "#home") render(); }, 60000);

// Coming back from Google's sign-in on the same computer.
if (/[?&](code|error)=/.test(location.search) && location.search.includes("state=")) {
  const url = location.href;
  history.replaceState(null, "", "/#settings");
  api("gmail/finish", "POST", { url }).then(() => toast("Gmail connected"), (e) => toast(e.message)).finally(render);
} else render();
