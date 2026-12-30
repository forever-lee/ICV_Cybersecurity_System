/* Web display time and the delay of that frame are sampled together. */
window.CockpitCalibration = (() => {
  function offset(displayMs, text) {
    if (!/^[0-5]?\d\.\d{3}$/.test(text)) throw Error("按画面输入秒和三位毫秒，例如 08.052");
    const lag = Math.round((displayMs - Number(text) * 1000 + 60000) % 60000);
    if (lag > 10000) throw Error("差值超过 10 秒，请核对时钟、输入值和视频延迟");
    return lag;
  }
  const median = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];

  function create(panel) {
    panel.innerHTML = `
      <label class="ce-enable"><input type="checkbox" data-ce-enable checked> 按开关变化自动判定</label>
      <div data-ce-options>
        <label class="ce-mode">画面对时<select data-ce-mode>
          <option value="web">Web 动态延迟补偿</option>
          <option value="capture">仅用车端逐帧时间</option>
          <option value="calibrated">光学校准 / 手动延迟</option>
        </select></label>
        <p data-ce-source>等待实时画面时间</p>
        <div class="ce-fields">
          <label hidden>视频延迟 ms<input data-ce-delay type="number" min="0" max="10000" placeholder="待校准"></label>
          <label>误差 ± ms<input data-ce-error type="number" min="0" max="3000" placeholder="待估计"></label>
          <label>Vector 通道<input data-ce-channel type="number" min="0" max="255" value="0"></label>
          <label>允许提前 ms<input data-ce-early type="number" min="0" max="5000" value="1500"></label>
          <label>允许滞后 ms<input data-ce-late type="number" min="0" max="5000" value="1500"></label>
          <label>等操作 s<input data-ce-wait type="number" min="5" max="90" value="20"></label>
        </div>
        <div class="ce-buttons" data-ce-optical hidden>
          <a href="/static/cockpit/cockpit-clock.html" target="_blank" rel="noopener">打开对时时钟 ↗</a>
          <button type="button" data-ce-freeze>截帧校准</button>
          <button type="button" data-ce-reset>重置对时</button>
        </div>
        <p data-ce-info>在 Vector 电脑打开时钟，让摄像头拍到数字。截帧读数至少 3 次，或填写实测延迟与误差。通道按采集程序填写。</p>
      </div>
      <p data-ce-progress role="status"></p>
      <details data-ce-records hidden>
        <summary>本页自动测试记录 · <span data-ce-count></span> 条</summary>
        <p>刷新或更换车辆后清空。可粘贴到 Excel，时间戳单位为毫秒。</p>
        <textarea readonly aria-label="本页自动测试记录" rows="4" wrap="off" data-ce-log></textarea>
        <button type="button" data-ce-copy>复制记录</button>
      </details>
      <dialog>
        <strong>读出定格画面里的 Vector 时钟</strong>
        <canvas></canvas>
        <div class="ce-buttons"><input data-ce-clock placeholder="秒.毫秒" aria-label="画面中的秒和毫秒" maxlength="6" inputmode="decimal">
          <button type="button" data-ce-add>加入样本</button>
          <button type="button" data-ce-close>取消</button>
        </div>
        <p data-ce-message></p>
      </dialog>`;
    const get = key => panel.querySelector(`[data-ce-${key}]`);
    const dialog = panel.querySelector("dialog");
    const canvas = panel.querySelector("canvas");
    const original = get("info").textContent;
    const samples = [];
    let pending, frame, stale;
    const rows = [["车辆", "功能", "目标", "开始时间", "对时方式", "新态首帧延迟", "误差", "提前", "滞后",
      "通道", "信号", "目标Raw", "A旧态", "B新态", "C首次置位", "比对帧", "Δt下限", "Δt上限",
      "首次置位数据", "图像", "CAN", "联合结果", "说明", "Web新态首帧时间", "C减B毫秒"].join("\t")];
    function record(vehicle, action, check, comparison, verdict) {
      const { config, range } = check;
      const clean = value => {
        if (typeof value !== "string") return value;
        const text = value.replace(/[\t\r\n]/g, " ");
        return /^\s*[=+@-]/.test(text) ? "'" + text : text;
      };
      rows.push([vehicle, action.feature_name, action.state, check.started, check.clockSource || "无有效画面时间",
        check.frameAge, config.error, config.early, config.late, config.channel, action.can.signalName,
        action.can.expectedRaw, ...[check.a, check.b, check.c, check.shotAt].map(v => v == null ? "" : Math.round(v)),
        range && Math.floor(range[0]), range && Math.ceil(range[1]), check.c ? check.latestFrame.data_hex : "",
        comparison.result?.status || "INVALID", check.state.toUpperCase(), verdict.toUpperCase(),
        [...new Set([check.reason, comparison.message || comparison.result?.switch_check?.detail])].filter(Boolean).join(" / "),
        check.webAt, check.c != null && check.b != null ? Math.round(check.c - check.b) : ""
      ].map(clean).join("\t"));
      get("records").hidden = false;
      get("count").textContent = rows.length - 1;
      get("log").value = rows.join("\n");
      get("copy").textContent = "复制记录";
    }
    get("copy").onclick = async () => {
      try {
        await navigator.clipboard.writeText(get("log").value);
        get("copy").textContent = "已复制";
      } catch {
        get("log").focus();
        get("log").select();
        get("copy").textContent = "已选中，请按 Ctrl+C";
      }
    };
    function reset() {
      samples.length = 0;
      clearTimeout(pending);
      pending = null;
      get("delay").value = get("error").value = "";
      get("info").textContent = original;
      dialog.close();
    }
    get("delay").oninput = () => {
      samples.length = 0;
      get("info").textContent = "手动补偿 · 请填写当前链路实测误差，视频缓冲变化后需重新校准。";
    };
    get("enable").onchange = () => {
      get("options").hidden = !get("enable").checked;
      get("progress").textContent = get("enable").checked ? "" : "手动模式 · 需要另行采集图片，不校验两路对时。";
    };
    get("reset").onclick = reset;
    get("mode").onchange = () => {
      reset();
      const mode = get("mode").value;
      get("optical").hidden = get("delay").parentElement.hidden = mode !== "calibrated";
      if (mode === "calibrated") return;
      get("error").value = mode === "capture" ? 200 : 400;
      get("info").textContent = mode === "capture"
        ? "请同步车端、Vector 和网页电脑时钟。逐帧时间无需再减显示延迟，误差请按实测调整。"
        : "按 Web 新态首帧时间减去当帧延迟，再匹配 Vector 报文。请同步车端、网页和 Vector 电脑时钟。";
    };
    get("mode").onchange();
    get("freeze").onclick = () => {
      get("info").textContent = "等待下一帧实时画面…";
      clearTimeout(pending);
      pending = setTimeout(() => {
        pending = null;
        get("info").textContent = "未收到新画面，请检查实时摄像头。";
      }, 4000);
    };
    get("close").onclick = () => dialog.close();
    get("clock").onkeydown = e => { if (e.key === "Enter") get("add").click(); };
    get("add").onclick = () => {
      try {
        const lag = offset(frame.shown, get("clock").value.trim());
        const anchor = frame.shown - lag - frame.pts;
        samples.push({ lag, anchor, stream: frame.stream });
        const center = median(samples.map(s => s.anchor));
        const uncertainty = Math.ceil(Math.max(...samples.map(s => Math.abs(s.anchor - center))) + 50);
        get("delay").value = median(samples.map(s => s.lag));
        get("error").value = uncertainty;
        get("info").textContent = `已采 ${samples.length} 次 · 最近延迟 ${lag} ms。误差暂按最大时间偏差加 50 ms 估计，可按实测调大。${samples.length < 3 ? "请继续截帧。" : "已按视频时间轴对时。"}`;
        dialog.close();
      } catch (e) { get("message").textContent = e.message; }
    };
    function onFrame(source, meta) {
      const mode = get("mode").value;
      const valid = Number.isFinite(meta.delayMs) && meta.delayMs >= 0 && meta.delayMs <= 10000;
      const mismatch = mode === "capture" && !meta.capturedAt;
      const line = get("source");
      const text = mismatch ? "缺少逐帧时间，请选择 Web 动态延迟补偿"
        : valid ? `当前延迟 ${meta.delayMs} ms · ${meta.source}`
        : "无法确定当前延迟，请检查视频和时钟";
      if (line.textContent !== text) line.textContent = text;
      line.hidden = mode === "calibrated";
      line.classList.toggle("ce-warning", mismatch || !valid);
      clearTimeout(stale);
      stale = setTimeout(() => {
        line.textContent = "等待新画面测量延迟";
        line.classList.add("ce-warning");
      }, 3500);
      if (samples.length && samples[0].stream !== meta.stream) {
        reset();
        get("info").textContent = "视频流已重连，请重新对时。";
      }
      if (!pending) return;
      clearTimeout(pending);
      pending = null;
      frame = meta;
      canvas.width = meta.width;
      canvas.height = meta.height;
      canvas.getContext("2d").drawImage(source, 0, 0);
      get("clock").value = get("message").textContent = "";
      get("info").textContent = samples.length ? `已采 ${samples.length} 次` : original;
      dialog.showModal();
      get("clock").focus();
    }
    function options() {
      if (pending || dialog.open) throw Error("请先完成截帧校准");
      if (samples.length && samples.length < 3) throw Error("请至少采集 3 次对时样本，或重置后手动填写");
      const config = { mode: get("mode").value };
      for (const name of ["delay", "error", "channel", "early", "late", "wait"]) {
        if (name === "delay" && config.mode !== "calibrated") continue;
        const input = get(name);
        if (input.value === "" || !input.validity.valid) {
          input.focus();
          throw Error(`请填写${input.parentElement.textContent}（${input.min}–${input.max}）`);
        }
        config[name] = input.valueAsNumber;
      }
      if (samples.length) {
        config.anchor = median(samples.map(s => s.anchor));
        if (samples.some(s => Math.abs(s.anchor - config.anchor) > config.error)) throw Error("误差小于实测偏差，请重新校准或增大误差");
      }
      return config;
    }
    return {
      get enabled() { return get("enable").checked; }, options, onFrame, record,
      show(visible) { panel.hidden = !visible; },
      progress(text) { if (get("progress").textContent !== text) get("progress").textContent = text; },
      lock(value) { get("options").inert = value; get("enable").disabled = value; },
    };
  }
  return { create, offset };
})();
