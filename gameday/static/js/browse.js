// Ai generated
// Browse page: shows the parking spots for the event that was clicked on the home page.
// The event id comes from the address, e.g. browse.html?event=v2 (the home page cards put it there).

// When the page is opened from localhost it talks to the same server; anywhere else it uses the Render backend.
const API = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? ""
  : "https://gameday-parking.onrender.com";
const eventId = new URLSearchParams(location.search).get("event");
const results = document.getElementById("results");
// "2026-11-15T15:00:00+00:00" -> "9:00 AM" in the visitor's own time zone.
const clock = (iso) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });


// Small helpers --------------------------------------------------------------------------

// Makes an HTML element, sets its properties, and adds children. textContent is used instead of innerHTML
// so text that came from the database can never run as code.
function el(tag, props = {}, ...kids) {
  const node = Object.assign(document.createElement(tag), props);
  kids.flat().forEach((k) => node.append(k));
  return node;
}


const miles = (m) => (m / 1609.34).toFixed(2) + " mi";
const money = (n) => "$" + Number(n).toFixed(2).replace(/\.00$/, "");

// "2026-11-15" + "12:00" -> a readable date in the visitor's own time zone.
function formatWhen(date, time) {
  const [y, m, d] = date.split("-").map(Number);
  const [h, min] = time.split(":").map(Number);
  return new Date(y, m - 1, d, h, min).toLocaleString([], { weekday: "long", month: "long", day: "numeric", hour: "numeric", minute: "2-digit" });
}

// A message in place of the results (used for errors and the empty state).
function showMessage(className, text) {
  results.replaceChildren(el("p", { className, textContent: text }));
}
// ---- The photo viewer: one large photo at a time, with arrows to move between them. ----
const viewer = el("dialog", { className: "viewer" });
viewer.innerHTML = `
  <button type="button" class="viewer-close" aria-label="Close">&times;</button>
  <img class="viewer-img" alt="">
  <div class="viewer-nav">
    <button type="button" class="viewer-prev" aria-label="Previous photo">&#8249;</button>
    <span class="viewer-count"></span>
    <button type="button" class="viewer-next" aria-label="Next photo">&#8250;</button>
  </div>`;
document.body.append(viewer);

const viewerImg = viewer.querySelector(".viewer-img");
let viewerPhotos = [], viewerIndex = 0;

// Shows photo number i, wrapping around at either end.
function showPhoto(i) {
  const n = viewerPhotos.length;
  viewerIndex = (i + n) % n;
  viewerImg.src = API + viewerPhotos[viewerIndex];
  viewerImg.alt = `Photo ${viewerIndex + 1} of the parking spot`;
  viewer.querySelector(".viewer-count").textContent = `${viewerIndex + 1} of ${n}`;
}

// Opens the viewer on a listing's first photo. The arrows hide when there's only one photo.
function openViewer(photos) {
  viewerPhotos = photos;
  viewer.querySelector(".viewer-prev").hidden = viewer.querySelector(".viewer-next").hidden = photos.length < 2;
  showPhoto(0);
  viewer.showModal();
}

// The "Photos (3)" button on a card. stopPropagation keeps the click from also selecting the card and moving the map.
function photosButton(photos) {
  const btn = el("button", { type: "button", className: "btn photos-btn", textContent: `Photos (${photos.length})` });
  btn.addEventListener("click", (e) => { e.stopPropagation(); openViewer(photos); });
  return btn;
}

viewer.querySelector(".viewer-close").addEventListener("click", () => viewer.close());
viewer.querySelector(".viewer-prev").addEventListener("click", () => showPhoto(viewerIndex - 1));
viewer.querySelector(".viewer-next").addEventListener("click", () => showPhoto(viewerIndex + 1));
viewer.addEventListener("keydown", (e) => {
  if (e.key === "ArrowLeft") showPhoto(viewerIndex - 1);
  if (e.key === "ArrowRight") showPhoto(viewerIndex + 1);
});
// Loading the data ------------------------------------------------------------------------

// Asks the backend for this event and its spots in ONE request, then draws the page.
// The backend returns {event: {...}, listings: [...]} with the spots already sorted closest first.
async function load() {
  if (!eventId) {
    document.getElementById("event-title").textContent = "Pick an event";
    showMessage("muted", "Go back to All events and choose an event to see its parking spots.");
    return;
  }
  try {
    const res = await fetch(`${API}/events/${encodeURIComponent(eventId)}/listings`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Couldn’t load this event (" + res.status + ").");
    render(data.event, data.listings);
  } catch (err) {
    document.getElementById("event-title").textContent = "Something went wrong";
    showMessage("status-error", err.message);
  }
}

// Drawing the page -------------------------------------------------------------------------

// Fills in the heading, then either the empty message or the map and list.
// Fills in the heading, then either the empty message or the map and list.
function render(ev, listings) {
  document.title = ev.name + " parking · GameDay Parking";
  document.getElementById("event-title").textContent = ev.name;
  document.getElementById("event-sub").textContent = ev.venue + " · " + formatWhen(ev.date, ev.time);

  // Empty state: no spots listed for this event yet.
  if (!listings.length) {
    showMessage("empty-state", "There are currently no spots available.");
    return;
  }

  const cards = [], markers = [];   // kept so that clicking a pin can highlight its card, and the other way round
  let map;                          // the Leaflet map, created once its box is on the page

  // Marks spot number i as selected in both the map and the list.
  const highlight = (i) => {
    cards.forEach((c, j) => c.classList.toggle("on", i === j));
    markers.forEach((m, j) => m.getElement()?.classList.toggle("on", i === j));
  };

  // ---- The list ----
  // One card per spot: address, price, distance, walking time, hours, flags and security details.
  const list = el("ul", { className: "spot-list" }, listings.map((l, i) => {
    const card = el("li", { className: "spot" },
      el("div", { className: "spot-top" },
        el("strong", {}, el("span", { className: "spot-num", textContent: String(i + 1) }), l.address),
        el("span", { className: "spot-price", textContent: money(l.price) })),
      el("p", { className: "spot-line muted", textContent: `${miles(l.dist)} from the venue · ${l.walk} min walk` }),
      el("p", { className: "spot-line muted", textContent: `Available ${clock(l.start_at)}–${clock(l.end_at)}` }),
      el("div", {},
        l.stacked ? el("span", { className: "flag", textContent: "Stacked parking" }) : "",
        l.overstay > 0 ? el("span", { className: "flag", textContent: money(l.overstay) + " overstay fee / 15 min" }) : ""),
      l.security ? el("p", { className: "spot-line", textContent: "Security: " + l.security }) : "",
      el("div", { className: "spot-actions" },
        el("a", { className: "btn btn-accent book-btn", href: `/static/booking.html?listing=${encodeURIComponent(l.id)}`, textContent: "Book this spot" }),
        l.photos.length ? photosButton(l.photos) : ""));
    // Clicking a card highlights its pin, centers the map on it, and opens its popup.
    card.addEventListener("click", () => {
      highlight(i);
      map.panTo(markers[i].getLatLng());
      markers[i].openPopup();
    });
    cards.push(card);
    return card;
  }));

  // The map's box has to be on the page before Leaflet can draw into it.
  // The map stays fixed on the left; the list scrolls by itself on the right.
  const mapBox = el("div", { className: "spot-map" });
  const panel = el("div", { className: "spot-panel" }, list);
  results.replaceChildren(
    el("p", { className: "muted", textContent: listings.length + (listings.length === 1 ? " spot" : " spots") + ", closest first" }),
    el("div", { className: "browse-layout" }, mapBox, panel));

  // ---- The map ----
  // Scroll-wheel zoom is off so scrolling the page doesn't zoom the map. The + and - buttons still work.
  map = L.map(mapBox, { scrollWheelZoom: false });
  // Plain gray base map, with no labels or building symbols.
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 16,
    attribution: "Tiles &copy; Esri",
  }).addTo(map);

  // Street and place names on top. Delete this part if you want no labels at all.
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 16,
  }).addTo(map);

  // The venue: a yellow dot with its name always showing.
  L.circleMarker([ev.lat, ev.lng], { radius: 9, color: "#24282C", weight: 3, fillColor: "#F2C230", fillOpacity: 1 })
    .bindTooltip(ev.venue, { permanent: true, direction: "bottom", offset: [0, 10] })
    .addTo(map);

  // One numbered pin per spot, matching the numbers in the list.
  listings.forEach((l, i) => {
    const icon = L.divIcon({ className: "map-pin", html: `<span>${i + 1}</span>`, iconSize: [26, 26], iconAnchor: [13, 13] });
    // The popup is built with el() so text from the database can't run as code.
    const popup = el("div", {},
      el("strong", { textContent: money(l.price) }),
      el("div", { textContent: `${l.walk} min walk · ${miles(l.dist)}` }),
      el("div", { className: "spot-actions" },
        el("a", { className: "btn btn-accent book-btn", href: `/static/booking.html?listing=${encodeURIComponent(l.id)}`, textContent: "Book this spot" }),
        l.photos.length ? photosButton(l.photos) : ""));
    const marker = L.marker([l.lat, l.lng], { icon, title: `Spot ${i + 1}: ${money(l.price)}` })
      .bindPopup(popup)
      .addTo(map);
      marker.on("click", () => {
      highlight(i);
      // Scroll only the list (not the page) so this spot's card sits in the middle of it.
      const card = cards[i];
      panel.scrollTo({ top: card.offsetTop - panel.clientHeight / 2 + card.offsetHeight / 2, behavior: "smooth" });
    });
    markers.push(marker);
  });

  // Zoom to fit the venue and every spot.
  const bounds = L.latLngBounds([[ev.lat, ev.lng], ...listings.map((l) => [l.lat, l.lng])]);
  map.fitBounds(bounds, { padding: [30, 30], maxZoom: 16 });
}

load();
