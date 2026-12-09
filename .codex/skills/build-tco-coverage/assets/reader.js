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
    document.querySelectorAll(".profile").forEach(function (card) {
      card.hidden = Boolean(tp.value && card.dataset.profile !== tp.value);
    });
    document.getElementById("filter-count").textContent = "当前显示 " + visible.size + " / " + new Set(cards.map(function (card) { return card.dataset.m; })).size + " 个唯一能力/规则";
  }
  [search, tp, m].forEach(function (control) { control.addEventListener("input", filter); });
  document.getElementById("expand").addEventListener("click", function () {
    cards.forEach(function (card) { if (!card.hidden) card.open = true; });
  });
  function revealHash() {
    let fragment;
    try {
      fragment = decodeURIComponent(location.hash.slice(1));
    } catch (error) {
      if (error instanceof URIError) return;
      throw error;
    }
    const target = document.getElementById(fragment);
    if (!target) return;
    const capability = target.closest(".capability");
    const profile = target.closest(".profile");
    if (capability && capability.hidden) {
      if (m.value && m.value !== capability.dataset.m) m.value = "";
      if (tp.value && !JSON.parse(capability.dataset.tps).includes(tp.value)) tp.value = "";
      if (!capability.textContent.toLocaleLowerCase().includes(search.value.toLocaleLowerCase())) search.value = "";
      filter();
    }
    if (profile && profile.hidden) {
      tp.value = profile.dataset.profile;
      filter();
    }
    let node = target;
    while (node) {
      if (node.tagName === "DETAILS") node.open = true;
      node = node.parentElement;
    }
    target.scrollIntoView({block: "center"});
  }
  window.addEventListener("click", function (event) {
    const link = event.target.closest('a[href^="#"]');
    if (link && link.hash === location.hash) revealHash();
  });
  window.addEventListener("hashchange", revealHash);
  filter();
  revealHash();
})();
