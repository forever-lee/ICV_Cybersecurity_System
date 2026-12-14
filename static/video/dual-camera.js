(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const video = $("camera2Video");
  const MediaSourceType = window.ManagedMediaSource || window.MediaSource;
  if (window.ManagedMediaSource && MediaSourceType === window.ManagedMediaSource) video.disableRemotePlayback = true;
  const canvas = $("camera2Canvas");
  const stage = $("camera2Stage");
  const status = $("camera2Status");
  const cameraId = "camera-002";
  const policy = window.VShieldVideoPlaybackPolicy;
  const latencyStats = window.VShieldLatencyStats.create(["camera2LatencyAvg", "camera2LatencyMin", "camera2LatencyMax"]);
  let socket = null;
  let metricsSocket = null;
  let metricsTimer = null;
  let latestMetrics = {};
  let playbackLatency = 0;
  let playbackLatencyAt = 0;
  let latestMediaCreatedAt = 0;
  let appending = null;
  let source = null;
  let buffer = null;
  let objectUrl = null;
  let queue = [];
  let reconnectTimer = null;
  let generation = 0;
  let started = false;
  let lastSegmentAt = 0;
  let lastSequence = null;
  let newestMediaCreatedAt = 0;
  let connectedAt = 0;
  let lagStartedAt = 0;
  let bufferLagStartedAt = 0;
  let seekAttemptAt = 0;
  let latencyStartedAt = 0;
  let lastRecoveryAt = 0;
  let lastLatencyRecoveryAt = 0;
  let rebuffering = false;

  function showStatus(message) {
    status.textContent = message;
    $("camera2Placeholder").classList.remove("hidden");
    stage.classList.remove("has-video");
  }

  function clearPlayer() {
    if (buffer?.updating) {
      try { buffer.abort(); } catch (_) { /* Already detached. */ }
    }
    queue = [];
    appending = null;
    latestMediaCreatedAt = 0;
    playbackLatency = 0;
    playbackLatencyAt = 0;
    buffer = null;
    source = null;
    started = false;
    rebuffering = false;
    bufferLagStartedAt = 0;
    seekAttemptAt = 0;
    video.playbackRate = 1;
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.classList.add("hidden");
    canvas.style.display = "block";
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }

  function closeSocket() {
    if (!socket) return;
    socket.onclose = null;
    socket.onmessage = null;
    socket.onerror = null;
    socket.close();
    socket = null;
  }

  function retry() {
    if (reconnectTimer) return;
    showStatus("视频连接中断，正在重连");
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, 1800);
  }

  function mimeFromInit(payload) {
    const bytes = new Uint8Array(payload);
    const text = String.fromCharCode(...bytes.subarray(0, Math.min(bytes.length, 4096)));
    const choices = /hvcC|hvc1|hev1/.test(text)
      ? ['video/mp4; codecs="hvc1"', 'video/mp4; codecs="hvc1.1.6.L93.B0"', 'video/mp4; codecs="hvc1.1.6.L120.B0"', 'video/mp4; codecs="hvc1.1.6.L123.B0"', 'video/mp4; codecs="hev1"']
      : ['video/mp4; codecs="avc1.640029"'];
    return choices.find((mime) => MediaSourceType.isTypeSupported(mime)) || null;
  }

  function appendNext() {
    if (!buffer || buffer.updating || !queue.length) return;
    appending = queue.shift();
    try { buffer.appendBuffer(appending.payload); }
    catch (_) { appending = null; reconnect(); }
  }

  function reconnect() {
    closeSocket();
    clearPlayer();
    retry();
  }

  function requestRecovery(reason, cooldownMs = policy.RECOVERY_COOLDOWN_MS) {
    const now = Date.now();
    if (now - lastRecoveryAt < cooldownMs
      || (lastLatencyRecoveryAt && now - lastLatencyRecoveryAt < policy.LATENCY_RECOVERY_COOLDOWN_MS)) return false;
    lastRecoveryAt = now;
    lagStartedAt = 0;
    showStatus(reason);
    reconnect();
    return true;
  }

  function latestBufferedPosition() {
    if (!video.buffered.length) return null;
    const index = video.buffered.length - 1;
    const start = video.buffered.start(index);
    const end = video.buffered.end(index);
    return { start, end, ahead: Math.max(0, end - (video.currentTime || start)) };
  }

  function monitorPlayback(forceCheck = false) {
    const buffered = latestBufferedPosition();
    if (!started || latestMetrics.status !== "online" || !buffered) {
      video.playbackRate = 1;
      bufferLagStartedAt = 0;
      seekAttemptAt = 0;
      return;
    }
    video.playbackRate = buffered.ahead > policy.CATCHUP_BUFFER_SECONDS
      ? policy.CATCHUP_PLAYBACK_RATE : 1;
    if (buffered.ahead <= policy.MAX_BUFFER_AHEAD_SECONDS) {
      bufferLagStartedAt = 0;
      seekAttemptAt = 0;
      return;
    }
    const now = Date.now();
    if (!bufferLagStartedAt) bufferLagStartedAt = forceCheck ? now - policy.BUFFER_LAG_GRACE_MS : now;
    if (now - bufferLagStartedAt < policy.BUFFER_LAG_GRACE_MS) return;
    if (!seekAttemptAt) {
      seekAttemptAt = now;
      try {
        video.playbackRate = 1;
        video.currentTime = Math.max(buffered.start, buffered.end - policy.TARGET_BUFFER_SECONDS);
        video.play().catch(() => {});
      } catch (_) { requestRecovery("无法跳转直播，正在重建视频连接"); }
      return;
    }
    if (now - seekAttemptAt >= policy.SEEK_RECOVERY_MS) {
      const afterSeek = latestBufferedPosition();
      if (afterSeek && afterSeek.ahead > policy.MAX_BUFFER_AHEAD_SECONDS) {
        requestRecovery("浏览器播放缓冲仍超过20秒，正在重建直播");
      } else {
        bufferLagStartedAt = 0;
        seekAttemptAt = 0;
      }
    }
  }

  function monitorLatency(latency) {
    const now = Date.now();
    if (!started || latestMetrics.status !== "online"
      || latency <= policy.MAX_END_TO_END_LATENCY_MS
      || now - lastLatencyRecoveryAt < policy.LATENCY_RECOVERY_COOLDOWN_MS) {
      latencyStartedAt = 0;
      return;
    }
    if (!latencyStartedAt) latencyStartedAt = now;
    if (now - latencyStartedAt < policy.LATENCY_RECOVERY_GRACE_MS) return;
    if (requestRecovery("端到端延迟持续超过10秒，正在重建直播", policy.LATENCY_RECOVERY_COOLDOWN_MS)) {
      lastLatencyRecoveryAt = now;
      latencyStartedAt = 0;
    }
  }

  function openSource(mime) {
    clearPlayer();
    source = new MediaSourceType();
    const activeSource = source;
    objectUrl = URL.createObjectURL(source);
    video.src = objectUrl;
    source.addEventListener("sourceopen", () => {
      if (source !== activeSource) return;
      try {
        buffer = source.addSourceBuffer(mime);
        buffer.mode = "segments";
        buffer.addEventListener("updateend", () => {
          if (source !== activeSource) return;
           if (appending?.kind === 1) {
             latestMediaCreatedAt = appending.createdAt;
             lastSequence = appending.sequence;
           }
          appending = null;
          if (buffer.buffered.length) {
            const ranges = buffer.buffered;
            const start = ranges.start(0);
            const end = ranges.end(ranges.length - 1);
            if (!started && end - start >= policy.TARGET_BUFFER_SECONDS) {
              video.currentTime = policy.startTime(start, end);
              started = true;
              rebuffering = false;
              video.play().catch(() => {});
            } else if (started && rebuffering && end - video.currentTime >= policy.RESUME_BUFFER_SECONDS) {
              rebuffering = false;
              video.play().catch(() => {});
            }
          }
          appendNext();
        });
        appendNext();
      } catch (_) { showStatus("浏览器不支持第二路视频编码"); closeSocket(); }
    }, { once: true });
  }

  function onSegment(event) {
    const data = event.data;
    if (!(data instanceof ArrayBuffer) || data.byteLength <= 17) return;
    const view = new DataView(data);
    if (view.getUint32(0) !== 0x464d5034) return; // FMP4
    const kind = view.getUint8(4);
    const sequence = view.getUint32(5, false);
    const createdAt = Number(view.getBigUint64(9, false));
    const payload = data.slice(17);
    if (kind === 0) {
      const mime = mimeFromInit(payload);
      if (!mime) { showStatus("浏览器不支持第二路 H.265/HEVC 视频"); closeSocket(); return; }
      openSource(mime);
      $("camera2Profile").textContent = mime.includes("hvc1") || mime.includes("hev1") ? "H.265 / fMP4" : "H.264 / fMP4";
    } else if (!source) return;
    if (kind === 1) {
      lastSegmentAt = Date.now();
      newestMediaCreatedAt = Math.max(newestMediaCreatedAt, createdAt);
      $("camera2Sequence").textContent = `SEG ${sequence.toLocaleString()}`;
      $("camera2Timestamp").textContent = new Date(createdAt).toLocaleTimeString("zh-CN", { hour12: false });
    }
    queue.push({ kind, payload, createdAt, sequence });
    const pending = [appending, ...queue].filter((item) => item?.kind === 1);
    if (pending.length > 1
      && (newestMediaCreatedAt - Math.min(...pending.map((item) => item.createdAt))) / 1000 > policy.MAX_PENDING_SECONDS) {
      if (requestRecovery("浏览器视频队列超过20秒，正在重建连续播放缓冲")) return;
    }
    appendNext();
  }

  async function connect() {
    const current = ++generation;
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
    closeSocket();
    clearPlayer();
    lastSegmentAt = 0;
    lastSequence = null;
    newestMediaCreatedAt = 0;
    lagStartedAt = 0;
    connectedAt = Date.now();
    $("camera2Profile").textContent = "等待视频参数";
    $("camera2Sequence").textContent = "SEG —";
    $("camera2Timestamp").textContent = "--:--:--.---";
    showStatus("正在连接 camera-002");
    if (!MediaSourceType) { showStatus("当前 iPhone 浏览器不支持第二路实时视频"); return; }
    const vehicleId = $("vehicleSelect").value || "VHC-001";
    $("camera2Vehicle").textContent = vehicleId;
    try {
      const response = await fetch(`/api/video-ticket?vehicle_id=${encodeURIComponent(vehicleId)}&camera_id=${cameraId}`);
      if (!response.ok) throw new Error("video ticket request failed");
      const access = await response.json();
      if (current !== generation) return;
      const url = `${access.ws_base}/ws/live-fmp4/${encodeURIComponent(vehicleId)}?camera_id=${cameraId}&ticket=${encodeURIComponent(access.ticket)}`;
      socket = new WebSocket(url);
      socket.binaryType = "arraybuffer";
      socket.onmessage = onSegment;
      socket.onclose = () => { socket = null; retry(); };
      socket.onerror = () => socket.close();
    } catch (_) { if (current === generation) retry(); }
  }

  function renderMetrics(metrics) {
    latestMetrics = metrics;
    const cloudSequence = Number(metrics.sequence);
    if (metrics.status === "online" && Number.isInteger(cloudSequence) && cloudSequence > 0) {
      const lag = policy.sequenceLag(cloudSequence, lastSequence);
      if (lastSequence != null && lag > policy.MAX_SEQUENCE_LAG) {
        if (!lagStartedAt) lagStartedAt = Date.now();
        if (Date.now() - lagStartedAt >= policy.SEQUENCE_LAG_GRACE_MS) {
          requestRecovery(`浏览器持续落后云端 ${lag} 个片段，正在重建连续播放缓冲`);
        }
      } else if (lastSequence == null && connectedAt && Date.now() - connectedAt > policy.CONNECT_GRACE_MS) {
        requestRecovery("云端已有视频，浏览器正在重新接入直播");
      } else lagStartedAt = 0;
    }
    const online = metrics.status === "online";
    const fps = Number(metrics.fps || metrics.encoded_fps || 0);
    const kbps = Number(metrics.upload_kbps || 0);
    const playbackFresh = playbackLatencyAt && Date.now() - playbackLatencyAt < 3000;
    const latency = playbackFresh
      ? Math.max(Number(metrics.ingest_latency_ms || 0), playbackLatency)
      : Number(metrics.ingest_latency_ms || 0);
    const dropped = Number(metrics.cloud_dropped_frames || 0)
      + Number(metrics.queue_dropped_frames || 0)
      + Number(metrics.stale_dropped_frames || 0);
    const health = online ? Math.max(0, Math.round(100 - dropped / Math.max(1, Number(metrics.received_frames || 0) + dropped) * 100 - Math.min(latency / 50, 8))) : 0;
    $("camera2LatencyValue").textContent = playbackFresh ? Math.round(latency) : "—";
    $("camera2LatencyState").textContent = online
      ? (playbackFresh ? "连续播放监测中" : "等待播放画面") : "等待车端";
    $("camera2FpsValue").textContent = fps ? fps.toFixed(1) : "—";
    $("camera2BitrateValue").textContent = kbps ? (kbps / 1000).toFixed(2) : "—";
    $("camera2QualityLabel").textContent = `${metrics.codec || "H.265"} ${metrics.bitrate_kbps || "—"} Kbps`;
    $("camera2FrameSizeLabel").textContent = metrics.segment_bytes ? `${(metrics.segment_bytes / 1024).toFixed(0)} KB/片段` : "— KB/片段";
    $("camera2DropValue").textContent = dropped.toLocaleString();
    $("camera2ViewerValue").textContent = metrics.viewer_count || 0;
    $("camera2ViewerCount").textContent = `观看端 ${metrics.viewer_count || 0}`;
    $("camera2ReconnectValue").textContent = Number(metrics.agent_reconnects || 0) + Number(metrics.capture_reconnects || 0);
    $("camera2HealthValue").textContent = online ? `${health}%` : "离线";
    $("camera2HealthBar").style.width = `${health}%`;
    if (video.videoWidth) $("camera2Profile").textContent = `${video.videoWidth} × ${video.videoHeight} · ${metrics.codec || "H.265"} · ${fps || "—"} FPS · ${policy.TARGET_BUFFER_SECONDS}s 缓冲`;
  }

  function connectMetrics() {
    clearTimeout(metricsTimer);
    if (metricsSocket) {
      metricsSocket.onclose = null;
      metricsSocket.close();
    }
    const vehicleId = $("vehicleSelect").value || "VHC-001";
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    metricsSocket = new WebSocket(`${protocol}//${location.host}/ws/metrics/${encodeURIComponent(vehicleId)}?camera_id=${cameraId}`);
    metricsSocket.onmessage = (event) => {
      try { renderMetrics(JSON.parse(event.data)); } catch (_) { /* Ignore malformed telemetry. */ }
    };
    metricsSocket.onclose = () => {
      metricsSocket = null;
      metricsTimer = setTimeout(connectMetrics, 1800);
    };
    metricsSocket.onerror = () => metricsSocket.close();
  }

  video.addEventListener("playing", () => {
    rebuffering = false;
    video.classList.remove("hidden");
    canvas.style.display = "none";
    $("camera2Placeholder").classList.add("hidden");
    stage.classList.add("has-video");
    $("camera2Profile").textContent = `${video.videoWidth} × ${video.videoHeight} · ${$("camera2Profile").textContent}`;
  });
  video.addEventListener("waiting", () => { if (started) rebuffering = true; });
  video.addEventListener("stalled", () => { if (started) rebuffering = true; });
  video.addEventListener("timeupdate", () => {
    if (!latestMediaCreatedAt || !video.buffered.length || video.paused) return;
    const ahead = Math.max(0, video.buffered.end(video.buffered.length - 1) - video.currentTime);
    playbackLatency = Math.max(0, Date.now() - latestMediaCreatedAt + ahead * 1000);
    playbackLatencyAt = Date.now();
    if (latestMetrics.status === "online") latencyStats.observe(playbackLatency);
    monitorLatency(playbackLatency);
    renderMetrics(latestMetrics);
  });
  $("camera2SnapshotButton").addEventListener("click", () => {
    if (!video.videoWidth) return;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    const link = document.createElement("a");
    link.download = `camera-002-${Date.now()}.jpg`;
    link.href = canvas.toDataURL("image/jpeg", .94);
    link.click();
  });
  $("camera2FullscreenButton").addEventListener("click", () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else stage.requestFullscreen().catch(() => {});
  });
  $("vehicleSelect").addEventListener("change", () => { latencyStats.reset(); connect(); connectMetrics(); });
  window.addEventListener("beforeunload", () => { clearTimeout(reconnectTimer); clearTimeout(metricsTimer); closeSocket(); metricsSocket?.close(); clearPlayer(); });
  setInterval(() => {
    monitorPlayback();
    if (lastSegmentAt && Date.now() - lastSegmentAt > 12000 && socket) reconnect();
  }, 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) monitorPlayback(true);
  });
  connect();
  connectMetrics();
})();
