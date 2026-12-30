(() => {
  "use strict";

  // The shared player owns decoding. Only the cockpit keeps evidence and a CAN subscription.
  let video, toast, wsUrl, formatFrameTime;
  const state = {
    vehicleId: "", currentView: "", latestMetrics: {}, canSocket: null, canReconnectTimer: null,
    h264Active: false, mediaSource: null, mediaMime: null, cockpitShownAt: 0,
    cockpitVideoCallbackId: null, cockpitAnimationFrameId: null,
    cockpitPlaybackVideo: null, cockpitPlaybackCallbackId: null,
    cockpitPlaybackAnimationFrameId: null, cockpitVideoMode: "live",
    cockpitCanSnapshot: null, cockpitCanListener: null,
  };
  const COCKPIT_REFERENCE_LIBRARY = {
    lowBeam: {
      label: "近光灯控制",
      steps: [
        { src: "/static/reference-library/low-beam/step-01-system-ready.png", label: "系统上电与灯光控制入口", source: "上汽大通 V90 使用手册" },
        { src: "/static/reference-library/low-beam/step-02-open-light-settings.jpg", label: "进入车辆灯光设置页面", source: "长安 CS55 PLUS 中控灯光界面" },
        { src: "/static/reference-library/low-beam/step-03-auto-light-off.jpg", label: "自动大灯关闭状态", source: "问界 M5 中控灯光界面" },
        { src: "/static/reference-library/low-beam/step-04-low-beam-on.jpeg", label: "近光灯开启操作", source: "深蓝 S7 中控灯光界面" },
        { src: "/static/reference-library/low-beam/step-05-on-state-check.jpg", label: "近光灯开启状态校验", source: "马自达 EZ-60 中控界面" },
        { src: "/static/reference-library/low-beam/step-06-low-beam-off.jpg", label: "近光灯关闭操作", source: "深蓝 S7 中控灯光界面" },
        { src: "/static/reference-library/low-beam/step-07-off-state-check.jpg", label: "近光灯关闭状态校验", source: "深蓝 S05 中控界面" },
      ],
    },
    climate: {
      label: "空调控制",
      steps: [
        { src: "/static/reference-library/climate/step-01-system-ready.jpg", label: "空调系统初始界面", source: "奇瑞瑞虎 8 中控空调界面" },
        { src: "/static/reference-library/climate/step-02-open-climate.jpg", label: "进入空调控制页面", source: "MG U9 中控空调界面" },
        { src: "/static/reference-library/climate/step-03-temperature-setting.webp", label: "空调温度设置", source: "广汽传祺 GS4 中控空调界面" },
        { src: "/static/reference-library/climate/step-04-fan-setting.jpg", label: "空调风量与模式设置", source: "奇瑞瑞虎 8 PRO 中控空调界面" },
        { src: "/static/reference-library/climate/step-05-state-check.jpg", label: "空调状态校验", source: "雪铁龙 C5 Aircross 中控空调界面" },
      ],
    },
    seatHeating: {
      label: "座椅加热",
      steps: [
        { src: "/static/reference-library/seat-heating/step-01-system-ready.jpg", label: "座椅加热初始界面", source: "CUPRA Born 中控界面" },
        { src: "/static/reference-library/seat-heating/step-02-open-seat-panel.jpg", label: "进入座椅加热页面", source: "CUPRA 中控座椅界面" },
        { src: "/static/reference-library/seat-heating/step-03-heating-level.webp", label: "座椅加热挡位设置", source: "DS 中控座椅界面" },
        { src: "/static/reference-library/seat-heating/step-04-indicator-check.jpg", label: "加热指示状态校验", source: "Chrysler 中控座椅控制界面" },
        { src: "/static/reference-library/seat-heating/step-05-state-check.jpg", label: "座椅加热结果校验", source: "Jeep Compass 中控座椅界面" },
      ],
    },
  };

  // Timings belong to the original demonstration video, not to the state or its CAN data.
  const COCKPIT_VIDEO_TIMES = { unlock_active_ventilation: 3, unlock_window_ventilation: 7, ac_self_drying: 9.5 };

  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>'"]/g, (char) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
    })[char]);
  }

  function renderCockpitPage() {
    return `
      <div class="cockpit-domain-shell">
        <div class="page-heading cockpit-domain-heading">
          <div><p class="eyebrow">SMART COCKPIT DOMAIN</p><h1>智能座舱域测试</h1><p>中控画面与 CANoe 实时报文联合校验，按测试步骤同步判断界面和车辆状态</p></div>
          <div class="domain-summary"><span class="status-chip active">中控单路监控</span><span class="status-chip">CANoe 报文联检</span><span class="status-chip">用例智能生成</span></div>
        </div>

        <div class="cockpit-live-layout">
          <aside class="panel cockpit-generator-panel">
            <div class="cockpit-module-head"><span>02</span><div><p class="eyebrow">TEST CASE GENERATOR</p><h2>中控用例生成</h2></div><em class="cockpit-prototype-tag" data-baseline-status>连接基线库…</em></div>
            <form class="cockpit-generator-form" data-cockpit-generator>
              <label for="cockpitFeatureName">功能与目标状态</label>
              <div class="cockpit-baseline-selects">
                <select data-baseline-feature aria-label="基线功能"><option value="">从基线库选择功能</option></select>
                <select data-baseline-state aria-label="目标状态" disabled><option value="">全部状态</option></select>
              </div>
              <div class="cockpit-generator-control">
                <input id="cockpitFeatureName" name="featureName" type="text" value="实车空调设置开启" placeholder="例如 迎宾灯开启 → 亮度5" maxlength="512" autocomplete="off" />
                <button type="submit"><i>✦</i><span>生成用例</span></button>
              </div>
              <p data-baseline-hint role="status">正在查询功能状态与图片…</p>
              <div class="cockpit-pairing" data-baseline-pairing hidden>
                <label for="cockpitDeviceCode">服务器连接码</label>
                <div>
                  <input id="cockpitDeviceCode" readonly spellcheck="false" aria-label="服务器连接码" />
                  <button type="button" data-copy-device-code>复制连接码</button>
                </div>
                <span>在数据库电脑上双击 authorize_icv.cmd，粘贴连接码并回车。授权后点击“生成用例”。</span>
              </div>
              <div class="cockpit-generator-presets" aria-label="功能示例">
                <span>快速选择</span>
                <button type="button" data-cockpit-preset="空调设置">空调设置</button>
                <button type="button" data-cockpit-preset="车身设置">车身设置</button>
                <button type="button" data-cockpit-preset="屏幕亮度">屏幕亮度</button>
                <button type="button" data-cockpit-preset="全部动作">全部动作</button>
                <button type="button" data-cockpit-preset="前除霜控制">前除霜控制</button>
                <button type="button" data-cockpit-preset="近光灯控制">近光灯控制</button>
                <button type="button" data-cockpit-preset="关屏效果">关屏效果</button>
                <button type="button" data-cockpit-preset="座椅加热">座椅加热</button>
              </div>
            </form>
            <div class="cockpit-generated-head"><span>生成结果</span><em data-cockpit-case-count>查询中</em></div>
            <div class="cockpit-generated-list" data-cockpit-generated-cases></div>
          </aside>

          <section class="panel cockpit-stream-panel">
            <div class="cockpit-module-head cockpit-stream-head"><span>01</span><div><p class="eyebrow">LIVE IVI CAMERA STREAM</p><h2>中控实时镜像</h2></div><em data-cockpit-stream-status><i></i><span data-cockpit-stream-status-label>等待车端视频</span></em></div>
            <div class="cockpit-camera-grid single">
              <article class="cockpit-camera-feed">
                <div class="cockpit-camera-title">
                  <div class="camera-title"><span class="camera-indicator"></span><div><strong>中控采集摄像头 · CAM-IVI-01</strong><small data-cockpit-stream-profile>复用智能驾驶域视频链路 · 等待视频参数</small></div></div>
                  <div class="cockpit-video-controls">
                    <label><span>画面来源</span><select data-cockpit-video-source aria-label="选择中控视频来源"><option value="live">实时摄像头</option><option value="" disabled>正在读取实车视频…</option></select></label>
                    <button type="button" data-cockpit-video-toggle disabled>播放</button>
                    <button type="button" data-cockpit-fullscreen="cockpitIviStage">全屏查看</button>
                  </div>
                </div>
                <div class="cockpit-video-stage" id="cockpitIviStage">
                  <canvas id="cockpitIviCanvas" aria-label="中控摄像头实时视频"></canvas>
                  <div class="cockpit-stream-placeholder" data-cockpit-stream-placeholder><div class="signal-symbol"><span></span><span></span><span></span></div><strong>等待车端摄像头视频流</strong><p>与智能驾驶域共用采集、传输、解码和重连链路</p></div>
                  <div class="cockpit-video-overlay cockpit-overlay-top"><span class="live-tag"><i></i> <b data-cockpit-live-tag>LIVE</b></span><span data-cockpit-sequence>SEQ —</span></div>
                  <div class="cockpit-video-overlay cockpit-overlay-bottom"><span data-cockpit-vehicle>CAM-IVI-01 · ${escapeHtml(state.vehicleId)}</span><span data-cockpit-transport>WS / VIDEO</span></div>
                </div>
                <div class="cockpit-stream-metrics" aria-label="中控视频链路实时指标" aria-live="polite">
                  <div class="cockpit-stream-metric" data-tone="waiting"><span>端到端延迟</span><strong data-cockpit-metric="latency">—</strong><small>ms</small><em data-cockpit-metric-state="latency">等待测量</em></div>
                  <div class="cockpit-stream-metric"><span>云端接收帧率</span><strong data-cockpit-metric="fps">—</strong><small>FPS</small><em>实时遥测</em></div>
                  <div class="cockpit-stream-metric"><span>上行传输速率</span><strong data-cockpit-metric="uplink">—</strong><small>Mbps</small><em data-cockpit-metric-state="buffer">队列 —</em></div>
                  <div class="cockpit-stream-metric"><span>链路丢帧</span><strong data-cockpit-metric="dropped">—</strong><small>帧</small><em data-cockpit-metric-state="loss">等待统计</em></div>
                  <div class="cockpit-stream-metric wide"><span>编码 / 传输</span><strong data-cockpit-metric="codec">—</strong><small data-cockpit-metric="transport">FMP4</small><em data-cockpit-metric-state="connection">观看端 0 · 重连 0</em></div>
                </div>
              </article>
            </div>
          </section>
        </div>

        <section class="panel cockpit-can-flow-panel" data-can-flow-panel data-flow-state="loading">
          <div class="cockpit-module-head cockpit-can-flow-head">
            <span>CAN</span>
            <div><p class="eyebrow">FUNCTION-SCOPED CAN FLOW</p><h2 data-flow-title>功能报文流 · 实车 BLF 回放</h2></div>
            <div class="cockpit-mode" role="group" aria-label="报文数据来源">
              <button type="button" data-flow-mode="blf" aria-pressed="true">BLF 回放</button>
              <button type="button" data-flow-mode="live" aria-pressed="false">实车实时</button>
            </div>
            <em data-flow-source-state><i></i><span>正在扫描实车日志</span></em>
          </div>
          <div class="cockpit-can-flow-toolbar">
            <label><span>测试功能</span><select data-flow-feature aria-label="选择要展示的座舱功能"><option value="">加载功能映射…</option></select></label>
            <label class="log-select"><span>实车日志</span><select data-flow-log aria-label="选择 BLF 日志"><option value="">扫描实车log目录…</option></select></label>
            <button type="button" class="cockpit-flow-play" data-flow-play disabled><i></i><span>加载中</span></button>
            <label class="speed-select"><span>回放速度</span><select data-flow-speed aria-label="选择回放速度"><option value="0.5">0.5×</option><option value="1" selected>1×</option><option value="2">2×</option><option value="5">5×</option><option value="10">10×</option></select></label>
            <button type="button" class="cockpit-flow-restart" data-flow-restart disabled>重新开始</button>
          </div>
          <div class="cockpit-live-tools" hidden>
            <label>报文范围<select data-live-filter><option value="all">全部已接入报文</option><option value="target">当前功能</option></select></label>
            <div><small>当前测试目标</small><strong data-live-target></strong></div>
            <button type="button" data-live-pause>暂停显示</button>
            <button type="button" data-live-stop title="仅控制本页 Trace，不会停止采集电脑">停止监听</button>
            <button type="button" data-live-clear>清空</button>
          </div>
          <div class="cockpit-live-stats" hidden>
            <div>目标车辆<strong data-live-vehicle></strong><small data-live-channel></small></div>
            <div>已接收<strong data-live-total>0</strong><small data-live-buffer>当前窗口 0 帧</small></div>
            <div>接收速率<strong data-live-rate>0</strong><small>帧 / 秒</small></div>
            <div>序号缺帧<strong data-live-missed>0</strong><small>采集端或传输中断</small></div>
            <div>最后采集时间<strong data-live-time>—</strong><small data-live-source>等待采集电脑上报</small></div>
          </div>
          <div class="cockpit-can-flow-summary" aria-live="polite">
            <div><span>相关报文</span><strong data-flow-message-count>—</strong><small>仅当前功能</small></div>
            <div><span>回放帧</span><strong data-flow-frame-count>—</strong><small data-flow-frame-sampled>等待载入</small></div>
            <div><span>记录时长</span><strong data-flow-duration>—</strong><small>筛选后时间轴</small></div>
            <div><span>实时速率</span><strong data-flow-rate>—</strong><small>frames/s</small></div>
            <div class="wide"><span>映射来源</span><strong data-flow-mapping>通信矩阵 / DBC</strong><small data-flow-matrix-status>正在校验矩阵</small></div>
          </div>
          <div class="cockpit-can-flow-visual">
            <div class="cockpit-flow-node source" data-flow-node="source">
              <i>HU</i><span><small>REQUEST SOURCE</small><strong data-flow-source-node>IVI / Gateway</strong><em>座舱控制请求</em></span>
            </div>
            <div class="cockpit-flow-bus">
              <div class="cockpit-flow-bus-meta"><span data-flow-filter-label>只显示当前功能相关报文</span><b data-flow-clock>00:00.000</b></div>
              <div class="cockpit-flow-track request"><span>REQUEST</span><div data-flow-packets="request"></div></div>
              <div class="cockpit-flow-bus-line"><i></i><strong>CAN BUS</strong><em data-flow-segment>等待选择网段</em></div>
              <div class="cockpit-flow-track feedback"><span>FEEDBACK</span><div data-flow-packets="feedback"></div></div>
            </div>
            <div class="cockpit-flow-node target" data-flow-node="target">
              <i>AC</i><span><small>CONTROL / FEEDBACK</small><strong data-flow-target-node>AC / TMS</strong><em>执行状态反馈</em></span>
            </div>
          </div>
          <div class="cockpit-flow-timeline">
            <button type="button" data-flow-scrub aria-label="拖动回放进度"><i data-flow-progress></i></button>
            <span><b data-flow-elapsed>00:00.000</b><em>/</em><b data-flow-total>00:00.000</b></span>
          </div>
          <section class="cockpit-trace" aria-label="CAN 报文跟踪">
            <div class="cockpit-trace-tools">
              <h3><span>TRACE</span>报文跟踪</h3>
              <span data-trace-count></span>
              <div class="cockpit-trace-actions">
                <select data-trace-id aria-label="按 CAN ID 筛选报文"></select>
                <select data-trace-changes aria-label="按变化类型筛选报文">
                  <option value="">全部报文</option>
                  <option value="bytes">仅字节变化</option>
                  <option value="signals">仅信号变化</option>
                </select>
                <button type="button" data-trace-follow aria-pressed="true">自动滚动</button>
              </div>
            </div>
            <div class="cockpit-trace-window" tabindex="0" role="region" aria-label="按时间排列的 CAN 报文">
              <table aria-label="CAN Trace">
                <colgroup>
                  <col style="width:58px"><col style="width:102px"><col style="width:90px">
                  <col style="width:66px"><col style="width:80px"><col style="width:14%">
                  <col style="width:58px"><col style="width:52px"><col class="trace-data-col"><col>
                </colgroup>
                <thead><tr>
                  <th>序号</th><th title="相对本次首帧">时间 (s)</th><th title="距同通道同 ID 上一帧的间隔">Δt (ms)</th>
                  <th>通道</th><th>CAN ID</th><th>报文名称</th><th title="采集记录中的收发方向">收发</th>
                  <th>DLC</th><th>数据 (Hex)</th><th>解码信号</th>
                </tr></thead>
                <tbody></tbody>
              </table>
              <p data-trace-empty hidden>当前进度下没有符合条件的报文</p>
            </div>
            <div class="cockpit-trace-note"><span>Δt、<mark>字节变化</mark>和<span class="trace-signal-change">信号变化</span>均与同通道、同 ID 的上一帧比较</span><span>单击报文查看详情</span></div>
            <div class="cockpit-trace-info" hidden>
              <strong></strong><span></span><button type="button" aria-label="关闭报文详情">×</button>
            </div>
          </section>
          <div class="cockpit-can-flow-detail">
            <article class="cockpit-flow-current" data-flow-current>
              <div><small>CURRENT FRAME</small><strong data-flow-current-id>—</strong><span data-flow-current-name>等待回放</span></div>
              <div class="cockpit-flow-current-payload"><span>DATA BYTES</span><code data-flow-current-data>-- -- -- -- -- -- -- --</code></div>
              <dl>
                <div><dt>时间</dt><dd data-flow-current-time>—</dd></div>
                <div><dt>方向</dt><dd data-flow-current-direction>—</dd></div>
                <div><dt>通道</dt><dd data-flow-current-channel>—</dd></div>
                <div><dt>DLC</dt><dd data-flow-current-dlc>—</dd></div>
                <div><dt>周期</dt><dd data-flow-current-cycle>—</dd></div>
                <div><dt>序号</dt><dd data-flow-current-sequence>—</dd></div>
                <div class="wide"><dt>端点</dt><dd data-flow-current-endpoints>—</dd></div>
                <div class="wide"><dt>解码来源</dt><dd data-flow-current-dbc>—</dd></div>
              </dl>
              <div class="cockpit-flow-current-signals">
                <span>DBC PARAMETERS</span>
                <div data-flow-current-signals><em>等待 DBC 解码…</em></div>
              </div>
            </article>
            <article class="cockpit-flow-signals"><div class="cockpit-flow-section-title"><span data-flow-signal-title>解码信号</span><small>变化值高亮</small></div><div data-flow-signals><em>选择功能和日志后显示 DBC 解码结果</em></div></article>
          </div>
          <div class="cockpit-flow-empty" data-flow-empty><i>BLF</i><strong>正在发现实车日志与功能映射</strong><p>系统只会载入当前测试功能关联的 CAN ID，不会把整个网段推送到界面。</p></div>
        </section>

        <div class="cockpit-analysis-grid">
          <section class="panel cockpit-test-steps">
            <div class="cockpit-module-head compact"><span>03</span><div><p class="eyebrow">CURRENT PROCEDURE</p><h2>当前测试步骤</h2></div><em data-cockpit-current-case>解锁主动换气功能开启</em></div>
            <div class="cockpit-step-toolbar">
              <span><small>当前步骤</small><b data-cockpit-current-step>01 · 点击中控“解锁主动换气”开关并切换为开启。</b></span>
              <div aria-label="设置当前步骤状态">
                <button type="button" class="running active" data-cockpit-step-status="running">RUNNING</button>
                <button type="button" class="pass" data-cockpit-step-status="pass">PASS</button>
                <button type="button" class="fail" data-cockpit-step-status="fail">FAIL</button>
              </div>
            </div>
            <div class="cockpit-event" hidden></div>
            <div class="cockpit-test-runner" data-cockpit-test-runner>
              <button type="button" data-cockpit-start-test><i>▶</i><span>开始测试</span></button>
              <em data-cockpit-test-run-status>选择用例后，一键同步启动视频与 BLF</em>
            </div>
            <div class="cockpit-test-runner cockpit-action-review" hidden>
              <button type="button" data-action-review>按动作复核</button>
              <em>按操作顺序分别检查录像和报文，未对时，不验证响应时间。</em>
            </div>
            <ol data-cockpit-test-steps></ol>
            <div class="cockpit-diagnostics" data-cockpit-diagnostics hidden aria-live="polite"></div>
          </section>

          <section class="panel cockpit-image-compare-panel">
            <div class="cockpit-module-head compact"><span>04</span><div><p class="eyebrow">IMAGE COMPARISON</p><h2>Expected / Actual</h2></div><em data-cockpit-compare-step>步骤 01 · 测试准备</em></div>
            <label class="cockpit-scope" hidden>图像判定
              <select data-cockpit-scope><option value="switch">目标开关 · 颜色和位置</option><option value="full">整图比对</option></select>
            </label>
            <div class="cockpit-image-compare">
              <figure>
                <div class="cockpit-shot-frame cockpit-reference-frame expected">
                  <img data-cockpit-expected-image alt="等待关联基线图片" />
                  <span data-baseline-source>EXPECTED</span>
                </div>
                <figcaption><span>EXPECTED</span><b data-cockpit-reference-caption></b></figcaption>
              </figure>
              <figure>
                <div class="cockpit-shot-frame cockpit-reference-frame actual">
                  <img class="hidden" data-cockpit-actual-image alt="摄像头采集到的中控图像" />
                  <div class="cockpit-actual-placeholder" data-cockpit-actual-placeholder><i>CAM</i><strong>等待摄像头采集</strong><small>选择步骤后采集对应的中控画面</small></div>
                  <span>CAMERA CAPTURE</span>
                </div>
                <figcaption>
                  <span>ACTUAL</span><b data-cockpit-actual-caption>步骤 01 · 等待上传或采集</b>
                  <div class="cockpit-image-actions">
                    <input class="hidden" type="file" accept="image/png,image/jpeg,image/webp" data-cockpit-upload-input />
                    <button type="button" data-cockpit-upload>上传 Actual</button>
                    <button type="button" data-cockpit-capture>采集当前画面</button>
                  </div>
                </figcaption>
              </figure>
            </div>
            <div class="cockpit-action-baseline" data-action-baseline hidden>
              <div class="cockpit-action-head"><strong data-action-name></strong><button type="button" data-action-preview>查看原图</button></div>
              <p data-action-description></p>
              <code data-action-rule></code>
              <div class="cockpit-action-faults"><select data-action-fault aria-label="对应的异常样本"></select><button type="button" data-fault-preview>查看异常</button></div>
            </div>
            <dialog class="cockpit-baseline-dialog" aria-label="动作基线图片预览">
              <form method="dialog"><strong></strong><button aria-label="关闭图片预览">×</button></form>
              <div></div><p></p>
            </dialog>
          </section>

          <section class="panel cockpit-can-compare-panel" data-cockpit-can-panel data-can-state="waiting">
            <div class="cockpit-module-head compact"><span>05</span><div><p class="eyebrow">CAN MESSAGE COMPARISON</p><h2 data-can-heading>CANoe 实时报文对比</h2></div><em data-cockpit-can-connection><i></i><span>等待 CANoe</span></em></div>
            <div class="cockpit-can-body">
              <div class="cockpit-can-pair">
                <article class="expected">
                  <small>EXPECTED MESSAGE</small>
                  <strong data-cockpit-can-expected-id>0x32C</strong>
                  <span data-cockpit-can-expected-message>TMS 状态报文</span>
                  <dl><div><dt>信号</dt><dd data-cockpit-can-expected-signal>TMSOperMod</dd></div><div><dt>期望</dt><dd data-cockpit-can-expected-value>1 · Standby</dd></div><div><dt>判定窗</dt><dd data-cockpit-can-window>1000 ms / 连续 2 帧</dd></div></dl>
                </article>
                <article class="actual">
                  <small data-can-origin>LIVE FROM CANOE</small>
                  <strong data-cockpit-can-actual-id>—</strong>
                  <span data-cockpit-can-actual-message>等待目标报文</span>
                  <dl><div><dt>实测</dt><dd data-cockpit-can-actual-value>—</dd></div><div><dt>时间</dt><dd data-cockpit-can-actual-time>—</dd></div><div><dt>来源</dt><dd data-cockpit-can-source>CANoe / CAN1</dd></div></dl>
                </article>
              </div>
              <div class="cockpit-can-raw"><span>RAW DATA</span><code data-cockpit-can-actual-hex>-- -- -- -- -- -- -- --</code></div>
              <div class="cockpit-can-result"><i data-cockpit-can-icon>…</i><span><strong data-cockpit-can-status>WAITING</strong><small data-cockpit-can-detail>选择步骤后自动监听对应报文</small></span><button type="button" data-cockpit-can-arm>重新监听</button></div>
              <details class="cockpit-manual-can" hidden>
                <summary>录入实测报文</summary>
                <p>同一动作、同一通道，每行一帧。依次填时间（毫秒）、十六进制 ID 和 8 个数据字节，空格分隔。单帧可省略时间，仅核对数值。</p>
                <textarea rows="3" spellcheck="false" maxlength="8192" aria-label="实测 CAN 帧" placeholder="时间(ms) 0x330 XX XX XX XX XX XX XX XX"></textarea>
                <button type="button" data-manual-check>核对报文</button>
                <small data-manual-message role="status"></small>
              </details>
              <div class="cockpit-can-live"><span data-can-history-label>最近报文</span><div data-cockpit-can-history><em>等待 CANoe 上报解码后的目标信号…</em></div></div>
            </div>
          </section>

          <section class="panel cockpit-verdict-panel" data-cockpit-verdict-panel data-verdict="waiting">
            <div class="cockpit-module-head compact"><span>06</span><div><p class="eyebrow">TEST VERDICT</p><h2>PASS / FAIL</h2></div></div>
            <div class="cockpit-verdict waiting" data-cockpit-verdict>
              <i data-cockpit-verdict-icon>…</i>
              <strong data-cockpit-verdict-status>WAITING</strong>
              <span><span data-cockpit-verdict-label>等待图像与 CAN 证据</span><b data-cockpit-verdict-score>—</b></span>
              <p data-cockpit-verdict-details>图像 WAITING · CAN WAITING</p>
            </div>
          </section>
        </div>
      </div>`;
  }

  function buildCockpitTestCases(featureName) {
    const feature = String(featureName || "中控功能").trim() || "中控功能";
    if (feature.includes("前除霜") || feature.includes("前风挡除霜")) {
      const tmsReady = {
        messageId: "0x32C", messageName: "TMS 状态报文", signalName: "TMSOperMod",
        expectedRaw: 1, expectedText: "Standby", timeoutMs: 1000, stableFrames: 2,
        cycleMs: 100, encoding: "Motorola", allowExisting: true,
      };
      const acHealthy = {
        messageId: "0x330", messageName: "空调状态报文", signalName: "AC_SystemFailureFlag",
        expectedRaw: 0, expectedText: "Not Failure", timeoutMs: 1000, stableFrames: 2,
        cycleMs: 100, encoding: "Motorola", allowExisting: true,
      };
      const defrostRequest = (expectedRaw, expectedText) => ({
        messageId: "0x2F9", messageName: "HU 空调控制请求", signalName: "HU_ACDEFAdjustReq",
        expectedRaw, expectedText, timeoutMs: 500, stableFrames: 1,
        cycleMs: 100, encoding: "Motorola", allowExisting: false,
      });
      const defrostFeedback = (expectedRaw, expectedText) => ({
        messageId: "0x330", messageName: "空调状态报文", signalName: "AC_FrontDefrosterSwitch",
        expectedRaw, expectedText, timeoutMs: 1000, stableFrames: 2,
        cycleMs: 100, encoding: "Motorola", allowExisting: true,
      });
      return [
        {
          id: "TC-TMS-001", type: "主流程", title: "前除霜基础功能", priority: "P0",
          description: "验证中控前除霜开关、HU 请求、空调反馈与界面显示保持一致。",
          steps: [
            ["系统就绪", "车辆上电，等待 TMS 进入待机状态。", tmsReady],
            ["健康检查", "确认空调控制器无系统故障后进入空调页面。", acHealthy],
            ["执行开启", "点击中控“前除霜”开关，开启前风挡除霜。", defrostRequest(2, "On")],
            ["开启反馈", "确认前除霜图标点亮，并收到空调控制器开启反馈。", defrostFeedback(1, "Active")],
            ["执行关闭", "再次点击“前除霜”开关，关闭前风挡除霜。", defrostRequest(1, "Off")],
            ["关闭反馈", "确认前除霜图标熄灭，并收到空调控制器关闭反馈。", defrostFeedback(0, "Inactive")],
          ],
        },
        {
          id: "TC-TMS-002", type: "状态保持", title: "前除霜状态保持", priority: "P1",
          description: "验证页面切换过程中，前除霜反馈状态和中控显示保持一致。",
          steps: [
            ["测试准备", "确认空调控制器无故障，前除霜处于关闭状态。", acHealthy],
            ["初始状态", "确认前除霜反馈为关闭，中控图标未点亮。", defrostFeedback(0, "Inactive")],
            ["设置状态", "点击前除霜开关并捕获 HU 开启请求。", defrostRequest(2, "On")],
            ["状态保持", "切换到其他中控页面，确认前除霜仍为开启。", defrostFeedback(1, "Active")],
            ["返回校验", "返回空调页面，确认图标和 CAN 反馈仍为开启。", defrostFeedback(1, "Active")],
            ["恢复关闭", "点击前除霜开关并捕获 HU 关闭请求。", defrostRequest(1, "Off")],
            ["最终校验", "确认图标熄灭且空调控制器反馈关闭。", defrostFeedback(0, "Inactive")],
          ],
        },
        {
          id: "TC-TMS-003", type: "信号校验", title: "前除霜请求与状态校验", priority: "P1",
          description: "分别按平台当前配置检查 500 ms 请求监听窗和 1 s 状态监听窗，避免只凭中控画面判定。",
          steps: [
            ["系统就绪", "确认 TMS 已进入待机状态。", tmsReady],
            ["开启请求", "点击前除霜后，在 500 ms 内捕获开启请求。", defrostRequest(2, "On")],
            ["开启状态", "选择本步骤后，在 1 s 监听窗内连续收到两帧前除霜开启状态。", defrostFeedback(1, "Active")],
            ["关闭请求", "再次点击前除霜后，在 500 ms 内捕获关闭请求。", defrostRequest(1, "Off")],
            ["关闭状态", "选择本步骤后，在 1 s 监听窗内连续收到两帧前除霜关闭状态。", defrostFeedback(0, "Inactive")],
          ],
        },
      ];
    }
    if (feature.includes("近光灯")) {
      return [
        {
          id: "TC-AUTO-001", type: "主流程", title: "近光灯基础功能", priority: "P0",
          description: "验证中控近光灯开关的开启、关闭操作及车辆灯光反馈。",
          steps: [
            ["测试准备", "车辆上电，确认中控屏和车身控制系统正常启动。"],
            ["进入页面", "在中控依次打开“车辆设置 > 灯光设置”。"],
            ["设置前置", "关闭“自动大灯”，确认近光灯当前处于熄灭状态。"],
            ["执行开启", "点击“近光灯”开关，将近光灯切换为开启状态。"],
            ["开启校验", "确认中控开关显示已开启，同时车辆近光灯实际点亮。"],
            ["执行关闭", "再次点击“近光灯”开关，将近光灯切换为关闭状态。"],
            ["关闭校验", "确认中控开关显示已关闭，同时车辆近光灯实际熄灭。"],
          ],
        },
        {
          id: "TC-AUTO-002", type: "状态保持", title: "近光灯控制状态保持", priority: "P1",
          description: "验证页面切换和屏幕休眠唤醒后，近光灯状态保持一致。",
          steps: [
            ["测试准备", "车辆上电，关闭自动大灯并进入中控“灯光设置”页面。"],
            ["初始状态", "确认近光灯开关显示关闭，车辆近光灯实际熄灭。"],
            ["设置状态", "点击近光灯开关开启近光灯，并确认灯光已经点亮。"],
            ["切换页面", "离开灯光设置页面，依次进入首页和其他中控功能页面。"],
            ["返回校验", "重新进入灯光设置，确认近光灯开关仍保持开启。"],
            ["休眠唤醒", "关闭中控屏后重新唤醒，再次进入灯光设置页面。"],
            ["一致性校验", "确认中控显示状态与车辆近光灯实际状态始终一致。"],
          ],
        },
        {
          id: "TC-AUTO-003", type: "异常恢复", title: "近光灯控制异常及恢复验证", priority: "P1",
          description: "验证控制链路异常时的提示、状态保护和恢复后重试能力。",
          steps: [
            ["测试准备", "车辆上电并进入灯光设置，确认近光灯初始状态为关闭。"],
            ["注入异常", "模拟中控与车身控制器之间的控制通信短暂中断。"],
            ["异常操作", "在通信中断期间点击近光灯开关，尝试开启近光灯。"],
            ["异常校验", "确认中控显示操作失败或超时提示，且不错误显示为已开启。"],
            ["恢复链路", "恢复中控与车身控制器之间的正常通信。"],
            ["恢复重试", "重新点击近光灯开关，确认控制指令可以正常下发。"],
            ["最终校验", "确认近光灯实际点亮、中控状态同步，且页面无卡死或异常。"],
          ],
        },
      ];
    }

    return [
      {
        id: "TC-AUTO-001", type: "主流程", title: `${feature}基础功能`, priority: "P0",
        description: `验证用户通过中控完成${feature}操作，界面响应与功能状态符合预期。`,
        steps: [
          ["测试准备", "车辆上电，确认中控系统和目标控制模块正常启动。"],
          ["进入功能", `从中控首页进入“${feature}”功能页面。`],
          ["记录初始", `确认并记录${feature}当前显示状态。`],
          ["执行操作", `通过中控完成一次${feature}核心操作。`],
          ["结果校验", `确认界面反馈与${feature}实际执行结果一致。`],
        ],
      },
      {
        id: "TC-AUTO-002", type: "状态保持", title: `${feature}状态保持`, priority: "P1",
        description: `验证${feature}切换后，中控显示、反馈信息与实际状态保持一致。`,
        steps: [
          ["测试准备", `进入${feature}页面并确认系统运行正常。`],
          ["设置状态", `设置一个可识别的${feature}目标状态。`],
          ["切换页面", "离开当前页面并进入其他中控功能。"],
          ["返回功能", `重新进入${feature}页面。`],
          ["状态校验", "确认页面显示、控制模块状态与离开前保持一致。"],
        ],
      },
      {
        id: "TC-AUTO-003", type: "异常恢复", title: `${feature}异常及恢复验证`, priority: "P1",
        description: `验证连续操作或通信短暂异常后，${feature}能够正确提示并恢复。`,
        steps: [
          ["测试准备", `进入${feature}页面并记录初始状态。`],
          ["注入异常", "模拟目标控制模块通信短暂中断。"],
          ["异常操作", `尝试执行一次${feature}操作。`],
          ["异常校验", "确认中控给出失败提示且不会显示错误状态。"],
          ["恢复重试", "恢复通信后重新执行操作，并确认功能恢复正常。"],
        ],
      },
    ];
  }

  function renderCockpitGeneratedCases(cases) {
    return cases.map((testCase, index) => {
      const mappedSteps = testCase.steps.filter((step) => step[2]).length;
      const canLabel = mappedSteps ? `CAN ${mappedSteps}/${testCase.steps.length}` : "CAN 待配置";
      const first = testCase.actions?.[0];
      const badge = testCase.viewReview ? `实测复核 ${testCase.review.verdict}` : "已生成";
      return `
      <button type="button" class="cockpit-generated-case${index === 0 ? " active" : ""}" data-cockpit-case="${escapeHtml(testCase.id)}" data-cockpit-case-title="${escapeHtml(testCase.title)}">
        <span class="cockpit-generated-case-meta"><b>${escapeHtml(testCase.id)}</b><em>${escapeHtml(testCase.type)}</em></span>
        ${first?.expected ? `<img loading="lazy" src="${escapeHtml(first.expected)}" alt="${escapeHtml(baselineTitle(first))}" />` : ""}
        <strong>${escapeHtml(testCase.title)}</strong>
        <p>${escapeHtml(testCase.description)}</p>
        <span class="cockpit-generated-case-foot"><i>${first ? "基线库" : "原有模板"}</i><i>${escapeHtml(canLabel)}</i><i>${escapeHtml(testCase.priority)}</i><em>${escapeHtml(badge)}</em></span>
      </button>`;
    }).join("");
  }

  function getCockpitReference(featureName) {
    const feature = String(featureName || "");
    if (feature.includes("近光灯") || feature.includes("灯光")) return COCKPIT_REFERENCE_LIBRARY.lowBeam;
    if (feature.includes("座椅") && (feature.includes("加热") || feature.includes("采暖"))) return COCKPIT_REFERENCE_LIBRARY.seatHeating;
    if (feature.includes("空调") || feature.includes("温度") || feature.includes("除霜")) return COCKPIT_REFERENCE_LIBRARY.climate;
    return COCKPIT_REFERENCE_LIBRARY.climate;
  }

  function baselineTitle(action) {
    const { feature_name: name, state, semantic_value: value } = action;
    return ["ON", "OFF"].includes(state) ? `${name}${value}` : `${name} · ${value}`;
  }

  function baselineCases(payload) {
    const groups = payload.sequence ? [payload.actions] : payload.actions.map((action) => [action]);
    return groups.map((actions) => {
      const first = actions[0];
      const can = first.can;
      const title = actions.map(baselineTitle).join(" → ");
      return {
        id: payload.sequence ? "TC-SEQUENCE-01" : `TC-DB-${String(first.id).padStart(3, "0")}`,
        title, type: payload.sequence ? "动作序列" : first.category,
        priority: can ? "P0" : "P1",
        description: payload.sequence ? `${actions.length} 个动作，逐步切换图片与报文`
          : can ? `${can.messageId} · ${can.encoding} · Raw ${can.expectedRaw}`
          : `${first.expected ? "已关联 Expected" : "图片缺失"} · CAN 待配置`,
        actions,
        review: !payload.sequence && payload.manual_reviews?.[first.code],
        captureAtSeconds: !payload.sequence && first.state === "ON" && can
          ? COCKPIT_VIDEO_TIMES[first.feature_code] : undefined,
        steps: actions.map((a) => [
          a.category,
          ["CURRENT", "DEFAULT"].includes(a.state) ? `核对“${a.feature_name}”显示为“${a.semantic_value}”。`
            : `在“${a.category}”中将“${a.feature_name}”设为“${a.semantic_value}”。`,
          a.can,
        ]),
      };
    });
  }

  function prepareCockpitCases(featureName, payload, initial = false) {
    const reference = getCockpitReference(featureName);
    const cases = payload?.actions.length ? baselineCases(payload) : buildCockpitTestCases(featureName);
    return cases.map((testCase) => ({
      ...testCase,
      baselineQuery: featureName,
      // A saved review is display-only. It never populates a new run's evidence.
      viewReview: initial && Boolean(testCase.review),
      imageScopes: {},
      stepReferences: testCase.steps.map((_, index) => {
        const action = testCase.actions?.[index];
        if (action) return {
          src: action.expected, label: baselineTitle(action), featureLabel: action.feature_name,
          source: action.image_source === "REAL" ? "实车拍摄" : action.image_source === "GENERATED" ? "生成图片" : action.image_source,
        };
        return { ...reference.steps[index % reference.steps.length], featureLabel: reference.label };
      }),
      stepStates: testCase.steps.map((_, index) => index === 0 ? "running" : "waiting"),
      captures: {},
      captureSources: {},
      comparisons: {},
      canChecks: {},
      manualOutcomes: {},
    }));
  }

  function renderCockpitCaseSteps(testCase, selectedIndex = 0) {
    if (!testCase) return "";
    const stateLabels = { waiting: "WAITING", running: "RUNNING", pass: "PASS", fail: "FAIL", invalid: "INVALID" };
    const states = testCase.viewReview ? [testCase.review.verdict.toLowerCase()] : testCase.stepStates;
    return testCase.steps.map(([phase, action, canExpectation], index) => `
      <li class="${index === selectedIndex ? "active " : ""}${escapeHtml(states?.[index] || (index === 0 ? "running" : "waiting"))}">
        <button type="button" data-cockpit-step-index="${index}">
          <span>${String(index + 1).padStart(2, "0")}</span>
          <b>${escapeHtml(action)}<small>${escapeHtml(phase)}${canExpectation ? ` · ${escapeHtml(canExpectation.messageId)} / ${escapeHtml(canExpectation.signalName)}` : " · CAN 待配置"}</small></b>
          <em>${testCase.viewReview ? "实测 " : ""}${stateLabels[states?.[index] || (index === 0 ? "running" : "waiting")]}</em>
        </button>
      </li>`).join("");
  }

  function setupCanTrace(panel, { channelDisplay, formatFrameSignals, signalSummary, frameEndpoints }) {
    const trace = panel.querySelector(".cockpit-trace");
    const viewport = trace.querySelector(".cockpit-trace-window");
    const body = viewport.querySelector("tbody");
    const count = trace.querySelector("[data-trace-count]");
    const empty = trace.querySelector("[data-trace-empty]");
    const idFilter = trace.querySelector("[data-trace-id]");
    const changeFilter = trace.querySelector("[data-trace-changes]");
    const followButton = trace.querySelector("[data-trace-follow]");
    const info = trace.querySelector(".cockpit-trace-info");
    const rowHeight = 28;
    trace.style.setProperty("--trace-row", `${rowHeight}px`);
    let rows = [];
    let displayed = [];
    let cursor = 0;
    let matched = 0;
    let following = true;
    let selected = null;
    let windowStart = -1;
    let windowEnd = -1;

    const setFollow = (enabled) => {
      following = enabled;
      followButton.setAttribute("aria-pressed", String(enabled));
      followButton.textContent = enabled ? "自动滚动" : "回到最新";
      followButton.title = enabled ? "停止自动滚动，继续接收报文" : "滚到最后一帧并继续跟随";
    };
    const offsetUs = (frame) => frame.offset_us ?? (frame.offset_ms || 0) * 1000;
    const signalText = (s) => `${s.label} ${s.value}`;

    const rowHtml = ({ frame, previous, index }) => {
      const time = (offsetUs(frame) / 1e6).toFixed(frame.offset_us == null ? 3 : 6);
      const delta = previous ? ((offsetUs(frame) - offsetUs(previous)) / 1000).toFixed(frame.offset_us == null ? 0 : 3) : "—";
      const oldBytes = previous?.data_hex?.split(" ");
      const bytes = (frame.data_hex || "").split(" ").map((byte, i) =>
        oldBytes && byte !== oldBytes[i] ? `<mark>${escapeHtml(byte)}</mark>` : escapeHtml(byte)
      ).join(" ");
      const dir = frame.is_rx === true ? "Rx" : frame.is_rx === false ? "Tx" : "—";
      const signals = signalSummary(frame, Infinity).sort((a, b) => Number(b.changed) - Number(a.changed));
      const signalHtml = signals.map((s) => {
        const text = escapeHtml(signalText(s));
        return s.changed ? `<span class="trace-signal-change">${text}</span>` : text;
      }).join(" · ");
      const name = escapeHtml(frame.message_name || "—");
      const seq = escapeHtml(frame.sequence ?? index + 1);
      return `<tr data-trace-index="${index}" class="${selected === index ? "selected" : ""}">
        <td><button type="button" aria-label="查看第 ${seq} 帧详情">${seq}</button></td>
        <td>${time}</td><td>${delta}</td><td>${escapeHtml(channelDisplay(frame))}</td>
        <td class="trace-id">${escapeHtml(frame.can_id)}${frame.is_extended_id ? "x" : ""}</td><td title="${name}">${name}</td>
        <td class="trace-${dir}">${dir}</td><td>${escapeHtml(frame.dlc ?? "—")}</td>
        <td class="trace-bytes">${bytes || "—"}</td><td title="${escapeHtml(signals.map(signalText).join(" · "))}">${signalHtml || "—"}</td>
      </tr>`;
    };

    // Keep the entire elapsed history scrollable, but only mount rows around the viewport.
    const makeSpacer = () => {
      const tr = document.createElement("tr");
      tr.setAttribute("aria-hidden", "true");
      tr.insertCell().colSpan = 10;
      return tr;
    };
    const before = makeSpacer();
    const after = makeSpacer();
    const renderWindow = () => {
      const total = displayed.length;
      const capacity = Math.ceil(viewport.clientHeight / rowHeight) || 10;
      const top = following ? total - capacity : Math.floor(viewport.scrollTop / rowHeight);
      const start = Math.max(0, top - 6);
      const end = Math.min(total, top + capacity + 6);
      // Reuse overlapping rows during forward playback so clicks and focus survive new frames.
      if (windowStart < 0 || start < windowStart || start >= windowEnd || end < windowEnd) {
        body.replaceChildren(before, after);
        windowStart = windowEnd = start;
      }
      while (windowStart < start) {
        before.nextElementSibling.remove();
        windowStart++;
      }
      if (windowEnd < end) {
        after.insertAdjacentHTML("beforebegin", displayed.slice(windowEnd, end).map(rowHtml).join(""));
        windowEnd = end;
      }
      before.cells[0].style.height = `${start * rowHeight}px`;
      after.cells[0].style.height = `${(total - end) * rowHeight}px`;
      body.classList.toggle("at-end", end === total);
      if (following) viewport.scrollTop = viewport.scrollHeight;
    };

    const clearSelection = () => {
      selected = null;
      info.hidden = true;
      body.querySelector(".selected")?.classList.remove("selected");
    };
    const setCursor = (next, reset = false, keepScroll = false) => {
      if (!reset && next === cursor) return;
      if (reset || next < cursor) {
        displayed = [];
        cursor = 0;
        windowStart = -1;
        if (!keepScroll) {
          clearSelection();
          setFollow(true);
        }
      }
      // The animated packets may skip frames at high speeds. Read the replay range directly.
      while (cursor < next) {
        const row = rows[cursor++];
        if (idFilter.value && row.frame.can_id !== idFilter.value) continue;
        if (changeFilter.value === "bytes" && !row.changed) continue;
        if (changeFilter.value === "signals" && !formatFrameSignals(row.frame).some((s) => s.changed)) continue;
        displayed.push(row);
      }
      const sample = matched > rows.length ? ` · 从 ${matched.toLocaleString()} 帧采样` : "";
      const filtered = idFilter.value || changeFilter.value ? ` · 筛出 ${displayed.length.toLocaleString()} 帧` : "";
      count.textContent = `${cursor.toLocaleString()} / ${rows.length.toLocaleString()} 帧${sample}${filtered}`;
      empty.hidden = displayed.length > 0;
      empty.textContent = cursor ? "没有符合筛选条件的报文" : panel.classList.contains("is-live") ? "等待实时数据帧…" : "等待回放…";
      renderWindow();
    };

    const last = new Map();
    const ids = new Set();
    let maxBytes = 8;
    const frameKey = frame => JSON.stringify([frame.capture_id, frame.channel, frame.can_id, !!frame.is_extended_id, !!frame.test]);
    const makeRow = (frame, index) => {
      ids.add(frame.can_id);
      const key = frameKey(frame);
      const previous = last.get(key);
      last.set(key, frame);
      maxBytes = Math.max(maxBytes, Math.ceil((frame.data_hex || "").length / 3));
      const changed = previous && (frame.data_hex !== previous.data_hex || frame.dlc !== previous.dlc);
      return { frame, previous, index, changed };
    };
    const setFrames = (frames, matchedCount) => {
      last.clear();
      ids.clear();
      maxBytes = 8;
      rows = frames.map(makeRow);
      matched = matchedCount;
      trace.style.setProperty("--trace-extra", `${(maxBytes - 8) * 24}px`);
      idFilter.replaceChildren(new Option("全部 CAN ID", ""), ...[...ids].sort().map((id) => new Option(id, id)));
      changeFilter.value = "";
      viewport.scrollLeft = 0;
      setCursor(0, true);
    };

    const appendLive = (batch) => {
      if (!batch.length) return;
      const oldMax = maxBytes;
      const oldCount = ids.size;
      for (const frame of batch) rows.push(makeRow(frame, rows.length));
      if (maxBytes !== oldMax) trace.style.setProperty("--trace-extra", `${(maxBytes - 8) * 24}px`);
      // Trim in chunks to keep the DOM and the previous-frame index bounded.
      const trim = rows.length > 6000 ? rows.length - 5000 : 0;
      const scrollTop = viewport.scrollTop;
      let removed = 0;
      if (trim) {
        removed = displayed.filter(row => row.index < trim).length;
        if (selected !== null && selected < trim) clearSelection();
        if (selected !== null) selected -= trim;
        rows.splice(0, trim);
        ids.clear();
        last.clear();
        rows.forEach((row, index) => {
          row.index = index;
          ids.add(row.frame.can_id);
          last.set(frameKey(row.frame), row.frame);
        });
      }
      if (trim || oldCount !== ids.size) {
        const chosen = idFilter.value;
        if (chosen) ids.add(chosen);
        idFilter.replaceChildren(new Option("全部 CAN ID", ""), ...[...ids].sort().map(id => new Option(id, id)));
        idFilter.value = chosen;
      }
      matched = rows.length;
      setCursor(rows.length, Boolean(trim), true);
      if (trim && !following) viewport.scrollTop = Math.max(0, scrollTop - removed * rowHeight);
    };

    for (const filter of [idFilter, changeFilter]) filter.addEventListener("change", () => setCursor(cursor, true));
    followButton.addEventListener("click", () => {
      setFollow(!following);
      if (following) clearSelection();
      renderWindow();
    });
    viewport.addEventListener("scroll", () => {
      if (following && viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop > 2) setFollow(false);
      renderWindow();
    });
    body.addEventListener("pointerdown", (event) => {
      if (event.button === 0 && event.target.closest("[data-trace-index]")) setFollow(false);
    });
    body.addEventListener("click", (event) => {
      const tr = event.target.closest("[data-trace-index]");
      if (!tr) return;
      const index = Number(tr.dataset.traceIndex);
      if (selected === index) return clearSelection();
      clearSelection();
      setFollow(false);
      selected = index;
      tr.classList.add("selected");
      const { frame } = rows[index];
      info.querySelector("strong").textContent = `#${frame.sequence ?? index + 1}  ${frame.can_id}`;
      info.querySelector("span").textContent = [frame.message_name, frameEndpoints(frame), frame.data_hex, ...signalSummary(frame, Infinity).map(signalText)].filter(Boolean).join("  ·  ");
      info.hidden = false;
    });
    info.querySelector("button").addEventListener("click", clearSelection);
    const observer = new ResizeObserver(() => {
      if (!trace.isConnected) observer.disconnect();
      else renderWindow();
    });
    observer.observe(viewport);
    return { setFrames, setCursor, appendLive };
  }

  function setupCanFlowUI(root) {
    const panel = root.querySelector("[data-can-flow-panel]");
    if (!panel) return {
      selectFeatureFromText: () => {},
      prepareTest: async () => { throw new Error("BLF 回放组件不可用"); },
      startPreparedTest: () => { throw new Error("BLF 回放组件不可用"); },
      finishTest: () => {},
    };

    const featureSelect = panel.querySelector("[data-flow-feature]");
    const logSelect = panel.querySelector("[data-flow-log]");
    const speedSelect = panel.querySelector("[data-flow-speed]");
    const playButton = panel.querySelector("[data-flow-play]");
    const playLabel = playButton?.querySelector("span");
    const restartButton = panel.querySelector("[data-flow-restart]");
    const scrubButton = panel.querySelector("[data-flow-scrub]");
    const progressBar = panel.querySelector("[data-flow-progress]");
    const emptyState = panel.querySelector("[data-flow-empty]");
    const emptyTitle = emptyState?.querySelector("strong");
    const emptyDetail = emptyState?.querySelector("p");
    const sourceState = panel.querySelector("[data-flow-source-state]");
    const sourceStateLabel = sourceState?.querySelector("span");
    const packetTracks = {
      request: panel.querySelector('[data-flow-packets="request"]'),
      feedback: panel.querySelector('[data-flow-packets="feedback"]'),
    };
    const signalsRoot = panel.querySelector("[data-flow-signals]");
    const currentSignalsRoot = panel.querySelector("[data-flow-current-signals]");

    let catalog = null;
    let replay = null;
    let frames = [];
    let frameIndex = 0;
    let playheadMs = 0;
    let durationMs = 0;
    let playing = false;
    let animationId = null;
    let anchorWallMs = 0;
    let anchorPlayheadMs = 0;
    let loadRequestId = 0;
    let testClock = null;
    let playbackEpoch = 0;
    let emittedAt = [];
    let requestedFeatureText = "";
    let requestedAction = null;
    let userSelectedLogId = "";

    const setText = (selector, value) => {
      const element = panel.querySelector(selector);
      if (element) element.textContent = value;
    };

    const formatDuration = (milliseconds, compact = false) => {
      const value = Math.max(0, Number(milliseconds) || 0);
      const minutes = Math.floor(value / 60000);
      const seconds = Math.floor((value % 60000) / 1000);
      const millis = Math.floor(value % 1000);
      if (compact && value >= 60000) return `${minutes}m ${seconds}s`;
      if (compact) return `${(value / 1000).toFixed(value < 10000 ? 1 : 0)}s`;
      return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}.${String(millis).padStart(3, "0")}`;
    };

    const profileCount = (log, featureId) => Number(
      log?.profile_counts?.[featureId]
      ?? log?.feature_counts?.[featureId]
      ?? log?.profiles?.[featureId]?.frame_count
      ?? 0
    );

    const featureById = (featureId = featureSelect?.value) => (
      catalog?.features || []
    ).find((feature) => feature.id === featureId);

    const featureIdFromText = (value) => {
      const text = String(value || "");
      return text.includes("解锁主动换气") || text.includes("实车空调设置") ? "unlock_active_ventilation"
        : text.includes("解锁降窗通风") ? "unlock_window_ventilation"
          : text.includes("空调自干燥") ? "ac_self_drying"
            : text.includes("除霜") ? "front_defrost"
        : text.includes("温度") ? "temperature"
          : text.includes("风量") ? "fan"
            : text.includes("出风") || text.includes("模式") ? "airflow_mode"
              : text.includes("循环") ? "circulation"
                : text.includes("离子") ? "ionizer"
                  : text.includes("空调") ? "climate" : null;
    };

    const logById = (logId = logSelect?.value) => (
      catalog?.logs || []
    ).find((log) => log.id === logId || log.name === logId);

    const recommendedLog = (featureId) => {
      const available = [...(catalog?.logs || [])];
      return available.sort((left, right) => (
        profileCount(right, featureId) - profileCount(left, featureId)
        || Number(right.modified_at_ms || 0) - Number(left.modified_at_ms || 0)
      ))[0] || null;
    };

    const stopPlayback = (complete = false) => {
      playing = false;
      testClock = null;
      if (animationId != null) cancelAnimationFrame(animationId);
      animationId = null;
      panel.dataset.flowState = complete ? "complete" : frames.length ? "paused" : panel.dataset.flowState;
      playButton?.classList.remove("playing");
      if (playLabel) playLabel.textContent = complete ? "再次播放" : "继续回放";
      setText("[data-flow-rate]", "0");
    };

    const resetVisualQueue = () => {
      emittedAt = [];
      Object.values(packetTracks).forEach((track) => {
        if (track) track.replaceChildren();
      });
      setText("[data-flow-current-id]", "—");
      setText("[data-flow-current-name]", "等待回放");
      setText("[data-flow-current-data]", "-- -- -- -- -- -- -- --");
      setText("[data-flow-current-time]", "—");
      setText("[data-flow-current-direction]", "—");
      setText("[data-flow-current-channel]", "—");
      setText("[data-flow-current-dlc]", "—");
      setText("[data-flow-current-cycle]", "—");
      setText("[data-flow-current-sequence]", "—");
      setText("[data-flow-current-endpoints]", "—");
      setText("[data-flow-current-dbc]", "—");
      if (currentSignalsRoot) currentSignalsRoot.innerHTML = "<em>等待 DBC 解码…</em>";
      if (signalsRoot) signalsRoot.innerHTML = "<em>选择功能和日志后显示 DBC 解码结果</em>";
    };

    const updateTimeline = (resetTrace = false) => {
      trace.setCursor(frameIndex, resetTrace);
      const ratio = durationMs > 0 ? Math.min(1, Math.max(0, playheadMs / durationMs)) : 0;
      if (progressBar) progressBar.style.width = `${(ratio * 100).toFixed(3)}%`;
      setText("[data-flow-elapsed]", formatDuration(playheadMs));
      setText("[data-flow-clock]", formatDuration(playheadMs));
      setText("[data-flow-total]", formatDuration(durationMs));
    };

    const formatFrameSignals = (frame) => {
      if (Array.isArray(frame?.signals)) return frame.signals;
      if (!frame?.signals || typeof frame.signals !== "object") return [];
      return Object.entries(frame.signals).map(([name, signal]) => ({
        name,
        ...(signal && typeof signal === "object" ? signal : { value: signal }),
      }));
    };

    const signalDisplay = (signal) => {
      const value = signal.physical_value ?? signal.value ?? signal.raw_value;
      const text = signal.text ?? signal.enum_text;
      const unit = signal.unit ? ` ${signal.unit}` : "";
      const valueText = value == null || value === "" ? "" : `${value}${unit}`;
      if (text != null && text !== "" && String(text) !== String(value)) {
        return valueText ? `${text} · ${valueText}` : String(text);
      }
      return valueText || (text == null || text === "" ? "—" : String(text));
    };

    const channelDisplay = (frame) => {
      const channel = frame?.channel;
      if (channel == null || channel === "") return "CH —";
      return /^ch/i.test(String(channel)) ? String(channel).toUpperCase() : `CH ${channel}`;
    };

    const cycleDisplay = (frame) => {
      const cycle = Number(frame?.cycle_ms);
      return Number.isFinite(cycle) && cycle > 0 ? `${cycle} ms` : "实车采样";
    };

    const frameEndpoints = (frame, direction = frame?.direction === "request" ? "request" : "feedback") => {
      if (frame.live) return `${frame.source} / CH ${frame.channel}${frame.test ? " · 模拟" : ""}`;
      const receivers = Array.isArray(frame?.receivers) ? frame.receivers.join(" / ") : frame?.receivers;
      const sender = frame?.sender || (direction === "request" ? "HU/GW" : "AC/TMS");
      return `${sender} → ${receivers || (direction === "request" ? "AC/TMS" : "HU/GW")}`;
    };

    const signalSummary = (frame, limit = 3) => formatFrameSignals(frame).slice(0, limit).map((signal) => ({
      label: signal.label || signal.name || "Signal",
      name: signal.name || "",
      value: signalDisplay(signal),
      changed: Boolean(signal.changed),
    }));

    const trace = setupCanTrace(panel, { channelDisplay, formatFrameSignals, signalSummary, frameEndpoints });

    const renderSignalChips = (frame, limit = 3) => {
      const items = signalSummary(frame, limit);
      if (!items.length) return "<em>该帧没有当前功能相关的 DBC 信号</em>";
      return items.map((signal) => `<span class="${signal.changed ? "changed" : ""}" title="${escapeHtml(signal.name)}"><b>${escapeHtml(signal.label)}</b><em>${escapeHtml(signal.value)}</em></span>`).join("");
    };

    const emitPacket = (frame) => {
      const direction = frame.direction === "request" ? "request" : "feedback";
      const track = packetTracks[direction];
      if (!track) return;
      const packet = document.createElement("span");
      packet.className = `cockpit-flow-packet ${direction}${frame.changed ? " changed" : ""}`;
      packet.innerHTML = `<b>${escapeHtml(frame.can_id || "—")}</b><em>${escapeHtml(frame.data_hex || frame.message_name || "CAN")}</em>`;
      packet.style.setProperty("--packet-lane", String(Math.floor(Math.random() * 3)));
      track.appendChild(packet);
      packet.addEventListener("animationend", () => packet.remove(), { once: true });
    };

    const renderFrame = (frame, animate = true, signalFrame = frame) => {
      if (!frame) return;
      const direction = frame.direction === "request" ? "request" : "feedback";
      const signals = formatFrameSignals(signalFrame);
      setText("[data-flow-current-id]", (frame.can_id || "—") + (frame.is_extended_id ? "x" : ""));
      setText("[data-flow-current-name]", frame.message_name || "未命名报文");
      setText("[data-flow-current-data]", frame.data_hex || "-- -- -- -- -- -- -- --");
      setText("[data-flow-current-time]", formatDuration(frame.offset_ms || 0));
      setText("[data-flow-current-direction]", frame.live
        ? frame.is_rx == null ? "—" : frame.is_rx ? "Rx" : "Tx"
        : direction === "request" ? "HU → 控制器" : "控制器 → HU");
      setText("[data-flow-current-channel]", channelDisplay(frame));
      setText("[data-flow-current-dlc]", String(frame.dlc ?? "—"));
      setText("[data-flow-current-cycle]", cycleDisplay(frame));
      setText("[data-flow-current-sequence]", `#${frame.sequence ?? "—"}`);
      setText("[data-flow-current-endpoints]", frameEndpoints(frame, direction));
      setText("[data-flow-current-dbc]", frame.dbc_source || "未命中 DBC");
      const receivers = Array.isArray(frame.receivers) ? frame.receivers.join(" / ") : frame.receivers;
      setText("[data-flow-source-node]", direction === "request" ? (frame.sender || "IVI / Gateway") : (receivers || "IVI / Gateway"));
      setText("[data-flow-target-node]", direction === "request" ? (receivers || "AC / TMS") : (frame.sender || "AC / TMS"));
      panel.querySelector("[data-flow-current]")?.setAttribute("data-direction", direction);
      if (currentSignalsRoot && !frame.live) currentSignalsRoot.innerHTML = renderSignalChips(frame, 4);
      if (signalsRoot) {
        signalsRoot.innerHTML = signals.length ? signals.slice(0, 8).map((signal) => `
          <span class="${signal.changed ? "changed" : ""}">
            <b title="${escapeHtml(signal.name || "")}">${escapeHtml(signal.label || signal.name || "Signal")}<small>${escapeHtml(signal.name || "")}</small></b>
            <em>${escapeHtml(signalDisplay(signal))}</em>
            ${signal.changed ? "<i>CHANGED</i>" : ""}
          </span>`).join("") : !signalFrame ? "<em>等待目标报文</em>" : "<em>该帧没有可展示的功能信号</em>";
      }
      if (frame.live) return;
      if (animate) emitPacket(frame);
      emittedAt.push(performance.now());
      emittedAt = emittedAt.filter((timestamp) => performance.now() - timestamp <= 1000);
      setText("[data-flow-rate]", String(emittedAt.length));
    };

    const frameIndexAt = (targetMs) => {
      let low = 0;
      let high = frames.length;
      while (low < high) {
        const middle = Math.floor((low + high) / 2);
        if (Number(frames[middle]?.offset_ms || 0) <= targetMs) low = middle + 1;
        else high = middle;
      }
      return low;
    };

    const seekTo = (targetMs, renderCurrent = true) => {
      playheadMs = Math.max(0, Math.min(durationMs, Number(targetMs) || 0));
      frameIndex = renderCurrent ? frameIndexAt(playheadMs) : 0;
      anchorPlayheadMs = playheadMs;
      anchorWallMs = performance.now();
      resetVisualQueue();
      if (renderCurrent && frameIndex > 0) renderFrame(frames[frameIndex - 1], false);
      updateTimeline(true);
    };

    const playbackTick = (wallMs) => {
      if (!panel.isConnected) return;
      if (!playing) return;
      const speed = Math.max(0.1, Number(speedSelect?.value || 1));
      // During a test the video, including buffering, owns the timeline.
      playheadMs = testClock
        ? Math.min(durationMs, testClock.endMs, testClock.startMs + testClock.video.currentTime * 1000)
        : Math.min(durationMs, anchorPlayheadMs + (wallMs - anchorWallMs) * speed);
      let emitted = 0;
      while (frameIndex < frames.length && Number(frames[frameIndex].offset_ms || 0) <= playheadMs) {
        renderFrame(frames[frameIndex]);
        frameIndex += 1;
        emitted += 1;
        if (emitted >= 18) {
          frameIndex = frameIndexAt(playheadMs);
          if (frameIndex > 0) renderFrame(frames[frameIndex - 1]);
          break;
        }
      }
      updateTimeline();
      if (playheadMs >= durationMs || frameIndex >= frames.length) {
        playheadMs = durationMs;
        updateTimeline();
        stopPlayback(true);
        return;
      }
      animationId = requestAnimationFrame(playbackTick);
    };

    const startPlayback = () => {
      if (!frames.length) return;
      if (animationId != null) cancelAnimationFrame(animationId);
      if (playheadMs >= durationMs || frameIndex >= frames.length) seekTo(0, false);
      playing = true;
      panel.dataset.flowState = "playing";
      playButton?.classList.add("playing");
      if (playLabel) playLabel.textContent = "暂停回放";
      anchorWallMs = performance.now();
      anchorPlayheadMs = playheadMs;
      animationId = requestAnimationFrame(playbackTick);
    };

    const togglePlayback = () => {
      if (!frames.length) return;
      if (playing) {
        anchorPlayheadMs = playheadMs;
        stopPlayback(false);
      } else startPlayback();
    };

    const refreshLogOptions = (selectBest = false) => {
      const featureId = featureSelect?.value || catalog?.default_feature || "climate";
      const currentLog = userSelectedLogId || logSelect?.value;
      const logs = catalog?.logs || [];
      if (logSelect) {
        logSelect.innerHTML = logs.length ? logs.map((log) => {
          const count = profileCount(log, featureId);
          const duration = Number(log.duration_ms || log.duration_seconds * 1000 || 0);
          const availability = count ? `${count.toLocaleString()} 相关帧` : "0 相关帧 · 可选择查看";
          return `<option value="${escapeHtml(log.id || log.name)}">${escapeHtml(log.name || log.id)} · ${availability}${duration ? ` · ${escapeHtml(formatDuration(duration, true))}` : ""}</option>`;
        }).join("") : '<option value="">未发现 BLF 日志</option>';
        const best = recommendedLog(featureId);
        const currentStillExists = logs.some((log) => log.id === currentLog || log.name === currentLog);
        const keepCurrent = currentStillExists && (!selectBest || Boolean(userSelectedLogId));
        if (userSelectedLogId && !currentStillExists) userSelectedLogId = "";
        logSelect.value = keepCurrent ? currentLog : (best?.id || best?.name || "");
      }
    };

    const live = window.CockpitLive.create(panel, trace, renderFrame, resetVisualQueue, state.vehicleId);
    const showLoadError = (message) => {
      if (live.active) return;
      stopPlayback(false);
      frames = [];
      frameIndex = 0;
      trace.setFrames([], 0);
      resetVisualQueue();
      panel.dataset.flowState = "error";
      panel.classList.add("show-empty");
      if (emptyTitle) emptyTitle.textContent = "实车日志载入失败";
      if (emptyDetail) emptyDetail.textContent = message || "请检查日志目录、python-can 与 DBC 配置。";
      if (sourceStateLabel) sourceStateLabel.textContent = "数据源不可用";
      sourceState?.classList.remove("online");
      if (playButton) playButton.disabled = true;
      if (restartButton) restartButton.disabled = true;
    };

    const loadReplay = async ({ autoplay = true } = {}) => {
      if (live.active) return;
      const featureId = featureSelect?.value;
      const logId = logSelect?.value;
      if (!featureId || !logId) {
        showLoadError("当前功能在已发现的 BLF 日志中没有匹配报文。");
        return;
      }
      const requestId = ++loadRequestId;
      const epoch = playbackEpoch;
      stopPlayback(false);
      frames = [];
      root.dispatchEvent(new Event("cockpit-flow-updated"));
      frameIndex = 0;
      trace.setFrames([], 0);
      panel.dataset.flowState = "loading";
      panel.classList.add("show-empty");
      if (emptyTitle) emptyTitle.textContent = "正在筛选功能相关报文";
      if (emptyDetail) emptyDetail.textContent = "读取 BLF、按功能 CAN ID 过滤并使用 DBC 解码…";
      if (playLabel) playLabel.textContent = "载入中";
      if (playButton) playButton.disabled = true;
      if (restartButton) restartButton.disabled = true;
      try {
        const params = new URLSearchParams({ log_id: logId, feature_id: featureId, limit: "6000" });
        const response = await fetch(`/api/cockpit/can-flow/replay?${params}`, { cache: "no-store" });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
        if (requestId !== loadRequestId) return;
        replay = payload;
        frames = Array.isArray(payload.frames) ? payload.frames : [];
        durationMs = Number(payload.duration_ms || payload.filtered_duration_ms || frames.at(-1)?.offset_ms || 0);
        frameIndex = frames.length ? 1 : 0;
        playheadMs = 0;
        resetVisualQueue();
        const profile = featureById(featureId);
        const log = logById(logId);
        const matchedCount = Number(payload.matched_frames || payload.matched_frame_count || payload.frame_count || frames.length);
        trace.setFrames(frames, matchedCount);
        const sampledCount = Number(payload.returned_frames || payload.sampled_frame_count || frames.length);
        const messageIds = payload.message_ids || profile?.message_ids || [];
        const observedMessageCount = new Set(frames.map((frame) => frame.can_id).filter(Boolean)).size;
        setText("[data-flow-message-count]", String(payload.message_count || observedMessageCount || messageIds.length || "—"));
        setText("[data-flow-frame-count]", matchedCount.toLocaleString());
        setText("[data-flow-frame-sampled]", sampledCount < matchedCount ? `展示 ${sampledCount.toLocaleString()} 帧` : `全部 ${sampledCount.toLocaleString()} 帧`);
        setText("[data-flow-duration]", formatDuration(durationMs, true));
        setText("[data-flow-rate]", "0");
        setText("[data-flow-filter-label]", `${profile?.label || featureId} · ${messageIds.join(" / ") || "功能映射"}`);
        setText("[data-flow-segment]", payload.segment || log?.segment || log?.name || "实车 BLF");
        updateTimeline();
        panel.classList.toggle("show-empty", !frames.length);
        panel.dataset.flowState = frames.length ? "ready" : "empty";
        if (emptyTitle && !frames.length) emptyTitle.textContent = "当前日志没有相关功能报文";
        if (emptyDetail && !frames.length) emptyDetail.textContent = "请选择另一份实车日志，或确认功能映射中的网段和 CAN ID。";
        sourceState?.classList.add("online");
        if (sourceStateLabel) sourceStateLabel.textContent = `${log?.name || logId} · ${matchedCount.toLocaleString()} 帧`;
        if (playButton) playButton.disabled = !frames.length;
        if (restartButton) restartButton.disabled = !frames.length;
        if (playLabel) playLabel.textContent = "开始回放";
        if (frames.length) {
          renderFrame(frames[0], false);
          if (autoplay && epoch === playbackEpoch) startPlayback();
          else setText("[data-flow-rate]", "0");
        }
        root.dispatchEvent(new Event("cockpit-flow-updated"));
      } catch (error) {
        if (requestId === loadRequestId) showLoadError(error.message || "无法载入 BLF 回放");
      }
    };

    const mappedFeature = () => {
      if (!requestedAction) return featureIdFromText(requestedFeatureText);
      const { can, feature_code } = requestedAction;
      if (!can) return null;
      return catalog?.features?.find((item) => item.id === feature_code
        && item.message_ids.includes(can.messageId) && item.signal_names.includes(can.signalName))?.id;
    };
    const showUnmapped = () => {
      if (live.active) return;
      ++loadRequestId;
      stopPlayback();
      frames = [];
      frameIndex = 0;
      trace.setFrames([], 0);
      resetVisualQueue();
      featureSelect.value = "";
      panel.dataset.flowState = "unmapped";
      panel.classList.add("show-empty");
      playButton.disabled = restartButton.disabled = true;
      emptyTitle.textContent = `${requestedAction ? baselineTitle(requestedAction) : requestedFeatureText} · 暂无对应 BLF 映射`;
      emptyDetail.textContent = requestedAction?.can ? "可通过 CANoe 监听已配置的目标信号。" : "CAN 待配置，当前动作仅校验中控图片。";
      sourceStateLabel.textContent = "暂无关联回放";
      sourceState.classList.remove("online");
    };

    const renderCatalog = (payload) => {
      catalog = payload;
      const features = payload.features || [];
      if (featureSelect) {
        featureSelect.innerHTML = features.map((feature) => `<option value="${escapeHtml(feature.id)}">${escapeHtml(feature.label || feature.id)}</option>`).join("");
        const defaultFeature = payload.default_feature_id || payload.default_feature;
        const preferred = features.some((feature) => feature.id === defaultFeature)
          ? defaultFeature : features[0]?.id || "";
        featureSelect.value = preferred;
        const requestedFeatureId = mappedFeature();
        if (requestedFeatureId && features.some((feature) => feature.id === requestedFeatureId)) {
          featureSelect.value = requestedFeatureId;
        }
      }
      refreshLogOptions(true);
      const matrix = payload.matrix || payload.sources?.matrix || {};
      const dbc = payload.dbc || payload.sources?.dbc || {};
      const matrixReady = ["ready", "loaded", "decrypted"].includes(String(matrix.status || "").toLowerCase());
      setText("[data-flow-mapping]", matrixReady ? "通信矩阵 + DBC" : "DBC 映射");
      setText("[data-flow-matrix-status]", matrixReady
        ? `${matrix.sheet_count || 5} 个矩阵工作表已校验`
        : dbc.message_count ? `${dbc.file_count || 1} 个 DBC · ${dbc.message_count} 条报文 · 矩阵${matrix.status === "encrypted" ? "已加密" : "待校验"}` : "功能清单已载入");
      if (live.active) return;
      if (sourceStateLabel) sourceStateLabel.textContent = `${(payload.logs || []).length} 份 BLF · 自动发现`;
      sourceState?.classList.add("online");
    };

    const loadCatalog = async () => {
      try {
        const response = await fetch("/api/cockpit/can-flow/catalog", { cache: "no-store" });
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload.detail || `HTTP ${response.status}`);
        renderCatalog(payload);
        if (requestedFeatureText && !mappedFeature()) return showUnmapped();
        if (!(payload.logs || []).length) {
          showLoadError("实车log目录中还没有可读取的 .blf 文件。新日志放入目录后刷新页面即可自动发现。");
          return;
        }
        await loadReplay({ autoplay: false });
      } catch (error) {
        showLoadError(error.message || "无法读取实车日志目录");
      }
    };

    featureSelect?.addEventListener("change", () => {
      requestedAction = null;
      refreshLogOptions(true);
      void loadReplay({ autoplay: true });
    });
    logSelect?.addEventListener("change", () => {
      userSelectedLogId = logSelect.value;
      void loadReplay({ autoplay: true });
    });
    playButton?.addEventListener("click", togglePlayback);
    restartButton?.addEventListener("click", () => {
      seekTo(0, false);
      startPlayback();
    });
    speedSelect?.addEventListener("change", () => {
      anchorPlayheadMs = playheadMs;
      anchorWallMs = performance.now();
    });
    scrubButton?.addEventListener("click", (event) => {
      const rect = scrubButton.getBoundingClientRect();
      const ratio = rect.width ? Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) : 0;
      seekTo(durationMs * ratio);
      if (playing) {
        anchorPlayheadMs = playheadMs;
        anchorWallMs = performance.now();
      }
    });

    const catalogReady = loadCatalog();
    const modes = panel.querySelectorAll("[data-flow-mode]");
    modes.forEach(button => button.addEventListener("click", () => {
      const enabled = button.dataset.flowMode === "live";
      if (enabled === live.active || root.classList.contains("cockpit-test-running")) return;
      ++loadRequestId;
      stopPlayback();
      frames = [];
      replay = null;
      panel.classList.remove("show-empty");
      panel.dataset.flowState = "loading";
      modes.forEach(item => item.setAttribute("aria-pressed", String(item === button)));
      live.setActive(enabled, state.cockpitCanSnapshot);
      root.dispatchEvent(new Event("cockpit-mode-changed"));
      if (enabled) return;
      resetVisualQueue();
      trace.setFrames([], 0);
      if (!catalog) { void loadCatalog(); return; }
      const feature = mappedFeature();
      if (!feature) return showUnmapped();
      featureSelect.value = feature;
      refreshLogOptions(true);
      void loadReplay({ autoplay: false });
    }));
    return {
      live,
      selectFeatureFromText(value, action = null, expectation = action?.can) {
        requestedFeatureText = String(value || "");
        requestedAction = action;
        live.setTarget(requestedFeatureText, expectation?.messageId);
        if (live.active) return;
        if (!catalog || !featureSelect) return;
        const featureId = mappedFeature();
        if (!featureId) return showUnmapped();
        if (!featureId || ![...featureSelect.options].some((option) => option.value === featureId)) return;
        if (featureSelect.value !== featureId) {
          featureSelect.value = featureId;
          refreshLogOptions(true);
          void loadReplay({ autoplay: false });
        }
      },
      async prepareTest(value) {
        requestedFeatureText = String(value || "");
        await catalogReady;
        if (!catalog || !featureSelect) throw new Error("BLF 功能目录尚未就绪");
        const featureId = mappedFeature();
        if (!featureId || ![...featureSelect.options].some((option) => option.value === featureId)) {
          throw new Error("当前用例没有可用的 BLF 功能映射");
        }
        featureSelect.value = featureId;
        refreshLogOptions(true);
        await loadReplay({ autoplay: false });
        if (!frames.length) throw new Error("当前用例没有可回放的 BLF 报文");
        seekTo(0, false);
        return { featureId, frames, durationMs, sampled: replay.sampled, source: replay.source_file?.name,
          actionWindow: replay.action_window };
      },
      reviewWindow(featureId) {
        return frames.length && featureSelect.value === featureId ? replay?.action_window : null;
      },
      startPreparedTest(video, endMs, startMs) {
        if (!frames.length) throw new Error("BLF 回放尚未准备完成");
        seekTo(startMs, startMs > 0);
        testClock = { video, endMs, startMs };
        startPlayback();
      },
      finishTest(endMs) {
        if (live.active) return live.finish();
        // Cancel late autoplay too. Keep Trace and the final data bytes inspectable.
        ++playbackEpoch;
        if (Number.isFinite(endMs) && frames.length) seekTo(endMs);
        else if (!playing) return;
        stopPlayback(playheadMs >= durationMs);
      },
    };
  }

  function stopCockpitPlaybackMirror(pause = false) {
    const playbackVideo = state.cockpitPlaybackVideo;
    if (state.cockpitPlaybackCallbackId !== null && playbackVideo && typeof playbackVideo.cancelVideoFrameCallback === "function") {
      playbackVideo.cancelVideoFrameCallback(state.cockpitPlaybackCallbackId);
    }
    if (state.cockpitPlaybackAnimationFrameId !== null) cancelAnimationFrame(state.cockpitPlaybackAnimationFrameId);
    state.cockpitPlaybackCallbackId = null;
    state.cockpitPlaybackAnimationFrameId = null;
    if (pause) playbackVideo?.pause();
  }

  function startCockpitPlaybackMirror() {
    stopCockpitPlaybackMirror();
    const playbackVideo = state.cockpitPlaybackVideo;
    if (!playbackVideo) return;
    const mirrorFrame = () => {
      state.cockpitPlaybackCallbackId = null;
      state.cockpitPlaybackAnimationFrameId = null;
      if (state.cockpitVideoMode !== "file" || playbackVideo.paused || playbackVideo.ended) return;
      if (playbackVideo.readyState >= 2 && playbackVideo.videoWidth && playbackVideo.videoHeight) {
        const elapsedMs = Math.max(0, playbackVideo.currentTime * 1000);
        const elapsedMinutes = Math.floor(elapsedMs / 60000);
        const elapsedSeconds = Math.floor((elapsedMs % 60000) / 1000);
        const elapsedMillis = Math.floor(elapsedMs % 1000);
        const elapsedLabel = `${String(elapsedMinutes).padStart(2, "0")}:${String(elapsedSeconds).padStart(2, "0")}.${String(elapsedMillis).padStart(3, "0")}`;
        drawCockpitStreamFrame(playbackVideo, playbackVideo.videoWidth, playbackVideo.videoHeight, {
          profile: `${playbackVideo.videoWidth} × ${playbackVideo.videoHeight} · 本地实车视频`,
          sequence: `VIDEO ${elapsedLabel}`,
          transport: "FILE / MP4",
          vehicleLabel: playbackVideo.dataset.fileName || "实车测试视频",
          statusLabel: "实车视频回放",
        });
      }
      if (typeof playbackVideo.requestVideoFrameCallback === "function") {
        state.cockpitPlaybackCallbackId = playbackVideo.requestVideoFrameCallback(mirrorFrame);
      } else {
        state.cockpitPlaybackAnimationFrameId = requestAnimationFrame(mirrorFrame);
      }
    };
    if (typeof playbackVideo.requestVideoFrameCallback === "function") {
      state.cockpitPlaybackCallbackId = playbackVideo.requestVideoFrameCallback(mirrorFrame);
    } else {
      state.cockpitPlaybackAnimationFrameId = requestAnimationFrame(mirrorFrame);
    }
  }

  function setupCockpitVideoSourceUI(root) {
    const sourceSelect = root.querySelector("[data-cockpit-video-source]");
    const toggleButton = root.querySelector("[data-cockpit-video-toggle]");
    const liveTag = root.querySelector("[data-cockpit-live-tag]");
    if (!sourceSelect || !toggleButton) return {
      prepareTest: async () => { throw new Error("实车视频组件不可用"); },
      startPreparedTest: async () => { throw new Error("实车视频组件不可用"); },
      finishTest: () => {},
    };

    stopCockpitPlaybackMirror(true);
    const playbackVideo = document.createElement("video");
    playbackVideo.muted = true;
    playbackVideo.playsInline = true;
    playbackVideo.preload = "metadata";
    playbackVideo.loop = true;
    state.cockpitPlaybackVideo = playbackVideo;
    state.cockpitVideoMode = "live";

    const updateToggle = () => {
      toggleButton.textContent = playbackVideo.paused ? "播放" : "暂停";
      toggleButton.disabled = state.cockpitVideoMode !== "file";
    };

    const selectLive = () => {
      state.cockpitVideoMode = "live";
      stopCockpitPlaybackMirror(true);
      if (liveTag) liveTag.textContent = "LIVE";
      updateToggle();
      if (state.h264Active && !video.paused) {
        startCockpitVideoMirror();
      } else {
        $("cockpitIviStage")?.classList.remove("has-video");
        root.querySelector("[data-cockpit-stream-placeholder]")?.classList.remove("hidden");
        setCockpitStreamConnection(false, "等待车端视频");
        updateCockpitStreamDetails({
          profile: "复用智能驾驶域视频链路 · 等待视频参数",
          sequence: "SEQ —",
          transport: "WS / VIDEO",
          vehicleLabel: `CAM-IVI-01 · ${state.vehicleId}`,
        });
      }
    };

    const selectFile = async (option, { autoplay = true } = {}) => {
      state.cockpitVideoMode = "file";
      stopCockpitVideoMirror();
      stopCockpitPlaybackMirror(true);
      playbackVideo.dataset.fileName = option.dataset.name || option.textContent || "实车测试视频";
      if (playbackVideo.src !== new URL(option.value, location.href).href) {
        playbackVideo.src = option.value;
        playbackVideo.load();
      }
      if (liveTag) liveTag.textContent = "FILE";
      setCockpitStreamConnection(true, "实车视频加载中");
      updateCockpitLatencyMetric(NaN);
      setCockpitMetric("fps", "—", "waiting");
      setCockpitMetric("uplink", "—", "waiting");
      setCockpitMetric("dropped", "—", "waiting");
      setCockpitMetric("codec", "MP4", "good");
      setCockpitMetric("transport", "FILE");
      updateCockpitStreamDetails({
        profile: `${playbackVideo.dataset.fileName} · 正在读取视频参数`,
        sequence: "VIDEO 00:00.000",
        transport: "FILE / MP4",
        vehicleLabel: playbackVideo.dataset.fileName,
      });
      updateToggle();
      if (autoplay) {
        try {
          await playbackVideo.play();
        } catch (_) {
          toast("视频已选择，点击“播放”开始回放");
        }
      }
      updateToggle();
    };

    const waitForPlayableFrame = async () => {
      const checkVideoTrack = () => {
        if (!playbackVideo.videoWidth || !playbackVideo.videoHeight) {
          throw new Error("浏览器未解码出视频画面，请使用兼容的视频编码或直接上传 Actual 照片");
        }
      };
      if (playbackVideo.readyState >= 2) return checkVideoTrack();
      if (playbackVideo.error) throw new Error(playbackVideo.error.message || "实车视频解码失败");
      await new Promise((resolve, reject) => {
        const timeoutId = setTimeout(() => { cleanup(); reject(new Error("实车视频载入超时")); }, 6000);
        const cleanup = () => {
          clearTimeout(timeoutId);
          playbackVideo.removeEventListener("loadeddata", handleReady);
          playbackVideo.removeEventListener("error", handleError);
        };
        const handleReady = () => { cleanup(); resolve(); };
        const handleError = () => { cleanup(); reject(new Error("无法读取实车测试视频")); };
        playbackVideo.addEventListener("loadeddata", handleReady, { once: true });
        playbackVideo.addEventListener("error", handleError, { once: true });
      });
      checkVideoTrack();
    };

    const seekPlayback = async (seconds) => {
      await waitForPlayableFrame();
      const target = Math.max(0, Math.min(Number(seconds) || 0, Number(playbackVideo.duration) || Number(seconds) || 0));
      if (Math.abs(playbackVideo.currentTime - target) <= 0.04) return;
      await new Promise((resolve, reject) => {
        const timeoutId = setTimeout(() => reject(new Error("实车视频定位超时")), 4000);
        playbackVideo.addEventListener("seeked", () => {
          clearTimeout(timeoutId);
          resolve();
        }, { once: true });
        playbackVideo.currentTime = target;
      });
    };

    sourceSelect.addEventListener("change", () => {
      const option = sourceSelect.selectedOptions[0];
      if (!option || option.value === "live") selectLive();
      else void selectFile(option);
    });
    toggleButton.addEventListener("click", async () => {
      if (state.cockpitVideoMode !== "file") return;
      if (playbackVideo.paused) {
        try { await playbackVideo.play(); } catch (_) { toast("浏览器未允许视频播放"); }
      } else {
        playbackVideo.pause();
      }
      updateToggle();
    });
    playbackVideo.addEventListener("playing", () => {
      startCockpitPlaybackMirror();
      updateToggle();
    });
    playbackVideo.addEventListener("pause", updateToggle);
    playbackVideo.addEventListener("error", () => {
      stopCockpitPlaybackMirror();
      setCockpitStreamConnection(false, "实车视频读取失败");
      toast("无法读取所选实车视频");
      updateToggle();
    });

    let videoCatalogError = null;
    const videoCatalogReady = fetch("/api/cockpit/videos", { cache: "no-store" })
      .then(async (response) => {
        const payload = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(payload.detail || "视频目录不可用");
        const videos = Array.isArray(payload.videos) ? payload.videos : [];
        sourceSelect.innerHTML = `<option value="live">实时摄像头</option>${videos.map((item) => (
          `<option value="${escapeHtml(item.url)}" data-name="${escapeHtml(item.name)}">实车视频 · ${escapeHtml(item.name)}</option>`
        )).join("")}`;
        if (!videos.length) sourceSelect.insertAdjacentHTML("beforeend", '<option value="" disabled>未发现可播放视频</option>');
        root.dispatchEvent(new Event("cockpit-flow-updated"));
      })
      .catch((error) => {
        sourceSelect.innerHTML = '<option value="live">实时摄像头</option><option value="" disabled>实车视频目录不可用</option>';
        console.warn("cockpit_video_catalog_failed", error);
        videoCatalogError = error;
      });
    return {
      async prepareTest() {
        await videoCatalogReady;
        if (videoCatalogError) throw videoCatalogError;
        const option = sourceSelect.value && sourceSelect.value !== "live" ? sourceSelect.selectedOptions[0]
          : [...sourceSelect.options].find((item) => item.value && item.value !== "live" && !item.disabled);
        if (!option) throw new Error("实车测试视频目录中没有可播放文件");
        sourceSelect.value = option.value;
        // The test waits for a decoded frame before calling play().
        playbackVideo.preload = "auto";
        await selectFile(option, { autoplay: false });
        playbackVideo.pause();
        await seekPlayback(0);
        drawCockpitStreamFrame(playbackVideo, playbackVideo.videoWidth, playbackVideo.videoHeight, {
          profile: `${playbackVideo.videoWidth} × ${playbackVideo.videoHeight} · 自动测试待启动`,
          sequence: "TEST 00:00.000",
          transport: "FILE / MP4",
          vehicleLabel: playbackVideo.dataset.fileName || "实车测试视频",
          statusLabel: "实车视频已就绪",
        });
        return playbackVideo;
      },
      async startPreparedTest() {
        await waitForPlayableFrame();
        await playbackVideo.play();
        return playbackVideo;
      },
      finishTest() {
        playbackVideo.pause();
        if (state.cockpitPlaybackVideo === playbackVideo) stopCockpitPlaybackMirror();
      },
    };
  }

  function setupCockpitUI(root) {
    const videoController = setupCockpitVideoSourceUI(root);
    const canFlow = setupCanFlowUI(root);
    const generator = root.querySelector("[data-cockpit-generator]");
    const featureInput = root.querySelector("#cockpitFeatureName");
    const generatedCases = root.querySelector("[data-cockpit-generated-cases]");
    const caseCount = root.querySelector("[data-cockpit-case-count]");
    const stepsPanel = root.querySelector(".cockpit-test-steps");
    const calibration = window.CockpitCalibration.create(root.querySelector(".cockpit-event"));
    let autoRun;
    state.cockpitFrameListener = (source, meta) => {
      if (state.currentView !== "cockpit" || !canFlow.live.active) return;
      calibration.onFrame(source, meta);
      autoRun?.frame(source, meta);
    };
    const stepsList = root.querySelector("[data-cockpit-test-steps]");
    const currentCaseLabel = root.querySelector("[data-cockpit-current-case]");
    const currentStepLabel = root.querySelector("[data-cockpit-current-step]");
    const statusButtons = [...root.querySelectorAll("[data-cockpit-step-status]")];
    const startTestButton = root.querySelector("[data-cockpit-start-test]");
    const actionReviewButton = root.querySelector("[data-action-review]");
    const testRunStatus = root.querySelector("[data-cockpit-test-run-status]");
    const diagnostics = root.querySelector("[data-cockpit-diagnostics]");
    const imageScope = root.querySelector("[data-cockpit-scope]");
    const manualCan = root.querySelector(".cockpit-manual-can");
    const manualInput = manualCan.querySelector("textarea");
    const manualCheck = manualCan.querySelector("button");
    const manualMessage = manualCan.querySelector("small");
    const expectedImage = root.querySelector("[data-cockpit-expected-image]");
    const referenceCaption = root.querySelector("[data-cockpit-reference-caption]");
    const compareStep = root.querySelector("[data-cockpit-compare-step]");
    const actualImage = root.querySelector("[data-cockpit-actual-image]");
    const actualPlaceholder = root.querySelector("[data-cockpit-actual-placeholder]");
    const actualCaption = root.querySelector("[data-cockpit-actual-caption]");
    const captureButton = root.querySelector("[data-cockpit-capture]");
    const uploadButton = root.querySelector("[data-cockpit-upload]");
    const uploadInput = root.querySelector("[data-cockpit-upload-input]");
    const canPanel = root.querySelector("[data-cockpit-can-panel]");
    const canConnection = root.querySelector("[data-cockpit-can-connection]");
    const canExpectedId = root.querySelector("[data-cockpit-can-expected-id]");
    const canExpectedMessage = root.querySelector("[data-cockpit-can-expected-message]");
    const canExpectedSignal = root.querySelector("[data-cockpit-can-expected-signal]");
    const canExpectedValue = root.querySelector("[data-cockpit-can-expected-value]");
    const canWindow = root.querySelector("[data-cockpit-can-window]");
    const canActualId = root.querySelector("[data-cockpit-can-actual-id]");
    const canActualMessage = root.querySelector("[data-cockpit-can-actual-message]");
    const canActualValue = root.querySelector("[data-cockpit-can-actual-value]");
    const canActualTime = root.querySelector("[data-cockpit-can-actual-time]");
    const canSource = root.querySelector("[data-cockpit-can-source]");
    const canActualHex = root.querySelector("[data-cockpit-can-actual-hex]");
    const canIcon = root.querySelector("[data-cockpit-can-icon]");
    const canStatus = root.querySelector("[data-cockpit-can-status]");
    const canDetail = root.querySelector("[data-cockpit-can-detail]");
    const canArmButton = root.querySelector("[data-cockpit-can-arm]");
    const canHistory = root.querySelector("[data-cockpit-can-history]");
    const verdictPanel = root.querySelector("[data-cockpit-verdict-panel]");
    const verdict = root.querySelector("[data-cockpit-verdict]");
    const verdictIcon = root.querySelector("[data-cockpit-verdict-icon]");
    const verdictStatus = root.querySelector("[data-cockpit-verdict-status]");
    const verdictLabel = root.querySelector("[data-cockpit-verdict-label]");
    const verdictScore = root.querySelector("[data-cockpit-verdict-score]");
    const verdictDetails = root.querySelector("[data-cockpit-verdict-details]");
    let currentCases = [];
    canFlow.selectFeatureFromText(featureInput?.value || "实车空调设置开启");
    let currentTestCase = {
      placeholder: true, title: "等待生成用例", steps: [["未选择", "请选择功能和目标状态"]], stepStates: ["waiting"],
      stepReferences: [{ label: "尚未关联图片", source: "", featureLabel: "" }],
      captures: {}, captureSources: {}, comparisons: {}, canChecks: {}, manualOutcomes: {},
    };
    let currentStepIndex = 0;
    let comparisonRequestId = 0;
    let comparisonService = { status: "starting", error: null };
    let latestCanSnapshot = state.cockpitCanSnapshot || { status: "offline", history: [] };
    let canWatchTimer = null;
    let activeTestRunId = 0;
    const allowCanTestFrames = new URLSearchParams(window.location.search).get("can_test") === "1";
    const maxCanCaptureSkewMs = 5000;

    const normalizeCanId = (value) => {
      if (typeof value === "number" && Number.isFinite(value)) return `0x${Math.trunc(value).toString(16).toUpperCase()}`;
      const text = String(value ?? "").trim();
      if (!text) return "";
      const number = /^0x/i.test(text) ? Number.parseInt(text.slice(2), 16)
        : /^[0-9A-F]+$/i.test(text) && /[A-F]/i.test(text) ? Number.parseInt(text, 16)
          : Number.parseInt(text, 10);
      return Number.isFinite(number) ? `0x${number.toString(16).toUpperCase()}` : text.toUpperCase();
    };

    const canExpectationFor = (testCase = currentTestCase, stepIndex = currentStepIndex) => testCase?.steps?.[stepIndex]?.[2] || null;

    const signalFromFrame = (frame, expectation) => {
      if (!frame || !expectation) return null;
      const signal = frame.signals?.[expectation.signalName];
      if (expectation.mask != null && frame.data_hex) {
        const byte = frame.data_hex.trim().split(/\s+/)[expectation.byteIndex];
        if (!/^[a-f0-9]{2}$/i.test(byte || "")) return null;
        const raw = (parseInt(byte, 16) & expectation.mask) >>> expectation.shift;
        return { raw_value: raw, quality: signal?.quality, text: raw === expectation.expectedRaw ? expectation.expectedText : "" };
      }
      if (signal == null) return null;
      return typeof signal === "object" ? signal : { value: signal, raw_value: signal };
    };

    const signalRawValue = (signal) => signal?.raw_value ?? signal?.rawValue ?? signal?.value ?? signal?.physical_value ?? signal?.physicalValue;

    const formatSignalValue = (signal) => {
      if (!signal) return "—";
      const raw = signalRawValue(signal);
      const physical = signal.physical_value ?? signal.physicalValue;
      const text = signal.text ?? signal.enum_text ?? signal.enumText;
      const unit = signal.unit || "";
      const quality = String(signal.quality || "valid");
      const parts = [];
      if (raw != null && raw !== "") parts.push(`raw ${raw}`);
      if (physical != null && physical !== "" && String(physical) !== String(raw)) parts.push(`${physical}${unit ? ` ${unit}` : ""}`);
      if (text) parts.push(String(text));
      if (!new Set(["valid", "good"]).has(quality.toLowerCase())) parts.push(`quality ${quality}`);
      return parts.join(" · ") || "—";
    };

    const compareCanSignal = (signal, expectation) => {
      if (!signal || !expectation) return false;
      const quality = String(signal.quality || "valid").toLowerCase().replace(/[ -]/g, "_");
      if (!new Set(["valid", "good"]).has(quality)) return false;
      const actual = expectation.compare === "physical"
        ? signal.physical_value ?? signal.physicalValue ?? signal.value
        : signalRawValue(signal);
      const expected = expectation.compare === "physical" ? expectation.expectedPhysical : expectation.expectedRaw;
      if (actual == null || actual === "" || expected == null) return false;
      const actualNumber = Number(actual);
      const expectedNumber = Number(expected);
      if (Number.isFinite(actualNumber) && Number.isFinite(expectedNumber)) {
        return Math.abs(actualNumber - expectedNumber) <= Number(expectation.tolerance || 0);
      }
      return String(actual) === String(expected);
    };

    const recentCanFrames = (snapshot) => {
      const seen = new Set();
      return [snapshot?.latest, ...(Array.isArray(snapshot?.history) ? snapshot.history : [])]
        .filter(Boolean)
        .filter((frame) => {
          const key = `${frame.sequence ?? ""}:${frame.received_at_ms ?? frame.captured_at_ms ?? ""}:${frame.can_id ?? frame.message_id ?? ""}`;
          if (seen.has(key)) return false;
          seen.add(key);
          return true;
        })
        .sort((left, right) => left.sequence - right.sequence);
    };

    const imageEvidenceState = (testCase = currentTestCase, stepIndex = currentStepIndex) => {
      const comparison = testCase?.comparisons?.[stepIndex];
      if (!comparison) return comparisonService.status === "error" ? "error" : "waiting";
      if (comparison.state === "running") return "running";
      if (comparison.state === "error") return "error";
      if (comparison.result) return ({ PASS: "pass", FAIL: "fail" })[comparison.result.status] || "invalid";
      return "waiting";
    };

    const canEvidenceState = (testCase = currentTestCase, stepIndex = currentStepIndex) => {
      if (!canExpectationFor(testCase, stepIndex)) return "not_required";
      return testCase?.canChecks?.[stepIndex]?.state || "waiting";
    };

    const combinedEvidenceState = (testCase = currentTestCase, stepIndex = currentStepIndex) => {
      if (testCase?.manualOutcomes?.[stepIndex] === "fail") return "fail";
      const imageState = imageEvidenceState(testCase, stepIndex);
      const canState = canEvidenceState(testCase, stepIndex);
      if (imageState === "fail" || canState === "fail") return "fail";
      if (imageState === "error" || imageState === "invalid" || canState === "invalid") return "invalid";
      if (imageState === "pass" && (canState === "pass" || canState === "not_required")) return "pass";
      if (imageState === "running" || canState === "watching") return "running";
      return "waiting";
    };

    const applyCombinedStepState = (testCase, stepIndex) => {
      const evidence = combinedEvidenceState(testCase, stepIndex);
      if (["pass", "fail", "invalid"].includes(evidence)) {
        testCase.stepStates[stepIndex] = evidence;
        if (testCase === currentTestCase && stepIndex === currentStepIndex) {
          const check = testCase.canChecks[stepIndex];
          if (check?.state === "watching") {
            clearTimeout(canWatchTimer);
            check.state = "incomplete";
            check.reason = "本轮测试已结束，报文尚未达到判定条件";
          }
          canFlow.finishTest();
        }
      }
      else if (testCase === currentTestCase && stepIndex === currentStepIndex) testCase.stepStates[stepIndex] = "running";
      return evidence;
    };

    const formatCanTime = (value) => {
      const timestamp = Number(value);
      if (!Number.isFinite(timestamp) || timestamp <= 0) return "—";
      try {
        return new Date(timestamp).toLocaleTimeString("zh-CN", {
          hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3,
        });
      } catch (_) {
        return formatFrameTime(timestamp);
      }
    };

    const renderCanHistory = (replayFrames, manual = false, liveFrames = null) => {
      if (!canHistory) return;
      const expectation = canExpectationFor();
      if (!expectation && currentTestCase.actions) {
        canHistory.innerHTML = "<em>此动作未关联 CAN 报文</em>";
        return;
      }
      const frames = (replayFrames || liveFrames || recentCanFrames(latestCanSnapshot))
        .filter((frame) => !expectation || normalizeCanId(frame.can_id ?? frame.message_id) === normalizeCanId(expectation.messageId))
        .filter((frame) => !expectation || !frame.is_extended_id || parseInt(expectation.messageId, 16) > 0x7ff)
        .slice(-4).reverse();
      if (!frames.length) {
        canHistory.innerHTML = manual ? "<em>等待录入实测报文</em>" : replayFrames || liveFrames ? "<em>本次判定窗内未收到有效目标帧</em>" : "<em>等待采集端上报目标报文…</em>";
        return;
      }
      canHistory.innerHTML = frames.map((frame) => {
        const target = signalFromFrame(frame, expectation);
        const signalEntry = target ? [expectation.signalName, target] : Object.entries(frame.signals || {})[0];
        const signalLabel = signalEntry
          ? `${signalEntry[0]}=${formatSignalValue(typeof signalEntry[1] === "object" ? signalEntry[1] : { value: signalEntry[1] })}`
          : "未包含解码信号";
        const time = replayFrames ? (frame.offset_ms == null ? "未标时" : `${frame.offset_ms} ms`) : formatCanTime(frame.captured_at_ms || frame.received_at_ms);
        return `<span><time>${escapeHtml(time)}</time><b>${escapeHtml(normalizeCanId(frame.can_id ?? frame.message_id))}</b><em>${escapeHtml(signalLabel)}</em></span>`;
      }).join("");
    };

    const renderCanPanel = () => {
      const expectation = canExpectationFor();
      const check = currentTestCase.canChecks[currentStepIndex];
      const fromReplay = Boolean(check?.replayFrames);
      const manual = Boolean(check?.manual);
      const locked = root.classList.contains("cockpit-test-running");
      manualCan.hidden = expectation?.mask == null;
      manualInput.disabled = manualCheck.disabled = locked;
      canPanel.querySelector("[data-can-heading]").textContent = manual ? "实测报文核对" : fromReplay ? "BLF 回放报文对比" : "实车 CAN 报文对比";
      canPanel.querySelector("[data-can-origin]").textContent = manual ? "手动录入" : fromReplay ? "BLF REPLAY" : "LIVE CAN";
      canPanel.querySelector("[data-can-history-label]").textContent = manual ? "录入的报文" : fromReplay ? "判定窗内的回放帧" : check?.liveFrames ? "本次判定的目标帧" : "最近报文";
      const online = latestCanSnapshot?.status === "online";
      canConnection?.classList.toggle("online", online && !fromReplay && !manual);
      const connectionLabel = canConnection?.querySelector("span");
      if (connectionLabel) connectionLabel.textContent = manual ? "手动核对" : fromReplay ? `BLF · ${check.endMs / 1000} s` : online
        ? `采集端在线 · ${Number(latestCanSnapshot.frame_count || 0).toLocaleString()} 帧`
        : latestCanSnapshot?.last_seen_ms ? "采集端已离线" : "等待采集端";
      renderCanHistory(manual ? check.frames : check?.replayFrames, manual, check?.liveFrames);

      if (!expectation) {
        const pending = Boolean(currentTestCase.actions);
        canPanel.dataset.canState = "not-required";
        canExpectedId.textContent = pending ? "待配置" : "N/A";
        canExpectedMessage.textContent = pending ? "基线库暂未配置完整报文" : "此步骤无 CAN 判定条件";
        canExpectedSignal.textContent = "—";
        canExpectedValue.textContent = "—";
        canWindow.textContent = "图像判定，不参与 CAN 门控";
        canActualId.textContent = "—";
        canActualMessage.textContent = "无目标报文";
        canActualValue.textContent = "—";
        canActualTime.textContent = canSource.textContent = canActualHex.textContent = "—";
        canIcon.textContent = "–";
        canStatus.textContent = pending ? "CAN 待配置" : "NOT REQUIRED";
        canDetail.textContent = pending ? "补充基线库报文后重新生成用例即可联检" : "该步骤仅核对图片";
        canArmButton.disabled = true;
        canArmButton.textContent = "未配置";
        return;
      }

      const expectedValue = expectation.compare === "physical" ? expectation.expectedPhysical : expectation.expectedRaw;
      canExpectedId.textContent = expectation.messageId;
      canExpectedMessage.textContent = expectation.messageName || "目标报文";
      canExpectedSignal.textContent = expectation.signalName;
      canExpectedValue.textContent = `${expectation.compare === "physical" ? "physical" : "raw"} ${expectedValue}${expectation.expectedText ? ` · ${expectation.expectedText}` : ""}${expectation.expectedDataHex ? ` · ${expectation.expectedDataHex}` : ""}`;
      canWindow.textContent = check?.auto ? `−${check.config.early} / +${check.config.late} ms · 变化后连续 2 帧`
        : hasEventTest() && calibration.enabled && !check?.manual ? "按 03 提前 / 滞后设置 · 变化后连续 2 帧"
        : `${expectation.timeoutMs} ms / 连续 ${expectation.stableFrames || 1} 帧`;

      const actualFrame = check?.latestFrame || (fromReplay || manual || check?.liveFrames ? null
        : latestCanSnapshot?.history?.find(frame => frame.can_id === expectation.messageId &&
          (!frame.is_extended_id || parseInt(expectation.messageId, 16) > 0x7ff) && signalFromFrame(frame, expectation)));
      const actualSignal = signalFromFrame(actualFrame, expectation);
      canActualId.textContent = normalizeCanId(actualFrame?.can_id ?? actualFrame?.message_id) || "—";
      canActualMessage.textContent = actualFrame?.message_name || (actualFrame ? check?.auto ? "Vector XL · 0x330" : "CANoe 解码报文" : "等待目标报文");
      canActualValue.textContent = actualSignal ? formatSignalValue(actualSignal) : actualFrame ? "目标信号未出现" : "—";
      canActualTime.textContent = actualFrame?.offset_ms != null ? `${manual ? "" : "BLF "}${actualFrame.offset_ms} ms` : formatCanTime(actualFrame?.captured_at_ms || actualFrame?.received_at_ms);
      canSource.textContent = manual ? "手动录入 · 未自动对时" : fromReplay ? `${check.source} / CH ${actualFrame?.channel ?? "—"}`
        : `${actualFrame?.source || "CANoe"} / ${actualFrame?.channel || "CAN1"}${actualFrame?.test ? " · SIM" : ""}`;
      canSource.title = canSource.textContent;
      canActualHex.textContent = actualFrame?.data_hex || "-- -- -- -- -- -- -- --";

      const canState = check?.state || "waiting";
      const presentation = {
        invalid: ["!", "INVALID", check?.reason],
        incomplete: ["…", "待补充", check?.reason],
        waiting: ["…", "WAITING", "选择步骤后自动监听对应报文"],
        armed: ["○", "ARMED", check?.reason || "点击开始监听后立即执行当前中控动作"],
        watching: ["↻", "LISTENING", check?.reason || `监听 ${expectation.messageId} / ${expectation.signalName}`],
        pass: ["✓", "MATCH", check?.reason || "目标报文与期望值一致"],
        fail: ["×", "MISMATCH", check?.reason || "时间窗内未收到期望报文"],
      }[canState] || ["…", "WAITING", "等待 CAN 数据"];
      canPanel.dataset.canState = canState;
      canIcon.textContent = presentation[0];
      canStatus.textContent = presentation[1];
      canDetail.textContent = presentation[2];
      canArmButton.disabled = root.classList.contains("cockpit-test-running");
      canArmButton.hidden = hasEventTest() && calibration.enabled;
      canArmButton.textContent = fromReplay || manual ? "实时监听" : canState === "watching" ? "重新计时" : canState === "armed" ? "开始监听" : "重新监听";
    };

    const renderDiagnostics = (status, label, comparison, check) => {
      const result = comparison?.result;
      const lines = [];
      const { review, viewReview } = currentTestCase;
      if (currentTestCase.manualOutcomes[currentStepIndex] === "fail") lines.push("已人工标记失败");
      if (comparison?.state === "error" && (!check?.auto || check.reason !== comparison.message)) lines.push(`${comparison.replay ? "回放" : "图像"} · ${comparison.message}`);
      if (!viewReview && !comparison && comparisonService.status === "error") lines.push(comparisonService.error || "无法连接图像比对服务");
      if (result?.switch_check) {
        lines.push(`开关 ${result.status} · ${result.switch_check.detail}`);
        lines.push(`整图相似度 ${result.similarity.toFixed(2)}%（仅供参考）`);
      } else if (result) {
        const reasons = result.full_frame_reasons || result.critical_failures || [];
        lines.push(`整图 ${result.status} · ${reasons.join("，") || `相似度 ${result.similarity?.toFixed(2) ?? "—"}%`}`);
      }
      if (check?.auto && check.state !== "watching") {
        const { a, b, c, config, shotAt } = check;
        lines.push(check.reason === comparison?.message ? check.reason : `实车 CAN ${check.state.toUpperCase()} · ${check.reason}`);
        if (check.webAt != null) lines.push(`Web 新态首帧  ${formatCanTime(check.webAt)}\n减去当帧延迟  ${check.frameAge} ms`);
        lines.push(`推算新态 B  ${formatCanTime(b)}\n首次置位 C  ${formatCanTime(c == null ? null : Math.round(c))}`);
        if (b != null && c != null) lines.push(`首次置位相对新画面 C − B = ${Math.round(c - b)} ms`);
        lines.push(`画面旧态 A  ${formatCanTime(a)}\n比对帧  ${formatCanTime(shotAt)}`);
        lines.push(`${check.clockSource || "缺少画面时间"} · 误差 ±${config.error} ms · 窗口 −${config.early} / +${config.late} ms`);
      } else if (check?.manual || check?.replayFrames || check?.state === "fail" || check?.state === "pass") {
        lines.push(`${check.manual ? "手动 CAN" : check.replayFrames ? check.source : "实时 CAN"} · ${check.reason}`);
      } else if (result && check?.state === "armed") {
        lines.push("CAN 尚未核对，照片不含报文证据。请录入实测报文或开始实时监听。");
      }
      if (review) {
        const recorded = review.recorded_at.slice(0, 10);
        lines.push(viewReview ? `${review.source}\n记录日期 ${recorded} · ${state.vehicleId}`
          : `历史实测复核 ${review.verdict} · ${recorded} · 不计入本轮`);
      }
      const title = viewReview ? `实车测试 · 人工复核 ${review.verdict}`
        : status === "FAIL" ? "失败原因" : status === "INVALID" ? "证据无效" : "判定依据";
      const message = lines.length ? [title, ...lines].join("\n") : "";
      diagnostics.hidden = !message;
      if (diagnostics.textContent !== message) diagnostics.textContent = message;
      const card = generatedCases.querySelector(".cockpit-generated-case.active");
      if (!card || card.dataset.cockpitCase !== currentTestCase.id) return;
      const states = currentTestCase.stepStates;
      const incomplete = states.findIndex(s => s === "fail" || s === "invalid");
      let badge = "";
      if (viewReview) badge = `实测复核 ${review.verdict}`;
      else if (states.length > 1 && incomplete >= 0) badge = `步骤 ${incomplete + 1} · ${states[incomplete].toUpperCase()}`;
      else if (states.every(s => s === "pass")) badge = check?.actionReview ? "动作复核 PASS"
        : Object.values(currentTestCase.canChecks).some(c => c?.estimated) ? "估时 PASS"
        : Object.values(currentTestCase.canChecks).some(c => c?.manual) ? "手动核对 PASS" : "PASS";
      else if (states.length === 1 && ["FAIL", "INVALID"].includes(status)) badge = `${status} · ${label}`;
      else if (states.length === 1 && (check?.state === "incomplete" || result && check?.state === "armed")) badge = "待核对 CAN";
      else if (comparison?.state === "running" || check?.state === "watching") badge = "核对中";
      else if (states.length > 1 && states.includes("pass")) badge = `已通过 ${states.filter(s => s === "pass").length}/${states.length}`;
      const foot = card.querySelector(".cockpit-generated-case-foot em");
      const text = badge || "已生成";
      if (foot.textContent !== text) foot.textContent = text;
      card.dataset.outcome = incomplete >= 0 ? "fail" : status.toLowerCase();
    };

    const updateVerdict = () => {
      const comparison = currentTestCase.comparisons[currentStepIndex];
      const check = currentTestCase.canChecks[currentStepIndex];
      const imageState = imageEvidenceState();
      const canState = canEvidenceState();
      const combinedState = combinedEvidenceState();
      let tone = combinedState;
      let icon = "…";
      let status = "WAITING";
      let label = canState === "not_required" ? "等待图像比对" : "等待图像与 CAN 证据";
      const score = comparison?.result && !comparison.result.switch_check && Number.isFinite(comparison.result.similarity)
        ? `${comparison.result.similarity.toFixed(2)}%` : "";

      if (currentTestCase.viewReview) {
        status = currentTestCase.review.verdict;
        tone = status.toLowerCase();
        icon = status === "PASS" ? "✓" : "×";
        label = "上次实车测试 · 人工复核";
      } else if (combinedState === "pass") {
        icon = "✓";
        status = "PASS";
        label = check?.actionReview ? "按动作复核通过 · 未对时"
          : check?.manual ? "图像与手动报文相符 · 未自动对时" : canState === "not_required" ? "图像判定通过" : "图像 + CAN 联合判定通过";
      } else if (combinedState === "fail") {
        icon = "×";
        status = "FAIL";
        label = currentTestCase.manualOutcomes?.[currentStepIndex] === "fail" ? "已人工标记失败"
          : imageState === "fail" && canState === "fail" ? "图像与 CAN 均未通过"
          : canState === "fail" ? "CAN 报文未通过" : "图像比对未通过";
      } else if (combinedState === "invalid") {
        tone = "invalid";
        icon = "!";
        status = "INVALID";
        label = check?.auto ? (imageState === "pass" ? "CAN 或时间证据不足" : "请核对本轮证据后重试")
          : comparison?.replay ? "回放取证失败" : imageState === "invalid" ? "图像证据无效" : "图像比对服务异常";
      } else if (combinedState === "running") {
        tone = "running";
        icon = "↻";
        status = imageState === "running" ? "ANALYZING" : "CAN WATCH";
        label = imageState === "running" ? "正在执行图像比对" : "正在监听步骤对应 CAN 报文";
      } else if (imageState === "pass" && canState !== "pass") {
        label = "图像已通过，等待实测报文";
      } else if (canState === "pass" && imageState === "waiting") {
        label = "报文已通过，等待上传照片";
      } else if (!comparison && comparisonService.status === "starting") {
        tone = "running";
        icon = "↻";
        status = "STARTING";
        label = "正在预加载图像比对算法";
      } else if (!comparison && comparisonService.status === "error") {
        tone = "invalid";
        icon = "!";
        status = "OFFLINE";
        label = "图像比对算法启动失败";
      }

      if (!currentTestCase.viewReview && check?.estimated) label = `Web 延迟估算 · ${label}`;
      const imageLabel = imageState === "error" && check?.auto ? "INVALID" : imageState.toUpperCase();
      const canLabel = canState === "not_required" ? (currentTestCase.actions ? "待配置" : "N/A")
        : canState === "incomplete" ? "待补充" : canState.toUpperCase();
      const detailParts = [`图像 ${imageLabel}`, `CAN ${canLabel}`];
      if (currentTestCase.manualOutcomes?.[currentStepIndex] === "fail") detailParts.push("人工 FAIL");
      verdictPanel.dataset.verdict = tone;
      verdict.className = `cockpit-verdict ${tone}`;
      verdictIcon.textContent = icon;
      verdictStatus.textContent = status;
      verdictLabel.textContent = label;
      verdictScore.textContent = score;
      verdictDetails.textContent = currentTestCase.viewReview
        ? "手动上传的照片 · 另行核对的 CAN 报文" : detailParts.join(" · ");
      renderDiagnostics(status, label, comparison, check);
      if (check?.manual && !root.classList.contains("cockpit-test-running")) {
        testRunStatus.textContent = "手动核对 · 请使用同一操作的照片和报文，系统未自动对时";
      } else if (canFlow.live.active && check?.liveFrames && !currentTestCase.viewReview) {
        if (["pass", "fail", "invalid"].includes(combinedState)) testRunStatus.textContent = `本轮 ${status} · ${label}`;
        else if (canState === "pass" && imageState === "waiting") testRunStatus.textContent = "报文已通过，请采集或上传本次操作的画面";
      }
    };

    const evaluateCanSnapshot = (snapshot = latestCanSnapshot) => {
      const expectation = canExpectationFor();
      const check = currentTestCase.canChecks[currentStepIndex];
      if (!expectation || !check || check.auto || check.state !== "watching") return false;
      window.CockpitLive.observe(check, snapshot, expectation, {
        signalFromFrame, compareCanSignal, allowTest: allowCanTestFrames, maxSkew: maxCanCaptureSkewMs,
      });
      const bestMatchCount = check.matchedFrames;
      const stableFrames = Math.max(1, Number(expectation.stableFrames || 1));
      if (Date.now() >= check.expiresAt) {
        check.state = "fail";
        check.completedAt = Date.now();
        const actualSignal = signalFromFrame(check.latestFrame, expectation);
        check.reason = actualSignal
          ? `超时 · 实测 ${formatSignalValue(actualSignal)}，期望 raw ${expectation.expectedRaw} · 连续匹配 ${bestMatchCount}/${stableFrames} 帧`
          : check.stale ? "采集时间早于测试或时间偏差过大，请核对采集电脑、服务器和浏览器时钟"
          : `超时 · 未收到 ${expectation.messageId} / ${expectation.signalName}`;
      } else if (bestMatchCount >= stableFrames) {
        check.state = "pass";
        check.completedAt = Date.now();
        check.reason = `${expectation.signalName} 已连续 ${bestMatchCount} 帧匹配 ${expectation.expectedRaw}`;
        clearTimeout(canWatchTimer);
        canWatchTimer = null;
      } else {
        check.reason = check.observed
          ? `已命中 ${check.observed} 帧，连续匹配 ${bestMatchCount}/${stableFrames}`
          : `监听 ${expectation.messageId} / ${expectation.signalName}`;
      }
      applyCombinedStepState(currentTestCase, currentStepIndex);
      return true;
    };

    const armCanComparison = (silent = false, startNow = true) => {
      if (currentTestCase.canChecks[currentStepIndex]?.auto) {
        // Never reuse a time-paired image when starting a separate CAN check.
        delete currentTestCase.captures[currentStepIndex];
        delete currentTestCase.captureSources[currentStepIndex];
        delete currentTestCase.comparisons[currentStepIndex];
        calibration.progress("");
      }
      if (startNow) currentTestCase.viewReview = false;
      if (startNow && canFlow.live.active) canFlow.live.start();
      clearTimeout(canWatchTimer);
      canWatchTimer = null;
      const expectation = canExpectationFor();
      if (!expectation) {
        currentTestCase.canChecks[currentStepIndex] = { state: "not_required" };
        applyCombinedStepState(currentTestCase, currentStepIndex);
        renderCanPanel();
        updateVerdict();
        return;
      }
      const now = Date.now();
      const stableFrames = Math.max(1, Number(expectation.stableFrames || 1));
      const frameCount = Number(latestCanSnapshot?.frame_count || latestCanSnapshot?.latest?.sequence || 0);
      const sequenceLookback = expectation.allowExisting ? stableFrames * 2 : 0;
      currentTestCase.canChecks[currentStepIndex] = {
        state: startNow ? "watching" : "armed",
        startedAt: now,
        expiresAt: now + Number(expectation.timeoutMs || 1000),
        sequenceAfter: Math.max(0, frameCount - sequenceLookback),
        streamId: latestCanSnapshot?.stream_id,
        liveFrames: startNow ? [] : null,
        latestFrame: null,
        matchedFrames: 0,
        reason: startNow
          ? `监听 ${expectation.messageId} / ${expectation.signalName}`
          : `已就绪；点击“开始监听”后执行 ${expectation.signalName} 对应动作`,
      };
      currentTestCase.stepStates[currentStepIndex] = "running";
      if (startNow && sequenceLookback && latestCanSnapshot) {
        evaluateCanSnapshot({ ...latestCanSnapshot, delta: recentCanFrames(latestCanSnapshot) });
      }
      const check = currentTestCase.canChecks[currentStepIndex];
      if (check.state === "watching") {
        const targetCase = currentTestCase;
        const targetStepIndex = currentStepIndex;
        canWatchTimer = setTimeout(() => {
          if (currentTestCase !== targetCase || currentStepIndex !== targetStepIndex) return;
          evaluateCanSnapshot(latestCanSnapshot);
          renderCurrentStep();
        }, Math.max(30, check.expiresAt - Date.now() + 25));
      }
      renderCanPanel();
      updateVerdict();
      if (!silent) toast(startNow
        ? `已开始监听 ${expectation.messageId} · ${expectation.signalName}`
        : `${expectation.messageId} · ${expectation.signalName} 已就绪`);
    };

    const baselinePanel = root.querySelector("[data-action-baseline]");
    const faultSelect = root.querySelector("[data-action-fault]");
    const previewDialog = root.querySelector(".cockpit-baseline-dialog");
    const currentAction = () => currentTestCase.actions?.[currentStepIndex];
    const hasEventTest = () => canFlow.live.active && window.CockpitEvent.isSwitch(currentAction());
    let shownAction;
    const showBaseline = (action, reference) => {
      if (shownAction === action) return;
      shownAction = action;
      baselinePanel.hidden = !action;
      if (!action) return;
      const can = action.can;
      baselinePanel.querySelector("[data-action-name]").textContent = baselineTitle(action);
      const approval = { CAPTURED: "实拍", DRAFT: "待复核", APPROVED: "已确认" }[action.approval_status] || action.approval_status;
      const source = action.image_source === "REAL" ? approval : `${reference.source} · ${approval}`;
      const description = baselinePanel.querySelector("[data-action-description]");
      description.textContent = `${action.category} · ${action.expected ? source : "图片缺失"} · ${action.width} × ${action.height}`;
      description.title = [action.code, action.image_file_name, action.notes].filter(Boolean).join(" · ");
      const rule = baselinePanel.querySelector("[data-action-rule]");
      rule.textContent = can ? `${can.messageId} · ${can.messageName} · ${can.signalName}\n${can.encoding} · bits ${can.bitRange} · Raw ${can.expectedRaw}\n连续 ${can.stableFrames} 帧 · 基线超时 ${can.timeoutMs} ms`
        : "CAN 待配置 · 仅校验图片";
      rule.title = can?.frameData || "";
      baselinePanel.querySelector("[data-action-preview]").disabled = !action.expected;
      faultSelect.parentElement.hidden = !action.faults.length;
      faultSelect.replaceChildren(...action.faults.map((item, index) => new Option(`${item.kind} · ${item.name}`, index)));
    };
    const preview = (withFault) => {
      const action = currentAction();
      if (!action) return;
      const fault = withFault && action.faults[Number(faultSelect.value)];
      previewDialog.querySelector("strong").textContent = baselineTitle(action);
      const images = previewDialog.querySelector("div");
      images.replaceChildren();
      for (const [src, label] of [[action.expected, "正常 Expected"], [fault?.url, fault?.name]]) {
        if (!src) continue;
        const img = new Image();
        const figure = document.createElement("figure");
        const caption = document.createElement("figcaption");
        img.alt = caption.textContent = label;
        img.onerror = () => { caption.textContent = `${label} · 加载失败，请重新生成用例`; };
        img.src = src;
        figure.append(img, caption);
        images.append(figure);
      }
      previewDialog.querySelector("p").textContent = fault
        ? [fault.review, fault.description, fault.notes, "异常样本仅供预览"].filter(Boolean).join(" · ")
        : [action.code, action.image_file_name, action.notes].filter(Boolean).join(" · ");
      previewDialog.showModal();
    };
    baselinePanel.querySelector("[data-action-preview]").addEventListener("click", () => preview(false));
    baselinePanel.querySelector("[data-fault-preview]").addEventListener("click", () => preview(true));
    expectedImage.addEventListener("click", () => preview(false));
    expectedImage.addEventListener("error", () => {
      if (currentAction()) referenceCaption.textContent = "图片缺失或已更新，请重新生成";
    });

    const updateComparison = () => {
      const [phase, action] = currentTestCase.steps[currentStepIndex];
      const stepNumber = String(currentStepIndex + 1).padStart(2, "0");
      const stepReference = currentTestCase.stepReferences[currentStepIndex];
      if (!stepReference.src) expectedImage.removeAttribute("src");
      else if (expectedImage.getAttribute("src") !== stepReference.src) expectedImage.src = stepReference.src;
      expectedImage.classList.toggle("hidden", !stepReference.src);
      expectedImage.classList.toggle("zoomable", Boolean(currentAction()));
      root.querySelector("[data-baseline-source]").textContent = currentAction() ? stepReference.source : "LOCAL REFERENCE";
      showBaseline(currentAction(), stepReference);
      expectedImage.alt = `${stepReference.featureLabel}，${currentTestCase.title}，步骤 ${stepNumber} 标准参考图`;
      referenceCaption.textContent = `步骤 ${stepNumber} · ${stepReference.label}`;
      referenceCaption.title = `${stepReference.source} · ${action}`;
      compareStep.textContent = `步骤 ${stepNumber} · ${phase}`;
      const capturedImage = currentTestCase.captures[currentStepIndex];
      const captureSource = currentTestCase.captureSources[currentStepIndex] || "已采集";
      const comparison = currentTestCase.comparisons[currentStepIndex];
      const locked = root.classList.contains("cockpit-test-running");
      imageScope.parentElement.hidden = !currentAction()?.switch_region;
      imageScope.value = currentTestCase.imageScopes?.[currentStepIndex] || "switch";
      imageScope.disabled = locked || comparison?.state === "running" || !!currentTestCase.canChecks[currentStepIndex]?.auto;
      if (capturedImage) {
        const preview = comparison?.result?.annotated_actual || capturedImage;
        if (actualImage.getAttribute("src") !== preview) actualImage.src = preview;
        actualImage.classList.remove("hidden");
        actualPlaceholder.classList.add("hidden");
        actualCaption.textContent = comparison?.state === "running"
          ? `步骤 ${stepNumber} · ${captureSource} · 对比中`
          : comparison?.result
            ? `步骤 ${stepNumber} · ${captureSource} · ${comparison.result.status} ${comparison.result.switch_check ? "开关定位" : "整图标注"}`
            : comparison?.state === "error"
              ? `步骤 ${stepNumber} · ${captureSource} · 对比失败，保留原图`
              : `步骤 ${stepNumber} · ${captureSource}`;
      } else {
        actualImage.removeAttribute("src");
        actualImage.classList.add("hidden");
        actualPlaceholder.classList.remove("hidden");
        actualPlaceholder.querySelector("small").textContent = `步骤 ${stepNumber} · ${phase}`;
        actualCaption.textContent = `步骤 ${stepNumber} · 等待上传或采集`;
      }
      captureButton.disabled = locked || !stepReference.src || comparison?.state === "running";
      const usesPostActionFrame = !canFlow.live.active && Number.isFinite(Number(currentTestCase.captureAtSeconds));
      captureButton.textContent = comparison?.state === "running"
        ? "算法对比中…"
        : capturedImage
          ? usesPostActionFrame ? "重新采集动作后画面" : "重新采集并对比"
          : usesPostActionFrame ? "采集动作后画面" : "采集当前画面";
      uploadButton.disabled = locked || !stepReference.src || comparison?.state === "running";
      uploadButton.textContent = comparison?.state === "running" ? "请稍候…" : capturedImage ? "重新上传" : "上传 Actual";
      renderCanPanel();
      updateVerdict();
    };

    const updateReviewButton = () => {
      const marker = canFlow.reviewWindow?.(currentAction()?.feature_code);
      const source = root.querySelector("[data-cockpit-video-source]");
      const selected = source?.value === "live" ? source.options[1] : source?.selectedOptions[0];
      actionReviewButton.parentElement.hidden = canFlow.live.active || !Number.isFinite(currentTestCase.captureAtSeconds)
        || !marker?.videos.includes(selected?.dataset.name);
      actionReviewButton.disabled = startTestButton.disabled || root.classList.contains("cockpit-test-running");
    };
    root.addEventListener("cockpit-flow-updated", updateReviewButton);
    root.querySelector("[data-cockpit-video-source]")?.addEventListener("change", updateReviewButton);

    const renderCurrentStep = () => {
      calibration.show(hasEventTest());
      const [, action] = currentTestCase.steps[currentStepIndex];
      const status = currentTestCase.viewReview ? currentTestCase.review.verdict.toLowerCase()
        : currentTestCase.stepStates[currentStepIndex];
      stepsList.innerHTML = renderCockpitCaseSteps(currentTestCase, currentStepIndex);
      currentStepLabel.textContent = `${String(currentStepIndex + 1).padStart(2, "0")} · ${action}`;
      if (!root.classList.contains("cockpit-test-running")) {
        startTestButton.disabled = !currentTestCase.stepReferences[currentStepIndex]?.src ||
          currentTestCase.comparisons[currentStepIndex]?.state === "running";
        startTestButton.querySelector("span").textContent = hasEventTest() && calibration.enabled ? "开始自动测试"
          : !canFlow.live.active && Number.isFinite(currentTestCase.captureAtSeconds)
          ? "同步回放" : canExpectationFor() ? "实时测试" : "开始测试";
      }
      updateReviewButton();
      statusButtons.forEach((button) => button.classList.toggle("active", button.dataset.cockpitStepStatus === status));
      updateComparison();
    };

    root.addEventListener("cockpit-mode-changed", () => {
      const active = canFlow.live.active;
      if (active) currentTestCase.viewReview = false;
      const videoSource = root.querySelector("[data-cockpit-video-source]");
      videoSource.disabled = active;
      if (active && state.cockpitVideoMode === "file") {
        videoSource.value = "live";
        videoSource.dispatchEvent(new Event("change"));
      }
      if (currentTestCase.canChecks[currentStepIndex]?.state === "watching") armCanComparison(true, false);
      testRunStatus.textContent = hasEventTest() && calibration.enabled ? "核对时间源，等“已就绪”再操作。"
        : active ? "点击实时测试，再操作中控并采集或上传画面。" : "已切回 BLF 回放";
      calibration.progress("");
      renderCurrentStep();
    });

    const restoreCanInput = () => {
      const check = currentTestCase.canChecks[currentStepIndex];
      manualInput.value = check?.input || "";
      manualCan.open = Boolean(check?.manual);
      manualMessage.textContent = "";
    };

    const selectStep = (stepIndex) => {
      if (root.classList.contains("cockpit-test-running")) return;
      if (!Number.isInteger(stepIndex) || !currentTestCase.steps[stepIndex]) return;
      clearTimeout(canWatchTimer);
      canWatchTimer = null;
      const previousCheck = currentTestCase.canChecks[currentStepIndex];
      if (previousCheck?.state === "watching") {
        previousCheck.state = "armed";
        previousCheck.reason = "监听已暂停；返回本步骤后点击“开始监听”重新执行";
      }
      currentStepIndex = stepIndex;
      calibration.progress("");
      restoreCanInput();
      canFlow.selectFeatureFromText(currentAction() ? baselineTitle(currentAction()) : currentTestCase.title, currentAction(), canExpectationFor());
      testRunStatus.textContent = currentAction() ? baselineTitle(currentAction()) : currentTestCase.title;
      if (currentTestCase.stepStates[stepIndex] === "waiting") {
        currentTestCase.stepStates = currentTestCase.stepStates.map((status) => status === "running" ? "waiting" : status);
        currentTestCase.stepStates[stepIndex] = "running";
      }
      if (!currentTestCase.canChecks[stepIndex]) armCanComparison(true, false);
      renderCurrentStep();
    };

    const setCurrentStepStatus = (status) => {
      if (root.classList.contains("cockpit-test-running")) return;
      if (!["running", "pass", "fail"].includes(status)) return;
      if (status === "pass" && combinedEvidenceState() !== "pass") {
        toast("图像与 CAN 必检证据尚未全部通过，不能手动标记 PASS");
        return;
      }
      if (status === "running") {
        currentTestCase.viewReview = false;
        delete currentTestCase.manualOutcomes[currentStepIndex];
        currentTestCase.stepStates = currentTestCase.stepStates.map((item) => item === "running" ? "waiting" : item);
        armCanComparison(true, false);
        restoreCanInput();
      } else if (status === "fail") {
        currentTestCase.viewReview = false;
        currentTestCase.manualOutcomes[currentStepIndex] = "fail";
      } else {
        delete currentTestCase.manualOutcomes[currentStepIndex];
      }
      currentTestCase.stepStates[currentStepIndex] = status;
      if (status !== "running") canFlow.finishTest();
      renderCurrentStep();
      toast(`步骤 ${String(currentStepIndex + 1).padStart(2, "0")} 状态已更新为 ${status.toUpperCase()}`);
    };

    const showCaseSteps = (caseId, revealPanel = false) => {
      if (root.classList.contains("cockpit-test-running")) return;
      const testCase = currentCases.find((item) => item.id === caseId);
      if (!testCase) return;
      clearTimeout(canWatchTimer);
      canWatchTimer = null;
      const previousCheck = currentTestCase?.canChecks?.[currentStepIndex];
      if (previousCheck?.state === "watching") {
        previousCheck.state = "armed";
        previousCheck.reason = "监听已暂停；返回本步骤后点击“开始监听”重新执行";
      }
      currentTestCase = testCase;
      if (canFlow.live.active) currentTestCase.viewReview = false;
      currentStepIndex = 0;
      calibration.progress("");
      restoreCanInput();
      canFlow.selectFeatureFromText(currentAction() ? baselineTitle(currentAction()) : testCase.title, currentAction(), canExpectationFor());
      root.querySelectorAll("[data-cockpit-case]").forEach((item) => item.classList.toggle("active", item.dataset.cockpitCase === caseId));
      currentCaseLabel.textContent = testCase.actions?.length > 1 ? `动作序列 · ${testCase.actions.length} 步` : testCase.title;
      currentCaseLabel.title = `${testCase.id} · ${testCase.title}`;
      if (testRunStatus) testRunStatus.textContent = !testCase.stepReferences[0]?.src ? "缺少 Expected 图片，请补充基线"
        : hasEventTest() && calibration.enabled ? "核对时间源，等“已就绪”再操作。"
        : canFlow.live.active ? "点击实时测试后执行动作，采集当前摄像头画面或上传照片。"
        : testCase.viewReview ? "正在查看上次实测复核。回放测试或上传新照片将开始独立判定。"
        : Number.isFinite(testCase.captureAtSeconds) ? `回放将使用 ${testCase.captureAtSeconds} s 视频和 BLF。手动核对请直接上传 Actual 并录入报文。`
        : canExpectationFor() ? "执行动作后采集画面，核对 CANoe 报文" : "执行动作后采集或上传画面";
      if (!currentTestCase.canChecks[currentStepIndex]) armCanComparison(true, false);
      renderCurrentStep();
      stepsPanel.classList.remove("is-updating");
      void stepsPanel.offsetWidth;
      stepsPanel.classList.add("is-updating");
      if (revealPanel) {
        const panelRect = stepsPanel.getBoundingClientRect();
        if (panelRect.top < 72 || panelRect.bottom > window.innerHeight) {
          stepsPanel.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
    };

    const featureSelect = generator.querySelector("[data-baseline-feature]");
    const stateSelect = generator.querySelector("[data-baseline-state]");
    const libraryStatus = root.querySelector("[data-baseline-status]");
    const generatorHint = generator.querySelector("[data-baseline-hint]");
    const pairing = generator.querySelector("[data-baseline-pairing]");
    const codeField = pairing.querySelector("input");
    const copyCode = pairing.querySelector("button");
    copyCode.addEventListener("click", async () => {
      if (!codeField.value) return;
      try {
        await navigator.clipboard.writeText(codeField.value);
        toast("已复制服务器连接码");
      } catch {
        codeField.focus();
        codeField.select();
        toast("已选中连接码，请按 Ctrl+C 复制");
      }
    });
    const defaultHint = "输入功能名生成全部状态，也可用 → 串联具体动作。";
    let features = [];
    let generationId = 0;
    const setStates = (feature, selected = "") => {
      const options = (feature?.states || []).map((s) => new Option(s.value, s.code));
      stateSelect.replaceChildren(new Option("全部状态", ""), ...options);
      stateSelect.disabled = !feature;
      stateSelect.value = selected;
    };
    const setChoices = (payload) => {
      features = payload.features;
      const groups = new Map();
      featureSelect.replaceChildren(new Option("从基线库选择功能", ""));
      for (const feature of features) {
        if (!groups.has(feature.category)) {
          const group = document.createElement("optgroup");
          group.label = feature.category;
          groups.set(feature.category, group);
          featureSelect.append(group);
        }
        groups.get(feature.category).append(new Option(feature.name, feature.code));
      }
      const first = payload.actions[0];
      const sameFeature = first && payload.actions.every((a) => a.feature_code === first.feature_code);
      const picked = sameFeature && features.find((f) => f.code === first.feature_code);
      featureSelect.value = picked?.code || "";
      setStates(picked, payload.actions.length === 1 ? first.state : "");
      const origin = payload.origin === "cache" ? "离线缓存 · " : payload.origin === "remote" ? "远程 · " : "";
      libraryStatus.textContent = `${origin}${features.length} 功能 · ${payload.count} 状态`;
    };
    featureSelect.addEventListener("change", () => {
      const feature = features.find((f) => f.code === featureSelect.value);
      setStates(feature);
      featureInput.value = feature?.name || "";
    });
    stateSelect.addEventListener("change", () => {
      const feature = features.find((f) => f.code === featureSelect.value);
      const target = feature?.states.find((s) => s.code === stateSelect.value);
      featureInput.value = feature.name + (target ? `设置为${target.value}` : "");
    });
    featureInput.addEventListener("input", () => {
      featureSelect.value = "";
      setStates(null);
    });
    const generateCases = async (value, initial = false) => {
      if (root.classList.contains("cockpit-test-running")) return;
      const featureName = String(value || "").trim();
      if (!featureName) {
        featureInput.focus();
        toast("请先输入中控功能名称");
        return;
      }
      const requestId = ++generationId;
      if (!initial) featureInput.value = featureName;
      generatorHint.textContent = "正在查询功能状态与图片…";
      pairing.hidden = true;
      codeField.value = "";
      generatorHint.classList.remove("warning");
      const legacy = /^(前除霜|前风挡除霜|近光灯|座椅加热|座椅采暖|温度调节)(控制|测试)?$/.test(featureName);
      let payload;
      let failure = "";
      try {
        const response = await fetch(`/api/cockpit/baselines?query=${encodeURIComponent(featureName)}&vehicle_id=${encodeURIComponent(state.vehicleId)}`, { cache: "no-store" });
        const result = await response.json().catch(() => null);
        if (requestId !== generationId || !root.isConnected) return;
        if (response.status === 401 || response.status === 403) {
          libraryStatus.textContent = "需要登录";
          failure = "请刷新页面并重新登录，再生成用例";
        } else if (response.status === 404) {
          libraryStatus.textContent = "接口未加载";
          failure = "当前服务未加载基线接口，请重启 ICV 项目的 run_cloud.py 后刷新页面";
        } else if (response.status === 503 && /^ICV-[0-9a-f]{64}$/.test(result?.device_code || "")) {
          libraryStatus.textContent = "等待授权";
          codeField.value = result.device_code;
          pairing.hidden = false;
          failure = "首次连接需要数据库电脑授权。";
        } else if (response.status === 503) {
          libraryStatus.textContent = "基线库不可用";
          failure = result?.detail || "请检查 COCKPIT_BASELINE_DB 指向的数据库文件";
        } else if (!response.ok || !Array.isArray(result?.actions) || !Array.isArray(result?.features)) {
          libraryStatus.textContent = "接口异常";
          failure = `基线接口响应异常（HTTP ${response.status}），请检查服务日志`;
        } else {
          setChoices(result);
          payload = result;
        }
      } catch (error) {
        if (requestId !== generationId || !root.isConnected) return;
        libraryStatus.textContent = "连接失败";
        failure = "无法连接基线服务，请确认 run_cloud.py 正在运行并点击“生成用例”重试";
      }
      if (!payload?.actions.length && (!legacy || payload?.error)) {
        const reason = failure || payload?.error || "未匹配到基线，请检查功能名或选择已收录的状态";
        generatorHint.textContent = reason + (currentTestCase.placeholder ? "" : "。下方保留上次结果。");
        generatorHint.classList.add("warning");
        if (!initial) toast(reason);
        if (currentTestCase.placeholder) {
          caseCount.textContent = "0 条用例";
          generatedCases.textContent = "等待选择有效动作";
        }
        return;
      }
      generatorHint.textContent = payload?.actions.length ? defaultHint : "该功能使用原有模板，尚未关联数据库。";
      if (payload?.origin === "cache") {
        const stamp = new Date(payload.cached_at * 1000).toLocaleString("zh-CN", { hour12: false });
        generatorHint.textContent = `本机基线 API 离线，使用 ${stamp} 的查询缓存。仅已缓存图片可用，恢复后请重新生成。`;
        generatorHint.classList.add("warning");
      }
      currentCases = prepareCockpitCases(featureName, payload, initial);
      generatedCases.innerHTML = renderCockpitGeneratedCases(currentCases);
      generatedCases.scrollTop = 0;
      generatedCases.scrollLeft = 0;
      caseCount.textContent = `${currentCases.length} 条用例`;
      showCaseSteps(currentCases[0].id);
      if (!initial) toast(`已生成 ${currentCases.length} 条用例`);
    };

    generator?.addEventListener("submit", (event) => {
      event.preventDefault();
      generateCases(featureInput.value);
    });
    root.querySelectorAll("[data-cockpit-preset]").forEach((button) => button.addEventListener("click", () => {
      generateCases(button.dataset.cockpitPreset);
    }));
    root.addEventListener("click", (event) => {
      const caseButton = event.target.closest("[data-cockpit-case]");
      if (caseButton && root.contains(caseButton)) {
        showCaseSteps(caseButton.dataset.cockpitCase, true);
        toast(`已选择 ${caseButton.dataset.cockpitCase} · ${caseButton.dataset.cockpitCaseTitle || "测试用例"}`);
        return;
      }
      const stepButton = event.target.closest("[data-cockpit-step-index]");
      if (stepButton && root.contains(stepButton)) {
        selectStep(Number(stepButton.dataset.cockpitStepIndex));
        return;
      }
      const statusButton = event.target.closest("[data-cockpit-step-status]");
      if (statusButton && root.contains(statusButton)) {
        setCurrentStepStatus(statusButton.dataset.cockpitStepStatus);
      }
    });
    const runImageComparison = async (actualCapture, sourceLabel) => {
      const targetCase = currentTestCase;
      const targetStepIndex = currentStepIndex;
      const targetReference = targetCase.stepReferences[targetStepIndex];
      const switchOnly = targetCase.actions?.[targetStepIndex]?.switch_region && imageScope.value === "switch";
      if (!targetReference.src) return;
      const requestId = ++comparisonRequestId;
      targetCase.viewReview = false;
      targetCase.captures[targetStepIndex] = actualCapture;
      targetCase.captureSources[targetStepIndex] = sourceLabel;
      targetCase.comparisons[targetStepIndex] = { state: "running", requestId };
      targetCase.stepStates[targetStepIndex] = "running";
      renderCurrentStep();
      toast(`步骤 ${String(targetStepIndex + 1).padStart(2, "0")} ${sourceLabel}，正在执行 Expected / Actual 对比`);

      try {
        const response = await fetch(`/api/vehicles/${encodeURIComponent(state.vehicleId)}/cockpit/compare`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_image: targetReference.src,
            ...(switchOnly ? { switch_query: targetCase.baselineQuery } : {}),
            actual_image: actualCapture,
            case_id: targetCase.id,
            step_index: targetStepIndex,
          }),
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(result.detail || `图像对比请求失败（HTTP ${response.status}）`);
        if (switchOnly && !result.switch_check) throw new Error("服务未返回目标开关结果，请重启 ICV 服务后重试");
        if (targetCase.comparisons[targetStepIndex]?.requestId !== requestId) return;
        targetCase.comparisons[targetStepIndex] = { state: "complete", requestId, result };
        const combined = applyCombinedStepState(targetCase, targetStepIndex);
        if (currentTestCase === targetCase && currentStepIndex === targetStepIndex) {
          renderCurrentStep();
          if (!root.classList.contains("cockpit-test-running") && !targetCase.canChecks[targetStepIndex]?.manual) {
            testRunStatus.textContent = `图像 ${result.status} · CAN ${canExpectationFor() ? canEvidenceState().toUpperCase() : "待配置"}`;
          }
        }
        toast(`步骤 ${String(targetStepIndex + 1).padStart(2, "0")} 图像对比 ${result.status} · 联合判定 ${combined.toUpperCase()}`);
      } catch (error) {
        if (targetCase.comparisons[targetStepIndex]?.requestId !== requestId) return;
        targetCase.comparisons[targetStepIndex] = { state: "error", requestId, message: error.message || "图像对比失败" };
        applyCombinedStepState(targetCase, targetStepIndex);
        if (currentTestCase === targetCase) renderCurrentStep();
        toast(error.message || "图像对比失败");
      }
    };

    imageScope.addEventListener("change", () => {
      currentTestCase.imageScopes[currentStepIndex] = imageScope.value;
      const actual = currentTestCase.captures[currentStepIndex];
      if (actual) void runImageComparison(actual, currentTestCase.captureSources[currentStepIndex]);
    });

    const captureCurrentFrame = async ({ automaticTest = false } = {}) => {
      if (canFlow.live.active && state.cockpitVideoMode !== "live") throw new Error("实车实时测试请使用实时摄像头或上传本次操作的照片");
      const sourceCase = currentTestCase;
      const sourceStep = currentStepIndex;
      const cockpitCanvas = root.querySelector("#cockpitIviCanvas");
      if (!cockpitCanvas?.width || !cockpitCanvas.height || !root.querySelector("#cockpitIviStage")?.classList.contains("has-video")) {
        throw new Error("当前还没有可采集的中控摄像头画面");
      }
      let sourceLabel = "已采集";
      const playbackVideo = state.cockpitPlaybackVideo;
      const captureAtSeconds = canFlow.live.active ? NaN : Number(currentTestCase.captureAtSeconds);
      if (
        state.cockpitVideoMode === "file"
        && playbackVideo
        && Number.isFinite(captureAtSeconds)
        && captureAtSeconds >= 0
      ) {
        captureButton.disabled = true;
        captureButton.textContent = "定位动作后画面…";
        playbackVideo.pause();
        stopCockpitPlaybackMirror();
        try {
          if (Math.abs(playbackVideo.currentTime - captureAtSeconds) > 0.04) {
            await new Promise((resolve, reject) => {
              const timeoutId = setTimeout(() => reject(new Error("定位动作后画面超时")), 3500);
              playbackVideo.addEventListener("seeked", () => {
                clearTimeout(timeoutId);
                resolve();
              }, { once: true });
              playbackVideo.currentTime = captureAtSeconds;
            });
          }
          if (playbackVideo.readyState < 2) {
            await new Promise((resolve, reject) => {
              const timeoutId = setTimeout(() => reject(new Error("视频帧尚未就绪")), 2500);
              playbackVideo.addEventListener("loadeddata", () => {
                clearTimeout(timeoutId);
                resolve();
              }, { once: true });
            });
          }
          drawCockpitStreamFrame(playbackVideo, playbackVideo.videoWidth, playbackVideo.videoHeight, {
            profile: `${playbackVideo.videoWidth} × ${playbackVideo.videoHeight} · 动作后稳定帧`,
            sequence: `EVIDENCE ${captureAtSeconds.toFixed(1)}s`,
            transport: "FILE / MP4",
            vehicleLabel: playbackVideo.dataset.fileName || "实车测试视频",
            statusLabel: "动作后画面已定位",
          });
          await new Promise((resolve) => requestAnimationFrame(() => resolve()));
          sourceLabel = `动作后稳定帧 ${captureAtSeconds.toFixed(1)}s`;
        } catch (error) {
          if (automaticTest) throw error;
          toast(error.message || "无法定位动作后画面，使用当前帧");
        }
      }
      const captureCanvas = document.createElement("canvas");
      captureCanvas.width = cockpitCanvas.width;
      captureCanvas.height = cockpitCanvas.height;
      captureCanvas.getContext("2d").drawImage(cockpitCanvas, 0, 0);
      const actualCapture = captureCanvas.toDataURL("image/jpeg", .92);
      if (sourceCase !== currentTestCase || sourceStep !== currentStepIndex) return;
      if (!automaticTest) prepareNewPhoto(false);
      await runImageComparison(actualCapture, sourceLabel);
      return currentTestCase.stepStates[currentStepIndex];
    };

    captureButton?.addEventListener("click", async () => {
      try {
        await captureCurrentFrame();
      } catch (error) {
        toast(error.message || "自动采集失败");
        renderCurrentStep();
      }
    });

    const waitForEvidenceTime = (playbackVideo, targetSeconds, runId, actionReview) => new Promise((resolve, reject) => {
      const timeoutMs = Math.max(7000, (targetSeconds + 6) * 1000);
      let tickId;
      const timeoutId = setTimeout(() => {
        cancelAnimationFrame(tickId);
        reject(new Error("等待视频动作帧超时"));
      }, timeoutMs);
      let lastLabel = "";
      const tick = () => {
        if (runId !== activeTestRunId || !root.isConnected) {
          clearTimeout(timeoutId);
          reject(new Error("测试已取消"));
          return;
        }
        const current = Number(playbackVideo.currentTime || 0);
        const remaining = Math.max(0, targetSeconds - current);
        const label = `${actionReview ? "按动作复核 · 未对时" : "视频 / BLF 同步执行中"} · ${remaining.toFixed(1)}s 后自动采集`;
        if (testRunStatus && label !== lastLabel) {
          testRunStatus.textContent = label;
          lastLabel = label;
        }
        if (current >= targetSeconds - 0.04) {
          clearTimeout(timeoutId);
          resolve();
          return;
        }
        tickId = requestAnimationFrame(tick);
      };
      tickId = requestAnimationFrame(tick);
    });

    const describeCanValue = (frame, expectation) => {
      const signal = signalFromFrame(frame, expectation);
      const byte = frame?.data_hex?.split(/\s+/)[expectation.byteIndex];
      const field = byte && expectation.mask != null ? `Data[${expectation.byteIndex}] 0x${byte} · ` : "";
      return `${expectation.messageId} ${field}实测 ${formatSignalValue(signal)}，期望 raw ${expectation.expectedRaw}`;
    };

    // Manual evidence stays on this step. Never send it to the live CAN feed.
    const readManualCan = (input, expectation) => {
      if (!input.trim()) throw new Error("请先填写实测报文");
      const lines = input.trim().split(/\r?\n/);
      let previous = -1;
      const frames = lines.map((line, index) => {
        const parts = line.trim().split(/[\s,，]+/);
        const time = parts.length === 10 ? parts.shift() : null;
        const id = parts.shift();
        const error = (detail) => { throw new Error(`第 ${index + 1} 行，${detail}`); };
        if (parts.length !== 8 || !parts.every(part => /^(?:0x)?[0-9a-f]{2}$/i.test(part))) error("请填写 ID 和完整的 8 字节十六进制数据");
        if (!/^(?:0x)?[0-9a-f]{1,8}$/i.test(id) || parseInt(id, 16) !== parseInt(expectation.messageId, 16)) error(`报文 ID 应为 ${expectation.messageId}`);
        if (time === null && lines.length > 1) error("多帧需填写毫秒时间");
        if (time !== null && (!/^\d+(\.\d+)?$/.test(time) || !Number.isFinite(Number(time)) || Number(time) <= previous)) error("时间需按毫秒严格递增");
        previous = Number(time);
        return { can_id: expectation.messageId, message_name: expectation.messageName,
          offset_ms: time === null ? null : Number(time),
          data_hex: parts.map(p => p.replace(/^0x/i, "").toUpperCase()).join(" ") };
      });
      const latestFrame = frames.at(-1);
      let matches = 0;
      for (const frame of frames) {
        if (latestFrame.offset_ms - frame.offset_ms > expectation.timeoutMs) continue;
        matches = compareCanSignal(signalFromFrame(frame, expectation), expectation) ? matches + 1 : 0;
      }
      const needed = expectation.stableFrames || 1;
      const state = matches >= needed ? "pass" : matches ? "incomplete" : "fail";
      const hint = state === "incomplete" ? `。请补齐 ${expectation.timeoutMs} ms 内连续 ${needed} 帧及时间` : "";
      return { manual: true, input, frames, latestFrame, state, matchedFrames: matches,
        reason: `${describeCanValue(latestFrame, expectation)} · 连续匹配 ${matches}/${needed} 帧${hint}` };
    };

    const pendingManual = () => ({ manual: true, input: manualInput.value, frames: [],
      state: "incomplete", reason: manualInput.value.trim() ? "报文已编辑，请重新核对" : "请录入与照片对应的实测帧，或选择实时监听" });
    const setManualEvidence = (check) => {
      currentTestCase.viewReview = false;
      clearTimeout(canWatchTimer);
      canWatchTimer = null;
      currentTestCase.canChecks[currentStepIndex] = check;
      applyCombinedStepState(currentTestCase, currentStepIndex);
      renderCurrentStep();
    };
    const prepareNewPhoto = (uploaded) => {
      if (canExpectationFor()?.mask == null) return;
      const check = currentTestCase.canChecks[currentStepIndex];
      // A new photo must not inherit evidence already paired with an older photo.
      const alreadyPaired = currentTestCase.captures[currentStepIndex] &&
        (check?.manual || ["pass", "fail"].includes(check?.state));
      if (alreadyPaired || check?.auto || check?.replayFrames || (uploaded && (!check || check.state === "armed"))) {
        manualInput.value = "";
        manualMessage.textContent = "";
        manualCan.open = true;
        setManualEvidence(pendingManual());
      }
    };
    manualInput.addEventListener("input", () => {
      manualMessage.textContent = "";
      setManualEvidence(pendingManual());
    });
    manualCheck.addEventListener("click", () => {
      try {
        setManualEvidence(readManualCan(manualInput.value, canExpectationFor()));
        manualMessage.textContent = "";
      } catch (error) {
        setManualEvidence(pendingManual());
        manualMessage.textContent = error.message;
      }
    });

    // A video frame and a CAN frame are separate evidence. Use the actual replay bytes
    // ending at the capture time, with independent streaks for each bus channel.
    const replayEvidence = (log, expectation, endMs) => {
      const counts = new Map();
      const replayFrames = [];
      let latestFrame = null;
      for (const frame of log.frames) {
        if (frame.offset_ms > endMs) break;
        if (frame.offset_ms < endMs - expectation.timeoutMs || normalizeCanId(frame.can_id) !== normalizeCanId(expectation.messageId)) continue;
        const signal = signalFromFrame(frame, expectation);
        counts.set(frame.channel, compareCanSignal(signal, expectation) ? (counts.get(frame.channel) || 0) + 1 : 0);
        latestFrame = frame;
        replayFrames.push(frame);
      }
      const matchedFrames = counts.get(latestFrame?.channel) || 0;
      const pass = !log.sampled && matchedFrames >= expectation.stableFrames;
      const next = !pass && !log.sampled && log.frames.find(frame => frame.offset_ms > endMs
        && normalizeCanId(frame.can_id) === normalizeCanId(expectation.messageId)
        && (latestFrame == null || frame.channel === latestFrame.channel)
        && compareCanSignal(signalFromFrame(frame, expectation), expectation));
      const hint = next ? `。窗外首次匹配在 ${next.offset_ms / 1000} s，未计入结果，请核对时间起点` : "";
      return {
        state: pass ? "pass" : "fail", latestFrame, matchedFrames, completedAt: Date.now(),
        replayFrames: replayFrames.slice(-4), source: log.source || "BLF", endMs,
        reason: log.sampled ? "BLF 已采样，无法确认连续帧，请使用实时监听" : !latestFrame
          ? `${endMs} ms 采集窗内没有 ${expectation.messageId} 报文${hint}`
          : `${endMs} ms · ${describeCanValue(latestFrame, expectation)} · 连续匹配 ${matchedFrames}/${expectation.stableFrames} 帧${hint}`,
      };
    };

    root.querySelector("[data-ce-enable]").addEventListener("change", () => {
      testRunStatus.textContent = calibration.enabled ? "等待就绪再操作" : "手动采集或上传画面";
      renderCurrentStep();
    });

    const runEventTest = async () => {
      const action = currentAction();
      let config;
      try {
        window.CockpitEvent.validate(action);
        config = calibration.options();
      } catch (e) {
        calibration.progress(e.message);
        toast(e.message);
        return;
      }
      clearTimeout(canWatchTimer);
      ++generationId;
      const test = currentTestCase;
      const step = currentStepIndex;
      const vehicle = state.vehicleId;
      const controls = root.querySelectorAll(".cockpit-mode, .cockpit-live-tools, .cockpit-generator-form, [data-cockpit-step-status]");
      root.classList.add("cockpit-test-running");
      controls.forEach(el => { el.inert = true; });
      calibration.lock(true);
      test.viewReview = false;
      delete test.manualOutcomes[step];
      delete test.captures[step];
      delete test.captureSources[step];
      delete test.comparisons[step];
      test.imageScopes[step] = "switch";
      test.stepStates[step] = "running";
      test.canChecks[step] = { state: "watching", auto: true, config, liveFrames: [], reason: "等待本次开关变化" };
      restoreCanInput();
      canFlow.live.start();
      startTestButton.querySelector("span").textContent = "取消本次测试";
      testRunStatus.textContent = "单次操作 · 自动采集";
      renderCurrentStep();
      const compare = async (picture, locate, signal) => {
        const timeout = AbortSignal.timeout(20000);
        const response = await fetch(`/api/vehicles/${encodeURIComponent(vehicle)}/cockpit/compare`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          signal: AbortSignal.any([signal, timeout]),
          body: JSON.stringify({
            expected_image: action.expected, switch_query: test.baselineQuery,
            actual_image: picture, locate_switch: locate, case_id: test.id, step_index: step,
          }),
        });
        const result = await response.json().catch(() => ({}));
        if (!response.ok || !result.switch_check) throw Error(result.detail || "未返回开关定位，请核对服务和基线版本");
        return result;
      };
      try {
        autoRun = window.CockpitAuto.start({
          action, config, compare, progress: calibration.progress,
          current: () => stepsPanel.isConnected && state.currentView === "cockpit" && state.vehicleId === vehicle,
        });
        const { check, comparison, shot } = await autoRun.done;
        test.canChecks[step] = check;
        test.comparisons[step] = comparison;
        if (shot) {
          test.captures[step] = shot;
          test.captureSources[step] = `实车自动截帧 · ${formatCanTime(check.shotAt)}`;
        }
      } catch (e) {
        test.canChecks[step] = { auto: true, config, liveFrames: [], state: "invalid", reason: e.message };
        test.comparisons[step] = { state: "error", message: e.message };
      } finally {
        autoRun = null;
        controls.forEach(el => { el.inert = false; });
        calibration.lock(false);
        calibration.progress("");
        root.classList.remove("cockpit-test-running");
        const verdict = applyCombinedStepState(test, step);
        calibration.record(vehicle, action, test.canChecks[step], test.comparisons[step], verdict);
        renderCurrentStep();
      }
    };
    const runCockpitTest = async (actionReview) => {
      if (autoRun) return autoRun.stop();
      if (root.classList.contains("cockpit-test-running")) return;
      const targetCase = currentTestCase;
      const targetStepIndex = currentStepIndex;
      const captureAtSeconds = canFlow.live.active ? NaN : Number(targetCase.captureAtSeconds);
      if (!Number.isFinite(captureAtSeconds) || captureAtSeconds < 0) {
        if (canExpectationFor() && !canFlow.live.active) root.querySelector('[data-flow-mode="live"]').click();
        if (hasEventTest() && calibration.enabled) return runEventTest();
        targetCase.viewReview = false;
        delete targetCase.captures[targetStepIndex];
        delete targetCase.captureSources[targetStepIndex];
        delete targetCase.comparisons[targetStepIndex];
        delete targetCase.manualOutcomes[targetStepIndex];
        armCanComparison(true, true);
        restoreCanInput();
        testRunStatus.textContent = canExpectationFor()
          ? "正在监听，请执行动作并采集或上传 Actual"
          : "请执行动作并采集或上传 Actual，仅判定图片";
        renderCurrentStep();
        return;
      }
      targetCase.viewReview = false;
      const runId = ++activeTestRunId;
      root.classList.add("cockpit-test-running");
      const controls = root.querySelectorAll(".cockpit-mode, .cockpit-can-flow-toolbar, [data-flow-scrub], [data-cockpit-video-source], [data-cockpit-video-toggle], [data-cockpit-step-status]");
      controls.forEach(control => { control.inert = true; });
      canFlow.finishTest();
      startTestButton.disabled = true;
      startTestButton.querySelector("span").textContent = "测试准备中…";
      if (testRunStatus) testRunStatus.textContent = "正在准备实车视频与 BLF 回放";
      delete targetCase.captures[targetStepIndex];
      delete targetCase.captureSources[targetStepIndex];
      delete targetCase.comparisons[targetStepIndex];
      delete targetCase.manualOutcomes[targetStepIndex];
      targetCase.canChecks[targetStepIndex] = null;
      restoreCanInput();
      targetCase.stepStates = targetCase.stepStates.map((_, index) => index === targetStepIndex ? "running" : "waiting");
      renderCurrentStep();
      try {
        const [playbackVideo, log] = await Promise.all([
          videoController.prepareTest(),
          canFlow.prepareTest(targetCase.title),
        ]);
        if (runId !== activeTestRunId || currentTestCase !== targetCase) throw new Error("测试已取消");
        const expectation = canExpectationFor(targetCase, targetStepIndex);
        const videoMs = Math.round(captureAtSeconds * 1000);
        const marker = actionReview ? log.actionWindow : null;
        if (actionReview && (!marker?.videos.includes(playbackVideo.dataset.fileName)
            || log.featureId !== currentAction()?.feature_code || marker.end_ms < videoMs)) {
          throw new Error("当前视频与 BLF 缺少对应动作标注，无法按动作复核");
        }
        const endMs = actionReview ? marker.end_ms : videoMs;
        targetCase.canChecks[targetStepIndex] = {
          state: "armed", reason: "等待对应采集时刻的 BLF 数据", endMs,
          replayFrames: [], source: log.source || "BLF",
        };
        renderCurrentStep();
        await videoController.startPreparedTest();
        canFlow.startPreparedTest(playbackVideo, endMs, endMs - videoMs);
        startTestButton.querySelector("span").textContent = "测试进行中…";
        await waitForEvidenceTime(playbackVideo, captureAtSeconds, runId, actionReview);
        videoController.finishTest();
        canFlow.finishTest(endMs);
        const check = replayEvidence(log, expectation, endMs);
        if (actionReview) {
          check.actionReview = true;
          check.reason = `未对时 · 视频 ${captureAtSeconds} s · BLF 第 ${marker.ordinal} 次变化 ${marker.change_ms} ms · 取样 ${check.reason}`;
        }
        targetCase.canChecks[targetStepIndex] = check;
        if (testRunStatus) testRunStatus.textContent = "已停止回放，正在核对画面和报文";
        await captureCurrentFrame({ automaticTest: true });
        const finalState = targetCase.stepStates[targetStepIndex];
        if (testRunStatus) testRunStatus.textContent = finalState === "pass"
          ? actionReview ? "动作复核 PASS · 录像与报文未对时" : "测试完成 · 视频与 CAN 联合判定 PASS"
          : `${finalState.toUpperCase()} · 详见下方判定依据`;
        toast(`${targetCase.id} 自动测试完成 · ${String(finalState).toUpperCase()}`);
      } catch (error) {
        if (runId === activeTestRunId) {
          targetCase.comparisons[targetStepIndex] = { state: "error", replay: true, message: error.message || "回放取证未完成" };
          if (targetCase.canChecks[targetStepIndex]?.state === "armed") delete targetCase.canChecks[targetStepIndex];
          applyCombinedStepState(targetCase, targetStepIndex);
          if (testRunStatus) testRunStatus.textContent = error.message || "自动测试未完成";
          toast(error.message || "自动测试未完成");
        }
      } finally {
        if (runId === activeTestRunId) {
          videoController.finishTest();
          canFlow.finishTest();
          controls.forEach(control => { control.inert = false; });
          root.classList.remove("cockpit-test-running");
          renderCurrentStep();
        }
      }
    };
    startTestButton.addEventListener("click", () => runCockpitTest(false));
    actionReviewButton.addEventListener("click", () => runCockpitTest(true));
    uploadButton?.addEventListener("click", () => uploadInput?.click());
    uploadInput?.addEventListener("change", async () => {
      const file = uploadInput.files?.[0];
      const uploadCase = currentTestCase;
      const uploadStep = currentStepIndex;
      if (!file) return;
      if (!/^image\/(jpeg|png|webp)$/i.test(file.type)) {
        toast("仅支持 JPEG、PNG 或 WebP 图像");
        uploadInput.value = "";
        return;
      }
      if (file.size > 4 * 1024 * 1024) {
        toast("Actual 图像不能超过 4 MB");
        uploadInput.value = "";
        return;
      }
      try {
        const actualImage = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => reject(new Error("无法读取上传图像"));
          reader.readAsDataURL(file);
        });
        if (currentTestCase === uploadCase && currentStepIndex === uploadStep && !root.classList.contains("cockpit-test-running")) {
          prepareNewPhoto(true);
          await runImageComparison(actualImage, `已上传 ${file.name}`);
        }
      } catch (error) {
        toast(error.message || "Actual 图像上传失败");
      } finally {
        // 处理结束后再清空，使同一张图片也可以再次选择上传。
        uploadInput.value = "";
      }
    });
    canArmButton?.addEventListener("click", () => {
      if (!canFlow.live.active) root.querySelector('[data-flow-mode="live"]').click();
      armCanComparison();
      restoreCanInput();
      testRunStatus.textContent = "正在监听实时 CAN 报文，请执行对应动作";
      renderCurrentStep();
    });

    let canPanelTimer;
    state.cockpitCanListener = (snapshot) => {
      latestCanSnapshot = snapshot && typeof snapshot === "object"
        ? snapshot
        : { status: "offline", history: [] };
      state.cockpitCanSnapshot = latestCanSnapshot;
      canFlow.live.ingest(latestCanSnapshot);
      autoRun?.ingest(latestCanSnapshot);
      const changed = evaluateCanSnapshot(latestCanSnapshot);
      // Evaluate all frames immediately, but limit the cost of rebuilding the evidence panel.
      if (!changed || currentTestCase.canChecks[currentStepIndex]?.state === "watching") {
        canPanelTimer ??= setTimeout(() => {
          canPanelTimer = null;
          if (canPanel.isConnected) renderCanPanel();
        }, 120);
        return;
      }
      stepsList.innerHTML = renderCockpitCaseSteps(currentTestCase, currentStepIndex);
      const status = currentTestCase.stepStates[currentStepIndex];
      statusButtons.forEach((button) => button.classList.toggle("active", button.dataset.cockpitStepStatus === status));
      renderCanPanel();
      updateVerdict();
    };

    const refreshComparisonService = async () => {
      try {
        const response = await fetch("/api/cockpit/comparison/status", { cache: "no-store" });
        const payload = await response.json().catch(() => ({}));
        comparisonService = response.ok ? payload : { status: "error", error: payload.detail || "无法读取算法状态" };
      } catch (error) {
        comparisonService = { status: "error", error: error.message || "无法连接图像对比服务" };
      }
      renderCurrentStep();
    };
    startTestButton.disabled = true;
    currentCaseLabel.textContent = currentTestCase.title;
    armCanComparison(true, false);
    renderCurrentStep();
    void generateCases(featureInput.value, true);
    void refreshComparisonService();
    root.querySelectorAll("[data-cockpit-fullscreen]").forEach((button) => button.addEventListener("click", () => {
      const target = document.getElementById(button.dataset.cockpitFullscreen);
      if (!target) return;
      if (document.fullscreenElement) document.exitFullscreen();
      else target.requestFullscreen().catch(() => toast("浏览器未允许全屏显示"));
    }));
  }

  function setCockpitStreamConnection(online, label) {
    const statusText = String(label || "");
    if (state.cockpitVideoMode === "file" && !statusText.startsWith("实车视频") && !statusText.startsWith("动作后")) return;
    const status = document.querySelector("[data-cockpit-stream-status]");
    const statusLabel = document.querySelector("[data-cockpit-stream-status-label]");
    if (status) status.classList.toggle("online", online);
    if (statusLabel) statusLabel.textContent = label;
    if (!online) updateCockpitLatencyMetric(NaN);
  }

  function setCockpitMetric(name, value, tone = null) {
    const element = document.querySelector(`[data-cockpit-metric="${name}"]`);
    if (!element) return;
    element.textContent = value;
    if (tone) element.closest(".cockpit-stream-metric")?.setAttribute("data-tone", tone);
  }

  function updateCockpitLatencyMetric(latency) {
    const rounded = Number.isFinite(latency) && latency >= 0 ? Math.round(latency) : null;
    const tone = rounded == null ? "waiting" : rounded < 1000 ? "good" : rounded < 3000 ? "warn" : "bad";
    setCockpitMetric("latency", rounded == null ? "—" : rounded, tone);
    const stateElement = document.querySelector('[data-cockpit-metric-state="latency"]');
    if (stateElement) stateElement.textContent = rounded == null
      ? "等待测量"
      : rounded < 1000 ? "实时性良好" : rounded < 3000 ? "链路延迟偏高" : "已偏离直播边缘";
  }

  function updateCockpitStreamMetrics(metrics) {
    if (state.cockpitVideoMode === "file") return;
    const stream = metrics.cockpit_stream || metrics;
    const online = stream.status === "online";
    const fps = Number(stream.fps || stream.encoded_fps || 0);
    const uploadKbps = Number(stream.upload_kbps || 0);
    const dropped = Number(stream.cloud_dropped_frames || 0)
      + Number(stream.queue_dropped_frames || 0)
      + Number(stream.invalid_frames || 0);
    const received = Number(stream.received_frames || 0);
    const lossRate = dropped / Math.max(1, received + dropped) * 100;
    const reconnects = Number(stream.agent_reconnects || 0) + Number(stream.capture_reconnects || 0);
    const queueSeconds = Number(stream.queue_seconds || 0);
    const codec = stream.codec || (String(stream.stream_mode || "").includes("fmp4") ? "H.264/H.265" : "JPEG");
    const transport = String(stream.transport || "WebSocket / fMP4").replace("WebSocket / ", "WS / ").toUpperCase();

    // Only a displayed frame can supply the cockpit delay. Ingest metrics
    // exclude playback buffering and can belong to a newer segment.
    if (Date.now() - state.cockpitShownAt > 3500) updateCockpitLatencyMetric(NaN);
    setCockpitMetric("fps", online && fps ? fps.toFixed(1) : "—", online ? "good" : "waiting");
    setCockpitMetric("uplink", online && uploadKbps ? (uploadKbps / 1000).toFixed(2) : "—", online ? "good" : "waiting");
    setCockpitMetric("dropped", online ? dropped.toLocaleString() : "—", !online ? "waiting" : lossRate < 1 ? "good" : lossRate < 5 ? "warn" : "bad");
    setCockpitMetric("codec", codec, online ? "good" : "waiting");
    setCockpitMetric("transport", transport);
    const queueElement = document.querySelector('[data-cockpit-metric-state="buffer"]');
    if (queueElement) queueElement.textContent = `发送队列 ${queueSeconds.toFixed(1)}s`;
    const lossElement = document.querySelector('[data-cockpit-metric-state="loss"]');
    if (lossElement) lossElement.textContent = online ? `丢失率 ${lossRate.toFixed(2)}%` : "等待统计";
    const connectionElement = document.querySelector('[data-cockpit-metric-state="connection"]');
    if (connectionElement) connectionElement.textContent = `上传 ${stream.ingest_connected ? "已连接" : "未连接"} · 观看端 ${Number(stream.viewer_count || 0)} · 重连 ${reconnects}`;
  }

  function updateCockpitStreamDetails({ profile, sequence, capturedAt, transport, vehicleLabel, liveFrame } = {}) {
    if (state.cockpitVideoMode === "file" && !vehicleLabel && !String(transport || "").startsWith("FILE")) return;
    const profileElement = document.querySelector("[data-cockpit-stream-profile]");
    const sequenceElement = document.querySelector("[data-cockpit-sequence]");
    const transportElement = document.querySelector("[data-cockpit-transport]");
    const vehicleElement = document.querySelector("[data-cockpit-vehicle]");
    if (profile && profileElement) profileElement.textContent = profile;
    if (sequence && sequenceElement) sequenceElement.textContent = sequence;
    if (transport && transportElement) transportElement.textContent = transport;
    if (vehicleElement) vehicleElement.textContent = vehicleLabel || `CAM-IVI-01 · ${state.vehicleId}`;
    const stage = $("cockpitIviStage");
    if (stage && transport) stage.title = capturedAt ? `${liveFrame?.source || "画面时间"} ${formatFrameTime(capturedAt)}` : "";
  }

  function drawCockpitStreamFrame(source, width, height, details = {}) {
    const cockpitCanvas = $("cockpitIviCanvas");
    if (!cockpitCanvas || !width || !height) return false;
    if (cockpitCanvas.width !== width || cockpitCanvas.height !== height) {
      cockpitCanvas.width = width;
      cockpitCanvas.height = height;
    }
    try {
      cockpitCanvas.getContext("2d", { alpha: false, desynchronized: true })
        .drawImage(source, 0, 0, width, height);
    } catch (_) {
      return false;
    }
    $("cockpitIviStage")?.classList.add("has-video");
    document.querySelector("[data-cockpit-stream-placeholder]")?.classList.add("hidden");
    setCockpitStreamConnection(true, details.statusLabel || "中控画面在线");
    updateCockpitStreamDetails(details);
    if (details.liveFrame && state.cockpitVideoMode === "live") {
      const frame = { ...details.liveFrame, width, height, shown: Date.now() };
      state.cockpitShownAt = frame.shown;
      frame.delayMs = window.CockpitTime.delay(frame);
      updateCockpitLatencyMetric(frame.delayMs);
      state.cockpitFrameListener?.(source, frame);
    }
    return true;
  }

  function stopCockpitVideoMirror() {
    if (state.cockpitVideoCallbackId !== null && typeof video.cancelVideoFrameCallback === "function") {
      video.cancelVideoFrameCallback(state.cockpitVideoCallbackId);
    }
    if (state.cockpitAnimationFrameId !== null) cancelAnimationFrame(state.cockpitAnimationFrameId);
    state.cockpitVideoCallbackId = null;
    state.cockpitAnimationFrameId = null;
  }

  let cockpitTimeline = new window.CockpitTime.Timeline();
  function startCockpitVideoMirror() {
    stopCockpitVideoMirror();
    const mirrorFrame = (_, metadata) => {
      state.cockpitVideoCallbackId = null;
      state.cockpitAnimationFrameId = null;
      if (state.cockpitVideoMode !== "live" || !state.h264Active || video.paused || video.ended) return;
      if (video.readyState >= 2 && video.videoWidth && video.videoHeight) {
        const metrics = state.latestMetrics;
        const codecLabel = metrics.codec || (state.mediaMime?.includes("hvc1") || state.mediaMime?.includes("hev1") ? "H.265/HEVC" : "H.264");
        const stamp = cockpitTimeline.at(metadata?.mediaTime * 1000);
        drawCockpitStreamFrame(video, video.videoWidth, video.videoHeight, {
          liveFrame: metadata && {
            ...stamp,
            stream: state.mediaSource, pts: metadata.mediaTime * 1000,
          },
          profile: `${video.videoWidth} × ${video.videoHeight} · ${codecLabel} · 与智能驾驶域同步`,
          sequence: `SEG ${Number(metrics.sequence || 0).toLocaleString()}`,
          capturedAt: stamp.capturedAt ?? (stamp.segmentAt - stamp.remainingMs),
          transport: `WS / ${codecLabel}`,
        });
      }
      if (typeof video.requestVideoFrameCallback === "function") {
        state.cockpitVideoCallbackId = video.requestVideoFrameCallback(mirrorFrame);
      } else {
        state.cockpitAnimationFrameId = requestAnimationFrame(mirrorFrame);
      }
    };
    if (typeof video.requestVideoFrameCallback === "function") {
      state.cockpitVideoCallbackId = video.requestVideoFrameCallback(mirrorFrame);
    } else {
      state.cockpitAnimationFrameId = requestAnimationFrame(mirrorFrame);
    }
  }

  function publishCockpitCanSnapshot(snapshot) {
    if (!snapshot || typeof snapshot !== "object") return;
    state.cockpitCanSnapshot = snapshot;
    if (typeof state.cockpitCanListener === "function") state.cockpitCanListener(snapshot);
  }

  function closeCockpitCan() {
    clearTimeout(state.canReconnectTimer);
    if (state.canSocket) {
      state.canSocket.onclose = null;
      state.canSocket.close();
      state.canSocket = null;
    }
  }

  function connectCockpitCan() {
    closeCockpitCan();
    if (state.currentView !== "cockpit") return;
    const resume = state.cockpitCanSnapshot;
    const query = new URLSearchParams({ stream: "1" });
    if (resume?.stream_id && resume.vehicle_id === state.vehicleId) {
      query.set("stream_id", resume.stream_id);
      query.set("after", String(resume.frame_count));
    }
    const socket = new WebSocket(wsUrl(`/ws/cockpit-can/${encodeURIComponent(state.vehicleId)}?${query}`));
    state.canSocket = socket;
    socket.onmessage = (event) => {
      if (state.canSocket !== socket) return;
      const packet = JSON.parse(event.data);
      if (packet.vehicle_id === state.vehicleId) publishCockpitCanSnapshot(window.CockpitLive.merge(state.cockpitCanSnapshot, packet));
    };
    socket.onclose = () => {
      if (state.canSocket !== socket) return;
      const previous = state.cockpitCanSnapshot || {};
      publishCockpitCanSnapshot({ ...previous, status: "offline", delta: [], missed: 0, restart: false });
      state.canReconnectTimer = setTimeout(connectCockpitCan, 1800);
    };
    socket.onerror = () => socket.close();
  }


  function render(root, hooks) {
    closeCockpitCan();
    stopCockpitVideoMirror();
    stopCockpitPlaybackMirror(true);
    ({ video, toast, wsUrl, formatFrameTime } = hooks);
    state.vehicleId = hooks.vehicleId();
    state.cockpitCanSnapshot = state.cockpitCanListener = state.cockpitFrameListener = null;
    state.latestMetrics = {};
    resetMedia();
    root.classList.add("cockpit-page");
    root.innerHTML = renderCockpitPage();
    setupCockpitUI(root.firstElementChild);
    if (state.currentView === "cockpit") connectCockpitCan();
  }

  function navigate(view) {
    state.currentView = view;
    if (view !== "cockpit") closeCockpitCan();
    else if (!state.canSocket) connectCockpitCan();
  }

  function resetMedia() {
    stopCockpitVideoMirror();
    state.h264Active = false;
    state.mediaSource = null;
    state.cockpitShownAt = 0;
    cockpitTimeline = new window.CockpitTime.Timeline();
  }

  function prepareSegment(item) {
    if (item.kind === 0) cockpitTimeline = new window.CockpitTime.Timeline();
    else {
      item.cockpitTimeline = cockpitTimeline;
      cockpitTimeline.unpack(item);
    }
  }

  function segmentAppended(item, ranges) {
    if (item?.cockpitTimeline === cockpitTimeline) {
      cockpitTimeline.appended(item, ranges.start(ranges.length - 1) * 1000, ranges.end(ranges.length - 1) * 1000);
    }
  }

  function playing(source, mime) {
    state.mediaSource = source;
    state.mediaMime = mime;
    state.h264Active = true;
    startCockpitVideoMirror();
  }

  function jpeg(source, frame, stream) {
    if (state.cockpitVideoMode !== "live") return;
    drawCockpitStreamFrame(source, frame.width, frame.height, {
      liveFrame: { stream, pts: frame.capturedAt, capturedAt: frame.capturedAt, source: "JPEG 逐帧接收" },
      profile: `${frame.width} × ${frame.height} · JPEG Q${frame.quality} · 与智能驾驶域同步`,
      sequence: `SEQ ${frame.sequence.toLocaleString()}`,
      capturedAt: frame.capturedAt,
      transport: "WS / JPEG",
    });
  }

  function updateMetrics(metrics) {
    state.latestMetrics = metrics;
    updateCockpitStreamMetrics(metrics);
  }

  window.VShieldCockpit = {
    render, navigate, updateMetrics, resetMedia, prepareSegment, segmentAppended, playing, jpeg,
    connection: setCockpitStreamConnection,
  };
})();
