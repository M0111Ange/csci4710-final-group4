/* Flood Risk Lookup */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const RISK_COLOR = { High: "#B4361F", Moderate: "#D9961A", Low: "#3E8E6A" };
const HAS_MAP = typeof window.L !== "undefined";
let META = null;

async function api(path, opts) {
  const r = await fetch(path, opts);
  let body;
  try { body = await r.json(); } catch (e) { throw new Error(`The server sent an unexpected reply (${r.status}).`); }
  if (!r.ok) throw new Error(body && body.error ? body.error : `Request failed (${r.status}).`);
  return body;
}
function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const nf = new Intl.NumberFormat("en-US");
function num(v, d = 0) { return v == null || isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: d, minimumFractionDigits: d }); }
function money(v) {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e9) return "$" + (v / 1e9).toFixed(1) + " billion";
  if (a >= 1e6) return "$" + (v / 1e6).toFixed(1) + " million";
  return "$" + nf.format(Math.round(v));
}
function moneyShort(v) {
  if (v == null || isNaN(v)) return "—";
  if (v >= 1e9) return "$" + (v / 1e9).toFixed(1) + "B";
  if (v >= 1e6) return "$" + (v / 1e6).toFixed(1) + "M";
  if (v >= 1e3) return "$" + Math.round(v / 1e3) + "K";
  return "$" + Math.round(v);
}
function pct(v, d = 1) { return v == null || isNaN(v) ? "—" : num(v, d) + "%"; }
function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }
function countyName(fips) { const c = META.counties.find(c => c.fips === fips); return c ? `${c.name} County, ${c.state}` : fips; }
function zoneWords(z) {
  if (z.is_floodway) return "floodway";
  if (z.sfha_tf === "T") return "high risk";
  if ((z.zone_subty || "").includes("0.2")) return "moderate risk";
  if ((z.zone_subty || "").includes("LEVEE")) return "behind a levee";
  return "other";
}
const KEEP_UPPER = new Set(["N", "S", "E", "W", "NE", "NW", "SE", "SW", "FM", "US", "SH", "CR", "II", "III", "IV"]);
function titleCase(t) {
  return String(t ?? "").split(" ").map(w => KEEP_UPPER.has(w) || /\d/.test(w) && !/^\d+(ST|ND|RD|TH)$/.test(w) ? w
    : w.charAt(0) + w.slice(1).toLowerCase()).join(" ");
}
const KIND_WORD = { street: "Street", city: "City", zip: "ZIP code" };
function placeTitle(pl) { return pl.kind === "zip" ? "ZIP code " + pl.name : titleCase(pl.name); }
function placeWhere(pl) {
  const bits = [pl.kind === "street" && pl.city ? titleCase(pl.city) : null, `${pl.county_name} County, ${pl.state_name}`];
  return bits.filter(Boolean).join(", ");
}
function busy(el, text = "Loading…") { el.innerHTML = `<p class="muted">${esc(text)}</p>`; }
function fail(el, err) { el.innerHTML = `<p class="error">${esc(err.message || err)}</p>`; }

// maps
const maps = {};
function makeMap(id) {
  if (maps[id]) return maps[id];
  const el = document.getElementById(id);
  if (!HAS_MAP) {
    el.innerHTML = '<p style="padding:20px">The map could not load. It needs an internet connection for the map library and background tiles. Everything else on this page still works.</p>';
    return null;
  }
  const m = L.map(el, { zoomControl: true, preferCanvas: true }).setView([29.76, -95.37], 10);
    const esri = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/";
    L.tileLayer(esri + "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 19, maxNativeZoom: 16,
      attribution: 'Background &copy; <a href="https://www.esri.com">Esri</a>, HERE, Garmin, &copy; OpenStreetMap contributors | Flood zones: FEMA',
    }).addTo(m);
  m.createPane("labels");
  m.getPane("labels").style.zIndex = 650;
  m.getPane("labels").style.pointerEvents = "none";
  L.tileLayer(esri + "World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}", { maxZoom: 19, maxNativeZoom: 16, pane: "labels" }).addTo(m);
  maps[id] = m;
  return m;
}
function bboxOf(m) { const b = m.getBounds(); return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(x => x.toFixed(5)).join(","); }
function zoneStyle(f) {
  const p = f.properties;
  if (p.floodway) return { color: "#12324A", weight: 1, fillColor: "#12324A", fillOpacity: 0.45 };
  if (p.high_risk) return { color: "#1C5A88", weight: 1, fillColor: "#2B78B0", fillOpacity: 0.35 };
  return { color: "#2B78B0", weight: 1, dashArray: "4 3", fillColor: "#8EC3E6", fillOpacity: 0.22 };
}
function zonePopup(p) {
  const kind = p.floodway ? "Floodway (high risk)" : p.high_risk ? "High-risk flood area (1% chance each year)" : "Moderate flood hazard (0.2% chance each year)";
  return `<b>Zone ${esc(p.zone)}</b><br>${esc(kind)}${p.bfe ? `<br>Base flood elevation: ${num(p.bfe)} ft` : ""}`;
}
function zonesLegend() {
  return `<div class="sw"><i style="background:rgba(18,50,74,.6)"></i>Floodway</div>
          <div class="sw"><i style="background:rgba(43,120,176,.55)"></i>High-risk area (1% chance each year)</div>
          <div class="sw"><i style="background:rgba(142,195,230,.5);outline:1px dashed #2B78B0"></i>Moderate (0.2% chance each year)</div>`;
}

// router
const VIEWS = ["check", "map", "find", "overview", "questions", "about"];
function route() {
  const [view, ...rest] = (location.hash.replace(/^#/, "") || "check").split("/");
  const v = VIEWS.includes(view) ? view : "check";
  $$(".view").forEach(s => s.hidden = s.dataset.view !== v);
  $$(".top nav a").forEach(a => { if (a.dataset.tab !== v) a.removeAttribute("aria-current"); else a.setAttribute("aria-current", "page"); });
  const arg = rest.length ? decodeURIComponent(rest.join("/")) : null;
  if (v === "check") { initCheck(); if (arg && arg.startsWith("place/")) loadPlace(arg.slice(6)); else if (arg) loadParcel(arg); }
  if (v === "map") initMap(arg);
  if (v === "find") initFind(arg);
  if (v === "overview") initOverview();
  if (v === "questions") initQuestions();
  if (v === "about") initAbout();
  setTimeout(() => Object.values(maps).forEach(m => m.invalidateSize()), 50);
}

// check an address
let checkReady = false, checkMarker = null, checkPlaceLayer = null, checkZones = null, sugIndex = -1, sugItems = [];
function initCheck() {
  if (checkReady) return;
  checkReady = true;
  const m = makeMap("map-check");
  if (m && META.counties.length) {
    const c = META.counties[0];
    m.fitBounds([[c.min_lat, c.min_lon], [c.max_lat, c.max_lon]]);
    m.on("moveend", debounce(() => { if (m.getZoom() >= 14) loadZones(m, "check"); }, 250));
  }
  const q = $("#q"), list = $("#suggest");
  const show = d => {
    sugItems = [...d.places.map(x => ({ place: x })), ...d.parcels.map(x => ({ parcel: x }))]; sugIndex = -1;
    const li = (it, i) => it.place
      ? `<li role="option" id="sug-${i}" data-i="${i}">${esc(placeTitle(it.place))}
          <small>${esc(KIND_WORD[it.place.kind])} in ${esc(placeWhere(it.place))} · ${num(it.place.parcels)} properties</small></li>`
      : `<li role="option" id="sug-${i}" data-i="${i}">${esc(it.parcel.address || "No street address")}
          <small>${esc([it.parcel.city, it.parcel.zip].filter(Boolean).join(" "))} · ${esc(it.parcel.county_name)} County · account ${esc(it.parcel.parcel_id.split("-").slice(1).join("-"))}</small></li>`;
    let html = "";
    if (d.places.length) html += '<li class="sughead" aria-disabled="true">Streets and areas</li>' + d.places.map((x, i) => li(sugItems[i], i)).join("");
    if (d.parcels.length) html += '<li class="sughead" aria-disabled="true">Properties</li>' + d.parcels.map((x, j) => li(sugItems[d.places.length + j], d.places.length + j)).join("");
    list.innerHTML = html || '<li aria-disabled="true"><small>No match. Check the spelling, or try fewer words.</small></li>';
    list.hidden = false; $(".search").setAttribute("aria-expanded", "true");
  };
  const hide = () => { list.hidden = true; $(".search").setAttribute("aria-expanded", "false"); };
  const pick = i => {
    const it = sugItems[i]; if (!it) return; hide();
    if (it.place) { q.value = placeTitle(it.place); location.hash = "#check/place/" + it.place.place_id; }
    else { q.value = it.parcel.address || it.parcel.parcel_id; location.hash = "#check/" + encodeURIComponent(it.parcel.parcel_id); }
  };
  q.addEventListener("input", debounce(async () => {
    const v = q.value.trim();
    if (v.length < 2) return hide();
    try { const d = await api("api/search?q=" + encodeURIComponent(v)); if (q.value.trim() === v) show(d); } catch (e) { hide(); }
  }, 200));
  q.addEventListener("keydown", e => {
    if (list.hidden) return;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      sugIndex = Math.max(0, Math.min(sugItems.length - 1, sugIndex + (e.key === "ArrowDown" ? 1 : -1)));
      $$("li[data-i]", list).forEach(li => li.setAttribute("aria-selected", +li.dataset.i === sugIndex));
      q.setAttribute("aria-activedescendant", "sug-" + sugIndex);
    } else if (e.key === "Enter") { e.preventDefault(); pick(sugIndex >= 0 ? sugIndex : 0); }
    else if (e.key === "Escape") hide();
  });
  list.addEventListener("mousedown", e => { const li = e.target.closest("li[data-i]"); if (li) pick(+li.dataset.i); });
  q.addEventListener("blur", () => setTimeout(hide, 150));
  api("api/examples").then(ex => {
    const keys = ["High", "Moderate", "Low"].filter(k => ex[k]);
    if (!keys.length) return;
    $("#examples").innerHTML = "Try an example: " + keys.map(k =>
      `<button type="button" data-pid="${esc(ex[k].parcel_id)}">${esc(k.toLowerCase())}-risk property</button>`).join("");
    $$("#examples button").forEach(b => b.onclick = () => location.hash = "#check/" + encodeURIComponent(b.dataset.pid));
  }).catch(() => {});
}

function gaugeSVG(score, cls) {
  const H = 230, top = 12, bot = 216, y = v => bot - (bot - top) * v / 100;
  let t = "";
  for (let v = 0; v <= 100; v += 5) {
    const long = v % 10 === 0;
    t += `<line x1="${long ? 22 : 28}" x2="36" y1="${y(v)}" y2="${y(v)}" stroke="#12324A" stroke-width="${long ? 1.6 : 1}"/>`;
    if (long) t += `<text x="19" y="${y(v) + 4}" text-anchor="end" font-size="10" fill="#4A6273" font-family="Public Sans">${v}</text>`;
  }
  const bands = [["Low", 0, 35], ["Moderate", 35, 70], ["High", 70, 100]].map(([k, a, b]) =>
    `<rect x="72" y="${y(b)}" width="8" height="${y(a) - y(b)}" fill="${RISK_COLOR[k]}"/>`).join("");
  const s = Math.max(0, Math.min(100, score || 0)), wy = y(s);
  const wave = `M37 ${wy} q4 -3 8 0 t8 0 t8 0 t8 0 t2 0 V${bot} H37 Z`;
  return `<svg viewBox="0 0 92 ${H}" role="img" aria-label="Risk score ${num(s)} out of 100, ${cls} risk">
    <rect x="37" y="${top}" width="34" height="${bot - top}" fill="#EAF2F7" stroke="#12324A" stroke-width="1.2"/>
    <path d="${wave}" fill="#2B78B0" fill-opacity=".78"/>
    ${t}${bands}
    <line x1="34" x2="86" y1="${wy}" y2="${wy}" stroke="#12324A" stroke-width="2"/>
    <text x="54" y="${Math.max(top + 12, wy - 6)}" text-anchor="middle" font-size="13" font-weight="800" fill="#12324A" font-family="Archivo">${num(s)}</text>
  </svg>`;
}

function explain(p) {
  const out = [];
  if (p.risk_class === "High") {
    out.push("This property is in FEMA's high-risk flood area. These areas have at least a 1% chance of flooding every year, which adds up to about a 26% chance over a 30-year mortgage.");
    out.push("Lenders usually require flood insurance for homes with a federally backed mortgage here.");
  } else if (p.risk_class === "Moderate") {
    out.push(p.sfha_overlap_pct > 0
      ? `About ${Math.round(p.sfha_overlap_pct)}% of this property lies in FEMA's high-risk flood area and the rest lies outside it, so its overall risk is moderate.`
      : "This property is in a moderate flood hazard area: about a 0.2% chance of flooding each year (the \"500-year\" flood), or protected by a levee.");
    out.push("Flood insurance is not required, but FEMA recommends it.");
  } else {
    out.push("FEMA does not map this property in a flood hazard area.");
    out.push("Flooding can still happen here, for example from heavy rain, so low risk does not mean no risk.");
  }
  if (p.in_floodway) out.push("Part of the property lies in a floodway, the channel that carries floodwater. Building there is strictly limited.");
  return out.map(s => `<p>${esc(s)}</p>`).join("");
}

async function loadParcel(pid) {
  const box = $("#result");
  busy(box, "Looking up the property…");
  try {
    const p = await api("api/parcel/" + encodeURIComponent(pid));
    const zones = p.zones.length
      ? p.zones.map(z => `<span class="zonechip">${esc(z.fld_zone)}</span>${esc(zoneWords(z))}, ${pct(z.pct, 0)} of the property`).join("<br>")
      : "None mapped";
    const bfe = Math.max(...p.zones.map(z => z.static_bfe || 0), 0) || p.nearest_bfe_ft;
    const dist = p.dist_to_water_m == null ? "—" : `about ${num(p.dist_to_water_m)} m (${num(p.dist_to_water_m / 1609.34, 2)} mi)`;
    const tr = p.tract_stats;
    const maxPct = Math.max(tr ? tr.pct : 0, p.county_pct || 0, 1);
    box.innerHTML = `<article class="result">
      <h2 class="addr">${esc(p.address || "Property without a street address")}</h2>
      <p class="where">${esc([p.city, p.zip].filter(Boolean).join(" "))}${p.city || p.zip ? ", " : ""}${esc(p.county_name)} County, ${esc(p.state_name)} · account ${esc(p.parcel_id.split("-").slice(1).join("-"))}</p>
      <div class="verdict">
        <div class="gauge">${gaugeSVG(p.risk_score, p.risk_class)}</div>
        <div><div class="level ${esc(p.risk_class)}">${esc(p.risk_class)} risk</div>${explain(p)}</div>
      </div>
      <dl class="facts">
        <dt>FEMA flood zone</dt><dd>${zones}</dd>
        <dt>In the high-risk area</dt><dd>${pct(p.sfha_overlap_pct, 0)} of the property</dd>
        <dt>Floodway</dt><dd>${p.in_floodway ? "Yes" : "No"}</dd>
        <dt>Base flood elevation</dt><dd>${bfe ? num(bfe) + " ft, the level a 1% flood is expected to reach" : "Not mapped here"}</dd>
        <dt>Nearest river or stream</dt><dd>${dist}</dd>
        <dt>Property value</dt><dd>${p.total_value != null ? money(p.total_value) + (p.tax_year ? ` (${p.tax_year})` : "") : "Not available"}</dd>
        <dt>Property type</dt><dd>${esc(p.land_use_name || "Not available")}</dd>
        <dt>Size</dt><dd>${p.acreage != null ? num(p.acreage, 2) + " acres" : num((p.area_sqm || 0) / 4046.86, 2) + " acres (from the map)"}</dd>
        ${p.year_improved ? `<dt>Year improved</dt><dd>${esc(p.year_improved)}</dd>` : ""}
        <dt>Model estimate</dt><dd>${p.ml_probability != null ? pct(100 * p.ml_probability, 0) + " chance of being high-risk, judged from location and property data only" : "Not available"}</dd>
      </dl>
      ${tr ? `<div class="compare"><h3>Compared with the area</h3>
        <div class="row"><span>${esc(p.tract_name || "This Census tract")}</span><b>${pct(tr.pct)}</b></div>
        <div class="bar"><span style="width:${100 * tr.pct / maxPct}%"></span></div>
        <div class="row"><span>${esc(p.county_name)} County</span><b>${pct(p.county_pct)}</b></div>
        <div class="bar"><span style="width:${100 * (p.county_pct || 0) / maxPct}%"></span></div>
        <p class="note">Share of properties in the high-risk flood area. <a href="#find/${encodeURIComponent(p.tract_geoid)}">See all ${num(tr.parcels)} properties in this tract</a>.</p></div>` : ""}
    </article>`;
    const m = maps["map-check"];
    if (m) {
      m.setView([p.lat, p.lon], 17);
      if (checkMarker) checkMarker.remove();
      if (checkPlaceLayer) { checkPlaceLayer.remove(); checkPlaceLayer = null; }
      checkMarker = L.circleMarker([p.lat, p.lon], { radius: 9, color: "#fff", weight: 3, fillColor: RISK_COLOR[p.risk_class], fillOpacity: 1 })
        .addTo(m).bindTooltip(esc(p.address || "This property"), { permanent: false });
      loadZones(m, "check");
    }
    box.scrollIntoView({ block: "nearest" });
  } catch (e) { fail(box, e); }
}

function placeSummary(pl) {
  const share = pl.parcels ? 100 * (pl.high_risk || 0) / pl.parcels : 0;
  const c = pl.county_pct || 0;
  let compare;
  if (!c) compare = "";
  else if (share >= 1.5 * c) compare = `That is ${share >= 3 * c ? "far " : ""}more than the county as a whole (${pct(c)}).`;
  else if (share <= c / 1.5) compare = `That is less than the county as a whole (${pct(c)}).`;
  else compare = `That is about the same as the county as a whole (${pct(c)}).`;
  const what = pl.kind === "street" ? "on this street" : pl.kind === "city" ? "in this city" : "in this ZIP code";
  const lead = !pl.high_risk
    ? `None of the ${num(pl.parcels)} properties ${what} are in FEMA's high-risk flood area.`
    : `${num(pl.high_risk)} of the ${num(pl.parcels)} properties ${what} (${pct(share)}) are in FEMA's high-risk flood area.`;
  return { share, text: `${lead} ${compare}` };
}

async function loadPlace(id) {
  const box = $("#result");
  busy(box, "Adding up the properties…");
  try {
    const pl = await api("api/place/" + encodeURIComponent(id));
    const { share, text } = placeSummary(pl), tot = pl.parcels || 1;
    const what = pl.kind === "street" ? "on this street" : pl.kind === "city" ? "in this city" : "in this ZIP code";
    const maxPct = Math.max(share, pl.county_pct || 0, 1);
    box.innerHTML = `<article class="result">
      <h2 class="addr">${esc(placeTitle(pl))}</h2>
      <p class="where">${esc(KIND_WORD[pl.kind])} in ${esc(placeWhere(pl))} · ${num(pl.parcels)} properties</p>
      <div class="placefig"><b>${pct(share)}</b><span>of the properties ${what} are in the high-risk flood area</span></div>
      <p>${esc(text)}</p>
      <h3 class="sub">Risk level of each property</h3>
      <div class="stack" role="img" aria-label="High ${num(pl.cls_high)}, moderate ${num(pl.cls_moderate)}, low ${num(pl.cls_low)}">
        <span style="width:${100 * pl.cls_high / tot}%;background:${RISK_COLOR.High}"></span>
        <span style="width:${100 * pl.cls_moderate / tot}%;background:${RISK_COLOR.Moderate}"></span>
        <span style="width:${100 * pl.cls_low / tot}%;background:${RISK_COLOR.Low}"></span></div>
      <div class="keys"><span><i style="background:${RISK_COLOR.High}"></i>High ${num(pl.cls_high)}</span>
        <span><i style="background:${RISK_COLOR.Moderate}"></i>Moderate ${num(pl.cls_moderate)}</span>
        <span><i style="background:${RISK_COLOR.Low}"></i>Low ${num(pl.cls_low)}</span></div>
      <dl class="facts">
        <dt>Touch a floodway</dt><dd>${num(pl.floodway)} properties</dd>
        <dt>FEMA flood zones</dt><dd>${pl.zones.length ? pl.zones.map(z => `<span class="zonechip">${esc(z.zone)}</span> ${num(z.parcels)}`).join("&emsp;") : pl.parcels > 60000 ? "See the map" : "None mapped"}</dd>
        <dt>Value in the high-risk area</dt><dd>${pl.has_values ? money(pl.value_at_risk) + (pl.total_value ? ` of ${money(pl.total_value)} in total` : "") : "Not available"}</dd>
        <dt>Average risk score</dt><dd>${num(pl.avg_score)} out of 100</dd>
      </dl>
      <div class="compare"><h3>Compared with the county</h3>
        <div class="row"><span>${esc(placeTitle(pl))}</span><b>${pct(share)}</b></div>
        <div class="bar"><span style="width:${100 * share / maxPct}%"></span></div>
        <div class="row"><span>${esc(pl.county_name)} County</span><b>${pct(pl.county_pct)}</b></div>
        <div class="bar"><span style="width:${100 * (pl.county_pct || 0) / maxPct}%"></span></div>
        <p class="note">Share of properties in the high-risk flood area.</p></div>
      ${pl.riskiest.length ? `<h3 class="sub">Properties with the highest risk</h3>
        <ul class="risky">${pl.riskiest.map(r => `<li><a href="#check/${encodeURIComponent(r.parcel_id)}">${esc(r.address || "No street address")}</a>
          <span class="pill ${esc(r.risk_class)}">${esc(r.risk_class)}</span></li>`).join("")}</ul>` : ""}
      <p class="note"><a href="#find/place=${pl.place_id}">See all ${num(pl.parcels)} properties ${what} in a list you can filter and download</a></p>
    </article>`;
    const m = maps["map-check"];
    if (m) {
      if (checkMarker) { checkMarker.remove(); checkMarker = null; }
      if (checkPlaceLayer) checkPlaceLayer.remove();
      if (pl.min_lat != null) m.fitBounds([[pl.min_lat, pl.min_lon], [pl.max_lat, pl.max_lon]], { padding: [20, 20], maxZoom: 17 });
      if (pl.kind === "street" || pl.parcels <= 4000) {
        const pts = await api("api/points?place=" + pl.place_id).catch(() => []);
        checkPlaceLayer = L.layerGroup(pts.map(p => L.circleMarker([p.lat, p.lon], {
          radius: 5, color: "#fff", weight: 1, fillColor: RISK_COLOR[p.risk_class], fillOpacity: 0.95,
        }).bindPopup(`<b>${esc(p.address || "No street address")}</b><br>${esc(p.risk_class)} risk<br>
           <a href="#check/${encodeURIComponent(p.parcel_id)}">Open details</a>`))).addTo(m);
      }
      loadZones(m, "check");
    }
    box.scrollIntoView({ block: "nearest" });
  } catch (e) { fail(box, e); }
}

const zoneLayers = {};
async function loadZones(m, key) {
  if (key === "map" && !$("#lyr-zones").checked) { if (zoneLayers[key]) zoneLayers[key].remove(); return; }
  if (m.getZoom() < 13) { if (zoneLayers[key]) zoneLayers[key].remove(); return; }
  try {
    const gj = await api("api/floodzones?bbox=" + bboxOf(m));
    if (zoneLayers[key]) zoneLayers[key].remove();
    zoneLayers[key] = L.geoJSON(gj, { style: zoneStyle, onEachFeature: (f, l) => l.bindPopup(zonePopup(f.properties)) }).addTo(m);
    zoneLayers[key].bringToBack();
  } catch (e) { /* the map keeps working without the zone layer */ }
}

// map view
let mapReady = false, tractLayer = null, tractData = {}, pointLayer = null, selectedTract = null;
const PCT_BREAKS = [5, 15, 30, 50], PCT_COLORS = ["#E8F1F7", "#B6D3E8", "#79ACD3", "#3D7FB7", "#16507F"];
let valueBreaks = [];
function tractColor(p) {
  const measure = $("#map-measure").value;
  if (measure === "pct") {
    if (p.pct == null) return "#F2F2F2";
    let i = 0; while (i < PCT_BREAKS.length && p.pct >= PCT_BREAKS[i]) i++; return PCT_COLORS[i];
  }
  const v = p.value_at_risk || 0; let i = 0; while (i < valueBreaks.length && v >= valueBreaks[i]) i++; return PCT_COLORS[i];
}
function renderLegend() {
  const measure = $("#map-measure").value;
  const labels = measure === "pct" ? ["0", "5%", "15%", "30%", "50%+"] : ["$0", ...valueBreaks.map(moneyShort)];
  $("#map-legend").innerHTML = `<b>${measure === "pct" ? "Share of properties in the high-risk area" : "Property value in the high-risk area"}</b>
    <div class="ramp">${PCT_COLORS.map(c => `<span style="background:${c}"></span>`).join("")}</div>
    <div class="ticks">${labels.map(l => `<span>${l}</span>`).join("")}</div>
    <div style="margin-top:10px">${zonesLegend()}</div>
    <div class="sw"><i style="background:#B4361F;border-radius:50%"></i>Property, high risk</div>
    <div class="sw"><i style="background:#D9961A;border-radius:50%"></i>Property, moderate risk</div>
    <div class="sw"><i style="background:#3E8E6A;border-radius:50%"></i>Property, low risk</div>`;
}
async function initMap(arg) {
  const m = makeMap("map-main");
  if (!mapReady) {
    mapReady = true;
    const sel = $("#map-county");
    sel.innerHTML = META.counties.map(c => `<option value="${c.fips}">${esc(c.name)} County, ${esc(c.state)}</option>`).join("");
    sel.onchange = () => loadTracts(sel.value, true);
    $("#map-measure").onchange = () => { if (tractLayer) tractLayer.setStyle(f => ({ fillColor: tractColor(f.properties) })); renderLegend(); };
    $("#lyr-zones").onchange = () => m && loadZones(m, "map");
    $("#lyr-points").onchange = () => m && loadPoints(m);
    if (m) m.on("moveend", debounce(() => { loadZones(m, "map"); loadPoints(m); mapStatus(m); }, 250));
    await loadTracts(sel.value, true);
  }
  if (arg && arg.startsWith("tract=")) focusTract(arg.slice(6));
}
function mapStatus(m) {
  const s = $("#map-status");
  if (m.getZoom() < 13) { s.textContent = "Zoom in to see FEMA flood zones"; s.hidden = false; }
  else if (m.getZoom() < 16 && $("#lyr-points").checked) { s.textContent = "Zoom in further to see individual properties"; s.hidden = false; }
  else s.hidden = true;
}
async function loadTracts(fips, fit) {
  const info = $("#tract-info");
  try {
    const gj = tractData[fips] || (tractData[fips] = await api(`api/county/${fips}/tracts`));
    const vals = gj.features.map(f => f.properties.value_at_risk || 0).filter(v => v > 0).sort((a, b) => a - b);
    valueBreaks = vals.length ? [0.2, 0.4, 0.6, 0.8].map(q => vals[Math.floor(q * (vals.length - 1))]) : [1, 2, 3, 4];
    renderLegend();
    const m = maps["map-main"];
    if (!m) return;
    if (tractLayer) tractLayer.remove();
    tractLayer = L.geoJSON(gj, {
      style: f => ({ color: "#ffffff", weight: 0.8, fillColor: tractColor(f.properties), fillOpacity: 0.72 }),
      onEachFeature: (f, l) => {
        l.on("click", () => showTract(f.properties, l));
        l.bindTooltip(`${esc(f.properties.name)}: ${pct(f.properties.pct)}`, { sticky: true });
      },
    }).addTo(m);
    tractLayer.bringToBack();
    if (fit && gj.features.length) m.fitBounds(tractLayer.getBounds());
    mapStatus(m);
  } catch (e) { fail(info, e); }
}
function showTract(p, layer) {
  if (selectedTract) tractLayer.resetStyle(selectedTract);
  if (layer) { layer.setStyle({ color: "#12324A", weight: 3 }); selectedTract = layer; }
  $("#tract-info").innerHTML = `<h3>${esc(p.name)}</h3>
    <dl class="facts"><dt>Properties</dt><dd>${num(p.parcels)}</dd>
    <dt>In the high-risk area</dt><dd>${num(p.high_risk)} (${pct(p.pct)})</dd>
    <dt>Value in the high-risk area</dt><dd>${money(p.value_at_risk)}</dd>
    <dt>Tract ID (GEOID)</dt><dd>${esc(p.geoid)}</dd></dl>
    <p class="note"><a href="#find/${encodeURIComponent(p.geoid)}">List the properties in this tract</a></p>`;
}
function focusTract(geoid) {
  if (!tractLayer) return;
  tractLayer.eachLayer(l => {
    if (l.feature.properties.geoid === geoid) { maps["map-main"].fitBounds(l.getBounds()); showTract(l.feature.properties, l); }
  });
}
async function loadPoints(m) {
  if (pointLayer) { pointLayer.remove(); pointLayer = null; }
  if (!$("#lyr-points").checked || m.getZoom() < 16) return;
  try {
    const pts = await api(`api/points?bbox=${bboxOf(m)}&county=${$("#map-county").value}`);
    if (pointLayer) pointLayer.remove();
    pointLayer = L.layerGroup(pts.map(p => L.circleMarker([p.lat, p.lon], {
      radius: 5, color: "#fff", weight: 1, fillColor: RISK_COLOR[p.risk_class], fillOpacity: 0.95,
    }).bindPopup(`<b>${esc(p.address || "No street address")}</b><br>${esc(p.risk_class)} risk<br>
       <a href="#check/${encodeURIComponent(p.parcel_id)}">Open details</a>`))).addTo(m);
  } catch (e) { }
}

// find properties
let findReady = false, findPage = 1;
function initFind(arg) {
  const form = $("#find-form");
  if (!findReady) {
    findReady = true;
    $("#f-county").innerHTML = '<option value="">Any county</option>' + META.counties.map(c => `<option value="${c.fips}">${esc(c.name)} County, ${esc(c.state)}</option>`).join("");
    $("#f-zone").innerHTML = '<option value="">Any zone</option>' + META.zones.map(z => `<option value="${esc(z.code)}">${esc(z.code)}: ${esc(z.description)}</option>`).join("");
    $("#f-landuse").innerHTML = '<option value="">Any type</option>' + META.land_use_groups.map(g => `<option>${esc(g)}</option>`).join("");
    $("#f-county").onchange = async () => {
      const c = $("#f-county").value, z = $("#f-zip");
      z.innerHTML = '<option value="">Any ZIP code</option>';
      if (!c) return;
      const zips = await api("api/zips?county=" + c).catch(() => []);
      z.innerHTML += zips.map(x => `<option>${esc(x)}</option>`).join("");
    };
    form.addEventListener("submit", e => { e.preventDefault(); findPage = 1; runFind(); });
    form.addEventListener("reset", () => setTimeout(() => { clearFindPlace(); $("#find-results").innerHTML = ""; $("#find-summary").innerHTML = ""; }, 0));
  }
  if (arg && arg.startsWith("place=")) { setFindPlace(arg.slice(6)); }
  else if (arg) { clearFindPlace(); form.tract.value = arg; findPage = 1; runFind(); }
}
function clearFindPlace() { $("#find-form").place.value = ""; $("#f-place").hidden = true; }
async function setFindPlace(id) {
  const form = $("#find-form"), chip = $("#f-place");
  try {
    const pl = await api("api/place/" + encodeURIComponent(id));
    form.place.value = pl.place_id;
    chip.innerHTML = `Only properties ${pl.kind === "street" ? "on" : "in"} <b>${esc(placeTitle(pl))}</b>, ${esc(placeWhere(pl))}
      <button type="button" class="ghost" id="f-place-x">Remove</button>`;
    chip.hidden = false;
    $("#f-place-x").onclick = () => { clearFindPlace(); findPage = 1; runFind(); };
    findPage = 1; runFind();
  } catch (e) { fail($("#find-results"), e); }
}
function findQuery() {
  const f = new FormData($("#find-form")), q = new URLSearchParams();
  for (const [k, v] of f.entries()) if (v && k !== "risk") q.set(k, v);
  const risks = f.getAll("risk"); if (risks.length) q.set("risk", risks.join(","));
  return q;
}
async function runFind() {
  const out = $("#find-results"), sum = $("#find-summary"), q = findQuery();
  q.set("page", findPage); q.set("page_size", 50);
  busy(out, "Searching the database…"); sum.innerHTML = "";
  try {
    const d = await api("api/parcels?" + q.toString());
    const pages = Math.max(1, Math.ceil(d.total / d.page_size));
    const csvQ = new URLSearchParams(q); csvQ.delete("page"); csvQ.delete("page_size");
    sum.innerHTML = d.total
      ? `<b>${num(d.total)}</b> properties match. ${num(d.summary.high_risk)} of them are in the high-risk flood area${d.summary.total_value ? `, and together they are worth ${money(d.summary.total_value)}` : ""}.
         <a href="api/parcels.csv?${csvQ}" download>Download as a spreadsheet (CSV)</a>`
      : "No properties match these filters. Try removing one.";
    if (!d.total) { out.innerHTML = ""; return; }
    out.innerHTML = `<div class="tablewrap"><table class="data"><thead><tr>
        <th>Address</th><th>County</th><th>Risk</th><th>FEMA zones</th><th class="num">In high-risk area</th>
        <th class="num">Value</th><th>Type</th><th class="num">Acres</th></tr></thead><tbody>
      ${d.rows.map(r => `<tr class="link" tabindex="0" data-pid="${esc(r.parcel_id)}">
        <td>${esc(r.address || "—")}<br><small class="muted">${esc([r.city, r.zip].filter(Boolean).join(" "))}</small></td>
        <td>${esc(r.county_name)}</td><td><span class="pill ${esc(r.risk_class)}">${esc(r.risk_class)}</span></td>
        <td>${esc((r.zones || "—").split(",").join(", "))}</td><td class="num">${pct(r.sfha_pct, 0)}</td>
        <td class="num">${r.total_value != null ? "$" + nf.format(Math.round(r.total_value)) : "—"}</td>
        <td>${esc(r.land_use_group || "—")}</td><td class="num">${num(r.acreage, 2)}</td></tr>`).join("")}
      </tbody></table></div>
      <div class="pager"><button type="button" class="ghost" id="pg-prev" ${d.page <= 1 ? "disabled" : ""}>Previous</button>
        Page ${num(d.page)} of ${num(pages)}
        <button type="button" class="ghost" id="pg-next" ${d.page >= pages ? "disabled" : ""}>Next</button></div>`;
    $$("tr.link", out).forEach(tr => {
      const go = () => location.hash = "#check/" + encodeURIComponent(tr.dataset.pid);
      tr.onclick = go; tr.onkeydown = e => { if (e.key === "Enter") go(); };
    });
    $("#pg-prev").onclick = () => { findPage--; runFind(); };
    $("#pg-next").onclick = () => { findPage++; runFind(); };
  } catch (e) { fail(out, e); }
}

// county overview
let ovReady = false;
function initOverview() {
  if (ovReady) return;
  ovReady = true;
  const sel = $("#ov-county");
  sel.innerHTML = META.counties.map(c => `<option value="${c.fips}">${esc(c.name)} County, ${esc(c.state)}</option>`).join("");
  sel.onchange = () => loadOverview(sel.value);
  loadOverview(sel.value);
}
async function loadOverview(fips) {
  const box = $("#overview");
  busy(box, "Adding up the whole county…");
  try {
    const s = await api(`api/county/${fips}/summary`);
    const c = META.counties.find(x => x.fips === fips);
    const tot = s.parcels || 1;
    const lu = s.by_land_use.filter(r => r.high_risk > 0);
    const luMax = Math.max(1, ...lu.map(r => r.high_risk));
    const zMax = Math.max(1, ...s.zones.map(r => r.parcels));
    box.innerHTML = `
      <div class="figures">
        <div><b>${num(s.parcels)}</b><span>properties</span></div>
        <div><b>${pct(s.pct_high_risk)}</b><span>in the high-risk flood area (${num(s.high_risk)})</span></div>
        <div><b>${num(s.floodway)}</b><span>touch a floodway</span></div>
        <div><b>${c && c.has_values ? money(s.value_at_risk) : "—"}</b><span>property value in the high-risk area</span></div>
      </div>
      <h2>Risk level of every property</h2>
      <div class="stack" role="img" aria-label="High ${num(s.cls_high)}, moderate ${num(s.cls_moderate)}, low ${num(s.cls_low)}">
        <span style="width:${100 * s.cls_high / tot}%;background:${RISK_COLOR.High}"></span>
        <span style="width:${100 * s.cls_moderate / tot}%;background:${RISK_COLOR.Moderate}"></span>
        <span style="width:${100 * s.cls_low / tot}%;background:${RISK_COLOR.Low}"></span></div>
      <div class="keys"><span><i style="background:${RISK_COLOR.High}"></i>High ${num(s.cls_high)} (${pct(100 * s.cls_high / tot)})</span>
        <span><i style="background:${RISK_COLOR.Moderate}"></i>Moderate ${num(s.cls_moderate)} (${pct(100 * s.cls_moderate / tot)})</span>
        <span><i style="background:${RISK_COLOR.Low}"></i>Low ${num(s.cls_low)} (${pct(100 * s.cls_low / tot)})</span></div>
      <div class="cols">
        <div><h2>High-risk properties by type</h2>
          ${lu.length && c && c.has_values ? `<table class="hbars">${lu.map(r => `<tr><td>${esc(r.grp)}</td>
            <td><div class="track"><div class="fill" style="width:${100 * r.high_risk / luMax}%"></div></div></td>
            <td class="num">${num(r.high_risk)}</td></tr>`).join("")}</table>`
            : '<p class="muted">Property types are not available for this county yet. Add the property value data (see README) to fill this in.</p>'}
          <h2>Properties in each FEMA zone</h2>
          <table class="hbars">${s.zones.map(r => `<tr><td>Zone ${esc(r.zone)}</td>
            <td><div class="track"><div class="fill" style="width:${100 * r.parcels / zMax}%"></div></div></td>
            <td class="num">${num(r.parcels)}</td></tr>`).join("")}</table>
          <p class="note">A property can touch more than one zone.</p></div>
        <div><h2>Tracts with the highest share at risk</h2>
          <div class="tablewrap"><table class="data"><thead><tr><th>Census tract</th><th class="num">Properties</th><th class="num">High-risk</th><th></th></tr></thead><tbody>
          ${s.top_tracts.map(t => `<tr><td>${esc(t.tract_name)}<br><small class="muted">${esc(t.geoid)}</small></td>
            <td class="num">${num(t.parcels)}</td><td class="num">${pct(t.pct)}</td>
            <td><a href="#map/tract=${encodeURIComponent(t.geoid)}">Map</a> · <a href="#find/${encodeURIComponent(t.geoid)}">List</a></td></tr>`).join("")}
          </tbody></table></div><p class="note">Tracts with at least 50 properties.</p></div>
      </div>`;
  } catch (e) { fail(box, e); }
}

// database questions
let QS = null;
async function initQuestions() {
  if (QS) return;
  const sel = $("#qs-select");
  try {
    QS = await api("api/questions");
    sel.innerHTML = QS.map(q => `<option value="${q.id}">${esc(q.id)}. ${esc(q.title)}</option>`).join("");
    sel.onchange = () => showQuestion(sel.value);
    showQuestion(sel.value);
  } catch (e) { fail($("#qs-result"), e); }
}
function showQuestion(id) {
  const q = QS.find(x => x.id === id), form = $("#qs-form");
  $("#qs-sql").textContent = q.sql;
  $("#qs-result").innerHTML = "";
  form.innerHTML = q.params.map(p => {
    if (p.name === "county")
      return `<label class="field">${esc(p.label)}<select name="county">${META.counties.map(c => `<option ${c.name === p.default ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select></label>`;
    if (p.name === "zone")
      return `<label class="field">${esc(p.label)}<select name="zone">${META.zones.map(z => `<option ${z.code === p.default ? "selected" : ""}>${esc(z.code)}</option>`).join("")}</select></label>`;
    const numeric = ["min_value", "max_value", "min_acres", "lat", "lon", "distance_m", "tax_year", "min_percent"].includes(p.name);
    return `<label class="field">${esc(p.label)}<input name="${esc(p.name)}" ${numeric ? 'type="number" step="any"' : 'type="text"'} value="${esc(p.default)}" required></label>`;
  }).join("") + '<button type="submit" class="primary">Run question</button>';
  form.onsubmit = async e => {
    e.preventDefault();
    const out = $("#qs-result"), body = Object.fromEntries(new FormData(form).entries());
    busy(out, "Running on the full database…");
    try {
      const d = await api("api/questions/" + id, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      out.innerHTML = `<p class="summary">${num(d.rows.length)}${d.truncated ? "+" : ""} row${d.rows.length === 1 ? "" : "s"} in ${d.seconds} s${d.truncated ? " (showing the first 500)" : ""}.</p>`
        + (d.rows.length ? `<div class="tablewrap"><table class="data"><thead><tr>${d.columns.map(c => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>
          ${d.rows.map(r => `<tr>${r.map(v => `<td class="${typeof v === "number" ? "num" : ""}">${typeof v === "number" ? num(v, Number.isInteger(v) ? 0 : 2) : esc(v ?? "—")}</td>`).join("")}</tr>`).join("")}
          </tbody></table></div>` : '<p class="muted">The question returned no rows for these values. Try other values.</p>');
    } catch (err) { fail(out, err); }
  };
  if (!q.params.length) form.requestSubmit();
}

function initAbout() {
  $("#about-counties").textContent = META.counties.map(c => `${c.name} County, ${c.state} (${num(c.parcels)} properties)`).join("; ");
  $("#about-built").textContent = META.built || "—";
  $("#about-sfha").textContent = META.sfha_min_pct;
  const m = META.model || {};
  if (m.auc && !$("#about-model").dataset.done) {
    $("#about-model").dataset.done = "1";
    $("#about-model").textContent += ` Tested on neighborhoods it never saw, it ranks a high-risk property above a property outside that area ${Math.round(100 * m.auc)}% of the time (ROC AUC ${m.auc}). When it says "high risk" it is right ${Math.round(100 * m.precision)}% of the time, and it finds ${Math.round(100 * m.recall)}% of the high-risk properties.`;
    const f = v => v == null ? "—" : (100 * v).toFixed(1) + "%";
    const names = Object.fromEntries(META.counties.map(c => [c.fips, `${c.name} County`]));
    const row = (label, x) => `<tr><td>${esc(label)}</td><td>${num(x.test_parcels)}</td><td>${f(x.accuracy)}</td><td>${f(x.precision)}</td>
      <td>${f(x.recall)}</td><td>${f(x.f1)}</td><td>${x.auc == null ? "—" : x.auc}</td></tr>`;
    if (m.accuracy != null && !$("#about-scores")) {
      $("#about-model").insertAdjacentHTML("afterend", `<table class="plain" id="about-scores">
        <thead><tr><th>Test set</th><th>Properties</th><th>Accuracy</th><th>Precision</th><th>Recall</th><th>F1</th><th>ROC AUC</th></tr></thead>
        <tbody>${row("All counties", m)}${Object.entries(m.by_county || {}).map(([k, x]) => row(names[k] || k, x)).join("")}</tbody></table>
        <p class="muted">Accuracy: share of all test properties it got right. Precision: when it says high-risk, how often that is true.
        Recall: share of the truly high-risk properties it found. F1: one number that balances precision and recall.</p>`);
    }
    if (m.confusion) renderModelExplain(m);
  }
}

// The model scores in plain words, shown as 100 test properties
function renderModelExplain(m) {
  const box = $("#model-explain");
  if (!box || box.dataset.done) return;
  box.dataset.done = "1";
  const c = m.confusion, total = c.true_negative + c.false_positive + c.false_negative + c.true_positive;
  if (!total) return;
  const per100 = v => Math.round(100 * v / total);
  const found = per100(c.true_positive), missed = per100(c.false_negative), alarms = per100(c.false_positive);
  const ok = 100 - found - missed - alarms, risky = found + missed, warnings = found + alarms;
  let dots = "";
  for (let i = 0; i < 100; i++) {
    const x = 15 + (i % 10) * 30, y = 15 + Math.floor(i / 10) * 30;
    const kind = i < found ? 'class="d-found"' : i < found + missed ? 'class="d-missed"' : i < found + missed + alarms ? 'class="d-alarm"' : 'class="d-ok"';
    dots += `<circle cx="${x}" cy="${y}" r="10" ${kind}/>`;
  }
  const n2 = v => v == null ? "—" : Number(v).toFixed(2);
  box.innerHTML = `
    <h3>How to read the model scores</h3>
    <div class="me-row">
      <figure class="me-dots">
        <svg viewBox="0 0 300 300" role="img" aria-label="100 test properties: ${found} found, ${missed} missed, ${alarms} false alarms, ${ok} correctly not high-risk">${dots}</svg>
        <figcaption>100 test properties</figcaption>
      </figure>
      <div class="me-text">
        <ul class="me-legend">
          <li><i class="d-found"></i><b>${found} found</b>: truly high-risk, and the model says high-risk</li>
          <li><i class="d-missed"></i><b>${missed} missed</b>: truly high-risk, but the model says not</li>
          <li><i class="d-alarm"></i><b>${alarms} false alarms</b>: the model says high-risk, FEMA does not</li>
          <li><i class="d-ok"></i><b>${ok} correct</b>: not high-risk, and the model agrees</li>
        </ul>
        <div class="me-cards">
          <div><b>Accuracy ${n2(m.accuracy)}</b><span>Right for ${found + ok} of 100 (${found} + ${ok}). High mainly because most properties are not high-risk.</span></div>
          <div><b>Precision ${n2(m.precision)}</b><span>Of its ${warnings} warnings, about ${found} are truly high-risk.</span></div>
          <div><b>Recall ${n2(m.recall)}</b><span>Of the ${risky} high-risk properties, it finds about ${found} and misses ${missed}.</span></div>
        </div>
        <p class="me-note"><b>What this means for you.</b> The risk level on this website comes from the official FEMA map, not from the model. The model is a second opinion: a model warning outside a FEMA zone means “worth a closer look”. A low model score does not mean safe, because the model misses some high-risk properties.</p>
      </div>
    </div>`;
  box.hidden = false;
}

// start
(async function start() {
  try {
    META = await api("api/meta");
    if (!META.counties.length) throw new Error("The database has no counties yet. Run build_database.py first.");
    window.addEventListener("hashchange", route);
    route();
  } catch (e) {
    document.querySelector("main").innerHTML = `<div class="page"><h1>The website could not start</h1><p class="error">${esc(e.message)}</p></div>`;
  }
})();
