(() => {
  "use strict";

  const HEADER_SIZE = 29;
  const FMP4_HEADER_SIZE = 17;
  const H264_MIME = 'video/mp4; codecs="avc1.640029"';
  const HEVC_MIMES = [
    'video/mp4; codecs="hvc1"',
    'video/mp4; codecs="hvc1.1.6.L93.B0"',
    'video/mp4; codecs="hvc1.1.6.L120.B0"',
    'video/mp4; codecs="hvc1.1.6.L123.B0"',
    'video/mp4; codecs="hev1"',
  ];
  // Keep navigation usable while static files are being uploaded to ECS one by one.
  // app.js also provides the shared policy if the separate policy file is absent.
  const playbackPolicy = window.VShieldVideoPlaybackPolicy || (window.VShieldVideoPlaybackPolicy = Object.freeze({
    TARGET_BUFFER_SECONDS: 1,
    RESUME_BUFFER_SECONDS: 1,
    MAX_PENDING_SECONDS: 20,
    MAX_SEQUENCE_LAG: 20,
    SEQUENCE_LAG_GRACE_MS: 15000,
    RECOVERY_COOLDOWN_MS: 6000,
    CONNECT_GRACE_MS: 7000,
    CATCHUP_BUFFER_SECONDS: 6,
    CATCHUP_PLAYBACK_RATE: 1.04,
    MAX_BUFFER_AHEAD_SECONDS: 20,
    BUFFER_LAG_GRACE_MS: 15000,
    SEEK_RECOVERY_MS: 5000,
    MAX_END_TO_END_LATENCY_MS: 10000,
    LATENCY_RECOVERY_GRACE_MS: 5000,
    LATENCY_RECOVERY_COOLDOWN_MS: 30000,
    startTime(start, end) {
      return Math.max(start, end - Math.min(this.TARGET_BUFFER_SECONDS, end - start - 0.2));
    },
    sequenceLag(newest, current) {
      if (!Number.isInteger(newest) || !Number.isInteger(current)) return 0;
      const distance = (newest - current) >>> 0;
      return distance < 0x80000000 ? distance : 0;
    },
  }));
  const H264_TARGET_BUFFER_SECONDS = playbackPolicy.TARGET_BUFFER_SECONDS;
  const H264_RESUME_BUFFER_SECONDS = playbackPolicy.RESUME_BUFFER_SECONDS;
  const H264_MAX_PENDING_SECONDS = playbackPolicy.MAX_PENDING_SECONDS;
  const H264_MAX_SEQUENCE_LAG = playbackPolicy.MAX_SEQUENCE_LAG;
  const H264_SEQUENCE_LAG_GRACE_MS = playbackPolicy.SEQUENCE_LAG_GRACE_MS;
  const H264_RECOVERY_COOLDOWN_MS = playbackPolicy.RECOVERY_COOLDOWN_MS;
  const H264_CONNECT_GRACE_MS = playbackPolicy.CONNECT_GRACE_MS;
  const H264_CATCHUP_BUFFER_SECONDS = playbackPolicy.CATCHUP_BUFFER_SECONDS;
  const H264_CATCHUP_PLAYBACK_RATE = playbackPolicy.CATCHUP_PLAYBACK_RATE;
  const H264_MAX_BUFFER_AHEAD_SECONDS = playbackPolicy.MAX_BUFFER_AHEAD_SECONDS;
  const H264_BUFFER_LAG_GRACE_MS = playbackPolicy.BUFFER_LAG_GRACE_MS;
  const H264_SEEK_RECOVERY_MS = playbackPolicy.SEEK_RECOVERY_MS;
  const H264_MAX_END_TO_END_LATENCY_MS = playbackPolicy.MAX_END_TO_END_LATENCY_MS;
  const H264_LATENCY_RECOVERY_GRACE_MS = playbackPolicy.LATENCY_RECOVERY_GRACE_MS;
  const H264_LATENCY_RECOVERY_COOLDOWN_MS = playbackPolicy.LATENCY_RECOVERY_COOLDOWN_MS;
  const latencyStats = window.VShieldLatencyStats.create(["latencyAvg", "latencyMin", "latencyMax"]);
  const MAP_DEMO_MODE = new URLSearchParams(location.search).get("map_demo") === "1";
  const MAP_DEMO_POINTS = [
    [106.611825, 29.537908],
    [106.612113, 29.537873],
    [106.612419, 29.537836],
    [106.612672, 29.537697],
    [106.612751, 29.537461],
    [106.612710, 29.537220],
    [106.612513, 29.537075],
    [106.612207, 29.537102],
    [106.611930, 29.537244],
    [106.611781, 29.537489],
  ];
  const VIEW_NAMES = {
    overview: "全局安全态势", telematics: "车联网域", bluetooth: "蓝牙域", adas: "智能驾驶域",
    chassis: "底盘域", powertrain: "动力域", body: "车身域", cockpit: "智能座舱域",
    attack: "攻击验证", defense: "检测防御", events: "安全事件",
    tools: "蓝牙测试工具", "tools-wifi": "WiFi测试工具", "tools-webscan": "Web扫描工具",
  };
  const DOMAIN_CONFIG = {
    chassis: {
      title: "底盘域安全", en: "CHASSIS DOMAIN", icon: "底",
      subtitle: "制动、转向与车身稳定系统运行数据及车载网络安全监测",
      assets: "EPS / ESC / EBS", surface: "CAN 报文注入、信号重放、诊断越权",
      fields: [["车辆速度", "speed_kph", "— km/h"], ["方向盘转角", "steering_deg", "— °"], ["制动状态", "brake_status", "—"], ["横摆角速度", "yaw_rate", "— °/s"]],
      capabilities: [["CAN", "CAN 异常报文检测", "识别频率突变、越界与伪造帧"], ["UDS", "诊断会话防护", "监测未授权会话与敏感服务"], ["SAFE", "安全状态联动", "异常条件下进入受控降级状态"]],
    },
    powertrain: {
      title: "动力域安全", en: "POWERTRAIN DOMAIN", icon: "动",
      subtitle: "整车控制、电池管理与电驱系统数据及关键控制指令安全监测",
      assets: "VCU / BMS / MCU", surface: "扭矩指令篡改、BMS 数据欺骗、诊断滥用",
      fields: [["电池 SOC", "soc_percent", "— %"], ["输出扭矩", "torque_nm", "— N·m"], ["母线电压", "voltage_v", "— V"], ["电驱温度", "motor_temp_c", "— °C"]],
      capabilities: [["CMD", "关键指令完整性", "校验扭矩与能量控制指令"], ["BMS", "电池数据一致性", "识别电压、温度与 SOC 异常"], ["UDS", "刷写与诊断防护", "限制高风险诊断服务调用"]],
    },
    body: {
      title: "车身域安全", en: "BODY DOMAIN", icon: "身",
      subtitle: "门锁、灯光、无钥匙进入与车身舒适控制系统安全监测",
      assets: "BCM / PEPS / TPMS", surface: "无线重放、非法解锁、车身控制报文伪造",
      fields: [["车门状态", "door_status", "—"], ["锁车状态", "lock_status", "—"], ["灯光状态", "light_status", "—"]],
      capabilities: [["PEPS", "无钥匙进入防护", "监测中继与重放攻击特征"], ["CAN", "车身控制白名单", "限制异常控制报文与频率"], ["AUD", "敏感操作审计", "记录解锁与远程控制行为"]],
    },
    cockpit: {
      title: "智能座舱域安全", en: "COCKPIT DOMAIN", icon: "舱",
      subtitle: "车机应用、蓝牙互联、信息娱乐与用户数据安全监测",
      assets: "IVI / HU / APP", surface: "应用漏洞、组件暴露、权限滥用、隐私泄露",
      fields: [["系统版本", "system_version", "—"], ["应用数量", "app_count", "—"], ["用户会话", "user_session", "—"], ["存储占用", "storage_percent", "— %"]],
      capabilities: [["APP", "应用运行时检测", "识别高危权限与异常调用"], ["DATA", "敏感数据防护", "监测隐私数据访问与外发"], ["BOOT", "启动与系统完整性", "验证系统镜像及关键组件"]],
    },
  };

  const state = {
    vehicleId: "VHC-001",
    connectGeneration: 0,
    cameraId: "camera-001",
    liveSocket: null, metricsSocket: null, reconnectTimer: null,
    liveConnectedAt: 0, liveRecoveryAt: 0, liveRecoveryTimer: null,
    sequenceLagStartedAt: 0,
    latencyThresholdStartedAt: 0, latencyRecoveryAt: 0,
    mseLagStartedAt: 0, mseSeekAttemptAt: 0,
    frameTimes: [], latencyHistory: [], rateHistory: [], lastFrameAt: 0,
    latestMetrics: {}, currentView: "overview",
    frameQueue: [], decoderBusy: false, playbackTimer: null,
    lastPresentedCaptureAt: 0, lastPlaybackWallAt: 0, playbackLatency: 0,
    lastPlaybackLatencyAt: 0,
    playbackStarted: false, bufferingStartedAt: 0,
    amap: null, vehicleMap: null, vehicleMarker: null, routeLine: null,
    routePoints: [], routeNavigationPoints: [], pendingNavigation: null, navigationUpdateId: 0,
    navigationPositionRequestId: 0,
    navigationFilter: new window.VShieldNavigationFilter.NavigationFilter(),
    navigationSourceKind: null, lastNavigationPointKey: null,
    navigationTrackingActive: false,
    navigationSessionId: null, pendingNavigationHistory: null,
    navigationHistoryRenderId: 0, navigationHistoryLoading: false,
    pendingLiveNavigationPoints: [], mapDemoTimer: null, mapDemoIndex: 0,
    mediaSource: null, sourceBuffer: null, sourceBufferUpdateHandler: null,
    appendingMedia: null, mediaQueue: [], mediaUrl: null,
    mediaMime: null,
    h264Active: false, h264Started: false, latestMediaCreatedAt: 0,
    latestReceivedMediaCreatedAt: 0, lastMediaSequence: null,
    h264Rebuffering: false,
    decoderCapabilityKey: null, decoderAccelerationLabel: "解码方式检测中",
    wifiClearBeforeMs: 0, wifiClearBaseCount: 0, wifiClearBaseAlertCount: 0,
    wifiSubmission: null, wifiMetricsAt: 0, wifiConnectAt: 0,
  };

  if (!window.VShieldBody?.BodyStatusDataSource) {
    throw new Error("V-SHIELD BodyStatus module is not available");
  }
  const bodyStatusDataSource = new window.VShieldBody.BodyStatusDataSource();

  const $ = (id) => document.getElementById(id);
  const canvas = $("videoCanvas");
  const video = document.createElement("video");
  video.id = "videoElement";
  video.className = "video-element hidden";
  video.muted = true;
  video.autoplay = true;
  video.playsInline = true;
  const MediaSourceType = window.ManagedMediaSource || window.MediaSource;
  if (window.ManagedMediaSource && MediaSourceType === window.ManagedMediaSource) video.disableRemotePlayback = true;
  $("videoStage").insertBefore(video, canvas);
  const context = canvas.getContext("2d", { alpha: false, desynchronized: true });
  const chart = $("trendChart");
  const chartContext = chart.getContext("2d");

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>'"]/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
    })[char]);
  }

  function renderBodyPage(root) {
    root.classList.add("body-monitor-page");
    root.innerHTML = `
      <div class="page-heading body-monitor-heading">
        <div>
          <p class="eyebrow">BODY DOMAIN CONTROLLER</p>
          <h1>车身域控制器实时状态</h1>
          <p>集中监测 BDC、车门、中央门锁与车灯的实时运行状态</p>
        </div>
        <div class="domain-summary">
          <span class="status-chip" data-domain-chip="body">数据接口待接入</span>
          <span class="status-chip" data-body-edge-chip>等待 Jetson 上传</span>
        </div>
      </div>

      <article class="panel body-controller-panel">
        <div class="panel-title">
          <div><p class="eyebrow">CONTROLLER STATUS</p><h2>车身域控制器状态</h2></div>
          <div class="body-controller-toolbar">
            <span class="body-controller-state" data-domain-state="body">设备未接入</span>
            <div class="body-transmission-controls">
              <button class="start" data-body-transmission="start">启动发送</button>
              <button class="stop" data-body-transmission="stop">停止发送</button>
            </div>
            <small data-body-transmission-state>等待控制</small>
          </div>
        </div>
        <div class="body-controller-overview">
          <div class="body-controller-identity">
            <i>BDC</i>
            <span><b>Body Domain Controller</b><small>车身域主控制器 · CAN 数据节点</small></span>
          </div>
          <div class="body-controller-metrics">
            <div class="body-metric-card can">
              <span>CAN 通信状态</span><strong data-body-field="can_status">未连接</strong>
              <em class="body-can-indicator"><i></i>CAN BUS</em>
            </div>
            <div class="body-metric-card updated">
              <span>最后数据更新</span><strong data-body-field="updated_at_ms">--</strong>
              <em>REAL-TIME DATA</em>
            </div>
          </div>
        </div>
      </article>

      <div class="body-demo-grid">
        <article class="panel body-demo-panel">
          <div class="panel-title">
            <div><p class="eyebrow">LIVE EVENT DEMO</p><h2>车身操作联调</h2></div>
            <span class="tag live" data-body-event-state>可点击联调</span>
          </div>
          <div class="body-action-grid">
            <button data-body-action="door_fl"><i>门</i><span>左前门</span><small>开 / 关</small></button>
            <button data-body-action="door_fr"><i>门</i><span>右前门</span><small>开 / 关</small></button>
            <button data-body-action="door_rl"><i>门</i><span>左后门</span><small>开 / 关</small></button>
            <button data-body-action="door_rr"><i>门</i><span>右后门</span><small>开 / 关</small></button>
            <button data-body-action="central_lock"><i>锁</i><span>中央门锁</span><small>锁止 / 解锁</small></button>
            <button data-body-action="low_beam"><i>近</i><span>近光灯</span><small>ON / OFF</small></button>
            <button data-body-action="high_beam"><i>远</i><span>远光灯</span><small>ON / OFF</small></button>
            <button data-body-action="turn_left"><i>←</i><span>左转灯</span><small>ON / OFF</small></button>
            <button data-body-action="turn_right"><i>→</i><span>右转灯</span><small>ON / OFF</small></button>
            <button data-body-action="hazard"><i>△</i><span>双闪</span><small>ON / OFF</small></button>
          </div>
        </article>
        <article class="panel body-protocol-summary">
          <div class="panel-title">
            <div><p class="eyebrow">MESSAGE OVERVIEW</p><h2>最新报文概览</h2></div>
            <span class="body-live-badge"><i></i> LIVE</span>
          </div>
          <div class="body-protocol-kpis">
            <div><span>CAN ID</span><strong data-body-protocol="can_id">—</strong><small data-body-protocol="frame_name">等待报文</small></div>
            <div><span>发送策略</span><strong data-body-protocol="cycle">—</strong><small data-body-protocol="send_type">周期 / 事件触发</small></div>
            <div><span>累计报文</span><strong data-body-protocol="frame_count">0</strong><small>云端已接收</small></div>
            <div><span>报文接收耗时</span><strong data-body-protocol="latency">—</strong></div>
          </div>
        </article>
      </div>

      <div class="body-canoe-tools-grid">
      <article class="panel body-intrusion-panel">
        <div class="panel-title">
          <div><p class="eyebrow">CANOE TAMPER ATTACK</p><h2>CANoe 报文篡改攻击</h2></div>
          <span class="tag danger" data-body-canoe-agent>等待 CANoe 代理</span>
        </div>
        <div class="body-intrusion-content">
          <div class="body-intrusion-copy">
            <b>CAN相关攻击类型</b>
          </div>
          <div class="body-intrusion-actions">
            <label class="body-intrusion-type-picker">
              <span>攻击类型</span>
              <select data-body-canoe-attack-type>
                <option selected>CAN消息重放</option>
                <option>有线通信安全类工具</option>
                <option>获取车辆控制权限</option>
                <option>车辆通信协议攻击</option>
                <option>UDS</option>
                <option>有线通信协议及接口攻击</option>
              </select>
            </label>
            <button data-body-canoe-attack><i>!</i><span>CANoe 发起篡改攻击</span><small>先手动打开工程、启动测量和代理；每次点击提交一次命令</small></button>
          </div>
          <div class="body-intrusion-latest" data-body-canoe-state>尚未创建攻击命令</div>
          <div class="body-intrusion-detail" data-body-canoe-detail hidden>
            <div><span>攻击类型</span><b data-body-canoe-detected-type>—</b></div>
            <div><span>报文 ID</span><b data-body-canoe-can-id>—</b></div>
            <div><span>CAN1 基线报文</span><code data-body-canoe-baseline>—</code></div>
            <div><span>CAN1 篡改报文</span><code data-body-canoe-payload>—</code></div>
            <div><span>异常位置</span><b data-body-canoe-location>—</b></div>
            <div><span>对应功能</span><b data-body-canoe-functions>—</b></div>
            <div><span>判定依据</span><b data-body-canoe-reason>—</b></div>
            <div><span>闭环链路</span><b data-body-canoe-path>CANoe CAN1 → S32K344 CAN1 接收 → Jetson → 云端</b></div>
          </div>
        </div>
      </article>
      <article class="panel body-blf-panel">
        <div class="panel-title"><div><p class="eyebrow">CAN FRAME INSPECTOR</p><h2>实车报文解析</h2></div></div>
        <div class="body-blf-content">
          <div class="body-blf-controls">
            <label class="body-blf-upload">上传 BLF<input type="file" accept=".blf" data-body-blf-file hidden></label>
            <button type="button" data-body-vector-start>开始实时监听</button>
            <button type="button" data-body-vector-stop>停止</button>
          </div>
          <div class="body-blf-status" data-body-blf-status>请选择 BLF 文件，或等待板端 CAN0 报文</div>
          <div class="body-blf-cards" data-body-blf-cards></div>
        </div>
      </article>
      </div>

      <div class="body-cloud-grid">
        <article class="panel body-diagnostic-panel">
          <div class="panel-title">
            <div><p class="eyebrow">STATUS DIAGNOSTICS</p><h2>状态诊断</h2></div>
            <span class="tag" data-body-alert-count>0 条异常</span>
          </div>
          <div class="body-change-time"><span>最近状态变化</span><strong data-body-change-time>—</strong></div>
          <div class="body-alert-list" data-body-alert-list><div class="body-alert-empty">暂无异常或状态冲突</div></div>
        </article>
      </div>

      <div class="body-monitor-layout">
        <article class="panel body-door-panel">
          <div class="panel-title">
            <div><p class="eyebrow">DOOR MONITOR</p><h2>车门状态</h2></div>
            <span class="tag">4 DOORS</span>
          </div>
          <div class="body-door-stage">
            <div class="body-door-card door-fl" data-body-door="Door_FL">
              <span><b>左前门</b><small>Door_FL</small></span><em>未接入</em>
            </div>
            <div class="body-door-card door-fr" data-body-door="Door_FR">
              <span><b>右前门</b><small>Door_FR</small></span><em>未接入</em>
            </div>
            <div class="body-door-card door-rl" data-body-door="Door_RL">
              <span><b>左后门</b><small>Door_RL</small></span><em>未接入</em>
            </div>
            <div class="body-door-card door-rr" data-body-door="Door_RR">
              <span><b>右后门</b><small>Door_RR</small></span><em>未接入</em>
            </div>
            <div class="body-car-visual" aria-hidden="true">
              <div class="body-car-model" data-body-car-model>
                <span class="body-car-direction">车头</span>
                <i class="body-beam body-beam-low left"></i>
                <i class="body-beam body-beam-low right"></i>
                <i class="body-beam body-beam-high left"></i>
                <i class="body-beam body-beam-high right"></i>
                <div class="body-car-shell">
                  <span class="body-windshield front"></span>
                  <span class="body-windshield rear"></span>
                  <span class="body-car-cabin"><b>BDC</b><small>BODY</small></span>
                  <i class="body-model-door fl" data-body-model-door="Door_FL"></i>
                  <i class="body-model-door fr" data-body-model-door="Door_FR"></i>
                  <i class="body-model-door rl" data-body-model-door="Door_RL"></i>
                  <i class="body-model-door rr" data-body-model-door="Door_RR"></i>
                  <i class="body-model-lamp headlamp left"></i>
                  <i class="body-model-lamp headlamp right"></i>
                  <i class="body-model-lamp turn front-left"></i>
                  <i class="body-model-lamp turn front-right"></i>
                  <i class="body-model-lamp turn rear-left"></i>
                  <i class="body-model-lamp turn rear-right"></i>
                </div>
              </div>
              <b>车辆模型实时状态</b>
            </div>
          </div>
        </article>

        <div class="body-side-stack">
          <article class="panel body-lock-panel">
            <div class="panel-title">
              <div><p class="eyebrow">CENTRAL LOCK</p><h2>中央门锁</h2></div>
              <span class="tag">CentralLockState</span>
            </div>
            <div class="body-lock-state" data-body-lock="CentralLockState">
              <i class="body-lock-icon"><span></span></i>
              <div><span>当前门锁状态</span><strong>未接入</strong><small>等待真实车身域数据</small></div>
            </div>
          </article>

          <article class="panel body-light-panel">
            <div class="panel-title">
              <div><p class="eyebrow">LIGHT SIGNALS</p><h2>车灯状态</h2></div>
              <span class="tag">5 SIGNALS</span>
            </div>
            <div class="body-light-grid">
              <div class="body-light-item" data-body-light="LowBeam"><i>近</i><span><b>近光灯</b><small>LowBeam</small></span><em>未接入</em></div>
              <div class="body-light-item" data-body-light="HighBeam"><i>远</i><span><b>远光灯</b><small>HighBeam</small></span><em>未接入</em></div>
              <div class="body-light-item turn" data-body-light="TurnLeft"><i>←</i><span><b>左转向灯</b><small>TurnLeft</small></span><em>未接入</em></div>
              <div class="body-light-item turn" data-body-light="TurnRight"><i>→</i><span><b>右转向灯</b><small>TurnRight</small></span><em>未接入</em></div>
              <div class="body-light-item hazard" data-body-light="Hazard"><i>△</i><span><b>双闪</b><small>Hazard</small></span><em>未接入</em></div>
            </div>
          </article>
        </div>
      </div>

      <article class="panel body-frame-panel">
        <div class="panel-title">
          <div><p class="eyebrow">CAN MESSAGE STREAM</p><h2>实时车身报文</h2></div>
          <span class="tag">最近 8 条</span>
        </div>
        <div class="body-frame-table">
          <div class="body-frame-row head"><span>车端时间</span><span>CAN ID / 帧名</span><span>原始数据 HEX</span><span>信号变化</span><span>耗时</span></div>
          <div class="body-frame-empty" data-body-frame-list>操作车门或灯光后，报文将实时出现在这里</div>
        </div>
      </article>

      `;
  }

  function renderDomainPages() {
    document.querySelectorAll("[data-domain-page]").forEach((root) => {
      const key = root.dataset.domainPage;
      const config = DOMAIN_CONFIG[key];
      if (key === "body") {
        renderBodyPage(root);
        return;
      }
      if (key === "cockpit" && window.VShieldCockpit) {
        window.VShieldCockpit.render(root, {
          vehicleId: () => state.vehicleId,
          toast,
        });
        return;
      }
      root.innerHTML = `
        <div class="page-heading">
          <div><p class="eyebrow">${config.en}</p><h1>${config.title}</h1><p>${config.subtitle}</p></div>
          <div class="domain-summary"><span class="status-chip" data-domain-chip="${key}">数据接口待接入</span><span class="status-chip">安全能力规划中</span></div>
        </div>
        <div class="domain-hero">
          <article class="panel domain-asset-panel">
            <div class="panel-title"><div><p class="eyebrow">DOMAIN ASSETS</p><h2>域控资产与实时数据</h2></div><span class="tag" data-domain-label="${key}">待接入</span></div>
            <div class="asset-summary">
              <div class="asset-status"><i>${config.icon}</i><span><b>${config.assets}</b><small>${config.subtitle}</small></span><em data-domain-state="${key}">OFFLINE</em></div>
              <div class="domain-fields">${config.fields.map(([label, field, fallback]) => `<div><span>${label}</span><b data-domain-field="${key}.${field}">${fallback}</b></div>`).join("")}</div>
            </div>
          </article>
          <article class="panel domain-security-panel">
            <div class="panel-title"><div><p class="eyebrow">SECURITY CAPABILITY</p><h2>域安全能力规划</h2></div><span class="tag plan">待建设</span></div>
            <div class="security-cap-list">${config.capabilities.map(([icon, title, desc]) => `<div><i>${icon}</i><span><b>${title}</b><small>${desc}</small></span><em>未接入</em></div>`).join("")}</div>
          </article>
        </div>
        <article class="panel domain-data-empty">
          <div><i>↗</i><strong>等待 ${config.title.replace("安全", "")}数据源</strong><p>后端接口已经预留。数据接入后，这里将实时显示资产遥测、通信状态与安全告警；当前攻击面重点为：${config.surface}。</p><code class="endpoint-code">POST /api/vehicles/${escapeHtml(state.vehicleId)}/domains/${key}</code></div>
        </article>`;
    });
  }

  function pageViewUrl(view) {
    const url = new URL(location.href);
    url.searchParams.delete("camera");
    url.hash = view;
    return `${url.pathname}${url.search}${url.hash}`;
  }

  function navigate(view, updateHash = true) {
    if (!VIEW_NAMES[view]) view = "overview";
    state.currentView = view;
    document.querySelectorAll("[data-view-panel]").forEach((panel) => panel.classList.toggle("active", panel.dataset.viewPanel === view));
    document.querySelectorAll(".side-link[data-view]").forEach((link) => link.classList.toggle("active", link.dataset.view === view));
    $("currentViewName").textContent = VIEW_NAMES[view];
    document.title = `${VIEW_NAMES[view]} · V-SHIELD`;
    if (updateHash) history.replaceState(null, "", pageViewUrl(view));
    closeMobileNav();
    const toolBridge = toolBridges[view];
    if (toolBridge) toolBridge.ensureFrame();
    else Object.values(toolBridges).forEach((instance) => instance.stop());
    if (view === "adas") requestAnimationFrame(() => {
      resizeChart();
      if (state.vehicleMap) state.vehicleMap.resize();
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function closeMobileNav() {
    $("sidebar").classList.remove("open");
    $("sidebarBackdrop").classList.remove("show");
  }

  // 智能驾驶域：双击左侧或右侧区域放大，再次双击或按 Esc 还原
  function setupAdasSplit() {
    const split = $("adasSplit");
    if (!split) return;
    const toggle = (pane) => {
      const current = split.dataset.focus || "";
      split.dataset.focus = current === pane ? "" : pane;
      // 容器尺寸变了，地图与趋势图都要重算
      requestAnimationFrame(() => {
        if (state.vehicleMap) state.vehicleMap.resize();
        if (state.currentView === "adas") resizeChart();
      });
    };
    split.querySelectorAll("[data-split-pane]").forEach((column) => {
      column.addEventListener("dblclick", (event) => {
        if (event.target.closest("button")) return;
        toggle(column.dataset.splitPane);
      });
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && split.dataset.focus) toggle(split.dataset.focus);
    });
  }

  function setupNavigation() {
    document.querySelectorAll("[data-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.view)));
    document.querySelectorAll("[data-open-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.openView)));
    setupToolBridges();
    setupAdasSplit();
    $("mobileMenu").addEventListener("click", () => { $("sidebar").classList.toggle("open"); $("sidebarBackdrop").classList.toggle("show"); });
    $("sidebarBackdrop").addEventListener("click", closeMobileNav);
    const initial = location.hash.replace("#", "");
    navigate(VIEW_NAMES[initial] ? initial : "overview", false);
  }

  function wsUrl(path) {
    return `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}${path}`;
  }

  function setMapPlaceholder(title, detail, isError = false) {
    const placeholder = $("mapPlaceholder");
    placeholder.classList.remove("hidden");
    placeholder.classList.toggle("error", isError);
    placeholder.querySelector("strong").textContent = title;
    placeholder.querySelector("p").textContent = detail;
  }

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = src;
      script.async = true;
      script.onload = resolve;
      script.onerror = () => reject(new Error("script load failed"));
      document.head.appendChild(script);
    });
  }

  async function initializeVehicleMap() {
    try {
      const response = await fetch("/api/config/map");
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const config = await response.json();
      if (!config.enabled || !config.key) {
        setMapPlaceholder(
          "高德地图 Key 未配置",
          "请在云端设置 AMAP_JS_KEY，并同时设置 AMAP_SECURITY_JS_CODE 或安全代理地址后重启服务。",
          true,
        );
        return;
      }
      window._AMapSecurityConfig = config.service_host
        ? { serviceHost: config.service_host }
        : { securityJsCode: config.security_js_code || "" };
      const source = `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(config.key)}&plugin=AMap.Scale`;
      await loadScript(source);
      if (!window.AMap) throw new Error("AMap unavailable");
      state.amap = window.AMap;
      state.vehicleMap = new window.AMap.Map("vehicleMap", {
        viewMode: "2D",
        zoom: 4,
        center: [104.1954, 35.8617],
        mapStyle: "amap://styles/normal",
        resizeEnable: true,
      });
      state.vehicleMap.addControl(new window.AMap.Scale());
      $("mapPlaceholder").classList.add("hidden");
      if (state.pendingNavigationHistory) {
        const pending = state.pendingNavigationHistory;
        renderNavigationHistory(pending.history, pending.sessionId);
      } else if (state.pendingNavigation) {
        renderNavigationOnMap(state.pendingNavigation);
      }
    } catch (_) {
      setMapPlaceholder(
        "高德地图加载失败",
        "请检查 Web 端 Key、安全密钥、绑定域名和云端网络，然后刷新页面重试。",
        true,
      );
    }
  }

  function navigationPosition(navigation, callback) {
    const raw = [Number(navigation.longitude), Number(navigation.latitude)];
    if (navigation.coordinate_system === "GCJ02") {
      callback(raw);
      return;
    }
    state.amap.convertFrom(raw, "gps", (status, result) => {
      if (status === "complete" && result && result.info === "ok" && result.locations && result.locations[0]) {
        callback(result.locations[0]);
      } else {
        callback(raw);
      }
    });
  }

  function squaredSegmentDistance(point, start, end) {
    let x = start.x;
    let y = start.y;
    let dx = end.x - x;
    let dy = end.y - y;
    if (dx !== 0 || dy !== 0) {
      const ratio = ((point.x - x) * dx + (point.y - y) * dy) / (dx * dx + dy * dy);
      if (ratio > 1) {
        x = end.x;
        y = end.y;
      } else if (ratio > 0) {
        x += dx * ratio;
        y += dy * ratio;
      }
    }
    dx = point.x - x;
    dy = point.y - y;
    return dx * dx + dy * dy;
  }

  function navigationSegmentDeviationMeters(point, start, end) {
    const latitudeScale = Math.cos(Number(point.latitude) * Math.PI / 180) * 111320;
    const project = (navigation) => ({
      x: Number(navigation.longitude) * latitudeScale,
      y: Number(navigation.latitude) * 110540,
    });
    return Math.sqrt(squaredSegmentDistance(project(point), project(start), project(end)));
  }

  function simplifyNavigationHistory(history, toleranceMeters = 2, maxPoints = 1200) {
    const valid = (Array.isArray(history) ? history : []).filter((point) => (
      Number.isFinite(Number(point.latitude)) && Number.isFinite(Number(point.longitude))
    ));
    const unique = valid.filter((point, index) => index === 0
      || Number(point.longitude) !== Number(valid[index - 1].longitude)
      || Number(point.latitude) !== Number(valid[index - 1].latitude));
    if (unique.length <= 2) return unique;

    const latitudeScale = Math.cos(Number(unique[0].latitude) * Math.PI / 180) * 111320;
    const projected = unique.map((point) => ({
      point,
      x: Number(point.longitude) * latitudeScale,
      y: Number(point.latitude) * 110540,
    }));

    function simplifyAtTolerance(tolerance) {
      const keep = new Uint8Array(projected.length);
      keep[0] = 1;
      keep[projected.length - 1] = 1;
      const stack = [[0, projected.length - 1]];
      const squaredTolerance = tolerance * tolerance;
      while (stack.length) {
        const [first, last] = stack.pop();
        let farthestIndex = 0;
        let farthestDistance = squaredTolerance;
        for (let index = first + 1; index < last; index += 1) {
          const distance = squaredSegmentDistance(projected[index], projected[first], projected[last]);
          if (distance > farthestDistance) {
            farthestDistance = distance;
            farthestIndex = index;
          }
        }
        if (farthestIndex) {
          keep[farthestIndex] = 1;
          stack.push([first, farthestIndex], [farthestIndex, last]);
        }
      }
      return projected.filter((_point, index) => keep[index]).map((entry) => entry.point);
    }

    let tolerance = toleranceMeters;
    let simplified = simplifyAtTolerance(tolerance);
    while (simplified.length > maxPoints && tolerance < 2048) {
      tolerance *= 2;
      simplified = simplifyAtTolerance(tolerance);
    }
    if (simplified.length <= maxPoints) return simplified;
    const sampled = [simplified[0]];
    const step = (simplified.length - 1) / (maxPoints - 1);
    for (let index = 1; index < maxPoints - 1; index += 1) {
      sampled.push(simplified[Math.round(index * step)]);
    }
    sampled.push(simplified[simplified.length - 1]);
    return sampled;
  }

  async function convertNavigationHistory(history) {
    const positions = new Array(history.length);
    const pending = [];
    history.forEach((navigation, index) => {
      const raw = [Number(navigation.longitude), Number(navigation.latitude)];
      if (navigation.coordinate_system === "GCJ02") positions[index] = raw;
      else pending.push({ index, raw });
    });
    const batches = [];
    for (let offset = 0; offset < pending.length; offset += 40) {
      batches.push(pending.slice(offset, offset + 40));
    }
    await Promise.all(batches.map((batch) => new Promise((resolve) => {
      state.amap.convertFrom(batch.map((entry) => entry.raw), "gps", (status, result) => {
        const converted = status === "complete" && result && result.info === "ok"
          ? result.locations : null;
        batch.forEach((entry, index) => {
          positions[entry.index] = converted && converted[index] ? converted[index] : entry.raw;
        });
        resolve();
      });
    })));
    return positions;
  }

  async function renderNavigationHistory(history, sessionId) {
    state.pendingNavigationHistory = { history, sessionId };
    if (!state.vehicleMap || !state.amap) return;
    const filter = new window.VShieldNavigationFilter.NavigationFilter();
    const alreadyFiltered = history.every((point) => point._mapFiltered);
    const filteredHistory = alreadyFiltered ? history : history
      .map((point) => filter.accept(point)).filter(Boolean)
      .map((point) => ({ ...point, _mapFiltered: true }));
    if (alreadyFiltered) filteredHistory.forEach((point) => filter.accept(point));
    const simplified = simplifyNavigationHistory(filteredHistory);
    if (!simplified.length) {
      state.pendingNavigationHistory = null;
      return;
    }
    const renderId = ++state.navigationHistoryRenderId;
    const updateId = ++state.navigationUpdateId;
    state.navigationHistoryLoading = true;
    state.pendingLiveNavigationPoints = [];
    const positions = await convertNavigationHistory(simplified);
    if (renderId !== state.navigationHistoryRenderId || updateId !== state.navigationUpdateId) return;
    state.navigationFilter = filter;

    if (state.vehicleMarker) state.vehicleMap.remove(state.vehicleMarker);
    if (state.routeLine) state.vehicleMap.remove(state.routeLine);
    const latestNavigation = simplified[simplified.length - 1];
    const latestPosition = positions[positions.length - 1];
    const markerContent = createVehicleMarkerContent();
    state.vehicleMarker = new state.amap.Marker({
      position: latestPosition,
      content: markerContent,
      offset: new state.amap.Pixel(-17, -17),
      zIndex: 120,
    });
    state.routeLine = new state.amap.Polyline({
      path: positions,
      strokeColor: "#20d6e7",
      strokeWeight: 4,
      strokeOpacity: 0.72,
      lineJoin: "round",
      showDir: true,
    });
    state.vehicleMap.add([state.routeLine, state.vehicleMarker]);
    state.vehicleMap.setZoomAndCenter(17, latestPosition);
    markerContent.querySelector(".vehicle-heading").style.transform =
      `rotate(${Number(latestNavigation.heading_deg || 0)}deg)`;
    state.routePoints = positions;
    state.routeNavigationPoints = simplified;
    state.lastNavigationPointKey = [
      Number(latestNavigation.longitude), Number(latestNavigation.latitude),
    ].join(":");
    state.navigationSessionId = sessionId;
    state.navigationSourceKind = "edge";
    state.navigationTrackingActive = true;
    state.pendingNavigationHistory = null;
    state.navigationHistoryLoading = false;
    const pendingLivePoints = state.pendingLiveNavigationPoints;
    state.pendingLiveNavigationPoints = [];
    pendingLivePoints.forEach((navigation) => renderNavigationOnMap(navigation));
    if (!pendingLivePoints.length && state.latestMetrics.navigation) {
      renderNavigationOnMap(state.latestMetrics.navigation);
    }
  }

  function renderNavigationOnMap(navigation) {
    if (!state.vehicleMap || !state.amap) {
      state.pendingNavigation = navigation;
      return;
    }
    if (state.navigationHistoryLoading) {
      const lastPending = state.pendingLiveNavigationPoints[state.pendingLiveNavigationPoints.length - 1];
      if (!lastPending || lastPending.captured_at_ms !== navigation.captured_at_ms) {
        state.pendingLiveNavigationPoints.push(navigation);
      }
      return;
    }
    if (navigation.source !== "WEB-DEMO" && !navigation._mapFiltered) {
      navigation = state.navigationFilter.accept(navigation);
      if (!navigation) return;
      navigation = { ...navigation, _mapFiltered: true };
    }
    state.pendingNavigation = navigation;
    const pointKey = [
      Number(navigation.longitude),
      Number(navigation.latitude),
    ].join(":");
    const updateId = state.navigationUpdateId;
    const positionRequestId = ++state.navigationPositionRequestId;
    navigationPosition(navigation, (position) => {
      if (updateId !== state.navigationUpdateId
        || positionRequestId !== state.navigationPositionRequestId) return;
      if (!state.vehicleMarker) {
        const demoMarker = state.navigationSourceKind === "demo";
        const markerContent = createVehicleMarkerContent(demoMarker);
        state.vehicleMarker = new state.amap.Marker({
          position,
          content: markerContent,
          offset: demoMarker
            ? new state.amap.Pixel(-16, -28)
            : new state.amap.Pixel(-17, -17),
          zIndex: 120,
        });
        state.routeLine = new state.amap.Polyline({
          path: [position],
          strokeColor: "#20d6e7",
          strokeWeight: 4,
          strokeOpacity: 0.72,
          lineJoin: "round",
          showDir: true,
        });
        state.vehicleMap.add([state.routeLine, state.vehicleMarker]);
        state.vehicleMap.setZoomAndCenter(17, position);
      } else {
        state.vehicleMarker.setPosition(position);
        state.vehicleMap.panTo(position);
      }
      const heading = state.vehicleMarker.getContent().querySelector(".vehicle-heading");
      heading.style.transform = `rotate(${Number(navigation.heading_deg || 0)}deg)`;
      if (pointKey !== state.lastNavigationPointKey) {
        const rawPoints = state.routeNavigationPoints;
        const canReplaceLast = rawPoints.length >= 2
          && navigationSegmentDeviationMeters(
            rawPoints[rawPoints.length - 1], rawPoints[rawPoints.length - 2], navigation,
          ) <= 2;
        if (canReplaceLast) {
          rawPoints[rawPoints.length - 1] = navigation;
          state.routePoints[state.routePoints.length - 1] = position;
        } else {
          rawPoints.push(navigation);
          state.routePoints.push(position);
        }
        state.lastNavigationPointKey = pointKey;
        state.routeLine.setPath(state.routePoints);
        if (rawPoints.length > 1500) {
          renderNavigationHistory(rawPoints.slice(), state.navigationSessionId);
        }
      }
    });
  }

  function createVehicleMarkerContent(demoMarker = false) {
    const markerContent = document.createElement("div");
    markerContent.className = "vehicle-map-marker";
    if (demoMarker) {
      markerContent.classList.add("demo-navigation-car");
      markerContent.innerHTML = `
        <svg class="vehicle-heading demo-car-svg" viewBox="0 0 32 56" aria-hidden="true">
          <defs>
            <linearGradient id="demo-car-body" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stop-color="#ffffff" />
              <stop offset=".42" stop-color="#e8edf1" />
              <stop offset=".72" stop-color="#aeb8c0" />
              <stop offset="1" stop-color="#f8fafb" />
            </linearGradient>
            <linearGradient id="demo-car-glass" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#73808d" />
              <stop offset=".22" stop-color="#182430" />
              <stop offset="1" stop-color="#05090d" />
            </linearGradient>
            <linearGradient id="demo-car-roof" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stop-color="#aeb8c0" />
              <stop offset=".48" stop-color="#ffffff" />
              <stop offset="1" stop-color="#929da6" />
            </linearGradient>
          </defs>
          <ellipse class="demo-car-shadow" cx="16" cy="29" rx="12" ry="24" />
          <path class="demo-car-body" d="M16 1.2c5.1 0 8.7 3.2 10.1 8.4l1.6 7.2v28.3c0 6-4.5 9.7-11.7 9.7S4.3 51.1 4.3 45.1V16.8l1.6-7.2C7.3 4.4 10.9 1.2 16 1.2Z" />
          <path class="demo-car-hood" d="M7.6 16.5 9.2 8.8C10.3 5.3 12.5 3.5 16 3.5s5.7 1.8 6.8 5.3l1.6 7.7-3.2-2.2H10.8l-3.2 2.2Z" />
          <path class="demo-car-windshield" d="m8.4 18.1 3.1-4h9l3.1 4-1.5 10.1H9.9L8.4 18.1Z" />
          <path class="demo-car-roof" d="M10.2 29h11.6l.8 11.1-2.8 3.8h-7.6l-2.8-3.8.8-11.1Z" />
          <path class="demo-car-rear-glass" d="m9.8 41.2 2.7 3.5h7l2.7-3.5.9 5.2-3.3 2.5h-7.6l-3.3-2.5.9-5.2Z" />
          <path class="demo-car-highlight" d="M7.7 17.3 6.9 44c-.1 4.2 2.1 6.8 6.2 8.1M24.3 17.3l.8 26.7c.1 4.2-2.1 6.8-6.2 8.1" />
          <path class="demo-car-headlight" d="m8.1 9.7 3.3-3-1.3 5-2.4 1.3.4-3.3Zm15.8 0-3.3-3 1.3 5 2.4 1.3-.4-3.3Z" />
          <path class="demo-car-rear-trim" d="M10.2 49.2c3.8 1.7 7.8 1.7 11.6 0l-.7 2.2c-3.4 1.3-6.8 1.3-10.2 0l-.7-2.2Z" />
        </svg>`;
      return markerContent;
    }
    markerContent.innerHTML = `
      <svg class="vehicle-heading" viewBox="0 0 24 34" aria-hidden="true">
        <path class="vehicle-marker-wheel" d="M1 8h3v7H1zM20 8h3v7h-3zM1 21h3v7H1zM20 21h3v7h-3z" />
        <path class="vehicle-marker-body" d="M12 1 17.5 4.5c1.3.8 2.2 2.3 2.3 3.8l.7 19.5c.1 2.8-2.1 5.2-4.9 5.2H8.4c-2.8 0-5-2.4-4.9-5.2l.7-19.5c.1-1.5 1-3 2.3-3.8L12 1Z" />
        <path class="vehicle-marker-glass" d="m7 8.5 2-3h6l2 3 .5 5.5h-11L7 8.5Zm-.3 16h10.6l-.2 4.4H6.9l-.2-4.4Z" />
        <path class="vehicle-marker-cabin" d="M6.5 16h11l-.3 6.1H6.8L6.5 16Z" />
        <path class="vehicle-marker-light" d="M6.1 6.9 8 5.3l-.7 2.9-1.2-1.3Zm11.8 0L16 5.3l.7 2.9 1.2-1.3Z" />
      </svg>`;
    return markerContent;
  }

  function formatNavigationAge(epoch) {
    if (!epoch) return "—";
    const ageSeconds = Math.max(0, Math.round((Date.now() - Number(epoch)) / 1000));
    return ageSeconds < 2 ? "刚刚更新" : `${ageSeconds} 秒前`;
  }

  function navigationIsFresh(navigation) {
    if (!navigation) return false;
    const capturedAt = Number(navigation.captured_at_ms || 0);
    return navigation.status === "online"
      && capturedAt > 0
      && Date.now() - capturedAt < 15000;
  }

  function updateNavigation(navigation, domains) {
    const chassisSpeed = domains && domains.chassis && domains.chassis.speed_kph != null
      ? Number(domains.chassis.speed_kph) : NaN;
    const hasPosition = navigation
      && Number.isFinite(Number(navigation.latitude))
      && Number.isFinite(Number(navigation.longitude));
    const navigationSpeed = hasPosition && navigation.speed_kph != null
      ? Number(navigation.speed_kph) : NaN;
    const speed = Number.isFinite(navigationSpeed) ? navigationSpeed : chassisSpeed;
    $("vehicleSpeed").textContent = Number.isFinite(speed) ? Math.max(0, speed).toFixed(1) : "—";
    $("speedSource").textContent = Number.isFinite(navigationSpeed)
      ? MAP_DEMO_MODE && navigation?.source === "WEB-DEMO" ? "网页模拟轨迹" : "边缘端 GNSS / CAN"
      : Number.isFinite(chassisSpeed) ? "底盘域 CAN" : "等待边缘端";
    if (!hasPosition) return;

    const demoNavigation = MAP_DEMO_MODE && navigation.source === "WEB-DEMO";
    const sourceKind = demoNavigation ? "demo" : "edge";
    if (state.navigationSourceKind && state.navigationSourceKind !== sourceKind) {
      state.routePoints = [];
      state.navigationFilter.reset();
      if (state.vehicleMap) {
        if (state.vehicleMarker) state.vehicleMap.remove(state.vehicleMarker);
        if (state.routeLine) state.vehicleMap.remove(state.routeLine);
      }
      state.vehicleMarker = null;
      state.routeLine = null;
    }
    state.navigationSourceKind = sourceKind;

    const online = navigationIsFresh(navigation);
    $("navigationDataSourceTag").textContent = demoNavigation
      ? "数据源：WEB-DEMO 模拟轨迹"
      : "数据源：边缘端 GNSS / CAN";
    $("vehicleLongitude").textContent = Number(navigation.longitude).toFixed(6);
    $("vehicleLatitude").textContent = Number(navigation.latitude).toFixed(6);
    $("vehicleHeading").textContent = navigation.heading_deg == null ? "—" : `${Number(navigation.heading_deg).toFixed(1)}°`;
    $("vehicleAccuracy").textContent = navigation.accuracy_m == null ? "—" : `± ${Number(navigation.accuracy_m).toFixed(1)} m`;
    $("coordinateSystem").textContent = navigation.coordinate_system === "GCJ02" ? "GCJ-02" : "WGS-84 → GCJ-02";
    $("navigationSource").textContent = `${navigation.source || "GNSS"} · ${navigation.coordinate_system || "WGS84"}`;
    $("navigationTime").textContent = formatFrameTime(navigation.captured_at_ms);
    $("navigationAge").textContent = formatNavigationAge(navigation.captured_at_ms);
    $("navigationPulse").classList.toggle("online", online);
    $("navigationStatus").className = `tag ${online ? "online" : "stale"}`;
    $("navigationStatus").textContent = online
      ? demoNavigation ? "地图演示运行中" : "边缘端定位在线"
      : "定位数据已过期";
    $("navigationHeadingStatus").classList.toggle("active", online);
    $("navigationHeadingStatus").textContent = online ? "实时定位" : "定位已过期";
    if (online) {
      state.navigationTrackingActive = true;
      renderNavigationOnMap(navigation);
    }
  }

  function mapDemoHeading(current, next) {
    const averageLatitude = (current[1] + next[1]) * Math.PI / 360;
    const east = (next[0] - current[0]) * Math.cos(averageLatitude);
    const north = next[1] - current[1];
    return (Math.atan2(east, north) * 180 / Math.PI + 360) % 360;
  }

  function startMapDemo() {
    if (!MAP_DEMO_MODE || state.mapDemoTimer) return;
    const update = () => {
      const current = MAP_DEMO_POINTS[state.mapDemoIndex];
      const nextIndex = (state.mapDemoIndex + 1) % MAP_DEMO_POINTS.length;
      const next = MAP_DEMO_POINTS[nextIndex];
      updateNavigation({
        longitude: current[0],
        latitude: current[1],
        coordinate_system: "GCJ02",
        heading_deg: mapDemoHeading(current, next),
        speed_kph: 20,
        accuracy_m: 1,
        source: "WEB-DEMO",
        status: "online",
        captured_at_ms: Date.now(),
      }, {});
      state.mapDemoIndex = nextIndex;
    };
    update();
    state.mapDemoTimer = window.setInterval(update, 1000);
  }

  function preferredNavigation() {
    return state.latestMetrics.navigation || null;
  }

  function applyPreferredNavigation() {
    updateNavigation(preferredNavigation(), state.latestMetrics.domains || {});
  }

  function resetNavigationView() {
    state.pendingNavigation = null;
    state.pendingNavigationHistory = null;
    state.navigationUpdateId += 1;
    state.navigationHistoryRenderId += 1;
    state.navigationHistoryLoading = false;
    state.pendingLiveNavigationPoints = [];
    state.routePoints = [];
    state.routeNavigationPoints = [];
    state.navigationFilter.reset();
    state.lastNavigationPointKey = null;
    state.navigationTrackingActive = false;
    state.navigationSessionId = null;
    if (state.vehicleMap) {
      if (state.vehicleMarker) state.vehicleMap.remove(state.vehicleMarker);
      if (state.routeLine) state.vehicleMap.remove(state.routeLine);
      state.vehicleMap.setZoomAndCenter(4, [104.1954, 35.8617]);
    }
    state.vehicleMarker = null;
    state.routeLine = null;
    state.navigationSourceKind = null;
    $("vehicleSpeed").textContent = "—";
    $("speedSource").textContent = "等待边缘端";
    $("vehicleLongitude").textContent = "—";
    $("vehicleLatitude").textContent = "—";
    $("vehicleHeading").textContent = "—";
    $("vehicleAccuracy").textContent = "—";
    $("coordinateSystem").textContent = "—";
    $("navigationSource").textContent = "GNSS / CAN 数据待接入";
    $("navigationDataSourceTag").textContent = "数据源：边缘端 GNSS / CAN";
    $("navigationTime").textContent = "--:--:--";
    $("navigationAge").textContent = "—";
    $("navigationPulse").classList.remove("online");
    $("navigationStatus").className = "tag";
    $("navigationStatus").textContent = "等待定位数据";
    $("navigationHeadingStatus").classList.remove("active");
    $("navigationHeadingStatus").textContent = "定位待接入";
  }

  function destroyMediaSource(preserveLastFrame = false) {
    let heldLastFrame = false;
    if (preserveLastFrame && video.videoWidth && video.videoHeight) {
      try {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        context.drawImage(video, 0, 0, canvas.width, canvas.height);
        heldLastFrame = true;
      } catch (_) {
        heldLastFrame = false;
      }
    }
    const previousSourceBuffer = state.sourceBuffer;
    if (previousSourceBuffer && state.sourceBufferUpdateHandler) {
      previousSourceBuffer.removeEventListener("updateend", state.sourceBufferUpdateHandler);
    }
    if (previousSourceBuffer?.updating) {
      try { previousSourceBuffer.abort(); } catch (_) { /* It may already be detached. */ }
    }
    state.mediaQueue = [];
    state.appendingMedia = null;
    state.sourceBufferUpdateHandler = null;
    state.sourceBuffer = null;
    state.mediaSource = null;
    state.mediaMime = null;
    state.h264Active = false;
    state.h264Started = false;
    state.latestMediaCreatedAt = 0;
    state.latestReceivedMediaCreatedAt = 0;
    state.lastMediaSequence = null;
    state.mseLagStartedAt = 0;
    state.mseSeekAttemptAt = 0;
    state.h264Rebuffering = false;
    state.decoderCapabilityKey = null;
    state.decoderAccelerationLabel = "解码方式检测中";
    video.playbackRate = 1;
    video.pause();
    video.removeAttribute("src");
    video.load();
    video.classList.add("hidden");
    canvas.style.display = "block";
    $("videoPlaceholder").classList.toggle("hidden", heldLastFrame);
    $("videoStage").classList.toggle("has-video", heldLastFrame);
    $("sequenceTag").textContent = "SEG —";
    $("overlayTimestamp").textContent = "--:--:--.---";
    if (state.mediaUrl) URL.revokeObjectURL(state.mediaUrl);
    state.mediaUrl = null;
  }

  function initContainsFourCc(buffer, fourCc) {
    const bytes = new Uint8Array(buffer);
    const target = [...fourCc].map((character) => character.charCodeAt(0));
    for (let index = 0; index <= bytes.length - target.length; index += 1) {
      if (target.every((value, offset) => bytes[index + offset] === value)) return true;
    }
    return false;
  }

  function mediaMimeFromInit(buffer) {
    if (initContainsFourCc(buffer, "hvcC") || initContainsFourCc(buffer, "hvc1") || initContainsFourCc(buffer, "hev1")) {
      return HEVC_MIMES.find((mime) => MediaSourceType.isTypeSupported(mime)) || null;
    }
    return MediaSourceType.isTypeSupported(H264_MIME) ? H264_MIME : null;
  }

  function ensureMediaSourceBuffer() {
    if (
      state.sourceBuffer
      || !state.mediaMime
      || !state.mediaSource
      || state.mediaSource.readyState !== "open"
    ) return;
    try {
      const sourceBuffer = state.mediaSource.addSourceBuffer(state.mediaMime);
      state.sourceBuffer = sourceBuffer;
      sourceBuffer.mode = "segments";
      state.sourceBufferUpdateHandler = () => {
        if (state.sourceBuffer !== sourceBuffer) return;
        onMediaUpdateEnd();
      };
      sourceBuffer.addEventListener("updateend", state.sourceBufferUpdateHandler);
      appendNextMediaSegment();
    } catch (_) {
      setConnection(false, state.mediaMime.includes("hvc1") || state.mediaMime.includes("hev1")
        ? "浏览器不支持 H.265/HEVC 播放"
        : "浏览器不支持 H.264 播放");
    }
  }

  function prepareMediaSource(mime = null, preserveLastFrame = false) {
    destroyMediaSource(preserveLastFrame);
    state.mediaMime = mime;
    const mediaSource = new MediaSourceType();
    state.mediaSource = mediaSource;
    state.mediaUrl = URL.createObjectURL(mediaSource);
    video.src = state.mediaUrl;
    mediaSource.addEventListener("sourceopen", () => {
      if (state.mediaSource !== mediaSource) return;
      ensureMediaSourceBuffer();
    }, { once: true });
  }

  function enqueueFmp4(event) {
    const buffer = event.data;
    if (!(buffer instanceof ArrayBuffer) || buffer.byteLength <= FMP4_HEADER_SIZE) return;
    const view = new DataView(buffer);
    const magic = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
    if (magic !== "FMP4") return;
    const item = {
      kind: view.getUint8(4),
      sequence: view.getUint32(5, false),
      createdAt: Number(view.getBigUint64(9, false)),
      payload: buffer.slice(FMP4_HEADER_SIZE),
    };
    if (item.kind === 0) {
      const mime = mediaMimeFromInit(item.payload);
      if (!mime) {
        state.mediaQueue = [];
        setConnection(false, "当前浏览器不支持摄像头的 H.265/HEVC 格式");
        return;
      }
      // FFmpeg or the edge uplink restarted. Rebuild MSE so an old timestamp
      // range cannot leave playback stalled in a discontinuity.
      if (state.h264Started || state.h264Active || (state.mediaMime && state.mediaMime !== mime)) {
        prepareMediaSource(mime, true);
      } else {
        state.mediaMime = mime;
        ensureMediaSourceBuffer();
      }
      state.mediaQueue = [];
    } else {
      state.latestReceivedMediaCreatedAt = Math.max(
        state.latestReceivedMediaCreatedAt,
        item.createdAt,
      );
    }
    state.mediaQueue.push(item);
    const pendingMedia = [state.appendingMedia, ...state.mediaQueue]
      .filter((pending) => pending?.kind === 1);
    if (pendingMedia.length > 1) {
      const oldestCreatedAt = Math.min(...pendingMedia.map((pending) => pending.createdAt));
      const pendingSeconds = (
        state.latestReceivedMediaCreatedAt - oldestCreatedAt
      ) / 1000;
      if (pendingSeconds > H264_MAX_PENDING_SECONDS) {
        requestLiveRecovery("浏览器视频队列超过20秒，正在重建连续播放缓冲");
        return;
      }
    }
    // Do not discard an intermediate media segment here. Dropping one creates
    // a timestamp hole in MSE and causes exactly the stop-at-each-segment issue.
    appendNextMediaSegment();
  }

  function appendNextMediaSegment() {
    const sourceBuffer = state.sourceBuffer;
    if (!sourceBuffer || sourceBuffer.updating || !state.mediaQueue.length) return;
    const item = state.mediaQueue.shift();
    state.appendingMedia = item;
    try {
      sourceBuffer.appendBuffer(item.payload);
    } catch (_) {
      state.appendingMedia = null;
      if (state.mediaQueue.length) setTimeout(appendNextMediaSegment, 100);
    }
  }

  function onMediaUpdateEnd() {
    const item = state.appendingMedia;
    state.appendingMedia = null;
    if (item && item.kind === 1) {
      state.latestMediaCreatedAt = item.createdAt;
      state.lastMediaSequence = item.sequence;
      state.lastFrameAt = Date.now();
      $("sequenceTag").textContent = `SEG ${item.sequence.toLocaleString()}`;
      $("overlayTimestamp").textContent = formatFrameTime(item.createdAt);
    }
    if (state.sourceBuffer && state.sourceBuffer.buffered.length) {
      const ranges = state.sourceBuffer.buffered;
      const start = ranges.start(0);
      const end = ranges.end(ranges.length - 1);
      const ahead = Math.max(0, end - (video.currentTime || start));
      const bufferedDuration = end - start;
      if (!state.h264Started && bufferedDuration >= H264_TARGET_BUFFER_SECONDS) {
        video.currentTime = playbackPolicy.startTime(start, end);
        state.h264Started = true;
        state.h264Rebuffering = false;
        video.play().catch(() => {});
      } else if (state.h264Started && state.h264Rebuffering && ahead >= H264_RESUME_BUFFER_SECONDS) {
        state.h264Rebuffering = false;
        video.play().catch(() => {});
      }
      // Do not seek based on wall-clock latency here.  The previous policy
      // sought to the end after every one-second fragment whenever transport
      // latency exceeded five seconds, which made motion visibly stutter.
      // monitorLivePlayback() handles only genuine MSE backlog.
      if (state.h264Started && start < video.currentTime - 10 && !state.sourceBuffer.updating) {
        state.sourceBuffer.remove(start, video.currentTime - 8);
        return;
      }
    }
    appendNextMediaSegment();
  }

  video.addEventListener("playing", () => {
    state.h264Active = true;
    state.h264Rebuffering = false;
    if (state.decoderAccelerationLabel === "解码能力未确认") {
      state.decoderAccelerationLabel = "画面已播放 · 解码方式未知";
    }
    refreshH264StreamProfile();
    video.classList.remove("hidden");
    canvas.style.display = "none";
    $("videoPlaceholder").classList.add("hidden");
    $("videoStage").classList.add("has-video");
    setConnection(true, "压缩码流连续播放");
  });

  video.addEventListener("loadedmetadata", () => refreshH264StreamProfile());
  video.addEventListener("resize", () => refreshH264StreamProfile());

  video.addEventListener("waiting", () => {
    if (!state.h264Started) return;
    state.h264Rebuffering = true;
    setConnection(true, "网络抖动，正在补充连续缓冲");
  });

  video.addEventListener("stalled", () => {
    if (state.h264Started) state.h264Rebuffering = true;
  });

  video.addEventListener("error", () => {
    const code = video.error ? video.error.code : 0;
    const labels = {
      1: "视频加载被中止",
      2: "视频网络读取失败",
      3: "浏览器无法解码 H.265/HEVC",
      4: "浏览器不支持该视频格式",
    };
    setConnection(false, labels[code] || "视频播放失败");
  });

  video.addEventListener("timeupdate", () => {
    if (!state.h264Active || !state.latestMediaCreatedAt || video.paused) return;
    let ahead = 0;
    if (video.buffered.length) ahead = Math.max(0, video.buffered.end(video.buffered.length - 1) - video.currentTime);
    const latency = Math.max(0, Date.now() - state.latestMediaCreatedAt + ahead * 1000);
    state.playbackLatency = latency;
    state.lastPlaybackLatencyAt = Date.now();
    latencyStats.observe(latency);
    $("latencyValue").textContent = Math.round(latency);
    updateLatencyState(latency);
    monitorEndToEndLatency(latency);
  });

  async function connect({ preserveLastFrame = false } = {}) {
    const generation = ++state.connectGeneration;
    clearTimeout(state.reconnectTimer);
    clearTimeout(state.liveRecoveryTimer);
    state.liveRecoveryTimer = null;
    closeSockets();
    state.wifiMetricsAt = 0;
    updateWifi(state.latestMetrics.wifi || {});
    const fmp4Supported = Boolean(MediaSourceType);
    resetPlayback({ resetMedia: !fmp4Supported, preserveLastFrame });
    setConnection(false, "正在连接");
    if (fmp4Supported) prepareMediaSource(null, preserveLastFrame);
    if (!fmp4Supported && state.cameraId === "camera-002") {
      setConnection(false, "当前浏览器不支持第二路 fMP4 视频");
      return;
    }
    const livePath = fmp4Supported ? "/ws/live-fmp4/" : "/ws/live/";
    let videoAccess;
    try {
      const response = await fetch(`/api/video-ticket?vehicle_id=${encodeURIComponent(state.vehicleId)}&camera_id=${encodeURIComponent(state.cameraId)}`);
      if (!response.ok) throw new Error("video ticket request failed");
      videoAccess = await response.json();
    } catch (_) {
      if (generation === state.connectGeneration) {
        setConnection(false, "视频隧道连接准备失败");
        scheduleReconnect();
      }
      return;
    }
    if (generation !== state.connectGeneration) return;
    const videoUrl = `${videoAccess.ws_base}${livePath}${encodeURIComponent(state.vehicleId)}?camera_id=${encodeURIComponent(state.cameraId)}&ticket=${encodeURIComponent(videoAccess.ticket)}`;
    const liveSocket = new WebSocket(videoUrl);
    state.liveSocket = liveSocket;
    liveSocket.binaryType = "arraybuffer";
    liveSocket.onmessage = fmp4Supported ? enqueueFmp4 : enqueueFrame;
    liveSocket.onopen = () => {
      if (state.liveSocket !== liveSocket) return;
      state.liveConnectedAt = Date.now();
      setConnection(false, "等待车端");
    };
    liveSocket.onclose = () => {
      if (state.liveSocket !== liveSocket) return;
      scheduleReconnect();
    };
    liveSocket.onerror = () => liveSocket.close();
    const metricsSocket = new WebSocket(wsUrl(`/ws/metrics/${encodeURIComponent(state.vehicleId)}?camera_id=${encodeURIComponent(state.cameraId)}`));
    state.metricsSocket = metricsSocket;
    state.wifiConnectAt = Date.now();
    metricsSocket.onmessage = (event) => {
      if (state.metricsSocket !== metricsSocket) return;
      try {
        const metrics = JSON.parse(event.data);
        state.wifiMetricsAt = Date.now();
        updateMetrics(metrics);
      } catch (_) { /* Ignore malformed telemetry. */ }
    };
    metricsSocket.onclose = () => {
      if (state.metricsSocket !== metricsSocket) return;
      state.wifiMetricsAt = 0;
      state.wifiConnectAt = 0;
      updateWifi(state.latestMetrics.wifi || {});
      scheduleReconnect();
    };
    metricsSocket.onerror = () => metricsSocket.close();
  }

  function closeSockets() {
    for (const socket of [state.liveSocket, state.metricsSocket]) {
      if (socket) { socket.onclose = null; socket.onmessage = null; socket.onerror = null; socket.close(); }
    }
    state.liveSocket = null;
    state.metricsSocket = null;
    state.liveConnectedAt = 0;
  }

  function sequenceLag(newest, current) {
    return playbackPolicy.sequenceLag(newest, current);
  }

  function requestLiveRecovery(
    reason,
    { preserveLastFrame = true, cooldownMs = H264_RECOVERY_COOLDOWN_MS } = {},
  ) {
    const now = Date.now();
    const latencyRecoveryCoolingDown = state.latencyRecoveryAt
      && now - state.latencyRecoveryAt < H264_LATENCY_RECOVERY_COOLDOWN_MS;
    if (
      state.liveRecoveryTimer
      || latencyRecoveryCoolingDown
      || now - state.liveRecoveryAt < cooldownMs
    ) {
      return false;
    }
    state.liveRecoveryAt = now;
    state.sequenceLagStartedAt = 0;
    setConnection(false, reason || "正在追赶直播");
    state.liveRecoveryTimer = setTimeout(() => {
      state.liveRecoveryTimer = null;
      connect({ preserveLastFrame });
    }, 0);
    return true;
  }

  function monitorEndToEndLatency(latency) {
    const now = Date.now();
    const streamOnline = state.latestMetrics.status === "online";
    if (
      !state.h264Active
      || !streamOnline
      || latency <= H264_MAX_END_TO_END_LATENCY_MS
    ) {
      state.latencyThresholdStartedAt = 0;
      return;
    }
    if (now - state.latencyRecoveryAt < H264_LATENCY_RECOVERY_COOLDOWN_MS) {
      state.latencyThresholdStartedAt = 0;
      return;
    }
    if (!state.latencyThresholdStartedAt) {
      state.latencyThresholdStartedAt = now;
      return;
    }
    if (now - state.latencyThresholdStartedAt < H264_LATENCY_RECOVERY_GRACE_MS) return;
    const requested = requestLiveRecovery(
      "端到端延迟持续超过10秒，正在保持最后画面并重建直播",
      {
        preserveLastFrame: true,
        cooldownMs: H264_LATENCY_RECOVERY_COOLDOWN_MS,
      },
    );
    if (requested) {
      state.latencyRecoveryAt = now;
      state.latencyThresholdStartedAt = 0;
    }
  }

  function latestBufferedPosition() {
    if (!video.buffered.length) return null;
    const index = video.buffered.length - 1;
    const start = video.buffered.start(index);
    const end = video.buffered.end(index);
    return {
      start,
      end,
      ahead: Math.max(0, end - (video.currentTime || start)),
    };
  }

  function monitorLivePlayback(forceCheck = false) {
    const buffered = latestBufferedPosition();
    const streamOnline = state.latestMetrics.status === "online";
    if (!state.h264Active || !streamOnline || !buffered) {
      video.playbackRate = 1;
      state.mseLagStartedAt = 0;
      state.mseSeekAttemptAt = 0;
      return;
    }
    // Gently consume accumulated media without dropping frames. A 4% speed-up
    // is visually smooth and removes one second of backlog in about 25 seconds.
    video.playbackRate = buffered.ahead > H264_CATCHUP_BUFFER_SECONDS
      ? H264_CATCHUP_PLAYBACK_RATE
      : 1;
    if (buffered.ahead <= H264_MAX_BUFFER_AHEAD_SECONDS) {
      state.mseLagStartedAt = 0;
      state.mseSeekAttemptAt = 0;
      return;
    }

    const now = Date.now();
    if (!state.mseLagStartedAt) {
      state.mseLagStartedAt = forceCheck
        ? now - H264_BUFFER_LAG_GRACE_MS
        : now;
    }
    if (now - state.mseLagStartedAt < H264_BUFFER_LAG_GRACE_MS) return;

    if (!state.mseSeekAttemptAt) {
      state.mseSeekAttemptAt = now;
      try {
        video.playbackRate = 1;
        video.currentTime = Math.max(
          buffered.start,
          buffered.end - H264_TARGET_BUFFER_SECONDS,
        );
        video.play().catch(() => {});
        setConnection(true, "播放积压过多，正在恢复连续缓冲");
      } catch (_) {
        requestLiveRecovery("无法跳转直播，正在重建视频连接");
      }
      return;
    }

    if (now - state.mseSeekAttemptAt >= H264_SEEK_RECOVERY_MS) {
      const afterSeek = latestBufferedPosition();
      if (afterSeek && afterSeek.ahead > H264_MAX_BUFFER_AHEAD_SECONDS) {
        requestLiveRecovery("浏览器播放缓冲仍超过20秒，正在重建直播");
      } else {
        state.mseLagStartedAt = 0;
        state.mseSeekAttemptAt = 0;
      }
    }
  }

  function scheduleReconnect() {
    setConnection(false, "连接中断");
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = setTimeout(() => connect({ preserveLastFrame: true }), 1800);
  }

  function enqueueFrame(event) {
    const buffer = event.data;
    if (!(buffer instanceof ArrayBuffer) || buffer.byteLength <= HEADER_SIZE) return;
    const view = new DataView(buffer);
    const magic = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
    if (magic !== "VCS1") return;
    const frame = {
      jpeg: buffer.slice(HEADER_SIZE),
      sequence: view.getUint32(4, false),
      capturedAt: Number(view.getBigUint64(8, false)),
      width: view.getUint16(24, false),
      height: view.getUint16(26, false),
      quality: view.getUint8(28),
    };
    state.frameQueue.push(frame);
    if (!state.bufferingStartedAt) state.bufferingStartedAt = performance.now();
    // 浏览器只承担短抖动整形，不再囤积长时间旧画面。
    while (
      state.frameQueue.length > 1
      && frame.capturedAt - state.frameQueue[0].capturedAt > 6000
    ) {
      state.frameQueue.shift();
    }
    schedulePlayback();
  }

  function resetPlayback({ resetMedia = true, preserveLastFrame = false } = {}) {
    if (resetMedia) destroyMediaSource(preserveLastFrame);
    state.frameQueue = [];
    state.decoderBusy = false;
    state.lastPresentedCaptureAt = 0;
    state.lastPlaybackWallAt = 0;
    state.playbackLatency = 0;
    state.lastPlaybackLatencyAt = 0;
    $("latencyValue").textContent = "—";
    $("latencyState").textContent = "等待播放画面";
    state.playbackStarted = false;
    state.bufferingStartedAt = 0;
    clearTimeout(state.playbackTimer);
    state.playbackTimer = null;
  }

  function schedulePlayback() {
    if (state.decoderBusy || state.playbackTimer != null || !state.frameQueue.length) return;
    if (!state.playbackStarted) {
      const bufferedDuration = state.frameQueue.length > 1
        ? state.frameQueue[state.frameQueue.length - 1].capturedAt - state.frameQueue[0].capturedAt
        : 0;
      const bufferingTime = performance.now() - state.bufferingStartedAt;
      if (bufferedDuration < 1000 && bufferingTime < 1500) {
        state.playbackTimer = setTimeout(() => {
          state.playbackTimer = null;
          schedulePlayback();
        }, 80);
        return;
      }
      state.playbackStarted = true;
    }
    const nextFrame = state.frameQueue[0];
    let delay = 0;
    if (state.lastPresentedCaptureAt && state.lastPlaybackWallAt) {
      const captureInterval = Math.max(10, Math.min(200, nextFrame.capturedAt - state.lastPresentedCaptureAt));
      const elapsed = performance.now() - state.lastPlaybackWallAt;
      delay = Math.max(0, captureInterval - elapsed);
    }
    state.playbackTimer = setTimeout(playbackTick, delay);
  }

  function playbackTick() {
    state.playbackTimer = null;
    if (state.decoderBusy) return;
    const frame = state.frameQueue.shift();
    if (!frame) return;
    decodeAndDraw(frame);
  }

  async function decodeAndDraw(frame) {
    state.decoderBusy = true;
    const blob = new Blob([frame.jpeg], { type: "image/jpeg" });
    try {
      if ("createImageBitmap" in window) {
        const bitmap = await createImageBitmap(blob);
        drawFrame(bitmap, frame);
        bitmap.close();
      } else {
        await drawFrameWithImage(blob, frame);
      }
    } catch (_) {
      // 损坏帧直接跳过，下一播放节拍会继续使用最新帧。
    } finally {
      state.decoderBusy = false;
      schedulePlayback();
    }
  }

  function drawFrame(source, frame) {
    if (canvas.width !== frame.width || canvas.height !== frame.height) {
      canvas.width = frame.width;
      canvas.height = frame.height;
    }
    context.drawImage(source, 0, 0, canvas.width, canvas.height);
    const now = Date.now();
    const latency = Math.max(0, now - frame.capturedAt);
    state.playbackLatency = latency;
    state.lastPlaybackLatencyAt = now;
    state.lastFrameAt = now;
    state.lastPresentedCaptureAt = frame.capturedAt;
    state.lastPlaybackWallAt = performance.now();
    state.frameTimes.push(now);
    state.frameTimes = state.frameTimes.filter((value) => now - value < 1000);
    $("videoPlaceholder").classList.add("hidden");
    $("videoStage").classList.add("has-video");
    $("sequenceTag").textContent = `SEQ ${frame.sequence.toLocaleString()}`;
    $("overlayTimestamp").textContent = formatFrameTime(frame.capturedAt);
    const bufferedSeconds = Number(state.latestMetrics.send_queue_seconds || 0);
    $("streamProfile").textContent = `${frame.width} × ${frame.height} · JPEG Q${frame.quality} · ${bufferedSeconds.toFixed(1)}s 缓冲`;
    $("latencyValue").textContent = Math.round(latency);
    latencyStats.observe(latency);
    updateLatencyState(latency);
    setConnection(true, "车端在线");
  }

  function drawFrameWithImage(blob, frame) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      const objectUrl = URL.createObjectURL(blob);
      image.onload = () => { drawFrame(image, frame); URL.revokeObjectURL(objectUrl); resolve(); };
      image.onerror = () => { URL.revokeObjectURL(objectUrl); reject(new Error("jpeg decode failed")); };
      image.src = objectUrl;
    });
  }

  function updateH264StreamProfile(metrics = state.latestMetrics) {
    if (!String(metrics.stream_mode || "").includes("fmp4")) return;
    const width = video.videoWidth || Number(metrics.width) || 1280;
    const height = video.videoHeight || Number(metrics.height) || 720;
    const codecLabel = metrics.codec || "H.264/H.265";
    const fps = Number(metrics.encoded_fps || metrics.fps || 25);
    const passthrough = metrics.encoder === "copy";
    const profile = $("streamProfile");
    profile.textContent = `${width} × ${height} · ${codecLabel} · ${fps} FPS · ${H264_TARGET_BUFFER_SECONDS}s 缓冲 · ${passthrough ? "原码流低延迟透传" : "编码模式"} · ${state.decoderAccelerationLabel}`;
    profile.title = "解码方式由浏览器 MediaCapabilities 的 powerEfficient 能力评估；DevTools Media 面板可查看实际解码器名称";
  }

  async function detectHardwareDecoding(metrics = state.latestMetrics) {
    if (!String(metrics.stream_mode || "").includes("fmp4")) return;
    const width = video.videoWidth || Number(metrics.width) || 1280;
    const height = video.videoHeight || Number(metrics.height) || 720;
    const fps = Number(metrics.encoded_fps || metrics.fps || 25);
    const bitrate = Math.max(1, Number(metrics.bitrate_kbps || 2200) * 1000);
    const contentType = state.mediaMime;
    if (!contentType || !navigator.mediaCapabilities?.decodingInfo) {
      state.decoderAccelerationLabel = "解码方式未知";
      updateH264StreamProfile(metrics);
      return;
    }
    const capabilityKey = `${contentType}|${width}x${height}|${fps}|${bitrate}`;
    if (state.decoderCapabilityKey === capabilityKey) return;
    state.decoderCapabilityKey = capabilityKey;
    state.decoderAccelerationLabel = "解码方式检测中";
    updateH264StreamProfile(metrics);
    try {
      const capability = await navigator.mediaCapabilities.decodingInfo({
        type: "media-source",
        video: { contentType, width, height, bitrate, framerate: fps },
      });
      if (state.decoderCapabilityKey !== capabilityKey) return;
      state.decoderAccelerationLabel = capability.supported && capability.powerEfficient
        ? "硬件解码"
        : capability.supported
          ? "硬件解码未确认"
          : video.videoWidth && video.readyState >= 2
            ? "画面已播放 · 解码方式未知"
            : "解码能力未确认";
    } catch (_) {
      if (state.decoderCapabilityKey !== capabilityKey) return;
      state.decoderAccelerationLabel = "解码方式未知";
    }
    updateH264StreamProfile(metrics);
  }

  function refreshH264StreamProfile(metrics = state.latestMetrics) {
    updateH264StreamProfile(metrics);
    detectHardwareDecoding(metrics);
  }

  function updateMetrics(metrics) {
    state.latestMetrics = metrics;
    window.VShieldCockpit?.updateMetrics(metrics);
    const online = metrics.status === "online";
    if (online) setConnection(true, "车端在线");
    else if (Date.now() - state.lastFrameAt > 3500) setConnection(false, "等待车端");
    const fps = Number(metrics.fps || metrics.encoded_fps || state.frameTimes.length || 0);
    const kbps = Number(metrics.upload_kbps || 0);
    const playbackFresh = state.lastPlaybackLatencyAt
      && Date.now() - state.lastPlaybackLatencyAt < 3000;
    const latency = playbackFresh
      ? Math.max(Number(metrics.ingest_latency_ms || 0), state.playbackLatency || 0)
      : Number(metrics.ingest_latency_ms || 0);
    if (!playbackFresh) {
      $("latencyValue").textContent = "—";
      $("latencyState").textContent = "等待播放画面";
      $("latencyState").className = "";
    }
    $("fpsValue").textContent = fps ? fps.toFixed(1) : "—";
    $("bitrateValue").textContent = kbps ? (kbps / 1000).toFixed(2) : "—";
    const h264 = String(metrics.stream_mode || "").includes("fmp4");
    const cloudSequence = Number(metrics.sequence);
    if (
      h264
      && metrics.status === "online"
      && Number.isInteger(cloudSequence)
      && cloudSequence > 0
    ) {
      const lag = sequenceLag(cloudSequence, state.lastMediaSequence);
      const connectionAge = state.liveConnectedAt ? Date.now() - state.liveConnectedAt : 0;
      if (state.lastMediaSequence != null && lag > H264_MAX_SEQUENCE_LAG) {
        if (!state.sequenceLagStartedAt) state.sequenceLagStartedAt = Date.now();
        if (Date.now() - state.sequenceLagStartedAt >= H264_SEQUENCE_LAG_GRACE_MS) {
          requestLiveRecovery(`浏览器持续落后云端 ${lag} 个片段，正在重建连续播放缓冲`);
        }
      } else if (
        state.lastMediaSequence == null
        && state.liveConnectedAt
        && connectionAge > H264_CONNECT_GRACE_MS
      ) {
        requestLiveRecovery("云端已有视频，浏览器正在重新接入直播");
      } else {
        state.sequenceLagStartedAt = 0;
      }
    }
    const passthrough = metrics.encoder === "copy";
    const codecLabel = metrics.codec || "H.264/H.265";
    $("qualityLabel").textContent = h264 ? `${codecLabel} ${metrics.bitrate_kbps || "—"} Kbps` : `JPEG Q${metrics.jpeg_quality || "—"}`;
    $("frameSizeLabel").textContent = h264 && metrics.segment_bytes
      ? `${(metrics.segment_bytes / 1024).toFixed(0)} KB/片段`
      : metrics.frame_bytes ? `${(metrics.frame_bytes / 1024).toFixed(0)} KB/帧` : "— KB/帧";
    if (h264) {
      refreshH264StreamProfile(metrics);
    }
    const droppedFrames = Number(metrics.cloud_dropped_frames || 0)
      + Number(metrics.queue_dropped_frames || 0)
      + Number(metrics.stale_dropped_frames || 0);
    $("dropValue").textContent = droppedFrames.toLocaleString();
    $("viewerValue").textContent = metrics.viewer_count || 0;
    $("reconnectValue").textContent = Number(metrics.agent_reconnects || 0) + Number(metrics.capture_reconnects || 0);
    $("overlayTransport").textContent = (metrics.transport || "WS / JPEG").toUpperCase();
    const total = Math.max(1, Number(metrics.received_frames || 0) + droppedFrames);
    const dropRate = droppedFrames / total;
    const health = online ? Math.max(0, Math.round(100 - dropRate * 100 - Math.min(latency / 50, 8))) : 0;
    $("healthValue").textContent = online ? `${health}%` : "离线";
    $("healthBar").style.width = `${health}%`;
    state.latencyHistory.push(latency);
    state.rateHistory.push(kbps / 1000);
    state.latencyHistory = state.latencyHistory.slice(-40);
    state.rateHistory = state.rateHistory.slice(-40);
    updateFpsBars(fps);
    updateDomains(metrics.domains || {});
    // Navigation has its own independently supervised uploader.  A vehicle can
    // have fresh GNSS data while every camera/video uplink is disabled, so map
    // rendering must not be gated by the video-derived vehicle online status.
    if (!MAP_DEMO_MODE) {
      const sessionId = metrics.navigation_session_id || "legacy";
      if (sessionId !== state.navigationSessionId) {
        resetNavigationView();
        state.navigationSessionId = sessionId;
      }
      // A fresh metrics connection includes the current session's full route.
      // Restore it even when the latest GNSS fix is stale, so a page refresh
      // does not erase the route from the map.
      if (Array.isArray(metrics.navigation_history) && metrics.navigation_history.length) {
        renderNavigationHistory(metrics.navigation_history, sessionId);
      }
      applyPreferredNavigation();
    }
    updateBluetooth(metrics.bluetooth || {});
    updateWifi(metrics.wifi || {});
    $("lastRefresh").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
    drawChart();
  }

  function setBodyField(root, name, value) {
    const element = root.querySelector(`[data-body-field="${name}"]`);
    if (element) element.textContent = value;
  }

  // ===== 外部测试工具嵌入与执行日志桥接 =====
  const TOOL_SOURCE_HINT = "bluetooth-test-tools";

  function createToolBridge({ view, frameId, logs = true }) {
    const instance = {
      view,
      frameId,
      logs,
      timer: null,
      follow: false,
      context: { taskId: null, caseId: null, resultId: null },
    };

    instance.panel = () => document.querySelector(`[data-view-panel="${view}"]`);
    instance.frame = () => $(frameId) || instance.panel()?.querySelector("[data-tool-frame]");
    instance.node = (selector) => instance.panel()?.querySelector(selector) || null;
    instance.active = () => Boolean(instance.panel()?.classList.contains("active"));
    instance.expectedOrigin = () => {
      try { return new URL(instance.frame()?.dataset.src, location.href).origin; }
      catch (_) { return ""; }
    };
    instance.apiBase = () => {
      const origin = instance.expectedOrigin();
      return origin ? `${origin}/api` : "";
    };
    instance.setLabel = (text) => {
      const label = instance.node("[data-btlog-context]");
      if (label) label.textContent = text;
    };
    instance.formatContext = () => {
      const { taskId, caseId, resultId } = instance.context;
      if (taskId == null && caseId == null && resultId == null) return "暂无执行中任务";
      const parts = [];
      if (taskId != null) parts.push(`任务 ${taskId}`);
      if (caseId != null) parts.push(`用例 ${caseId}`);
      if (resultId != null) parts.push(`结果 ${resultId}`);
      return parts.join(" · ");
    };
    instance.renderEmpty = (text) => {
      const body = instance.node("[data-btlog-body]");
      if (body) body.innerHTML = `<div class="tool-logs-empty">${escapeHtml(text)}</div>`;
      const count = instance.node("[data-btlog-count]");
      if (count) count.textContent = "0 条";
    };
    instance.render = (rows) => {
      const body = instance.node("[data-btlog-body]");
      if (!body) return;
      const limit = 300;
      const visible = rows.slice(-limit);
      if (!visible.length) {
        instance.renderEmpty("当前任务暂无日志");
        return;
      }
      const stickToBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 48;
      body.innerHTML = visible.map((row) => {
        const type = String(row.type || "").trim() || "信息";
        const stamp = String(row.logTime || "");
        const time = stamp.length >= 19 ? stamp.slice(11, 19) : stamp;
        return `<div class="tool-log-row" data-type="${escapeHtml(type)}"><time>${escapeHtml(time)}</time><i>${escapeHtml(type)}</i><p>${escapeHtml(row.content || "")}</p></div>`;
      }).join("");
      const count = instance.node("[data-btlog-count]");
      if (count) count.textContent = rows.length > limit ? `${limit} / ${rows.length} 条` : `${rows.length} 条`;
      if (stickToBottom) body.scrollTop = body.scrollHeight;
    };
    instance.fetchLogs = async () => {
      const base = instance.apiBase();
      if (!base) return;
      if (instance.follow) {
        const response = await fetch(`${base}/embed/listTestLog?pageNum=1&pageSize=300&asc=0`, { cache: "no-store" });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json();
        const rows = Array.isArray(data?.rows) ? data.rows : [];
        const latest = rows.find((row) => Number(row.taskId) > 0);
        if (!latest) {
          instance.context = { taskId: null, caseId: null, resultId: null };
          instance.setLabel("暂无执行中任务");
          instance.renderEmpty("暂无执行中任务");
          return;
        }
        const hasCase = latest.caseId != null || latest.resultId != null;
        instance.context = {
          taskId: latest.taskId,
          caseId: hasCase ? (latest.caseId ?? null) : null,
          resultId: hasCase ? (latest.resultId ?? null) : null,
        };
        instance.setLabel(`${instance.formatContext()} · 跟随最新`);
        const { taskId, caseId, resultId } = instance.context;
        instance.render(rows.filter((row) => Number(row.taskId) === Number(taskId)
          && (caseId == null || row.caseId === caseId)
          && (resultId == null || row.resultId === resultId)).reverse());
        return;
      }
      const { taskId, caseId, resultId } = instance.context;
      if (taskId == null && resultId == null) {
        instance.renderEmpty("暂无执行中任务");
        return;
      }
      const query = new URLSearchParams({ pageNum: "1", pageSize: "500", asc: "1" });
      if (taskId != null) query.set("taskId", taskId);
      if (caseId != null) query.set("caseId", caseId);
      if (resultId != null) query.set("resultId", resultId);
      const response = await fetch(`${base}/embed/listTestLog?${query}`, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (!data?.success) throw new Error(data?.message || "日志查询失败");
      instance.render(Array.isArray(data.rows) ? data.rows : []);
    };
    instance.start = () => {
      if (!instance.logs || instance.timer) return;
      const tick = () => {
        if (document.hidden || !instance.active()) return;
        instance.fetchLogs().catch((error) => console.warn(`[tool-embed:${view}] 日志拉取失败`, error));
      };
      tick();
      instance.timer = setInterval(tick, 3000);
    };
    instance.stop = () => {
      if (!instance.timer) return;
      clearInterval(instance.timer);
      instance.timer = null;
    };
    instance.requestContext = () => {
      const frame = instance.frame();
      const origin = instance.expectedOrigin();
      if (!frame?.contentWindow || !origin) return;
      frame.contentWindow.postMessage(
        { source: TOOL_SOURCE_HINT, type: "bt-request-log-context", payload: {}, ts: Date.now() },
        origin,
      );
    };
    instance.ensureFrame = () => {
      const frame = instance.frame();
      if (!frame) return;
      const url = frame.dataset.src;
      instance.panel()?.querySelectorAll("[data-tool-url]").forEach((node) => {
        if (node.tagName === "A") node.href = url;
        else node.textContent = url;
      });
      if (!frame.getAttribute("src")) {
        frame.addEventListener("load", instance.requestContext, { once: true });
        frame.src = url;
      }
      instance.start();
    };
    instance.reload = () => {
      const frame = instance.frame();
      if (!frame) return;
      frame.src = "about:blank";
      setTimeout(() => { frame.src = frame.dataset.src; }, 60);
    };
    instance.applyContext = (payload) => {
      instance.context = {
        taskId: payload.taskId ?? null,
        caseId: payload.caseId ?? null,
        resultId: payload.resultId ?? null,
      };
      instance.setLabel(instance.formatContext());
    };
    return instance;
  }

  const toolBridges = {
    tools: createToolBridge({ view: "tools", frameId: "bt-tool-frame" }),
    "tools-wifi": createToolBridge({ view: "tools-wifi", frameId: "wifi-tool-frame" }),
    "tools-webscan": createToolBridge({ view: "tools-webscan", frameId: "webscan-tool-frame", logs: false }),
  };

  function toolBridgeForWindow(sourceWindow) {
    return Object.values(toolBridges).find((instance) => instance.frame()?.contentWindow === sourceWindow) || null;
  }

  function setupToolBridges() {
    window.addEventListener("message", (event) => {
      const data = event.data;
      const instance = toolBridgeForWindow(event.source)
        || (data?.source === TOOL_SOURCE_HINT ? toolBridges.tools : null);
      if (!instance || !data || typeof data !== "object") return;
      const expectedOrigin = instance.expectedOrigin();
      if (expectedOrigin && event.origin !== expectedOrigin) return;
      if (data.type === "bt-embed-ready") {
        if (instance.active()) instance.start();
      } else if (data.type === "bt-log-context") {
        instance.follow = false;
        instance.applyContext(data.payload || {});
        instance.start();
      } else if (data.type === "bt-log-context-clear") {
        instance.follow = false;
        instance.applyContext({});
        instance.renderEmpty("暂无执行中任务");
      }
    });
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) return;
      Object.values(toolBridges).forEach((instance) => {
        if (instance.active() && instance.timer) {
          instance.fetchLogs().catch((error) => console.warn(`[tool-embed:${instance.view}] 刷新失败`, error));
        }
      });
    });
    Object.values(toolBridges).forEach((instance) => {
      instance.node("[data-tool-reload]")?.addEventListener("click", instance.reload);
      instance.node("[data-btlog-bootstrap]")?.addEventListener("click", () => {
        instance.follow = true;
        instance.start();
        instance.fetchLogs().catch((error) => {
          console.warn(`[tool-embed:${instance.view}] 跟随最新任务失败`, error);
          instance.renderEmpty("跟随失败，请检查工具接口是否可达");
        });
      });
    });
  }

  function synchronizeBodyHazardBlink(root, hazardOn) {
    const targets = root.querySelectorAll([
      ".body-car-model .body-model-lamp.turn",
      '[data-body-light="TurnLeft"]',
      '[data-body-light="TurnRight"]',
      '[data-body-light="Hazard"]',
    ].join(","));
    const wasOn = root.dataset.bodyHazardActive === "true";

    if (!hazardOn) {
      targets.forEach((element) => element.classList.remove("body-hazard-sync"));
      root.dataset.bodyHazardActive = "false";
      return;
    }

    if (!wasOn) {
      targets.forEach((element) => element.classList.remove("body-hazard-sync"));
      // Force one shared animation start so the left and right lamps keep the same phase.
      void root.offsetWidth;
      targets.forEach((element) => element.classList.add("body-hazard-sync"));
    }
    root.dataset.bodyHazardActive = "true";
  }

  function renderBodyStatus(bodyStatus) {
    const root = document.querySelector('[data-domain-page="body"]');
    if (!root) return;

    const connected = bodyStatus.connected;
    root.classList.toggle("is-stale", !connected);

    setBodyField(root, "can_status", bodyStatus.canConnected ? "已连接" : "未连接");
    const canCard = root.querySelector(".body-metric-card.can");
    if (canCard) {
      canCard.classList.toggle("is-normal", bodyStatus.canConnected);
    }

    const updateTime = bodyStatus.timestamp == null ? "--" : formatFrameTime(bodyStatus.timestamp);
    setBodyField(root, "updated_at_ms", updateTime);
    const doors = [
      ["Door_FL", bodyStatus.doors.fl],
      ["Door_FR", bodyStatus.doors.fr],
      ["Door_RL", bodyStatus.doors.rl],
      ["Door_RR", bodyStatus.doors.rr],
    ];
    doors.forEach(([name, doorState]) => {
      const element = root.querySelector(`[data-body-door="${name}"]`);
      if (element) {
        element.classList.toggle("is-open", doorState === "OPEN");
        element.classList.toggle("is-closed", doorState === "CLOSED");
        element.querySelector("em").textContent = doorState === "OPEN" ? "开启" : doorState === "CLOSED" ? "关闭" : "未接入";
      }
      const modelDoor = root.querySelector(`[data-body-model-door="${name}"]`);
      if (modelDoor) {
        modelDoor.classList.toggle("is-open", doorState === "OPEN");
        modelDoor.classList.toggle("is-closed", doorState === "CLOSED");
      }
    });

    const lockElement = root.querySelector('[data-body-lock="CentralLockState"]');
    if (lockElement) {
      const isLocked = bodyStatus.centralLock === "LOCKED";
      const isUnlocked = bodyStatus.centralLock === "UNLOCKED";
      lockElement.classList.toggle("is-locked", isLocked);
      lockElement.classList.toggle("is-unlocked", isUnlocked);
      lockElement.querySelector("strong").textContent = isLocked ? "已锁止" : isUnlocked ? "已解锁" : "未接入";
      lockElement.querySelector("small").textContent = isLocked || isUnlocked ? "中央门锁实时状态" : "等待真实车身域数据";
    }

    const lights = [
      ["LowBeam", bodyStatus.lights.lowBeam],
      ["HighBeam", bodyStatus.lights.highBeam],
      ["TurnLeft", bodyStatus.lights.turnLeft],
      ["TurnRight", bodyStatus.lights.turnRight],
      ["Hazard", bodyStatus.lights.hazard],
    ];
    lights.forEach(([name, isOn]) => {
      const element = root.querySelector(`[data-body-light="${name}"]`);
      if (!element) return;
      element.classList.toggle("is-on", isOn === true);
      element.querySelector("em").textContent = isOn == null ? "未接入" : isOn ? "ON" : "OFF";
    });

    const hazardOn = bodyStatus.lights.hazard === true;
    const carModel = root.querySelector("[data-body-car-model]");
    if (carModel) {
      carModel.classList.toggle("is-low-beam", bodyStatus.lights.lowBeam === true);
      carModel.classList.toggle("is-high-beam", bodyStatus.lights.highBeam === true);
      carModel.classList.toggle("is-turn-left", bodyStatus.lights.turnLeft === true);
      carModel.classList.toggle("is-turn-right", bodyStatus.lights.turnRight === true);
      carModel.classList.toggle("is-hazard", hazardOn);
      carModel.classList.toggle("is-disconnected", !connected);
    }
    synchronizeBodyHazardBlink(root, hazardOn);

  }

  function renderBodyCloudStatus(payload) {
    const root = document.querySelector('[data-domain-page="body"]');
    if (!root) return;
    const validity = payload.signal_validity || {};
    ["Door_FL", "Door_FR", "Door_RL", "Door_RR"].forEach((name) => {
      const element = root.querySelector(`[data-body-door="${name}"]`);
      const invalid = Object.prototype.hasOwnProperty.call(validity, name) && validity[name] === false;
      if (!element) return;
      element.classList.toggle("is-invalid", invalid);
      if (invalid) element.querySelector("em").textContent = "无效";
    });
    const lockElement = root.querySelector('[data-body-lock="CentralLockState"]');
    const lockInvalid = validity.CentralLockState === false;
    if (lockElement) {
      lockElement.classList.toggle("is-invalid", lockInvalid);
      if (lockInvalid) {
        lockElement.querySelector("strong").textContent = "无效";
        lockElement.querySelector("small").textContent = payload.signal_invalid_reasons?.CentralLockState || "信号有效性校验失败";
      }
    }
    ["LowBeam", "HighBeam", "TurnLeft", "TurnRight", "Hazard"].forEach((name) => {
      const element = root.querySelector(`[data-body-light="${name}"]`);
      const invalid = validity[name] === false;
      if (!element) return;
      element.classList.toggle("is-invalid", invalid);
      if (invalid) element.querySelector("em").textContent = "无效";
    });

    const link = payload.link || {};
    const onlineValues = ["online", "active", "ok", "connected"];
    const updateLink = (name, value, onlineText = "在线") => {
      const element = root.querySelector(`[data-body-link="${name}"]`);
      if (!element) return;
      const online = onlineValues.includes(String(value || "").toLowerCase());
      element.classList.toggle("online", online);
      element.classList.toggle("offline", !online);
      element.querySelector("em").textContent = online ? onlineText : (value === "timeout" ? "超时" : "离线");
    };
    updateLink("mcu", link.mcu_status);
    updateLink("edge", link.edge_status);
    updateLink("upload", link.cloud_status || link.upload_status, "正常");
    const ageElement = root.querySelector('[data-body-link="age"]');
    if (ageElement) {
      const ageMs = Number(link.age_ms);
      const fresh = Number.isFinite(ageMs) && ageMs <= 10000;
      ageElement.classList.toggle("online", fresh);
      ageElement.classList.toggle("offline", !fresh);
      ageElement.querySelector("em").textContent = Number.isFinite(ageMs) ? `${(ageMs / 1000).toFixed(1)} s` : "—";
    }
    const interfaceElement = root.querySelector("[data-body-interface]");
    if (interfaceElement) interfaceElement.textContent = link.interface_path || "等待接口数据";
    const modeElement = root.querySelector("[data-body-mode]");
    if (modeElement) {
      modeElement.textContent = payload.data_mode === "event" ? "事件触发" : payload.data_mode === "real" ? "真实数据" : payload.data_mode === "test" ? "测试数据" : "等待数据";
      modeElement.classList.toggle("live", ["real", "event"].includes(payload.data_mode));
    }
    const eventCommand = payload.event_command || {};
    const eventState = root.querySelector("[data-body-event-state]");
    if (eventState) {
      const labels = {
        pending: "命令待Jetson下发",
        executing: "等待K3 CAN回读",
        succeeded: "真实CAN执行成功",
        restored: "已恢复周期触发",
        failed: "K3执行失败",
        timeout: "真实CAN回读超时",
      };
      eventState.textContent = labels[eventCommand.status] || "可点击联调";
      eventState.classList.toggle("event-active", ["pending", "executing"].includes(eventCommand.status));
    }
    const actionStates = {
      door_fl: bodySwitchForUi(payload.Door_FL),
      door_fr: bodySwitchForUi(payload.Door_FR),
      door_rl: bodySwitchForUi(payload.Door_RL),
      door_rr: bodySwitchForUi(payload.Door_RR),
      central_lock: String(payload.CentralLockState || "").toLowerCase() === "locked",
      low_beam: bodySwitchForUi(payload.LowBeam),
      high_beam: bodySwitchForUi(payload.HighBeam),
      turn_left: bodySwitchForUi(payload.TurnLeft),
      turn_right: bodySwitchForUi(payload.TurnRight),
      hazard: bodySwitchForUi(payload.Hazard),
    };
    root.querySelectorAll("[data-body-action]").forEach((button) => {
      button.classList.toggle("active", actionStates[button.dataset.bodyAction] === true);
      button.disabled = ["pending", "executing"].includes(eventCommand.status)
        || payload.canoe_attack?.active === true;
    });
    const edgeChip = root.querySelector("[data-body-edge-chip]");
    if (edgeChip) {
      const edgeOnline = onlineValues.includes(String(link.edge_status || "").toLowerCase()) && payload.connected;
      edgeChip.textContent = edgeOnline ? "Jetson链路正常" : "等待 Jetson 上传";
      edgeChip.classList.toggle("active", edgeOnline);
    }
    const changeTime = root.querySelector("[data-body-change-time]");
    if (changeTime) changeTime.textContent = formatFrameTime(payload.latest_change_at_ms);
    const alerts = Array.isArray(payload.alerts) ? payload.alerts : [];
    const alertCount = root.querySelector("[data-body-alert-count]");
    if (alertCount) {
      alertCount.textContent = `${alerts.length} 条异常`;
      alertCount.classList.toggle("warning", alerts.length > 0);
    }
    const alertList = root.querySelector("[data-body-alert-list]");
    if (alertList) alertList.innerHTML = alerts.length ? alerts.slice(0, 4).map((alert) => `
      <div class="body-alert-item ${escapeHtml(alert.level || "warning")}"><i>!</i><span><b>${escapeHtml(alert.title)}</b><small>${escapeHtml(alert.detail)}</small></span><time>${escapeHtml(formatFrameTime(alert.created_at_ms))}</time></div>
    `).join("") : '<div class="body-alert-empty">暂无异常或状态冲突</div>';
  }

  function bodySignalText(changes) {
    const labels = {
      Door_FL: "左前门", Door_FR: "右前门", Door_RL: "左后门", Door_RR: "右后门",
      CentralLockState: "中央门锁", LowBeam: "近光灯", HighBeam: "远光灯",
      TurnLeft: "左转灯", TurnRight: "右转灯", Hazard: "双闪",
    };
    return Object.entries(changes || {}).map(([key, value]) => {
      const active = value === true || ["open", "opened", "locked", "on"].includes(String(value).toLowerCase());
      return `${labels[key] || key}=${active ? "ON" : "OFF"}`;
    }).join(" · ") || "状态刷新";
  }

  function bodySwitchForUi(value) {
    if (typeof value === "boolean") return value;
    if (typeof value === "number") return value === 1;
    return ["1", "true", "on", "open", "opened", "active"].includes(String(value ?? "").toLowerCase());
  }

  function setBodyProtocol(root, name, value) {
    const element = root.querySelector(`[data-body-protocol="${name}"]`);
    if (element) element.textContent = value;
  }

  function bodyFrameDisplay(frame) {
    if (String(frame.can_id || "").toLowerCase() !== "0x180" || frame.simulation_step == null) {
      return { canId: frame.can_id || "—", name: frame.frame_name || "—", mapped: false };
    }
    const step = Number(frame.simulation_step);
    if (!Number.isInteger(step) || step < 0) {
      return { canId: frame.can_id || "—", name: frame.frame_name || "—", mapped: false };
    }
    if (step >= 1 && step <= 4) return { canId: "0x351", name: "BodyDoorStatus", mapped: true };
    if (step >= 5 && step <= 9) return { canId: "0x353", name: "BodyLightStatus", mapped: true };
    return { canId: "0x352", name: "CentralLockStatus", mapped: true };
  }

  function renderBodyProtocol(payload) {
    const root = document.querySelector('[data-domain-page="body"]');
    if (!root) return;
    const frames = Array.isArray(payload.frame_history) ? payload.frame_history.slice(0, 8) : [];
    const latest = payload.latest_frame || frames[0];
    const intrusion = payload.intrusion || {};
    const canoeAttack = payload.canoe_attack || null;
    setBodyProtocol(root, "frame_count", Number(payload.frame_count || 0).toLocaleString());
    const agentChip = root.querySelector("[data-body-canoe-agent]");
    if (agentChip) {
      agentChip.textContent = payload.canoe_agent_online ? "CANoe 代理在线" : "等待 CANoe 代理";
      agentChip.classList.toggle("online", payload.canoe_agent_online === true);
    }
    const attackState = root.querySelector("[data-body-canoe-state]");
    const attackButton = root.querySelector("[data-body-canoe-attack]");
    const attackTypeSelect = root.querySelector("[data-body-canoe-attack-type]");
    if (attackTypeSelect) {
      const attackIsActive = canoeAttack?.active === true;
      attackTypeSelect.disabled = attackIsActive;
      // Only mirror the command while it is executing. Once it finishes, keep
      // the operator's next selection instead of restoring the previous type
      // on every telemetry refresh.
      if (attackIsActive && canoeAttack?.attack_type) {
        attackTypeSelect.value = canoeAttack.attack_type;
      }
    }
    const attackTypeText = canoeAttack?.attack_type ? `【${canoeAttack.attack_type}】` : "";
    const stateText = {
      queued: `${attackTypeText}等待 CANoe 代理领取命令`,
      injecting: `${attackTypeText}等待两帧 0x211 经板端回传`,
      detected: `${attackTypeText}已对比 CAN1 回传的 0x211 基线与篡改帧`,
      timeout: canoeAttack?.error || "30 秒内未检测到目标异常",
    };
    if (attackState) {
      attackState.textContent = canoeAttack ? stateText[canoeAttack.status] || "等待攻击命令" : "尚未创建攻击命令";
      attackState.classList.toggle("active", canoeAttack?.status === "detected");
      attackState.classList.toggle("pending", ["queued", "injecting"].includes(canoeAttack?.status));
    }
    if (attackButton) attackButton.disabled = canoeAttack?.active === true
      || ["pending", "executing"].includes(payload.event_command?.status);
    const detectedFrame = canoeAttack?.detected_frame || null;
    const detail = root.querySelector("[data-body-canoe-detail]");
    if (detail) detail.hidden = !detectedFrame;
    if (detectedFrame) {
      const canId = root.querySelector("[data-body-canoe-can-id]");
      const detectedType = root.querySelector("[data-body-canoe-detected-type]");
      const payloadCode = root.querySelector("[data-body-canoe-payload]");
      const location = root.querySelector("[data-body-canoe-location]");
      const reason = root.querySelector("[data-body-canoe-reason]");
      if (canId) canId.textContent = detectedFrame.can_id || "0x211";
      if (detectedType) detectedType.textContent = detectedFrame.attack_type || canoeAttack?.attack_type || "CAN消息重放";
      if (location) location.textContent = detectedFrame.anomaly_location || "—";
      if (reason) reason.textContent = detectedFrame.reason || "—";
      const baselineCode = root.querySelector("[data-body-canoe-baseline]");
      if (baselineCode) baselineCode.textContent = detectedFrame.baseline_hex || "—";
      const functionsText = root.querySelector("[data-body-canoe-functions]");
      if (functionsText) {
        const names = Array.isArray(detectedFrame.changed_functions) ? detectedFrame.changed_functions : [];
        functionsText.innerHTML = names.length
          ? names.map((name) => `<mark>${escapeHtml(name)}</mark>`).join(" ")
          : "—";
      }
      const path = root.querySelector("[data-body-canoe-path]");
      if (path) path.textContent = detectedFrame.source || "CANoe CAN1 → S32K344 CAN1 接收 → Jetson → 云端";
      if (payloadCode) {
        const bytes = String(detectedFrame.data_hex || "").trim().split(/\s+/).filter(Boolean);
        const changed = new Set(detectedFrame.changed_bytes || []);
        payloadCode.innerHTML = bytes.length
          ? bytes.map((item, index) => changed.has(index) ? `<mark>${escapeHtml(item)}</mark>` : escapeHtml(item)).join(" ")
          : "—";
      }
    }
    if (!latest) return;

    const latestIsIntrusion = latest.is_intrusion === true;
    const summary = root.querySelector(".body-protocol-summary");
    if (summary) summary.classList.toggle("intrusion", latestIsIntrusion);
    const liveBadge = root.querySelector(".body-live-badge");
    if (liveBadge) {
      liveBadge.innerHTML = latestIsIntrusion ? "<i></i> INTRUSION" : "<i></i> LIVE";
      liveBadge.classList.toggle("intrusion", latestIsIntrusion);
    }
    setBodyProtocol(root, "can_id", latest.can_id || "—");
    setBodyProtocol(root, "frame_name", latest.frame_name || "等待报文");
    setBodyProtocol(root, "cycle", latest.cycle_ms ? `${latest.cycle_ms} ms` : "事件触发");
    setBodyProtocol(root, "send_type", latest.send_type || "—");
    setBodyProtocol(root, "latency", `${Math.round(Number(latest.latency_ms || 0))} ms`);
    const frameList = root.querySelector("[data-body-frame-list]");
    if (!frameList) return;
    frameList.classList.remove("body-frame-empty");
    frameList.classList.add("body-frame-list");
    frameList.innerHTML = frames.map((frame) => {
      const displayed = bodyFrameDisplay(frame);
      return `
      <div class="body-frame-row${frame.test ? " test" : ""}${frame.valid === false ? " invalid" : ""}${frame.is_intrusion ? " intrusion" : ""}">
        <span><b>${escapeHtml(formatFrameTime(frame.vehicle_time_ms))}</b><small>SEQ ${Number(frame.sequence || 0)}</small></span>
        <span><b${displayed.mapped ? ' title="K3原始ID为0x180，此处按周期阶段显示逻辑ID"' : ""}>${escapeHtml(displayed.canId)}</b><small>${escapeHtml(frame.is_intrusion ? `⚠ ${frame.intrusion_label || "入侵报文"}` : displayed.name)}${displayed.mapped ? " · 分组显示" : ""}</small></span>
        <code>${escapeHtml(frame.data_hex || "—")}</code>
        <span><b>${escapeHtml(frame.is_intrusion ? frame.intrusion_reason || "检测到模拟攻击" : bodySignalText(frame.signal_changes))}</b></span>
        <span><b class="body-latency">${Math.round(Number(frame.latency_ms || 0))} ms</b><small>${frame.is_intrusion ? "入侵报文" : frame.valid === false ? "无效报文" : frame.test ? "演示报文" : "真实报文"}</small></span>
      </div>`;
    }).join("");
  }

  function updateDomains(domains) {
    let activeCount = 1;
    Object.keys(DOMAIN_CONFIG).forEach((key) => {
      const payload = domains[key] || {};
      const bodyStatus = key === "body" ? bodyStatusDataSource.ingest(payload) : null;
      if (key === "body") {
        renderBodyProtocol(payload);
        renderBodyCloudStatus(payload);
        renderBodyTransmissionControl(payload);
      }
      const active = bodyStatus
        ? bodyStatus.connected
        : payload.status === "active" || payload.status === "online";
      if (active) activeCount += 1;
      document.querySelectorAll(`[data-domain-indicator="${key}"]`).forEach((element) => element.classList.toggle("online", active));
      document.querySelectorAll(`[data-domain-label="${key}"]`).forEach((element) => { element.textContent = active ? "已接入" : "待接入"; });
      document.querySelectorAll(`[data-domain-state="${key}"]`).forEach((element) => {
        element.textContent = key === "body" ? active ? "设备已接入" : "设备未接入" : active ? "ONLINE" : "OFFLINE";
        element.classList.toggle("online", active);
      });
      document.querySelectorAll(`[data-domain-chip="${key}"]`).forEach((element) => { element.textContent = active ? "实时数据已接入" : "数据接口待接入"; element.classList.toggle("active", active); });
      if (key !== "body") {
        for (const [, field, fallback] of DOMAIN_CONFIG[key].fields) {
          const element = document.querySelector(`[data-domain-field="${key}.${field}"]`);
          if (element) element.textContent = payload[field] ?? fallback;
        }
      }
    });
    $("activeDomainCount").textContent = activeCount;
  }

  function updateBluetooth(bluetooth) {
    const latest = bluetooth.latest;
    const online = bluetooth.status === "online" && latest;
    const status = $("bluetoothStatus");
    if (!status) return;
    updateBluetoothControl(bluetooth.control || {});
    status.classList.toggle("online", Boolean(online));
    status.classList.toggle("offline", !online);
    status.querySelector("span").textContent = online ? "数据在线" : "等待数据";
    $("bluetoothPacketCount").textContent = Number(bluetooth.packet_count || 0).toLocaleString();
    const domainPacketTotal = $("bluetoothDomainPacketTotal");
    if (domainPacketTotal) domainPacketTotal.textContent = Number(bluetooth.packet_count || 0).toLocaleString();
    updateBluetoothAbnormal(bluetooth);
    updateWirelessTotal(bluetooth, state.latestMetrics.wifi || {});
    $("bluetoothHistory").innerHTML = renderBluetoothTraffic(
      bluetooth.traffic_history || bluetooth.history, "等待蓝牙模块发送数据…");
    if (!latest) {
      $("bluetoothText").textContent = "尚未收到蓝牙数据"; $("bluetoothHex").textContent = "—"; $("bluetoothRssi").textContent = "—"; $("bluetoothTime").textContent = "—"; $("bluetoothLatency").textContent = "待时间同步";
      return;
    }
    $("bluetoothText").textContent = latest.text || "（空报文）";
    $("bluetoothHex").textContent = latest.hex || "—";
    $("bluetoothRssi").textContent = latest.rssi == null ? "—" : `${latest.rssi} dBm`;
    $("bluetoothTime").textContent = formatFrameTime(latest.received_at_ms);
    const latency = Number(latest.latency_ms);
    const synced = latest.latency_quality === "synced" && latest.latency_ms != null && Number.isFinite(latency);
    const edgeLatency = Number(latest.source_to_jetson_ms);
    const edgeTimed = latest.latency_quality === "invalid_time" &&
      latest.source_to_jetson_ms != null && Number.isFinite(edgeLatency);
    $("bluetoothLatency").textContent = synced
      ? `${latency.toFixed(1)} ms（端到端）`
      : edgeTimed ? `${edgeLatency.toFixed(1)} ms（至 Jetson）` : "待时间同步";
    $("bluetoothLatency").title = synced
      ? `发送电脑写入 BLE 前 → 云端接收（估算）；蓝牙对时往返 ${Number(latest.sync_rtt_ms).toFixed(1)} ms，Jetson/云端校时往返 ${Number(latest.cloud_clock_rtt_ms).toFixed(1)} ms`
      : edgeTimed
        ? latest.latency_reason === "awaiting_cloud_clock"
          ? "发送电脑 → Jetson 已完成硬件对时；正在测量 Jetson 与云端的时钟偏差"
          : "发送电脑 → Jetson 已完成硬件对时；云端校时结果或上传耗时异常，暂不能报告端到端延迟"
        : "等待硬件往返对时；请检查 Jetson、S32K344、nRF52840 与发送电脑的同步链路";
  }

  function renderBluetoothTraffic(history, emptyText) {
    const records = Array.isArray(history) ? history.slice(0, 8) : [];
    return records.map((record) => {
      const direction = record.direction === "TX" ? "TX" : "RX";
      return `<div class="history-row bluetooth-traffic-row ${direction.toLowerCase()} ${record.test ? "test" : ""}">
        <span class="bluetooth-direction" title="${direction === "TX" ? "云端发出，笔记本已确认收到" : "云端收到笔记本上行报文"}">${direction}</span>
        <span>${escapeHtml(formatFrameTime(record.received_at_ms))}</span>
        <span class="history-source" title="${escapeHtml(record.source || "")}">${escapeHtml(record.source || "BLE-UDP")}</span>
        <code title="${escapeHtml(record.hex || "")}">${record.sender_sequence == null ? "" : `<b>SEQ ${escapeHtml(record.sender_sequence)} · </b>`}${escapeHtml(record.text || "（空报文）")}</code>
        <span class="history-size">${escapeHtml(record.byte_count || 0)} B</span>
      </div>`;
    }).join("") || `<div class="history-empty">${emptyText}</div>`;
  }

  function updateBluetoothControl(control) {
    const label = $("bluetoothControlStatus");
    const onButton = $("bluetoothOnButton");
    const offButton = $("bluetoothOffButton");
    if (!label || !onButton || !offButton) return;
    const online = control.agent_status === "online";
    const localSender = control.mode === "local_sender";
    const pending = Boolean(control.pending);
    const result = control.last_ack || {};
    const status = control.status || "idle";
    const messageButton = $("bluetoothMessageButton");
    const messageStatus = $("bluetoothMessageStatus");
    if (messageButton) messageButton.disabled = !online || pending || localSender;
    if (messageStatus) messageStatus.textContent = pending && control.pending_command === "message"
      ? "TX 传输中，等待笔记本确认"
      : result.command === "message" && status === "applied"
        ? "TX 已到达笔记本"
        : result.command === "message" && status === "expired"
          ? "TX 未收到笔记本确认"
          : localSender ? "当前模式不支持硬件下行报文" : online ? "可下发报文" : "等待蓝牙控制链路连接";
    label.className = pending ? "pending" : status === "error" || status === "expired" ? "error" : online ? "online" : "offline";
    if (pending) label.textContent = control.pending_command === "message" ? "云端报文传输中，等待笔记本确认" : localSender ? "等待笔记本 CMD 执行命令" :
      status === "delivering" ? "命令传输中，等待设备确认" : "命令排队中";
      else if (localSender && !online) label.textContent = "笔记本发送程序已离线";
      else if (status === "applied") label.textContent = result.command === "message" ? "云端报文已到达笔记本" : `${localSender ? "笔记本发送进程已" : "设备已确认"}${control.state === "on" ? "打开发送" : "关闭发送"}`;
    else if (status === "expired") label.textContent = localSender ? "命令超时，笔记本发送程序未确认" : "命令超时，未收到设备确认";
    else if (status === "error") label.textContent = localSender ? "笔记本控制失败" : "设备拒绝或控制失败";
    else if (localSender && online) label.textContent = `笔记本发送程序在线（${control.state === "on" ? "发送中" : control.state === "off" ? "已暂停" : "状态待确认"}${control.ble_connected ? "，BLE 已连接" : "，BLE 未连接"}）`;
    else label.textContent = online ? "边缘端在线，可发送命令" : localSender ? "等待笔记本发送程序连接" : "等待边缘端连接";
    label.title = result.message || label.textContent;
    // state is the last device-confirmed state, never the newly requested state.
    onButton.classList.toggle("active", control.state === "on");
    offButton.classList.toggle("active", control.state === "off");
    onButton.disabled = !online || pending;
    offButton.disabled = !online || pending;
      onButton.title = online ? "让笔记本恢复发送蓝牙业务报文" : label.textContent;
      offButton.title = online ? "让笔记本暂停发送蓝牙业务报文" : label.textContent;
  }

  async function sendBluetoothControl(command) {
    const control = state.latestMetrics.bluetooth?.control || {};
    if (control.agent_status !== "online" || control.pending) return;
    const onButton = $("bluetoothOnButton");
    const offButton = $("bluetoothOffButton");
    onButton.disabled = true;
    offButton.disabled = true;
    try {
      const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/bluetooth/control`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const bluetooth = state.latestMetrics.bluetooth || {};
      state.latestMetrics.bluetooth = { ...bluetooth, control: data.control };
      updateBluetoothControl(data.control);
      toast(control.mode === "local_sender" ? "命令已提交，等待笔记本 CMD 执行" : "蓝牙命令已提交，等待设备确认");
    } catch (_) {
      updateBluetoothControl(control);
      toast("蓝牙命令提交失败，请检查云端连接");
    }
  }

  async function sendBluetoothMessage() {
    const control = state.latestMetrics.bluetooth?.control || {};
    const input = $("bluetoothMessageText");
    const button = $("bluetoothMessageButton");
    const text = input?.value.trim() || "";
    if (!text || new TextEncoder().encode(text).length > 64) {
      toast("请输入不超过 64 字节的单行报文");
      return;
    }
    if (control.agent_status !== "online" || control.pending || control.mode === "local_sender") return;
    button.disabled = true;
    try {
      const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/bluetooth/control`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: "message", text }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const bluetooth = state.latestMetrics.bluetooth || {};
      state.latestMetrics.bluetooth = { ...bluetooth, control: data.control };
      updateBluetoothControl(data.control);
      input.value = "";
      toast("TX 已下发，等待笔记本确认");
    } catch (_) {
      updateBluetoothControl(control);
      toast("报文下发失败，请检查蓝牙控制链路");
    }
  }

  function updateBluetoothAbnormal(bluetooth) {
    const panel = $("bluetoothAbnormalPanel");
    const history = $("bluetoothAbnormalHistory");
    if (!panel || !history) return;
    const records = Array.isArray(bluetooth.abnormal_history)
      ? bluetooth.abnormal_history.slice(0, 8) : [];
    const count = Number(bluetooth.abnormal_count || 0);
    $("bluetoothAbnormalCount").textContent = count.toLocaleString();
    panel.classList.toggle("active", count > 0);
    history.innerHTML = records.map((record) => `
      <div class="abnormal-row">
        <div class="abnormal-meta"><b>#${escapeHtml(record.sequence)} · ${escapeHtml(formatFrameTime(record.received_at_ms))}</b>${record.sender_sequence == null ? "" : `发送 SEQ ${escapeHtml(record.sender_sequence)} · `}${escapeHtml(record.abnormal_reason || "设备上报异常")} · ${escapeHtml(record.source || "BLE-UDP")}</div>
        <code title="${escapeHtml(record.text || "")}">${escapeHtml(record.text || "（空报文）")}</code>
        <div class="abnormal-hex" title="${escapeHtml(record.hex || "")}"><span>HEX</span>${escapeHtml(record.hex || "—")}</div>
      </div>`).join("") || '<div class="abnormal-empty">尚未检测到异常报文</div>';
  }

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

  function formatEstimatedLatency(value) {
    if (value === null || value === undefined || value === "") return "—";
    const latency = Number(value);
    if (!Number.isFinite(latency)) return "—";
    return latency < 0 ? `时钟偏差 ${latency.toFixed(0)} ms` : `${latency.toFixed(0)} ms（估算）`;
  }

  function updateWirelessTotal(bluetooth, wifi) {
    const total = $("wirelessPacketTotal");
    if (total) total.textContent = (Number(bluetooth.packet_count || 0) + Number(wifi.packet_count || 0)).toLocaleString();
  }

  function renderHistory(history, source, emptyText, wifiTraffic = false) {
    const records = Array.isArray(history) ? history.slice(0, 8) : [];
    return records.map((record) => {
      const anomaly = record.ids_verdict === "anomaly";
      return `
      <div class="history-row ${record.test ? "test" : ""} ${anomaly ? "anomaly" : ""}">
        <span title="${wifiTraffic ? "云端视角的收发方向" : "云端接收编号"}">${wifiTraffic ? escapeHtml(record.direction || "RX") : "#" + escapeHtml(record.sequence)}</span><span>${escapeHtml(formatFrameTime(record.received_at_ms))}</span>
        <span class="history-source">${escapeHtml(record.source || source)}</span>
        <code title="${escapeHtml(record.hex || "")}">${record.sender_sequence == null ? "" : `<b title="发送端报文序号">SEQ ${escapeHtml(record.sender_sequence)} · </b>`}${anomaly ? '<b class="history-alert-badge">异常</b>' : ""}${escapeHtml(record.text || "（空报文）")}</code>
        <span class="history-size">${escapeHtml(record.byte_count || 0)} B</span>
      </div>`;
    }).join("") || `<div class="history-empty">${emptyText}</div>`;
  }

  function updateLatencyState(latency) {
    const element = $("latencyState");
    element.className = latency <= H264_MAX_END_TO_END_LATENCY_MS ? "good" : "warn";
    element.textContent = latency <= H264_MAX_END_TO_END_LATENCY_MS
      ? "连续播放稳定"
      : "延迟过高，准备自动恢复";
  }

  function setConnection(online, label) {
    $("connectionPill").classList.toggle("online", online);
    $("connectionPill").classList.toggle("offline", !online);
    $("connectionText").textContent = label;
  }

  function updateFpsBars(fps) {
    const values = Array.from({ length: 30 }, (_, index) => Math.max(12, Math.min(100, (fps / 30) * 75 + Math.sin(index * .9 + Date.now() / 500) * 12)));
    $("fpsBars").innerHTML = values.map((height) => `<i style="height:${height.toFixed(0)}%"></i>`).join("");
  }

  function resizeChart() {
    const rect = chart.getBoundingClientRect();
    const ratio = Math.min(devicePixelRatio || 1, 2);
    chart.width = Math.max(1, Math.round(rect.width * ratio));
    chart.height = Math.max(1, Math.round(rect.height * ratio));
    drawChart();
  }

  function drawChart() {
    const width = chart.width; const height = chart.height;
    if (!width || !height) return;
    chartContext.clearRect(0, 0, width, height);
    chartContext.strokeStyle = "rgba(111, 171, 219, .09)"; chartContext.lineWidth = 1;
    for (let i = 1; i < 5; i += 1) { const y = (height / 5) * i; chartContext.beginPath(); chartContext.moveTo(0, y); chartContext.lineTo(width, y); chartContext.stroke(); }
    drawSeries(state.latencyHistory, 20000, "#20d6e7", width, height);
    drawSeries(state.rateHistory, Math.max(20, ...state.rateHistory), "#f2b84b", width, height);
  }

  function drawSeries(values, max, color, width, height) {
    if (values.length < 2) return;
    chartContext.beginPath();
    values.forEach((value, index) => { const x = (index / 39) * width; const y = height - Math.min(1, value / Math.max(1, max)) * height * .82 - height * .08; if (index === 0) chartContext.moveTo(x, y); else chartContext.lineTo(x, y); });
    chartContext.strokeStyle = color; chartContext.lineWidth = Math.max(1.3, devicePixelRatio || 1); chartContext.shadowColor = color; chartContext.shadowBlur = 6; chartContext.stroke(); chartContext.shadowBlur = 0;
  }

  function updateClock() {
    const now = new Date();
    $("clock").textContent = now.toLocaleTimeString("zh-CN", { hour12: false });
    $("date").textContent = `${now.getFullYear()}/${String(now.getMonth() + 1).padStart(2, "0")}/${String(now.getDate()).padStart(2, "0")} · CST`;
  }

  function formatFrameTime(epoch) {
    if (!epoch) return "—";
    const date = new Date(epoch);
    return `${date.toLocaleTimeString("zh-CN", { hour12: false })}.${String(date.getMilliseconds()).padStart(3, "0")}`;
  }

  function toast(message) {
    const element = $("toast"); element.textContent = message; element.classList.add("show");
    setTimeout(() => element.classList.remove("show"), 1800);
  }

  $("snapshotButton").addEventListener("click", () => {
    if (!state.lastFrameAt) { toast("当前还没有可保存的画面"); return; }
    if (state.h264Active && video.videoWidth) {
      canvas.width = video.videoWidth; canvas.height = video.videoHeight;
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
    }
    const link = document.createElement("a"); link.download = `${state.vehicleId}-${Date.now()}.jpg`; link.href = canvas.toDataURL("image/jpeg", .94); link.click(); toast("当前画面已保存");
  });
  $("fullscreenButton").addEventListener("click", () => { const target = $("videoStage"); if (document.fullscreenElement) document.exitFullscreen(); else target.requestFullscreen().catch(() => toast("浏览器未允许全屏显示")); });
  $("mapFullscreenButton").addEventListener("click", () => {
    const target = $("mapPanel");
    if (document.fullscreenElement === target) document.exitFullscreen();
    else target.requestFullscreen().catch(() => toast("浏览器未允许全屏显示"));
  });
  document.addEventListener("fullscreenchange", () => {
    $("mapFullscreenButton").textContent = document.fullscreenElement === $("mapPanel") ? "退出全屏" : "全屏查看";
    requestAnimationFrame(() => state.vehicleMap?.resize());
  });

  $("vehicleSelect").addEventListener("change", (event) => {
    state.vehicleId = event.target.value; $("overlayVehicle").textContent = state.vehicleId;
    latencyStats.reset();
    state.liveRecoveryAt = 0;
    state.latencyThresholdStartedAt = 0;
    state.latencyRecoveryAt = 0;
    clearTimeout(state.liveRecoveryTimer);
    state.liveRecoveryTimer = null;
    delete state.latestMetrics.wifi;
    state.wifiClearBeforeMs = 0; state.wifiClearBaseCount = 0; state.wifiClearBaseAlertCount = 0;
    resetNavigationView();
    bodyStatusDataSource.reset();
    history.replaceState(null, "", pageViewUrl(state.currentView));
    renderDomainPages(); setupDomainOpenButtons(); setupBodyDemo(); setupBodyCanoeAttack(); setupBodyTransmissionControls(); connect();
  });

  function setupDomainOpenButtons() {
    document.querySelectorAll(".domain-page [data-open-view]").forEach((button) => button.addEventListener("click", () => navigate(button.dataset.openView)));
  }

  function setupBodyDemo() {
    document.querySelectorAll("[data-body-action]").forEach((button) => {
      button.addEventListener("click", async () => {
        const action = button.dataset.bodyAction;
        let accepted = false;
        button.disabled = true;
        button.classList.add("loading");
        try {
          const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/body/event`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ action }),
          });
          if (!response.ok) {
            const error = await response.json().catch(() => ({}));
            throw new Error(error.detail || `HTTP ${response.status}`);
          }
          const data = await response.json();
          accepted = true;
          renderBodyProtocol(data.body || {});
        } catch (error) {
          const root = button.closest('[data-domain-page="body"]');
          const eventState = root?.querySelector('[data-body-event-state]');
          if (eventState) eventState.textContent = `事件未提交：${error.message || "连接云端失败"}`;
        } finally {
          if (!accepted) button.disabled = false;
          button.classList.remove("loading");
        }
      });
    });
  }

  function setupBodyCanoeAttack() {
    document.querySelectorAll("[data-body-canoe-attack]").forEach((button) => {
      button.addEventListener("click", async () => {
        let accepted = false;
        button.disabled = true;
        button.classList.add("loading");
        try {
          const root = button.closest('[data-domain-page="body"]') || document;
          const attackType = root.querySelector("[data-body-canoe-attack-type]")?.value || "CAN消息重放";
          const response = await fetch(
            `/api/vehicles/${encodeURIComponent(state.vehicleId)}/body/canoe-attack`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ attack: "door_fl_tamper", attack_type: attackType }),
            },
          );
          if (!response.ok) {
            const failure = await response.json().catch(() => ({}));
            throw new Error(failure.detail || `HTTP ${response.status}`);
          }
          const data = await response.json();
          accepted = true;
          renderBodyProtocol(data.body || {});
          toast(`${attackType}命令已提交，已连接的 CANoe 代理正在领取`);
        } catch (error) {
          toast(`CANoe 命令未提交：${error.message || "连接云端失败"}`);
        } finally {
          if (!accepted) button.disabled = false;
          button.classList.remove("loading");
        }
      });
    });
  }

  function setupBodyFrameInspector() {
    const root = document.querySelector('[data-domain-page="body"]');
    if (!root) return;
    const cards = root.querySelector('[data-body-blf-cards]');
    const status = root.querySelector('[data-body-blf-status]');
    const file = root.querySelector('[data-body-blf-file]');
    const url = () => `/api/vehicles/${encodeURIComponent(state.vehicleId)}/body/edge-monitor`;
    let mode = "idle";
    const liveDelayText = (result, frame, requestMs) => {
      if (!frame.count || !frame.last_timestamp) return "延时 —";
      if (result.running === false) return "延时：未更新";
      const serverTimeMs = Number(result.server_time_ms);
      if (!Number.isFinite(serverTimeMs) || serverTimeMs <= 0) return "延时：请重启云端";
      const cloudReceivedAtMs = Number(frame.cloud_received_at_ms);
      const cloudAgeMs = cloudReceivedAtMs > 0 ? serverTimeMs - cloudReceivedAtMs : NaN;
      if (Number.isFinite(cloudAgeMs) && cloudAgeMs > 5000) return "延时：未更新";
      const ageMs = serverTimeMs - Number(frame.last_timestamp) * 1000;
      const responseEstimateMs = Math.max(0, requestMs / 2);
      if (Number.isFinite(ageMs) && ageMs >= -200 && ageMs <= 5000) {
        const elapsed = Math.round(Math.max(0, ageMs + responseEstimateMs));
        return frame.latency_source === "board_can_receive"
          ? `${elapsed} ms` : `Jetson到网页约 ${elapsed} ms`;
      }
      if (Number.isFinite(cloudAgeMs) && cloudAgeMs >= -200 && cloudAgeMs <= 5000) {
        return `云端到网页约 ${Math.round(Math.max(0, cloudAgeMs + responseEstimateMs))} ms`;
      }
      return cloudReceivedAtMs > 0 ? "延时：时钟不同步" : "延时：请重启云端";
    };
    const display = (result, source, requestMs = 0) => {
      cards.innerHTML = (result.frames || []).map((frame) => `<div class="body-blf-card">
        <div class="body-blf-heading"><strong>${escapeHtml(frame.id)}</strong>
          ${source === "BLF 文件" ? `<span class="body-blf-delay" title="本次 BLF 文件上传、解析到页面显示的耗时；历史报文没有实时传输延迟">上传解析 ${Math.round(requestMs)} ms</span>` : ""}
          ${source === "板端 CAN0 实时" ? `<span class="body-blf-delay" title="时钟同步时估算检测端到网页耗时；时钟不同步时仅显示云端到网页耗时">${liveDelayText(result, frame, requestMs)}</span>` : ""}
          <small>${escapeHtml(source)}</small></div>
        <div><span>报文数量</span><b>${Number(frame.count || 0).toLocaleString()}</b></div>
        <div><span>周期</span><b>${frame.cycle_ms == null ? "—" : `${escapeHtml(frame.cycle_ms)} ms`}</b></div>
        <div><span>DLC</span><b>${frame.dlc ?? "—"}</b></div>
        <div><span>CAN 类型</span><b>${escapeHtml(frame.can_type || "—")}</b></div>
        <div><span>方向</span><b>${escapeHtml(frame.direction || "—")}</b></div>
        <div class="body-blf-data"><span>最新数据</span><code>${escapeHtml(frame.data || "—")}</code></div>
        <div class="body-blf-signals">${(frame.signals || []).map((signal) => `<div class="body-blf-signal">
          <b>${escapeHtml(signal.label)}</b><small>${escapeHtml(signal.name)}</small>
          <span>原始值 ${escapeHtml(signal.raw)} · ${escapeHtml(signal.start_bit)} 位起 / ${escapeHtml(signal.bit_length)} 位</span>
          <strong>${escapeHtml(signal.meaning || `${signal.value}${signal.unit ? ` ${signal.unit}` : ""}`)}</strong>
          ${signal.meaning && signal.unit ? `<em>${escapeHtml(signal.value)} ${escapeHtml(signal.unit)}</em>` : ""}
          ${signal.note ? `<p>${escapeHtml(signal.note)}</p>` : ""}
        </div>`).join("")}</div>
      </div>`).join("");
    };
    const showError = async (response) => {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || `HTTP ${response.status}`);
    };
    file.addEventListener("change", async () => {
      const selected = file.files?.[0];
      if (!selected) return;
      if (selected.size > 64 * 1024 * 1024) { status.textContent = "文件超过 64 MB"; return; }
      status.textContent = `正在解析 ${selected.name}…`;
      try {
        const uploadStarted = performance.now();
        const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/body/blf`, {
          method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: selected,
        });
        if (!response.ok) await showError(response);
        const result = await response.json();
        mode = "file";
        display(result, "BLF 文件", performance.now() - uploadStarted);
        status.textContent = `${selected.name} · 共 ${Number(result.total_frames).toLocaleString()} 帧`;
      } catch (error) { status.textContent = `解析失败：${error.message}`; }
      file.value = "";
    });
    root.querySelector('[data-body-vector-start]').addEventListener("click", () => {
      mode = "live";
      status.textContent = "等待板端收到 0x1D1 / 0x228…";
    });
    root.querySelector('[data-body-vector-stop]').addEventListener("click", async () => {
      mode = "idle";
      status.textContent = "实时显示已停止";
    });
    window.setInterval(async () => {
      if (mode !== "live") return;
      try {
        const requestStarted = performance.now();
        const response = await fetch(url());
        if (!response.ok) return;
        const result = await response.json();
        display(result, "板端 CAN0 实时", performance.now() - requestStarted);
        status.textContent = result.running ? "板端报文实时更新中" : "等待板端报文（请检查 CANoe/域控与 Jetson）";
      } catch (_) { status.textContent = "实时状态获取失败"; }
    }, 1000);
    display({ frames: [{ id: "0x1D1" }, { id: "0x228" }] }, "等待数据");
  }

  function renderBodyTransmissionControl(body) {
    const control = body?.transmission_control || {};
    const actualState = typeof body?.transmission_enabled === "boolean"
      ? body.transmission_enabled ? "running" : "stopped"
      : "unknown";
    const desiredState = control.desired_state || actualState;
    const pending = ["queued", "delivering"].includes(control.status);
    const root = document.querySelector('[data-domain-page="body"]');
    const status = document.querySelector("[data-body-transmission-state]");
    const startButton = document.querySelector('[data-body-transmission="start"]');
    const stopButton = document.querySelector('[data-body-transmission="stop"]');
    if (status) {
      if (control.status === "queued") {
        status.textContent = desiredState === "running" ? "启动命令待Jetson下发" : "停止命令待Jetson下发";
      } else if (control.status === "delivering") {
        status.textContent = "命令已下发，等待K3确认";
      } else if (["error", "expired"].includes(control.status)) {
        status.textContent = control.error || "K3执行失败";
      } else {
        status.textContent = actualState === "running"
          ? "板端发送中"
          : actualState === "stopped" ? "板端已停止" : "等待K3状态";
      }
      status.classList.toggle("pending", pending);
      status.classList.toggle("running", !pending && actualState === "running");
      status.classList.toggle("stopped", !pending && actualState === "stopped");
    }
    if (startButton) {
      startButton.classList.toggle("active", actualState === "running");
      startButton.disabled = pending;
    }
    if (stopButton) {
      stopButton.classList.toggle("active", actualState === "stopped");
      stopButton.disabled = pending;
    }
    if (root) root.classList.toggle("is-transmission-stopped", actualState === "stopped");
  }

  function setupBodyTransmissionControls() {
    document.querySelectorAll("[data-body-transmission]").forEach((button) => {
      button.addEventListener("click", async () => {
        const action = button.dataset.bodyTransmission;
        const buttons = document.querySelectorAll("[data-body-transmission]");
        buttons.forEach((item) => { item.disabled = true; });
        try {
          const response = await fetch(
            `/api/vehicles/${encodeURIComponent(state.vehicleId)}/body/transmission`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action }),
            },
          );
          if (!response.ok) throw new Error(`HTTP ${response.status}`);
          await response.json();
          toast(action === "start" ? "启动命令已提交，等待K3确认" : "停止命令已提交，等待K3确认");
        } catch (_) {
          toast("板端发送控制失败，请检查云端与串口转发程序");
        } finally {
          buttons.forEach((item) => { item.disabled = false; });
        }
      });
    });
  }

  async function createTestData(kind, abnormal = false) {
    const button = abnormal ? $("bluetoothAnomalyTestButton") : $(`${kind}TestButton`);
    if (!button) return;
    const originalLabel = button.textContent;
    button.disabled = true; button.textContent = "生成中…";
    try {
      const suffix = abnormal ? "?abnormal=true" : "";
      const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/${kind}/test${suffix}`, { method: "POST" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json(); const record = data[kind]; const current = state.latestMetrics[kind] || {};
      const isBluetoothAbnormal = kind === "bluetooth" && record.abnormal;
      const next = {
        ...current,
        status: "online",
        packet_count: record.sequence,
        latest: isBluetoothAbnormal ? current.latest : record,
        history: isBluetoothAbnormal
          ? (current.history || [])
          : [record, ...(current.history || []).filter((item) => item.sequence !== record.sequence)],
      };
      if (isBluetoothAbnormal && !record.abnormal_duplicate) {
        next.abnormal_count = Number(current.abnormal_count || 0) + 1;
        next.latest_abnormal = record;
        next.abnormal_history = [record, ...(current.abnormal_history || []).filter((item) => item.sequence !== record.sequence)];
      }
      state.latestMetrics[kind] = next;
      if (kind === "bluetooth") updateBluetooth(next); else updateWifi(next);
      toast(abnormal ? "已生成一条蓝牙异常测试报文" : `已生成一条随机${kind === "bluetooth" ? "蓝牙" : " WiFi"}测试数据`);
    } catch (_) { toast("测试数据发送失败，请检查云端服务"); }
    finally { button.disabled = false; button.textContent = originalLabel; }
  }

  const bluetoothTestButton = $("bluetoothTestButton");
  const bluetoothAnomalyTestButton = $("bluetoothAnomalyTestButton");
  const wifiTestButton = $("wifiTestButton");
  if (bluetoothTestButton) bluetoothTestButton.addEventListener("click", () => createTestData("bluetooth"));
  if (bluetoothAnomalyTestButton) bluetoothAnomalyTestButton.addEventListener("click", () => createTestData("bluetooth", true));
  $("bluetoothOnButton")?.addEventListener("click", () => sendBluetoothControl("on"));
  $("bluetoothOffButton")?.addEventListener("click", () => sendBluetoothControl("off"));
  $("bluetoothMessageButton")?.addEventListener("click", sendBluetoothMessage);
  $("bluetoothMessageText")?.addEventListener("keydown", (event) => {
    if (event.key === "Enter") sendBluetoothMessage();
  });
  if (wifiTestButton) wifiTestButton.addEventListener("click", () => createTestData("wifi"));

  const wifiClearButton = $("wifiClearButton");
  if (wifiClearButton) wifiClearButton.addEventListener("click", async () => {
    const wifi = state.latestMetrics.wifi || {};
    state.wifiClearBeforeMs = Date.now();
    state.wifiClearBaseCount = Number(wifi.packet_count || 0);
    state.wifiClearBaseCharge = Number(wifi.charge_count || 0);
    state.wifiClearBaseAlertCount = Number((wifi.ids || {}).alert_count || 0);
    updateWifi(wifi);
    toast("页面 WiFi 数据已清零，设备与后端记录未改动");
  });

  async function loadVehicles() {
    try {
      const response = await fetch("/api/vehicles"); const data = await response.json(); const select = $("vehicleSelect");
      select.innerHTML = data.vehicles.map((vehicle) => `<option value="${escapeHtml(vehicle.vehicle_id)}">${escapeHtml(vehicle.vehicle_id)}</option>`).join("");
      if (![...select.options].some((option) => option.value === state.vehicleId)) select.add(new Option(state.vehicleId, state.vehicleId));
      select.value = state.vehicleId;
    } catch (_) { /* Default vehicle remains usable. */ }
  }

  renderDomainPages();
  bodyStatusDataSource.subscribe(renderBodyStatus);
  initializeVehicleMap();
  setupNavigation();
  startMapDemo();
  setupDomainOpenButtons();
  setupBodyDemo();
  setupBodyCanoeAttack();
  setupBodyFrameInspector();
  setupBodyTransmissionControls();
  setTimeout(() => {
    if (!MAP_DEMO_MODE
      && typeof startBrowserLocationFallback === "function"
      && !navigationIsFresh(state.latestMetrics.navigation)) {
      startBrowserLocationFallback();
    }
  }, 1500);
  window.addEventListener("resize", () => { if (state.currentView === "adas") resizeChart(); });
  window.addEventListener("beforeunload", () => {
    if (state.mapDemoTimer) window.clearInterval(state.mapDemoTimer);
    closeSockets();
  });
  setInterval(updateClock, 1000);
  setInterval(() => {
    monitorLivePlayback();
    if (state.lastFrameAt && Date.now() - state.lastFrameAt > 4000) {
      setConnection(false, "画面中断");
    }
  }, 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) monitorLivePlayback(true);
  });
  updateClock();
  $("overlayVehicle").textContent = state.vehicleId;
  loadVehicles().finally(connect);
})();
