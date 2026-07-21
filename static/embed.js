/*
 * Podgen embed widget — drop-in blog/podcast feed for any website.
 *
 * Usage (paste once, anywhere on the page):
 *   <div id="podgen-content"></div>
 *   <script data-client="fics" data-api="https://<podgen-host>"
 *           src="https://<podgen-host>/static/embed.js"></script>
 *
 * Optional attributes on the <script> tag:
 *   data-type   "posts" (default) | "podcasts"
 *   data-target target element id (default "podgen-content")
 *   data-limit  how many items to show (default 6)
 *
 * Optional theming via CSS custom properties on the target element or an
 * ancestor: --podgen-accent, --podgen-font, --podgen-bg, --podgen-fg,
 * --podgen-border.
 */
(function () {
  var script = document.currentScript;
  var clientSlug = script.dataset.client;
  var type = script.dataset.type || "posts";
  var targetId = script.dataset.target || "podgen-content";
  var apiBase = (script.dataset.api || "").replace(/\/$/, "");
  var limit = parseInt(script.dataset.limit || "6", 10);

  if (!clientSlug) { console.error("[podgen-embed] data-client is required"); return; }
  if (!apiBase) { console.error("[podgen-embed] data-api is required"); return; }

  var el = document.getElementById(targetId);
  if (!el) { console.error("[podgen-embed] target #" + targetId + " not found"); return; }

  var styleId = "podgen-embed-style";
  if (!document.getElementById(styleId)) {
    var style = document.createElement("style");
    style.id = styleId;
    style.textContent =
      ".podgen-grid{display:grid;gap:1.25rem;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));" +
      "font-family:var(--podgen-font,system-ui,-apple-system,sans-serif)}" +
      ".podgen-card{border:1px solid var(--podgen-border,#e5e7eb);border-radius:.75rem;overflow:hidden;" +
      "background:var(--podgen-bg,#fff);color:var(--podgen-fg,#111)}" +
      ".podgen-card img{width:100%;height:160px;object-fit:cover;display:block}" +
      ".podgen-card .podgen-body{padding:1rem}" +
      ".podgen-card h3{margin:0 0 .5rem;font-size:1.05rem;line-height:1.3}" +
      ".podgen-card p{margin:0;font-size:.9rem;opacity:.8;line-height:1.5}" +
      ".podgen-card small{display:block;margin-top:.5rem;opacity:.6;font-size:.78rem}" +
      ".podgen-card .podgen-full{display:none;margin-top:.75rem;font-size:.9rem;line-height:1.65}" +
      ".podgen-card.podgen-open .podgen-full{display:block}" +
      ".podgen-card audio{width:100%;margin-top:.6rem}" +
      ".podgen-card button{margin-top:.75rem;cursor:pointer;border:0;background:var(--podgen-accent,#111);" +
      "color:#fff;padding:.45rem .9rem;border-radius:.4rem;font-size:.85rem;font-family:inherit}" +
      ".podgen-card button:hover{opacity:.85}" +
      ".podgen-empty,.podgen-error{font-family:var(--podgen-font,system-ui,sans-serif);opacity:.7}";
    document.head.appendChild(style);
  }

  function esc(s) {
    var d = document.createElement("div");
    d.textContent = s || "";
    return d.innerHTML;
  }

  var endpoint = apiBase + "/api/public/" + encodeURIComponent(clientSlug) + "/" + type + "?limit=" + limit;

  fetch(endpoint)
    .then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    })
    .then(function (data) {
      var items = data.posts || data.podcasts || [];
      if (!items.length) {
        el.innerHTML = '<p class="podgen-empty">No content yet.</p>';
        return;
      }
      var grid = document.createElement("div");
      grid.className = "podgen-grid";
      items.forEach(function (item) {
        var card = document.createElement("div");
        card.className = "podgen-card";
        var img = item.image ? '<img src="' + item.image + '" alt="">' : "";
        var meta = type === "posts" ? (item.readTime || "") : (item.duration || "");
        var audio = type === "podcasts" && item.audioUrl
          ? '<audio controls src="' + item.audioUrl + '"></audio>' : "";
        card.innerHTML =
          img +
          '<div class="podgen-body">' +
            "<h3>" + esc(item.title) + "</h3>" +
            "<p>" + esc(item.description) + "</p>" +
            (meta ? "<small>" + esc(meta) + "</small>" : "") +
            audio +
            '<div class="podgen-full"></div>' +
            (type === "posts" ? '<button type="button">Read more</button>' : "") +
          "</div>";
        if (type === "posts") {
          var btn = card.querySelector("button");
          var fullDiv = card.querySelector(".podgen-full");
          btn.addEventListener("click", function () {
            var open = card.classList.toggle("podgen-open");
            if (open && !fullDiv.dataset.loaded) {
              fullDiv.innerHTML = item.fullContent || "";
              fullDiv.dataset.loaded = "1";
            }
            btn.textContent = open ? "Show less" : "Read more";
          });
        }
        grid.appendChild(card);
      });
      el.innerHTML = "";
      el.appendChild(grid);
    })
    .catch(function (err) {
      console.error("[podgen-embed]", err);
      el.innerHTML = '<p class="podgen-error">Unable to load content.</p>';
    });
})();
