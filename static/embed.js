/*
 * NetraSocial embed widget — drop-in blog/podcast feed for any website.
 *
 * Usage (paste once, anywhere on the page):
 *   <div id="netrasocial-content"></div>
 *   <script data-client="fics" data-api="https://<netrasocial-host>"
 *           src="https://<netrasocial-host>/static/embed.js"></script>
 *
 * Optional attributes on the <script> tag:
 *   data-type   "posts" (default) | "podcasts"
 *   data-target target element id (default "netrasocial-content")
 *   data-limit  how many items to show (default 6)
 *
 * Optional theming via CSS custom properties on the target element or an
 * ancestor: --netrasocial-accent, --netrasocial-font, --netrasocial-bg,
 * --netrasocial-fg, --netrasocial-border.
 */
(function () {
  var script = document.currentScript;
  var clientSlug = script.dataset.client;
  var type = script.dataset.type || "posts";
  var targetId = script.dataset.target || "netrasocial-content";
  var apiBase = (script.dataset.api || "").replace(/\/$/, "");
  var limit = parseInt(script.dataset.limit || "6", 10);

  if (!clientSlug) { console.error("[netrasocial-embed] data-client is required"); return; }
  if (!apiBase) { console.error("[netrasocial-embed] data-api is required"); return; }

  var el = document.getElementById(targetId);
  if (!el) { console.error("[netrasocial-embed] target #" + targetId + " not found"); return; }

  var styleId = "netrasocial-embed-style";
  if (!document.getElementById(styleId)) {
    var style = document.createElement("style");
    style.id = styleId;
    style.textContent =
      ".netrasocial-grid{display:grid;gap:1.25rem;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));" +
      "font-family:var(--netrasocial-font,system-ui,-apple-system,sans-serif)}" +
      ".netrasocial-card{border:1px solid var(--netrasocial-border,#e5e7eb);border-radius:.75rem;overflow:hidden;" +
      "background:var(--netrasocial-bg,#fff);color:var(--netrasocial-fg,#111)}" +
      // aspect-ratio matches the width/height attributes on the tag so the
      // browser reserves the correct box before the image arrives (no CLS),
      // while object-fit keeps the previous cropped look.
      ".netrasocial-card img{width:100%;height:160px;aspect-ratio:16/9;object-fit:cover;display:block;background:#f1f5f9}" +
      ".netrasocial-card .netrasocial-body{padding:1rem}" +
      ".netrasocial-card h3{margin:0 0 .5rem;font-size:1.05rem;line-height:1.3}" +
      ".netrasocial-card p{margin:0;font-size:.9rem;opacity:.8;line-height:1.5}" +
      ".netrasocial-card small{display:block;margin-top:.5rem;opacity:.6;font-size:.78rem}" +
      ".netrasocial-card .netrasocial-full{display:none;margin-top:.75rem;font-size:.9rem;line-height:1.65}" +
      ".netrasocial-card.netrasocial-open .netrasocial-full{display:block}" +
      ".netrasocial-card audio{width:100%;margin-top:.6rem}" +
      ".netrasocial-card button{margin-top:.75rem;cursor:pointer;border:0;background:var(--netrasocial-accent,#111);" +
      "color:#fff;padding:.45rem .9rem;border-radius:.4rem;font-size:.85rem;font-family:inherit}" +
      ".netrasocial-card button:hover{opacity:.85}" +
      ".netrasocial-empty,.netrasocial-error{font-family:var(--netrasocial-font,system-ui,sans-serif);opacity:.7}";
    document.head.appendChild(style);
  }

  function esc(s) {
    var d = document.createElement("div");
    d.textContent = s || "";
    return d.innerHTML;
  }

  // This widget renders every item as an expand-in-place card on ONE page —
  // there's no dedicated per-post URL to route to. That means the full
  // Article/FAQPage schema the single-post API endpoint returns doesn't fit
  // here (it needs a real canonical URL per post, which doesn't exist in
  // this integration). What DOES fit: an ItemList describing the collection
  // shown on this page, so search engines still see it as a real content
  // listing rather than an opaque JS-rendered block.
  function injectListSchema(items, type) {
    var schema = {
      "@context": "https://schema.org",
      "@type": "ItemList",
      "itemListElement": items.map(function (item, i) {
        return {
          "@type": "ListItem",
          "position": i + 1,
          "item": {
            "@type": type === "posts" ? "BlogPosting" : "PodcastEpisode",
            "headline": item.title || "",
            "description": item.description || "",
            "image": item.image || undefined,
            "datePublished": item.date || undefined,
          },
        };
      }),
    };
    var existing = document.getElementById("netrasocial-embed-schema");
    if (existing) existing.remove();
    var tag = document.createElement("script");
    tag.type = "application/ld+json";
    tag.id = "netrasocial-embed-schema";
    tag.textContent = JSON.stringify(schema);
    document.head.appendChild(tag);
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
        el.innerHTML = '<p class="netrasocial-empty">No content yet.</p>';
        return;
      }
      var grid = document.createElement("div");
      grid.className = "netrasocial-grid";
      items.forEach(function (item) {
        var card = document.createElement("div");
        card.className = "netrasocial-card";
        // width/height are set explicitly and mirrored in CSS aspect-ratio:
        // without intrinsic dimensions the browser can't reserve space before
        // the image loads, so every card shifts on load — a direct Cumulative
        // Layout Shift penalty. loading="lazy" keeps below-the-fold images out
        // of the initial load (helps LCP), and decoding="async" stops image
        // decode from blocking paint.
        var img = item.image
          ? '<img src="' + item.image + '" alt="' + esc(item.imageAlt || item.title || "") + '"' +
            ' width="640" height="360" loading="lazy" decoding="async">'
          : "";
        var meta = type === "posts" ? (item.readTime || "") : (item.duration || "");
        var audio = type === "podcasts" && item.audioUrl
          ? '<audio controls src="' + item.audioUrl + '"></audio>' : "";
        card.innerHTML =
          img +
          '<div class="netrasocial-body">' +
            "<h3>" + esc(item.title) + "</h3>" +
            "<p>" + esc(item.description) + "</p>" +
            (meta ? "<small>" + esc(meta) + "</small>" : "") +
            audio +
            '<div class="netrasocial-full"></div>' +
            (type === "posts" ? '<button type="button">Read more</button>' : "") +
          "</div>";
        if (type === "posts") {
          var btn = card.querySelector("button");
          var fullDiv = card.querySelector(".netrasocial-full");
          btn.addEventListener("click", function () {
            var open = card.classList.toggle("netrasocial-open");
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
      injectListSchema(items, type);
    })
    .catch(function (err) {
      console.error("[netrasocial-embed]", err);
      el.innerHTML = '<p class="netrasocial-error">Unable to load content.</p>';
    });
})();
