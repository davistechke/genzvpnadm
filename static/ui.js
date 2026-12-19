(function () {
  // Show only the form section that matches the chosen server type
  var sel = document.getElementById("protocol");
  if (sel) {
    var groups = document.querySelectorAll("[data-group]");
    var apply = function () {
      groups.forEach(function (g) {
        var on = g.dataset.group === sel.value;
        g.classList.toggle("hide", !on);
        // disabled fields are not submitted, which avoids duplicate host/port inputs
        g.querySelectorAll("input,textarea,select").forEach(function (el) { el.disabled = !on; });
      });
    };
    sel.addEventListener("change", apply);
    apply();
  }
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) { if (!confirm(f.dataset.confirm)) e.preventDefault(); });
  });
  // Live countdown (admin > Theme > New Year): days, hours, minutes and seconds left to the moment phones switch themes
  var box = document.querySelector("[data-countdown-at]");
  if (box) {
    var at = parseInt(box.dataset.countdownAt, 10);
    var units = {};
    box.querySelectorAll("[data-unit]").forEach(function (el) { units[el.dataset.unit] = el; });
    var done = document.querySelector("[data-countdown-done]");
    var pad = function (n) { return n < 10 ? "0" + n : String(n); };
    var tick = function () {
      var left = Math.max(0, Math.floor((at - Date.now()) / 1000));
      units.d.textContent = String(Math.floor(left / 86400));
      units.h.textContent = pad(Math.floor(left / 3600) % 24);
      units.m.textContent = pad(Math.floor(left / 60) % 60);
      units.s.textContent = pad(left % 60);
      if (done) done.style.display = left === 0 ? "block" : "none";
      if (left > 0) setTimeout(tick, 1000 - (Date.now() % 1000));
    };
    tick();
  }
})();
