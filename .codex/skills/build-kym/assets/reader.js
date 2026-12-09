"use strict";
(function () {
  const search = document.getElementById("search");
  const tp = document.getElementById("tp-filter");
  const m = document.getElementById("m-filter");
  const cards = Array.from(document.querySelectorAll(".capability"));
  function filter() {
    const query = search.value.toLocaleLowerCase();
    const visible = new Set();
    cards.forEach(function (card) {
      const matches = (!tp.value || JSON.parse(card.dataset.tps).includes(tp.value)) &&
        (!m.value || card.dataset.m === m.value) && card.textContent.toLocaleLowerCase().includes(query);
      card.hidden = !matches;
      if (matches) visible.add(card.dataset.m);
    });
    document.querySelectorAll(".capability-link").forEach(function (link) {
      link.hidden = !visible.has(link.dataset.m);
    });
    document.querySelectorAll(".profile").forEach(function (card) {
      card.hidden = Boolean(tp.value && card.dataset.profile !== tp.value);
    });
    document.getElementById("filter-count").textContent = "当前显示 " + visible.size + " / " + new Set(cards.map(function (card) { return card.dataset.m; })).size + " 个唯一能力/规则";
  }
  [search, tp, m].forEach(function (control) { control.addEventListener("input", filter); });
  document.getElementById("expand").addEventListener("click", function () {
    cards.forEach(function (card) { if (!card.hidden) card.open = true; });
  });
  document.querySelectorAll("a.capability-link, a.analysis-capability-link").forEach(function (link) {
    if (!link.hash || typeof link.addEventListener !== "function") return;
    link.addEventListener("click", function () {
      const origin = link.closest("[data-target-profile], .profile, .responsibility-matrix, section[id]");
      const destination = document.getElementById(link.hash.slice(1));
      const card = destination && destination.closest(".capability");
      const back = card && card.querySelector(".return-target");
      if (origin && origin.id && back) {
        back.href = "#" + origin.id;
        back.hidden = false;
      }
    });
  });
  function revealHash() {
    let fragment;
    try {
      fragment = decodeURIComponent(location.hash.slice(1));
    } catch (error) {
      // An invalid URL fragment must not interrupt filtering or later valid jumps.
      return;
    }
    const target = document.getElementById(fragment);
    if (!target) return;
    let capability = target;
    while (capability && !(capability.dataset && capability.dataset.m && capability.tagName === "DETAILS")) {
      capability = capability.parentElement;
    }
    if (capability && capability.hidden) {
      search.value = "";
      m.value = "";
      if (tp.value && !JSON.parse(capability.dataset.tps).includes(tp.value)) tp.value = "";
      filter();
    }
    if (target.matches?.(".panorama-requirement")) target.querySelector("details").open = true;
    let node = target;
    while (node) {
      if (node.tagName === "DETAILS") { node.open = true; node.hidden = false; }
      node = node.parentElement;
    }
    target.scrollIntoView({block: "center"});
  }
  window.addEventListener("click", function (event) {
    const link = event.target.closest("a[href^=\"#\"]");
    if (link && link.hash === location.hash) revealHash();
  });
  window.addEventListener("hashchange", revealHash);
  filter();
  revealHash();
})();
