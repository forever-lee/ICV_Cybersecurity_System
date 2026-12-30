/* EV460 live evidence. All event times are milliseconds on the Vector PC clock. */
window.CockpitEvent = (() => {
  const masks = { unlock_active_ventilation: 3, unlock_window_ventilation: 12, ac_self_drying: 48 };
  const maxCycle = 180; // Local 5/13 recording: 100 ms. Never bridge a missing period.
  const time = frame => frame.captured_at_us / 1000;
  const raw = (frame, rule) => (parseInt(frame.data_hex.split(" ")[2], 16) & rule.mask) >>> rule.shift;
  const invalid = reason => ({ state: "invalid", reason });
  const isSwitch = action => !!action && Object.hasOwn(masks, action.feature_code) && ["ON", "OFF"].includes(action.state);
  function validate(action) {
    const r = action?.can;
    if (!isSwitch(action) || !action.expected || !action.switch_region || r?.messageId !== "0x330" ||
        r.byteIndex !== 2 || r.mask !== masks[action.feature_code] || ![0, 2, 4].includes(r.shift) || r.mask !== (3 << r.shift) ||
        r.expectedRaw !== (action.state === "ON" ? 2 : 1) || r.stableFrames !== 2) {
      throw Error("当前基线缺少开关标注或 0x330 字段定义不一致，请核对后重新生成");
    }
  }

  // Preserve the two bounds of the change, even if a finger covers the switch.
  // A frame with an unreadable label or ambiguous colors breaks the streak.
  class Vision {
    constructor(target) {
      this.target = target;
      this.history = [];
      this.count = 0;
    }
    add(t, value, shown) {
      const last = this.history.at(-1);
      if (last && t <= last.t) return;
      this.history.push({ t, value, shown });
      while (this.history[0].t < t - 30000) this.history.shift();
      this.count = value ? (last?.value === value && t - last.t <= 250 ? this.count + 1 : 1) : 0;
      if (this.count < 3) return;
      if (value !== this.target) {
        this.a = t;
        return "old";
      }
      if (this.a == null) return "already";
      if (this.b == null) {
        const first = this.history.at(-3);
        this.b = first.t;
        this.webAt = first.shown;
      }
      return "new";
    }
  }

  class CanWindow {
    constructor(rule, channel) {
      this.rule = rule;
      this.channel = channel;
      this.frames = [];
    }
    ingest(snapshot, now) {
      if (snapshot.restart || (this.stream && snapshot.stream_id && this.stream !== snapshot.stream_id)) {
        this.problem = "CAN 服务已重启，请重新测试";
      }
      this.stream = snapshot.stream_id || this.stream;
      for (const f of snapshot.delta || []) {
        if (f.can_id !== "0x330" || f.is_extended_id || f.is_fd || f.test || f.is_rx !== true ||
            f.source !== "Vector XL" || String(f.channel) !== this.channel || !f.capture_id ||
            !Number.isSafeInteger(f.source_sequence) || !Number.isSafeInteger(f.captured_at_us)) continue;
        const t = time(f);
        if (t < now - 5000 || t > now + 200) {
          this.hint = "Vector 时间偏差过大或报文积压，请同步两台电脑时钟";
          continue;
        }
        const prev = this.frames.at(-1);
        if (prev) {
          if (prev.capture_id !== f.capture_id) {
            this.problem = "Vector 采集会话变化，不能跨会话配对";
            continue;
          }
          if (f.source_sequence <= prev.source_sequence || t <= time(prev)) continue;
        }
        if (f.dlc !== 8 || !/^(?:[0-9A-F]{2} ){7}[0-9A-F]{2}$/i.test(f.data_hex) ||
            !["valid", "good"].includes(String(f.signals?.[this.rule.signalName]?.quality || "valid").toLowerCase())) {
          this.problem = "0x330 长度、数据或信号质量无效";
          continue;
        }
        this.frames.push(f);
        while (this.frames.length > 1000 || time(this.frames[0]) < t - 30000) this.frames.shift();
      }
    }
    // Require stable old and stable new. C is the FIRST new sample, never the confirmation.
    edges(since) {
      const changes = [];
      const r = this.rule;
      for (let i = 2; i + 1 < this.frames.length; i++) {
        const [p, q, c, d] = this.frames.slice(i - 2, i + 2);
        if (time(c) < since || time(q) - time(p) > maxCycle || time(c) - time(q) > maxCycle ||
            time(d) - time(c) > maxCycle) continue;
        if (raw(p, r) === 3 - r.expectedRaw && raw(q, r) === raw(p, r) &&
            raw(c, r) === r.expectedRaw && raw(d, r) === r.expectedRaw) changes.push(i);
      }
      return changes;
    }
    get latest() {
      return this.frames.length ? time(this.frames.at(-1)) : -Infinity;
    }
    evaluate({ a, b }, { early, late, error }, since) {
      const start = a - early - error;
      const end = b + late + error;
      const list = this.frames;
      const events = this.edges(since);
      const index = events[0];
      const edge = list[index];
      const evidence = {
        latestFrame: edge || list.at(-1),
        liveFrames: edge ? list.slice(index - 2, index + 2) : list.slice(-4),
        c: edge ? time(edge) : null,
      };
      const finish = (state, reason) => ({ ...evidence, state, reason });
      if (this.problem) return finish("invalid", this.problem);
      if (events.length > 1) return finish("invalid", "同一轮出现多次置位，请单次操作后重测");
      if (a == null || b == null) {
        return finish("invalid", edge ? "已确认 CAN 变化，未观测到画面变化，无法核对时间" : this.hint || "没有可配对的开关变化");
      }
      if (!list.length) return finish("invalid", this.hint || `未收到 CH ${this.channel} 的 Vector XL 实车 0x330，请检查通道和采集端`);
      if (time(list[0]) > start || this.latest < end + maxCycle) {
        return finish("invalid", "0x330 未覆盖完整判定窗及确认帧，请检查延迟、掉线或过早操作");
      }
      if (list.some((f, i) => i && time(f) >= start && time(list[i - 1]) <= end + maxCycle &&
          time(f) - time(list[i - 1]) > maxCycle)) {
        return finish("invalid", "判定窗内 0x330 周期中断，无法确定首次置位时间");
      }
      const inside = list.filter(f => time(f) >= start && time(f) <= end);
      if (!inside.length) return finish("invalid", "判定窗内没有采样点，请核对窗口宽度");
      if (!edge) {
        const values = inside.map(f => raw(f, this.rule));
        if (values.every(v => v === this.rule.expectedRaw)) return finish("invalid", "报文已在目标值，缺少本次操作前的反向状态");
        if (values.some(v => v !== 1 && v !== 2)) return finish("invalid", "目标字段含未定义的 Raw 值，请检查通信矩阵");
        return finish("fail", `0x330 窗内 Raw ${[...new Set(values)].join("/")}，未出现从 ${3 - this.rule.expectedRaw} 到 ${this.rule.expectedRaw} 的连续两帧有效置位`);
      }
      const lower = time(edge) - b - error;
      const upper = time(edge) - a + error;
      evidence.range = [lower, upper];
      const note = `Raw ${3 - this.rule.expectedRaw} → ${this.rule.expectedRaw}，连续 2 帧 · Δt [${Math.floor(lower)}, ${Math.ceil(upper)}] ms`;
      if (upper < -early || lower > late) return finish("fail", note + "，置位时间超窗");
      if (lower < -early || upper > late) return finish("invalid", note + "，跨越窗口边界，请缩短遮挡或重新对时");
      return finish("pass", note + "，完整落在判定窗内");
    }
  }

  return { CanWindow, Vision, validate, isSwitch, invalid, time, raw, maxCycle };
})();
