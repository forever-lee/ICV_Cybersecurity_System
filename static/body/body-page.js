(() => {
  "use strict";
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

  window.VShieldBodyPage = { render: renderBodyPage };
})();
