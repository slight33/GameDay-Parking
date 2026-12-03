// Ai generated
// The "Spot photos" pop-up. Any page with this file can open it by calling openPhotos().
// It lists the host's photos as small thumbnails, and lets them add, remove, or view one larger.
// Everything is wrapped in a function so names like API don't clash with the page's own script.
(function () {
  const API = ["localhost", "127.0.0.1"].includes(location.hostname)
    ? ""
    : "https://gameday-parking.onrender.com";
  const TOKEN_KEY = "gdp-token";
  const MAX_PHOTOS = 5;   // matches the backend's limit

  // ---- The pop-up's look. Added once to the page, so pages don't need another CSS file. ----
  const style = document.createElement("style");
  style.textContent = `
    .photos-dialog { width: min(520px, calc(100% - 32px)); padding: 1.25rem; color: #fff; background: #2F3439;
                     border: 0; border-radius: 12px; font-family: system-ui, -apple-system, "Segoe UI", Arial, sans-serif; }
    .photos-dialog::backdrop { background: rgba(0, 0, 0, 0.35); -webkit-backdrop-filter: blur(4px); backdrop-filter: blur(4px); }
    .pd-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 0.5rem; }
    .pd-head h2 { margin: 0; font-size: 1.3rem; }
    .pd-close { width: 32px; height: 32px; font-size: 1.3rem; color #fff; background: none; border: 0; cursor: pointer; }
    .pd-intro, .pd-count, .pd-msg { margin: 0 0 0.75rem; }
    .pd-count { color: #C8CDD1; font-size: 0.9rem; }
    .pd-msg.bad { color: #B3261E; }
    .pd-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(88px, 1fr)); gap: 0.5rem; }
    .pd-thumb { position: relative; aspect-ratio: 1; }
    .pd-open { display: block; width: 100%; height: 100%; padding: 0; background: none; border: 0; cursor: zoom-in; }
    .pd-open img { display: block; width: 100%; height: 100%; object-fit: cover; border-radius: 6px; }
    .pd-remove { position: absolute; top: 4px; right: 4px; width: 24px; height: 24px; line-height: 1;
                 color: #fff; background: rgba(0, 0, 0, 0.65); border: 0; border-radius: 50%; cursor: pointer; }
    .pd-view img { display: block; width: 100%; max-height: 60vh; object-fit: contain; border-radius: 8px; }
    .pd-actions { display: flex; justify-content: space-between; gap: 0.5rem; margin-top: 1rem; }
    .pd-btn { padding: 0.5rem 1rem; font: inherit; font-weight: 600; background: #fff;
              border: 2px solid #fff; border-radius: 6px; cursor: pointer; }
    .pd-btn.primary { background: #F2C230; border-color: #F2C230; }
  `;
  document.head.append(style);

  // ---- The pop-up's layout ----
  const dialog = document.createElement("dialog");
  dialog.className = "photos-dialog";
  dialog.setAttribute("aria-labelledby", "pd-title");
  dialog.innerHTML = `
    <div class="pd-head">
      <h2 id="pd-title">Spot photos</h2>
      <button type="button" class="pd-close" aria-label="Close">&times;</button>
    </div>
    <p class="pd-intro" hidden></p>
    <p class="pd-count"></p>
    <div class="pd-grid"></div>
    <div class="pd-view" hidden>
      <img alt="Your parking spot">
      <div class="pd-actions"><button type="button" class="pd-btn pd-back">Back to all photos</button></div>
    </div>
    <p class="pd-msg" role="status"></p>
    <div class="pd-actions pd-main-actions">
      <button type="button" class="pd-btn primary pd-add">Add photo</button>
      <button type="button" class="pd-btn pd-done">Done</button>
    </div>
    <input type="file" accept="image/jpeg,image/png,image/webp" hidden>
  `;
  document.body.append(dialog);

  const $ = (sel) => dialog.querySelector(sel);
  const grid = $(".pd-grid"), count = $(".pd-count"), msg = $(".pd-msg"), intro = $(".pd-intro");
  const view = $(".pd-view"), mainActions = $(".pd-main-actions"), addBtn = $(".pd-add"), fileInput = $("input[type=file]");
  let onClose = null;   // optional function to run when the pop-up closes

  const auth = () => ({ Authorization: "Bearer " + localStorage.getItem(TOKEN_KEY) });

  // Shows a message under the photos. isError turns it red.
  function say(text, isError) {
    msg.textContent = text;
    msg.className = "pd-msg" + (isError ? " bad" : "");
  }

  // Switches between the thumbnail grid and one photo shown larger.
  function showLarge(url) {
    $(".pd-view img").src = url;
    view.hidden = false;
    grid.hidden = count.hidden = mainActions.hidden = true;
  }
  function showGrid() {
    view.hidden = true;
    grid.hidden = count.hidden = mainActions.hidden = false;
  }

  // Loads the host's photos and draws the thumbnails.
  async function load() {
    try {
      const res = await fetch(`${API}/host/photos`, { headers: auth() });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return say(typeof data.detail === "string" ? data.detail : "Couldn't load your photos.", true);

      grid.replaceChildren();
      data.forEach((p) => {
        const url = API + p.url;
        const thumb = document.createElement("div");
        thumb.className = "pd-thumb";

        const open = document.createElement("button");
        open.type = "button";
        open.className = "pd-open";
        open.setAttribute("aria-label", "View photo larger");
        const img = document.createElement("img");
        img.src = url;
        img.alt = "";
        open.append(img);
        open.addEventListener("click", () => showLarge(url));

        const remove = document.createElement("button");
        remove.type = "button";
        remove.className = "pd-remove";
        remove.setAttribute("aria-label", "Remove photo");
        remove.textContent = "×";
        remove.addEventListener("click", () => removePhoto(p.id));

        thumb.append(open, remove);
        grid.append(thumb);
      });

      count.textContent = `${data.length} of ${MAX_PHOTOS} photos` + (data.length ? "" : ". Photos help guests trust your spot.");
      addBtn.hidden = data.length >= MAX_PHOTOS;   // hide Add once the limit is reached
    } catch (err) {
      say("Couldn't reach the server. Is it running?", true);
    }
  }

  // Uploads the chosen file, then reloads the thumbnails.
  async function upload(file) {
    const form = new FormData();
    form.append("photo", file);   // the name must match the backend's "photo" parameter
    addBtn.disabled = true;
    say("Uploading…", false);
    try {
      const res = await fetch(`${API}/host/photos`, { method: "POST", headers: auth(), body: form });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) return say(typeof data.detail === "string" ? data.detail : "Couldn't upload that photo.", true);
      say("Photo added.", false);
      await load();
    } catch (err) {
      say("Couldn't reach the server. Is it running?", true);
    } finally {
      addBtn.disabled = false;
      fileInput.value = "";   // lets the same file be chosen again
    }
  }

  // Deletes one photo after confirming, then reloads the thumbnails.
  async function removePhoto(id) {
    if (!confirm("Remove this photo?")) return;
    try {
      const res = await fetch(`${API}/host/photos/${encodeURIComponent(id)}`, { method: "DELETE", headers: auth() });
      if (!res.ok) return say("Couldn't remove that photo. Try again.", true);
      say("Photo removed.", false);
      await load();
    } catch (err) {
      say("Couldn't reach the server. Is it running?", true);
    }
  }

  addBtn.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => { if (fileInput.files[0]) upload(fileInput.files[0]); });
  $(".pd-back").addEventListener("click", showGrid);
  $(".pd-close").addEventListener("click", () => dialog.close());
  $(".pd-done").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { if (onClose) onClose(); });

  // Opens the pop-up. Options: intro (a message shown at the top) and onClose (runs when it closes).
  window.openPhotos = function (options = {}) {
    onClose = options.onClose || null;
    intro.textContent = options.intro || "";
    intro.hidden = !options.intro;
    say("", false);
    showGrid();
    dialog.showModal();
    load();
  };
})();