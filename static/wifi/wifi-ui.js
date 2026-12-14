(() => {
  "use strict";
  window.VShieldWifiUi = { create({ state, $, renderHistory, formatFrameTime, formatEstimatedLatency, toast, scheduleReconnect }) {
  function updateWifi(wifi) {
    wifi = wifiDisplaySnapshot(wifi || {});
    updateWifiControl(wifi.control || {});
    const latest = wifi.latest_charge;
    const paused = wifi.control?.last_confirmed_state === "paused";
    const online = wifiBrowserConnected() && (wifi.control?.state_fresh || (wifi.status === "online" && latest));
    const status = $("wifiStatus");
    status.classList.toggle("online", Boolean(online));
    status.classList.toggle("offline", !online);
    status.querySelector("span").textContent = paused ? "充电已暂停" : online ? "数据在线" : latest ? "等待新数据" : "等待数据";
    $("wifiPacketCount").textContent = Number(wifi.charge_count || 0).toLocaleString();
    const control = wifi.control || {};
    $("wifiTxCount").textContent = `${Number(control.tx_count || 0).toLocaleString()} / ${Number(control.rx_count || 0).toLocaleString()}`;
    $("wifiHistory").innerHTML = renderHistory(wifi.charge_history, "WIFI-UDP", "等待充电报文…", true);
    $("wifiControlHistory").innerHTML = renderHistory(control.history, "WIFI-CTRL", "等待控制报文…", true);
    updateWifiIds(wifi.ids || {});
    updateChargingSimulation(wifi);
    if (!latest) {
      $("wifiText").textContent = "尚未收到 WiFi 数据"; $("wifiHex").textContent = "—"; $("wifiSeq").textContent = "—"; $("wifiState").textContent = "—"; $("wifiTime").textContent = "—"; $("wifiLatency").textContent = "—";
      return;
    }
    const charge = latest.parsed_charge || parseChargingPacket(latest.text || "");
    $("wifiText").textContent = latest.text || "（空报文）";
    $("wifiHex").textContent = latest.hex || "—";
    $("wifiSeq").textContent = charge.sequence === null ? "—" : String(charge.sequence).padStart(4, "0");
    $("wifiState").textContent = charge.state || "—";
    $("wifiTime").textContent = formatFrameTime(latest.received_at_ms);
    $("wifiLatency").textContent = formatEstimatedLatency(latest.e2e_latency_ms);
  }

  function wifiDisplaySnapshot(wifi) {
    if (!state.wifiClearBeforeMs) return wifi;
    const isNew = (record) => Number(record && record.received_at_ms || 0) > state.wifiClearBeforeMs;
    const history = (wifi.history || []).filter(isNew);
    const latest = isNew(wifi.latest) ? wifi.latest : null;
    const rawIds = wifi.ids || {};
    const latestAlert = rawIds.latest_alert && Number(rawIds.latest_alert.detected_at_ms || 0) > state.wifiClearBeforeMs
      ? rawIds.latest_alert : null;
    return {
      ...wifi,
      status: latest ? wifi.status : "offline",
      packet_count: Math.max(0, Number(wifi.packet_count || 0) - state.wifiClearBaseCount),
      charge_count: Math.max(0, Number(wifi.charge_count || 0) - (state.wifiClearBaseCharge || 0)),
      latest_charge: isNew(wifi.latest_charge) ? wifi.latest_charge : null,
      charge_history: (wifi.charge_history || []).filter(isNew),
      latest,
      history,
      ids: {
        ...rawIds,
        status: latestAlert ? "alert" : "normal",
        alert_count: Math.max(0, Number(rawIds.alert_count || 0) - state.wifiClearBaseAlertCount),
        latest_alert: latestAlert,
      },
    };
  }

  function wifiBrowserConnected() {
    return Boolean(state.wifiMetricsAt && Date.now() - state.wifiMetricsAt < 10000);
  }

  setInterval(() => {
    const lastActivity = state.wifiMetricsAt || state.wifiConnectAt;
    if (lastActivity && Date.now() - lastActivity >= 10000) {
      state.wifiMetricsAt = 0;
      state.wifiConnectAt = 0;
      updateWifi(state.latestMetrics.wifi || {});
      state.metricsSocket?.close();
      scheduleReconnect();
    }
  }, 1000);

  function updateWifiControl(control) {
    const label = $("wifiControlStatus");
    const pause = $("wifiPauseButton");
    const resume = $("wifiResumeButton");
    if (!label || !pause || !resume) return;
    const browserOnline = wifiBrowserConnected();
    const online = browserOnline && control.agent_status === "online";
    const submitting = state.wifiSubmission?.vehicleId === state.vehicleId ? state.wifiSubmission.command : null;
    const pending = Boolean(submitting || control.pending);
    const names = {pause:"暂停充电", resume:"恢复充电", soc:"SOC 突变", flood:"流量模拟", stop:"停止攻击"};
    const confirmed = control.last_confirmed_state;
    const current = confirmed === "paused" ? "充电已暂停" : confirmed === "running" ? "允许充电" : "等待状态确认";
    label.textContent = confirmed && confirmed !== "unknown" && (!online || !control.state_fresh) ? `最后确认：${current}` : current;
    $("wifiControlLink").textContent = !browserOnline ? "页面与云端连接中断，等待重连" :
      !online ? "控制连接中断，等待接收端重连" : control.state_fresh ? "控制连接在线" : "接收端在线，等待发送端回复";
    $("wifiControlOperation").textContent = pending ? `正在处理${names[submitting || control.pending?.command] || "操作"}…` :
      ["expired", "stale"].includes(control.status) ? "上次操作未确认，可以重试" : "";
    label.dataset.status = pending ? "pending" : control.status || "idle";
    pause.disabled = resume.disabled = !online || pending;
    $("wifiAttackStart").disabled = !online || pending || control.state !== "running" || !["none"].includes(control.mode);
    $("wifiAttackStop").disabled = !online || pending;
    $("wifiAttackStatus").textContent = control.mode === "soc" ? "SOC 突变待执行" : control.mode === "flood" ? "DDoS 流量模拟已启用" : control.mode === "unknown" ? "等待状态确认" : "未启用攻击";
  }

  async function sendWifiControl(command) {
    const control = state.latestMetrics.wifi?.control || {};
    const vehicleId = state.vehicleId;
    if (!wifiBrowserConnected() || control.agent_status !== "online" || control.pending
        || state.wifiSubmission?.vehicleId === vehicleId) return;
    const submission = {vehicleId, command};
    state.wifiSubmission = submission;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    updateWifiControl(control);
    try {
      const response = await fetch(`/api/vehicles/${encodeURIComponent(vehicleId)}/wifi/control`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ command }), signal: controller.signal,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
      if (state.vehicleId !== vehicleId) return;
      const current = state.latestMetrics.wifi?.control || {};
      const order = data.control.pending?.order || 0;
      if (Math.max(current.last_ack?.order || 0, current.pending?.order || 0) < order) {
        state.latestMetrics.wifi = { ...(state.latestMetrics.wifi || {}), control: data.control };
      }
      toast("操作已提交，正在处理");
    } catch (error) {
      if (state.vehicleId === vehicleId) {
        toast(error.name === "AbortError" ? "提交未确认，请查看操作状态" : `WiFi 控制失败：${error.message}`);
      }
    } finally {
      clearTimeout(timer);
      if (state.wifiSubmission === submission) state.wifiSubmission = null;
      updateWifiControl(state.latestMetrics.wifi?.control || {});
    }
  }

  $("wifiPauseButton")?.addEventListener("click", () => sendWifiControl("pause"));
  $("wifiResumeButton")?.addEventListener("click", () => sendWifiControl("resume"));
  $("wifiAttackStart")?.addEventListener("click", () => sendWifiControl(document.querySelector('input[name="wifiAttack"]:checked').value));
  $("wifiAttackStop")?.addEventListener("click", () => sendWifiControl("stop"));

  function updateWifiIds(ids) {
    const container = $("wifiIdsAlert");
    if (!container) return;
    const alert = ids && ids.latest_alert;
    const rateAlert = alert?.rule === "WIFI_RATE";
    $("wifiIdsBaselineLabel").textContent = rateAlert ? "告警阈值" : "正常基线";
    $("wifiIdsObservedLabel").textContent = rateAlert ? "接收速率" : "异常数值";
    $("wifiIdsDeltaLabel").textContent = rateAlert ? "检测窗口" : "变化幅度";
    container.classList.toggle("idle", !alert);
    const icon = $("wifiIdsAlertIcon");
    if (!alert) {
      icon.textContent = "✓";
      $("wifiIdsAlertTitle").textContent = "当前未发现异常";
      $("wifiIdsAlertHint").textContent = "持续检测 SOC 变化与充电报文接收速率。";
      $("wifiIdsSequence").textContent = "----";
      $("wifiIdsBaseline").textContent = "--%";
      $("wifiIdsObserved").textContent = "--%";
      $("wifiIdsDelta").textContent = "--%";
      $("wifiIdsTime").textContent = "--:--:--";
      $("wifiIdsCount").textContent = String(Number(ids.alert_count || 0));
      return;
    }
    icon.textContent = "!";
    const delta = Number(alert.delta_soc);
    $("wifiIdsAlertTitle").textContent = alert.title || "SOC 数据突变攻击";
    $("wifiIdsAlertHint").textContent = "检测到充电状态数据与可信变化趋势不一致，原始报文已保留。";
    $("wifiIdsSequence").textContent = String(Number(alert.sequence || 0)).padStart(4, "0");
    $("wifiIdsBaseline").textContent = `${Number(alert.baseline_soc).toFixed(1)}%`;
    $("wifiIdsObserved").textContent = `${Number(alert.observed_soc).toFixed(1)}%`;
    $("wifiIdsDelta").textContent = `${delta >= 0 ? "+" : ""}${delta.toFixed(1)}%`;
    $("wifiIdsTime").textContent = formatFrameTime(alert.detected_at_ms);
    $("wifiIdsCount").textContent = String(Number(ids.alert_count || 0));
    if (rateAlert) {
      $("wifiIdsAlertHint").textContent = "充电报文接收频率超过阈值，状态查询与确认不参与计数。";
      $("wifiIdsBaseline").textContent = `${alert.threshold_pps} 条/秒`;
      $("wifiIdsObserved").textContent = `${alert.rate_pps} 条/秒`;
      $("wifiIdsDelta").textContent = `${alert.window_seconds} 秒`;
    }
  }

  function parseChargingPacket(text) {
    const source = String(text || "");
    const socMatch = source.match(/(?:^|,)SOC=([0-9]+(?:\.[0-9]+)?)(?:,|$)/i);
    const sequenceMatch = source.match(/(?:^|,)SEQ=(\d+)(?:,|$)/i);
    const stateMatch = source.match(/(?:^|,)STATE=([A-Z_]+)(?:,|$)/i);
    return {
      soc: socMatch ? Math.max(0, Math.min(100, Number(socMatch[1]))) : null,
      sequence: sequenceMatch ? Number(sequenceMatch[1]) : null,
      state: stateMatch ? stateMatch[1].toUpperCase() : "",
    };
  }

  function updateChargingSimulation(wifi) {
    const latest = wifi.latest_charge;
    const charge = latest ? (latest.parsed_charge || parseChargingPacket(latest.text || "")) : { soc: null, sequence: null, state: "" };
    const hasSoc = Number.isFinite(charge.soc);
    const paused = wifi.control?.last_confirmed_state === "paused";
    const stateText = paused ? "充电已暂停" : charge.state === "FULL" ? "充电完成" : charge.state === "CHARGING" ? "充电中" : "等待启动";
    const socText = hasSoc ? `${charge.soc.toFixed(1)}%` : "--%";
    const progress = $("chargeProgress");
    progress.style.width = hasSoc ? `${charge.soc}%` : "0%";
    progress.parentElement.setAttribute("aria-valuenow", hasSoc ? String(charge.soc) : "0");
    $("chargeSocValue").textContent = socText;
    $("chargeSocStat").innerHTML = hasSoc ? `${charge.soc.toFixed(1)}<small>%</small>` : "--<small>%</small>";
    $("chargeStateStat").textContent = stateText;
    $("chargeSeqStat").textContent = charge.sequence === null ? "--" : String(charge.sequence).padStart(4, "0");
    $("chargeStateLabel").textContent = charge.state ? `${stateText} · ${charge.state}` : "等待合法 START 报文";
    $("chargeHeaderState").textContent = stateText;
    $("chargeUpdateTime").textContent = latest ? formatFrameTime(latest.received_at_ms) : "--:--:--";
    $("chargeRing").style.setProperty("--soc", hasSoc ? String(charge.soc) : "0");
    $("chargeRingValue").textContent = hasSoc ? charge.soc.toFixed(1) + "%" : "--";
    const chargePile = $("chargePile");
    if (chargePile) {
      chargePile.classList.toggle("charging", !paused && charge.state === "CHARGING");
      chargePile.classList.toggle("full", charge.state === "FULL");
    }
    const latency = latest && latest.e2e_latency_ms !== null && latest.e2e_latency_ms !== undefined && Number.isFinite(Number(latest.e2e_latency_ms)) ? Number(latest.e2e_latency_ms) : null;
    $("chargeLatencyStat").innerHTML = latency === null ? "--<small>ms</small>" : `${Math.abs(latency).toFixed(0)}<small>ms</small>`;
    $("chargeLatencyHint").textContent = latency === null ? "等待带 TS 的报文" : latency < 0 ? "时钟偏差：A/B 未校时" : "含 A/B 系统时钟偏差";
    $("chargeLatencyStat").closest("article").classList.toggle("clock-skew", latency !== null && latency < 0);
  }

    return { updateWifi, wifiDisplaySnapshot, wifiBrowserConnected, updateWifiControl, sendWifiControl };
  } };
})();
