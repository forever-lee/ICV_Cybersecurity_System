(() => {
  "use strict";

  function create(ids) {
    const elements = ids.map((id) => document.getElementById(id));
    let count = 0;
    let sum = 0;
    let min = Infinity;
    let max = -Infinity;

    function render() {
      const values = count ? [sum / count, min, max] : [null, null, null];
      elements.forEach((element, index) => {
        element.textContent = values[index] === null ? "—" : Math.round(values[index]).toLocaleString();
      });
    }

    function reset() {
      count = 0;
      sum = 0;
      min = Infinity;
      max = -Infinity;
      render();
    }

    function observe(value) {
      if (!Number.isFinite(value) || value < 0 || value > 600000) return;
      count += 1;
      sum += value;
      min = Math.min(min, value);
      max = Math.max(max, value);
      render();
    }

    reset();
    return { observe, reset };
  }

  window.VShieldLatencyStats = { create };
})();
