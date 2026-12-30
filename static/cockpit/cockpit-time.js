/* Only cockpit evidence uses this timeline. The server forwards fMP4 unchanged. */
window.CockpitTime = (() => {
  class Timeline {
    constructor() {
      this.batches = [];
      this.timed = false;
    }
    unpack(item) {
      const data = new DataView(item.payload);
      // run_cockpit_jetson.py prefixes a free box with the ICV1 signature.
      if (data.byteLength < 12 || data.getUint32(4) !== 0x66726565 || data.getUint32(8) !== 0x49435631) return;
      this.timed = true;
      const size = data.getUint32(0);
      if (size < 28 || size + 8 > data.byteLength || (size - 12) % 16 || size > 3212 ||
          data.getUint32(size + 4) !== 0x6d6f6f66) return;
      const points = new Map();
      for (let i = 12; i < size; i += 16) {
        const pts = Number(data.getBigUint64(i));
        const at = Number(data.getBigUint64(i + 8));
        if (!Number.isSafeInteger(pts) || !Number.isSafeInteger(at) || !at || points.has(pts)) return;
        points.set(pts, at);
      }
      item.points = points;
      item.payload = item.payload.slice(size);
    }
    appended(item, start, end) {
      if (!(end > start)) return;
      this.batches.push({ points: item.points, at: item.createdAt, start: Math.max(start, this.end ?? start), end });
      this.end = end;
      while (this.batches.length > 120 || this.batches[0].end < end - 30000) this.batches.shift();
    }
    at(pts) {
      if (!Number.isFinite(pts)) return {};
      const us = Math.round(pts * 1000);
      for (let i = this.batches.length - 1; i >= 0; i--) {
        const batch = this.batches[i];
        if (batch.points) {
          // Chromium rounds the MP4 time to whole microseconds.
          const capturedAt = batch.points.get(us) ?? batch.points.get(us - 1) ?? batch.points.get(us + 1);
          if (capturedAt) return { capturedAt, source: "Jetson 逐帧接收" };
        } else if (!this.timed && batch.at > 0 && pts >= batch.start && pts < batch.end) {
          return { segmentAt: batch.at, remainingMs: batch.end - pts, source: "分片估算" };
        }
      }
      return {};
    }
  }

  // Measure at the canvas draw, on the same clock as the Web header. For the
  // standard uplink, only the part AFTER this frame in its own fragment counts.
  function delay(meta) {
    const { shown, capturedAt, segmentAt, remainingMs } = meta;
    if (Number.isFinite(capturedAt) && capturedAt > 0) return shown - capturedAt;
    if (Number.isFinite(segmentAt) && segmentAt > 0 && Number.isFinite(remainingMs) && remainingMs >= 0) {
      return Math.round(shown - segmentAt + remainingMs);
    }
    return NaN;
  }

  function resolve(meta, config, origin) {
    let t, source;
    if (config.mode === "web") {
      if (!Number.isFinite(meta.delayMs)) throw Error("当前帧缺少视频延迟，请检查实时视频时间信息或选择光学校准");
      if (meta.delayMs < 0 || meta.delayMs > 10000) throw Error("当前帧视频延迟异常，请检查车端与网页时钟及视频缓冲");
      t = meta.shown - meta.delayMs;
      source = `Web 动态补偿 · ${meta.source}`;
    } else if (config.mode === "capture") {
      t = meta.capturedAt;
      source = meta.source;
      if (!Number.isFinite(t) || !source) throw Error("缺少逐帧时间，请切回 Web 动态补偿或选择光学校准");
    } else if (config.mode === "calibrated") {
      const manual = config.anchor == null;
      source = manual ? "手动延迟" : "光学对时";
      t = manual ? meta.shown - config.delay : meta.pts + config.anchor;
      const drift = meta.shown - origin.shown - (meta.pts - origin.pts);
      if (manual && Math.abs(drift) > config.error + 50) throw Error("视频延迟变化超出校准范围，请重新对时");
    } else throw Error("请选择画面对时方式");
    const age = meta.shown - t;
    if (!Number.isFinite(age) || age < -200 || age > 10000) throw Error("画面时间超前或积压，请同步车端、Vector 和网页电脑的时钟并检查视频缓冲");
    return { t, source, age: Math.round(age) };
  }
  return { Timeline, delay, resolve };
})();
