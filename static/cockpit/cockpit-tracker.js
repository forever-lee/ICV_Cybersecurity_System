/* Locate once via the Expected comparison service. Track small camera movements
   against the same row's label, then independently classify both switch halves. */
window.CockpitTracker = (() => {
  const canvas = (w, h) => {
    const el = document.createElement("canvas");
    el.width = w;
    el.height = h;
    return el.getContext("2d", { willReadFrequently: true, alpha: false });
  };

  function classify(data) {
    function count(x) {
      let warm = 0, dark = 0, light = 0;
      for (let y = 5; y < 19; y++) {
        for (let i = 0; i < 14; i++) {
          const p = (y * 48 + i + x) * 4;
          const r = data[p], g = data[p + 1], b = data[p + 2];
          const v = Math.max(r, g, b);
          const sat = v ? 255 * (1 - Math.min(r, g, b) / v) : 0;
          if (sat < 100 && v < 145) dark++;
          else if (sat < 95 && v >= 145) light++;
          else if (sat >= 95 && r >= 125 && r >= g - 6 && g >= b - 6) warm++;
        }
      }
      return { warm: warm >= 128, dark: dark >= 128, light: light >= 128 };
    }
    const left = count(5), right = count(29);
    if (left.warm && right.light) return "ON";
    if (left.light && right.dark) return "OFF";
    return null;
  }

  function create(source, geometry) {
    const [x, y, w, h] = geometry.switch;
    const [l, t, lw, lh] = geometry.label;
    const field = canvas(128, 44), control = canvas(48, 24);
    const row = image => {
      field.drawImage(image, l - lw / 2, t - lh * .6, lw * 2, lh * 2.2, 0, 0, 128, 44);
      return field.getImageData(0, 0, 128, 44).data;
    };
    const template = row(source);
    const samples = [];
    let sum = 0;
    for (let j = 12; j < 32; j += 2) {
      for (let i = 32; i < 96; i += 2) {
        const p = 4 * (128 * j + i) + 1;
        samples.push(p);
        sum += template[p];
      }
    }
    const weights = samples.map(p => template[p] - sum / samples.length);
    const energy = weights.reduce((total, v) => total + v * v, 0);
    if (energy < samples.length * 64) throw Error("功能文字对比度过低，请检查反光或焦距");
    let dx = 0, dy = 0;
    return image => {
      const pixels = row(image);
      const score = (a, b) => {
        const offset = 4 * (b * 128 + a);
        let total = 0, square = 0, dot = 0;
        for (let k = 0; k < samples.length; k++) {
          const v = pixels[samples[k] + offset];
          total += v;
          square += v * v;
          dot += v * weights[k];
        }
        const variance = square - total * total / samples.length;
        return variance < samples.length * 36 ? 0 : dot / Math.sqrt(energy * variance);
      };
      let best = -1;
      const search = (cx, cy, rx, ry, step) => {
        for (let b = Math.max(-11, cy - ry); b <= Math.min(11, cy + ry); b += step) {
          for (let a = Math.max(-30, cx - rx); a <= Math.min(30, cx + rx); a += step) {
            const s = score(a, b);
            if (s > best) { best = s; dx = a; dy = b; }
          }
        }
      };
      search(dx, dy, 3, 3, 1);
      if (best < .68) {
        search(0, 0, 30, 11, 2);
        search(dx, dy, 2, 2, 1);
      }
      if (best < .55) return null;
      const left = x + dx * lw / 64, top = y + dy * lh / 20;
      if (left < 0 || top < 0 || left + w > geometry.width || top + h > geometry.height) return null;
      control.drawImage(image, left, top, w, h, 0, 0, 48, 24);
      return classify(control.getImageData(0, 0, 48, 24).data);
    };
  }
  return { create, classify };
})();
