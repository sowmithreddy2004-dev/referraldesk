/*! ReferralDesk website widget.
 * Add to any web page:
 *   <script src="https://YOUR-REFERRALDESK-SITE/widget.js" async></script>
 * Options (attributes on the script tag):
 *   data-label="Request a referral"   button text
 *   data-color="#1b5fc1"              button colour (default: the brand colour in Settings)
 *   data-position="right" | "left"    corner for the floating button
 *   data-button="false"               no floating button (use inline or ReferralDesk.open())
 * Inline form: put <div data-referraldesk-form></div> where the form should appear.
 * From your own button: onclick="ReferralDesk.open()"
 * Requests go straight into the ReferralDesk inbox.
 */
(function () {
  if (window.ReferralDesk && window.ReferralDesk._loaded) return;
  var script = document.currentScript || document.querySelector('script[src*="widget.js"]');
  if (!script) return;
  var origin = new URL(script.src, location.href).origin;
  var attr = function (k, d) { var v = script.getAttribute("data-" + k); return v == null || v === "" ? d : v; };
  var cfg = {
    label: attr("label", "Request a referral"),
    color: attr("color", ""),
    position: attr("position", "right") === "left" ? "left" : "right",
    button: attr("button", "true") !== "false",
  };
  var formUrl = origin + "/refer?embed=1&site=" + encodeURIComponent(location.hostname || "unknown");
  var frames = [];

  function makeFrame() {
    var f = document.createElement("iframe");
    f.src = formUrl;
    f.title = "Request a referral";
    f.setAttribute("allow", "clipboard-write");
    f.style.cssText = "width:100%;height:900px;border:0;display:block;background:#fff;";
    frames.push(f);
    return f;
  }

  // Resize frames to their content, so there is never a scrollbar inside a scrollbar.
  window.addEventListener("message", function (e) {
    if (e.origin !== origin || !e.data) return;
    for (var i = 0; i < frames.length; i++) {
      if (frames[i].contentWindow !== e.source) continue;
      if (e.data.type === "referraldesk:height") frames[i].style.height = Math.max(320, e.data.height + 4) + "px";
      // After sending, bring the confirmation into view (the page may be scrolled far down the form).
      if (e.data.type === "referraldesk:done" && frames[i].parentNode !== panel) frames[i].scrollIntoView({ behavior: "smooth", block: "start" });
      if (e.data.type === "referraldesk:done" && overlay && frames[i].parentNode === panel) overlay.scrollTop = 0;
    }
  });

  var overlay, panel;
  function open() {
    if (!overlay) {
      overlay = document.createElement("div");
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-label", cfg.label);
      overlay.style.cssText = "position:fixed;inset:0;z-index:2147483646;background:rgba(18,35,59,.45);display:flex;align-items:flex-start;justify-content:center;overflow-y:auto;padding:24px 12px;";
      panel = document.createElement("div");
      panel.style.cssText = "position:relative;width:min(760px,100%);background:#fff;border-radius:12px;box-shadow:0 18px 48px rgba(0,0,0,.28);padding:8px 8px 4px;";
      var close = document.createElement("button");
      close.type = "button";
      close.setAttribute("aria-label", "Close");
      close.textContent = "×";
      close.style.cssText = "position:absolute;top:6px;right:10px;border:0;background:none;font:400 28px/1 system-ui,sans-serif;cursor:pointer;color:#4b5969;z-index:1;";
      close.onclick = hide;
      panel.appendChild(close);
      panel.appendChild(makeFrame());
      overlay.appendChild(panel);
      overlay.addEventListener("click", function (e) { if (e.target === overlay) hide(); });
      document.addEventListener("keydown", function (e) { if (e.key === "Escape") hide(); });
      document.body.appendChild(overlay);
    }
    overlay.style.display = "flex";
  }
  function hide() { if (overlay) overlay.style.display = "none"; }

  function init() {
    var spots = document.querySelectorAll("[data-referraldesk-form]");
    for (var i = 0; i < spots.length; i++) {
      if (!spots[i].firstChild) spots[i].appendChild(makeFrame());
    }
    if (cfg.button) {
      var b = document.createElement("button");
      b.type = "button";
      b.textContent = cfg.label;
      b.style.cssText = "position:fixed;bottom:20px;" + cfg.position + ":20px;z-index:2147483645;background:" + cfg.color +
        ";color:#fff;border:0;border-radius:999px;padding:12px 20px;font:600 15px/1.2 system-ui,-apple-system,'Segoe UI',sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.22);cursor:pointer;";
      b.onclick = open;
      document.body.appendChild(b);
      // No colour given: use the client's brand colour from their ReferralDesk settings.
      if (!cfg.color) {
        b.style.background = "#1b5fc1";
        fetch(origin + "/api/public/intake-config").then(function (r) { return r.json(); })
          .then(function (c) { if (/^#[0-9a-fA-F]{6}$/.test(c.brand_color || "")) b.style.background = c.brand_color; })
          .catch(function () {});
      }
    }
  }

  window.ReferralDesk = { open: open, close: hide, _loaded: true };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
