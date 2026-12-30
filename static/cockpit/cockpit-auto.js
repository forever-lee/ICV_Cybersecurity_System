/* One armed step owns its own video timestamps and CAN buffer. The browser
   sends only the two evidence pictures to the existing switch comparator. */
window.CockpitAuto = (() => {
  const { CanWindow, Vision, invalid, time, raw, maxCycle } = window.CockpitEvent;
  function start({ action, config, compare, progress, current }) {
    const bus = new CanWindow(action.can, String(config.channel));
    const eyes = new Vision(action.state);
    const controller = new AbortController();
    const target = action.state === "ON" ? "开启" : "关闭";
    const old = action.state === "ON" ? "关闭" : "开启";
    const started = Date.now();
    const stableClock = started - performance.now();
    let end, ended = false, busy = false, origin, tracker, lastPts, lastSeen;
    let clockSource, frameAge, previousTime;
    let ready, deadline, shot, shotAt, reason, initial, gap = false, canNote = "";
    const done = new Promise(resolve => { end = resolve; });
    const since = () => ready - config.error;
    const jpeg = el => el.toDataURL("image/jpeg", .93);
    const copy = (source, meta) => {
      const el = document.createElement("canvas");
      el.width = meta.width;
      el.height = meta.height;
      el.getContext("2d", { alpha: false }).drawImage(source, 0, 0);
      return el;
    };
    const edge = () => ready && bus.frames[bus.edges(since())[0]];
    // The confirmation frame can arrive with a different delay. Retain the
    // first target frame's display time and delay for the verdict and export.
    const details = () => ({
      auto: true, config, clockSource, started, ready, a: eyes.a, b: eyes.b, shotAt, initial,
      webAt: eyes.webAt, frameAge: eyes.webAt == null ? null : Math.round(eyes.webAt - eyes.b),
      estimated: config.mode === "web" && origin?.segmentAt != null,
    });
    const finish = (check, comparison) => {
      if (ended) return;
      ended = true;
      clearInterval(timer);
      controller.abort();
      end({ check: { liveFrames: [], ...details(), ...check }, comparison, shot });
    };
    function stop(message = "已取消，本轮不计入通过或失败") {
      const c = edge();
      finish({ ...invalid(message), c: c && time(c), latestFrame: c, liveFrames: bus.frames.slice(-4) },
        { state: "error", message });
    }

    async function locate(source, meta) {
      busy = true;
      progress("正在核对功能行和初始状态，请先不要按开关");
      const picture = copy(source, meta);
      try {
        const result = await compare(jpeg(picture), true, controller.signal);
        if (ended) return;
        const sw = result.switch_check;
        if (!sw?.actual) return stop(sw?.detail || "无法定位，请让完整空调设置页清晰可见");
        if (!sw.tracking) return stop("没有有效的开关坐标，请检查服务版本、取景和画面清晰度");
        if (sw.actual === action.state) return stop(`开关已经${target}。请先切到${old}，待画面稳定后重新开始`);
        if (sw.tracking.width !== picture.width || sw.tracking.height !== picture.height) return stop("定位分辨率不一致，请重新取景");
        tracker = window.CockpitTracker.create(picture, sw.tracking);
        if (tracker(picture) !== sw.actual) return stop("初始开关识别不稳定，请调整镜头或反光");
        initial = sw.actual;
        busy = false;
        progress("已定位，等待稳定的初始画面与 0x330");
      } catch (e) { stop(e.message); }
    }

    async function judge() {
      if (busy || ended) return;
      busy = true;
      const check = bus.evaluate(eyes, config, since());
      progress("已截取稳定画面，正在与 Expected 比对…");
      try {
        const result = await compare(shot, false, controller.signal);
        if (!result.switch_check?.actual && result.status === "FAIL") {
          result.status = "INVALID";
          result.passed = false;
          result.switch_check.detail = "稳定帧开关无法可靠识别，可能有遮挡或反光，请重试";
        }
        finish(check, { state: "complete", result });
      } catch (e) { finish(check, { state: "error", message: e.message }); }
    }

    function tick() {
      if (ended) return;
      const now = Date.now();
      if (!current() || document.hidden) return stop("页面或车辆已切换，本轮已取消");
      if (Math.abs(now - performance.now() - stableClock) > 100) return stop("电脑时钟发生跳变，请重新对时");
      if (busy) return;
      if (shot) {
        // Wait for the full capture window plus the next cycle. Network grace
        // only delays finalization, and never widens the acceptance interval.
        const high = eyes.b + config.late + config.error + 200;
        if (!eyes.b || bus.latest >= high || now > high + 5000) void judge();
        return;
      }
      if (now - (lastSeen || started) > 4500) return stop("未收到连续实时视频，请检查摄像头、网络及页面可见性");
      if (!tracker) return;
      if (!ready && now - started > 25000) return stop(reason || "初始状态不稳定，请重新取景");
      if (!ready) return;
      const c = edge();
      const lag = Math.max(0, frameAge ?? 0);
      if (c && now > time(c) + lag + config.early + config.error + 5000) {
        return stop("CAN 已变化，视频中没有可判定的清晰画面，请检查遮挡与对时");
      }
      if (!c && now > deadline + lag + config.error + 1500) {
        return stop(gap ? "操作未确认，开关被遮挡或画面不稳定，请重试" : "未观测到有效切换，请确认点到目标开关后重试");
      }
    }

    function read(source, meta) {
      if (ended || shot) return;
      if (origin && (meta.stream !== origin.stream || meta.width !== origin.width || meta.height !== origin.height)) {
        return stop("视频流或分辨率发生变化，请重新校准");
      }
      origin ??= meta;
      if (meta.pts === lastPts) return;
      if (meta.pts < lastPts) return stop("视频时间轴回退，请重新校准");
      lastSeen = Date.now();
      lastPts = meta.pts;
      const { t, source: clock, age } = window.CockpitTime.resolve(meta, config, origin);
      if (clockSource && clockSource !== clock) return stop("画面时间来源发生变化，请重新开始");
      if (t < previousTime) return stop("画面时间回退，请检查车端时钟、视频帧顺序或改用光学对时");
      if (t === previousTime) return;
      previousTime = t;
      clockSource = clock;
      frameAge = age;
      if (busy) return;
      if (!tracker) { void locate(source, meta).catch(e => stop(e.message)); return; }

      const value = tracker(source);
      const status = eyes.add(t, value, meta.shown);
      const now = Date.now();
      if (!ready) {
        if (status === "new" || status === "already") return stop("操作发生在就绪前，请恢复初始状态后重试");
        if (status !== "old") return;
        const pair = bus.frames.slice(-2);
        const present = pair.length === 2 && time(pair[1]) - time(pair[0]) <= maxCycle && now - bus.latest < 5000;
        const opposite = present && pair.every(f => raw(f, action.can) === 3 - action.can.expectedRaw);
        reason = present ? `画面为${old}，请核对报文初值是否也为${old}` :
          bus.hint || `未收到 CH ${config.channel} 的连续 Vector XL 0x330，请检查采集端`;
        // Keep the image check available if CAN is offline. Never use an
        // already-set field alone as evidence for a new operation.
        if (!opposite && now - started < 4500) { progress(reason); return; }
        if (opposite && now - time(bus.frames[0]) < config.early + config.error + 250) {
          progress("正在收集变化前的 0x330，请暂缓操作");
          return;
        }
        canNote = opposite ? "" : " · CAN 初值未确认";
        ready = now;
        deadline = ready + config.wait * 1000;
        progress(`已就绪 · 请${target}“${action.feature_name}”${opposite ? "" : "（CAN 初值未确认）"}`);
        return;
      }
      if (status === "new") {
        if (eyes.b < since()) return stop("变化早于就绪时刻，请检查延迟或等待就绪后操作");
        if (eyes.b > deadline + config.error) return stop("操作超过等待时间，请重新开始");
        shot = jpeg(copy(source, meta));
        shotAt = t;
        progress("已确认开关变化，正在核对前后 0x330…");
        tick();
        return;
      }
      if (!value) {
        gap = true;
        progress("暂时看不清开关，等待手指移开和画面稳定…");
        return;
      }
      const c = edge();
      if (c && status === "old" && t > time(c) + Math.max(1000, config.early) + config.error) {
        // An independent CAN edge can expose a stuck display. Three fresh,
        // readable old frames are required before submitting a negative image.
        if (eyes.history.at(-3).t > time(c) + config.early + config.error) {
          shot = jpeg(copy(source, meta));
          shotAt = t;
          void judge();
        }
        return;
      }
      if (c) progress("已确认 0x330 变化，等待对应画面，请勿再次操作");
      else if (status === "old") {
        const seconds = Math.ceil((deadline - now) / 1000);
        progress(seconds > 0 ? `已就绪 · 请${target}“${action.feature_name}” · 剩余 ${seconds} s${canNote}` : "正在等候延迟到达的画面…");
      }
    }
    const timer = setInterval(tick, 100);
    progress("等待实时摄像头，暂时不要操作");
    return {
      done, stop,
      frame(source, meta) {
        try { read(source, meta); }
        catch (e) { stop("读取开关失败 · " + e.message); }
      },
      ingest(snapshot) { if (!ended) bus.ingest(snapshot, Date.now()); },
    };
  }
  return { start };
})();
