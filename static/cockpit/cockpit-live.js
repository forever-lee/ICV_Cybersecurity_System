/* Real vehicle data only enters the existing trace through this adapter. */
window.CockpitLive = (() => {
  const stamp = frame => frame.captured_at_us ?? frame.captured_at_ms * 1000;
  const key = frame => JSON.stringify([frame.capture_id || frame.source, frame.channel, frame.can_id, !!frame.is_extended_id, !!frame.test]);

  // Keep old clients/snapshot servers usable, but don't replay overlapping history as new frames.
  function merge(previous, packet) {
    const restart = Boolean(previous?.stream_id && packet.stream_id && previous.stream_id !== packet.stream_id);
    const before = restart ? null : previous;
    const cursor = before?.frame_count ?? 0;
    const incoming = packet.frames || [...(packet.history || [])].reverse();
    const delta = incoming.filter(frame => frame.sequence > cursor);
    const history = [...delta].reverse().concat(before?.history || []).slice(0, 120);
    const missed = before && delta.length ? Math.max(0, delta[0].sequence - cursor - 1) : 0;
    return { ...packet, history, delta, restart, missed: Math.max(missed, packet.missed || 0) };
  }

  // Evaluate incoming frames once, in acquisition order, independent of Trace filters and redraws.
  function observe(check, snapshot, expected, { signalFromFrame, compareCanSignal, allowTest, maxSkew }) {
    if (!snapshot) return;
    check.streaks ??= new Map();
    check.sources ??= new Map();
    if (check.streamId && snapshot.stream_id && check.streamId !== snapshot.stream_id) {
      check.streaks.clear();
      check.sources.clear();
      check.sequenceAfter = 0;
      check.latestFrame = null;
      check.liveFrames = [];
      check.matchedFrames = 0;
    }
    check.streamId = snapshot.stream_id;
    for (const frame of snapshot.delta || []) {
      if (frame.sequence <= check.sequenceAfter) continue;
      if (frame.sequence !== check.sequenceAfter + 1) {
        check.streaks.clear();
        check.matchedFrames = 0;
      }
      check.sequenceAfter = frame.sequence;
      if (frame.capture_id) {
        const prev = check.sources.get(frame.capture_id);
        if (prev != null && frame.source_sequence <= prev) continue;
        if (prev != null && frame.source_sequence !== prev + 1) {
          check.streaks.clear();
          check.matchedFrames = 0;
        }
        check.sources.set(frame.capture_id, frame.source_sequence);
      }
      if (frame.can_id !== expected.messageId || (frame.test && !allowTest)) continue;
      if (frame.is_extended_id && parseInt(expected.messageId, 16) <= 0x7ff) continue;
      const id = key(frame);
      const us = stamp(frame);
      const previous = check.streaks.get(id);
      if (previous && us <= previous.us) continue;
      if (!allowTest && (Math.abs(frame.received_at_ms - frame.captured_at_ms) > maxSkew
          || (!expected.allowExisting && frame.captured_at_ms < check.startedAt))) {
        check.streaks.delete(id);
        check.matchedFrames = 0;
        check.stale = true;
        continue;
      }
      const signal = signalFromFrame(frame, expected);
      const matches = compareCanSignal(signal, expected);
      const count = matches ? (previous?.count || 0) + 1 : 0;
      check.streaks.set(id, {us, count});
      check.latestFrame = frame;
      check.liveFrames ??= [];
      check.liveFrames.push(frame);
      if (check.liveFrames.length > 4) check.liveFrames.shift();
      check.matchedFrames = count;
      check.observed = (check.observed || 0) + 1;
      if (count >= (expected.stableFrames || 1)) break;
    }
  }

  function create(panel, trace, renderFrame, reset, vehicleId) {
    const get = name => panel.querySelector(`[data-live-${name}]`);
    const filter = get("filter");
    const pause = get("pause");
    const stop = get("stop");
    const connection = panel.querySelector("[data-flow-source-state]");
    const clock = new Intl.DateTimeFormat("zh-CN", {
      hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3,
    });
    const last = new Map();
    let active = false;
    let mode = "off";
    let target = "";
    let online = false;
    let rows = [];
    let pending = [];
    let rate = [];
    let total = 0;
    let missed = 0;
    let origin = null;
    let timer;
    let redraw = true;
    let lastCapture;
    let lastSeq;
    let stream;
    get("vehicle").textContent = vehicleId;

    const resetWindow = () => {
      rows = [];
      pending = [];
      rate = [];
      last.clear();
      total = missed = 0;
      origin = lastCapture = lastSeq = null;
      redraw = true;
    };
    const clearTrace = () => {
      trace.setFrames([], 0);
      reset();
      panel.querySelector("[data-flow-current-name]").textContent = "等待实时数据帧";
      panel.querySelector("[data-flow-signals]").textContent = target ? `等待 ${target} 目标帧` : "等待实时信号";
      panel.querySelector("[data-flow-signal-title]").textContent = target ? "最近目标报文" : "解码信号";
    };
    const matchesTarget = frame => frame.can_id === target && (!frame.is_extended_id || parseInt(target, 16) > 0x7ff);
    const displayFrame = (frame, buffer) => {
      const signalFrame = target ? buffer.findLast(matchesTarget) : frame;
      renderFrame(frame, false, signalFrame || null);
      panel.querySelector("[data-flow-signal-title]").textContent = target
        ? `最近目标报文 · ${target}${signalFrame ? " · #" + signalFrame.sequence + " · " + clock.format(signalFrame.captured_at_ms) : ""}`
        : "当前帧解码信号";
    };
    const status = () => {
      const state = mode === "paused" ? "画面已暂停" : mode === "frozen" ? "测试已冻结"
        : mode === "off" ? "本页已停止监听" : online ? "正在接收" : total ? "采集端已离线" : "等待采集端";
      connection.querySelector("span").textContent = state;
      connection.classList.toggle("online", mode === "running" && online);
      pause.textContent = mode === "running" ? "暂停显示" : "继续显示";
      pause.disabled = mode === "off";
      stop.textContent = mode === "off" ? "开始监听" : "停止监听";
      if (mode !== "running") get("rate").textContent = "0";
      panel.dataset.flowState = mode;
    };
    const paint = () => {
      clearTimeout(timer);
      timer = null;
      if (!active || !panel.isConnected) return;
      if (redraw) clearTrace();
      const batch = filter.value === "target" ? pending.filter(matchesTarget) : pending;
      trace.appendLive(batch);
      if (batch.length) displayFrame(batch.at(-1), rows);
      pending = [];
      redraw = false;
      const time = performance.now();
      rate = rate.filter(pair => time - pair.time < 1000);
      get("rate").textContent = rate.reduce((n, pair) => n + pair.count, 0).toLocaleString();
      get("total").textContent = total.toLocaleString();
      get("buffer").textContent = `缓存 ${rows.length.toLocaleString()} 帧 · 最近 6,000 帧`;
      get("missed").textContent = missed.toLocaleString();
      get("missed").classList.toggle("warning", Boolean(missed));
      const latest = rows.at(-1);
      get("time").textContent = latest ? clock.format(latest.captured_at_ms) : "—";
      get("channel").textContent = latest ? `最近通道 ${latest.channel}` : "等待通道";
      get("source").textContent = latest ? latest.source + (latest.test ? " · 模拟" : "") : "等待采集电脑上报";
      status();
      if (mode === "running" && rate.length) timer = setTimeout(paint, 120);
    };
    const repaint = () => {
      redraw = true;
      pending = rows.slice();
      paint();
    };
    const ingest = snapshot => {
      if (!active) return;
      online = snapshot.status === "online";
      if (mode === "off" || mode === "frozen") return;
      if (stream && snapshot.stream_id && stream !== snapshot.stream_id) resetWindow();
      stream = snapshot.stream_id;
      const fresh = snapshot.delta || [];
      for (const frame of fresh) {
        if (lastSeq != null && frame.sequence <= lastSeq) continue;
        const gap = lastSeq == null ? 0 : frame.sequence - lastSeq - 1;
        const sourceGap = frame.capture_id && frame.capture_id === lastCapture?.capture_id
          ? frame.source_sequence - lastCapture.source_sequence - 1 : 0;
        missed += Math.max(0, gap, sourceGap || 0);
        lastSeq = frame.sequence;
        lastCapture = frame;
        const us = stamp(frame);
        origin ??= us;
        const previous = last.get(key(frame));
        const signals = {};
        for (const [name, signal] of Object.entries(frame.signals || {})) {
          const old = previous?.signals?.[name];
          signals[name] = { ...signal, changed: !!old && (old.raw_value ?? old.value) !== (signal.raw_value ?? signal.value) };
        }
        const live = {
          ...frame, signals, live: true, offset_us: us - origin, offset_ms: (us - origin) / 1000,
          cycle_ms: frame.cycle_ms ?? (previous ? (us - stamp(previous)) / 1000 : undefined),
          message_name: (frame.test ? "[模拟] " : "") + (frame.message_name || (frame.can_id === "0x330" && !frame.is_extended_id ? "AC_330" : frame.is_fd ? "CAN FD" : "CAN")),
          dbc_source: frame.can_id === "0x330" && !frame.is_extended_id && frame.dlc >= 3 ? "座舱 0x330 映射" : Object.keys(signals).length ? "采集端信号" : "原始字节",
        };
        last.set(key(frame), live);
        if (last.size > 6000) last.delete(last.keys().next().value);
        rows.push(live);
        pending.push(live);
        total++;
      }
      if (rows.length > 6000) rows.splice(0, rows.length - 6000);
      if (pending.length > 6000) {
        pending = rows.slice();
        redraw = true;
      }
      if (fresh.length) rate.push({time: performance.now(), count: fresh.length});
      if (rate.length > 500) rate = rate.slice(-500);
      if (mode === "running" && !timer) timer = setTimeout(paint, 65);
    };
    const start = () => {
      resetWindow();
      mode = "running";
      paint();
    };
    const freeze = phase => {
      if (!active || mode === "off") return;
      if (mode === "running" || phase === "frozen") paint();
      clearTimeout(timer);
      timer = null;
      mode = phase;
      status();
    };
    filter.addEventListener("change", () => {
      repaint();
    });
    pause.addEventListener("click", () => {
      if (mode === "running") freeze("paused");
      else if (mode === "paused") { mode = "running"; paint(); }
      else start();
    });
    stop.addEventListener("click", () => {
      if (mode === "off") start();
      else freeze("off");
    });
    get("clear").addEventListener("click", () => { resetWindow(); paint(); });
    return {
      get active() { return active; },
      setActive(enabled, snapshot) {
        active = enabled;
        clearTimeout(timer);
        timer = null;
        panel.classList.toggle("is-live", enabled);
        panel.querySelector(".cockpit-live-tools").hidden = !enabled;
        panel.querySelector(".cockpit-live-stats").hidden = !enabled;
        panel.querySelector("[data-flow-title]").textContent = enabled ? "功能报文流 · 实车实时" : "功能报文流 · 实车 BLF 回放";
        if (enabled) {
          online = snapshot?.status === "online";
          start();
          if (online) ingest({ ...snapshot, delta: [...(snapshot.history || [])].reverse() });
        } else {
          mode = "off";
          panel.querySelector("[data-flow-signal-title]").textContent = "解码信号";
          resetWindow();
        }
      },
      setTarget(name, id) {
        const previous = target;
        target = id || "";
        get("target").textContent = target ? `${name} · ${target}` : "当前功能暂无 CAN 映射";
        filter.options[1].disabled = !target;
        if (active && previous !== target) {
          if (!target) filter.value = "all";
          repaint();
        }
      },
      ingest,
      start,
      finish: () => freeze("frozen"),
    };
  }
  return { create, merge, observe };
})();
