# CANoe 车身域篡改攻击代理

## 0x211 单次台架篡改

当前左侧攻击模块每次点击只让 CANoe 输出两帧：先输出 BLF 中一帧原始 0x211
作为基线，再在约 20 ms 后输出一帧随机改变 Byte 1～3 中有明确信号定义的某一位。
网页根据实际变化的位，把对应的中文功能名称和改变的报文字节一起标红。
两帧都必须由 S32K344 CAN1 接收，经 Jetson 上传云端，网页才会标红真实变化的字节。
这是隔离台架演示；该示例未重算 0x211 的校验字节，不用于实车控制或 ECU 接受性判断。
`BodyAttack.can` 更新后须在 CANoe 中重新编译 CAPL 并保存配置；旧的 `BodyAttack.cbf`
不会自动包含新逻辑。板端需先应用 `firmware/body_can_inspector/attack_211.patch`，
再应用 `firmware/body_can_inspector/attack_can1.patch`
并重新烧录，Jetson 需更新 `body_edge_agent.py`，云端需更新 `server.py` 与 `static/app.js`。

## 实车报文解析面板

车身域页面的“实车报文解析”与攻击面板并排展示。上传 BLF 可统计
`0x1D1`、`0x228` 的报文数量、实测周期、DLC、CAN 类型、方向、最新数据，
并按 VCU-ESP 通信矩阵显示各信号的原始值、物理值和状态含义。
通信矩阵未明确字节序，目前按 Intel 小端、LSB0 位序解析，接实车后需对照 CANoe 数据库验证。
实时模式从 S32K344 CAN0 接收的两种报文获取数据，经 Jetson 独立上传到
`/body/edge-monitor`；不会读 CANoe Trace，也不会写入原有车身状态或攻击记录。
台架测试时 CANoe 代替域控发送两种报文；上车后由域控发送，Web/Jetson
链路无需切换。板端须烧录包含专用报文转发标记的新版固件，Jetson 须更新
`body_protocol.py`、`body_edge_agent.py`，云端须更新 `server.py` 和
`body_blf_monitor.py`。BLF 上传功能仍需 `python-can`。

当前工程的 CAN IG 虽设有 0x1D1/0x228、10 ms 周期，但两帧配置在 CANoe CAN1。
若唯一的 VN5640 DB9 只接 K3 CAN1，这两帧不会进入 K3 CAN0，实时解析计数将保持 0。
要同时演示两个独立模块，须用第二路独立的 Vector CAN 通道接 K3 CAN0，
并把 IG 两帧配置到该通道；原有 CAN1 保留给攻击模块。仅测试实时报文解析时，
可在台架断开其他 CAN0 来源后临时把 DB9 改接 K3 CAN0，攻击模块此时不能同时验证。

两个 ID 旁边显示毫秒耗时。上传 BLF 时显示本次文件上传、解析到网页展示的耗时；
历史文件无法还原当时的实车到网页延时。实时模式在板端已烧录
`inspector_capture_timestamp.patch` 且时钟同步时，估算从 CAN0 检测到网页展示的
耗时；否则页面明确显示从 Jetson 收到 UDP 到网页展示的耗时。

本目录实现 Web 到真实 CAN 总线的实验台架闭环。请勿连接实车或道路运行网络。

## 一次性配置 CANoe

1. 直接打开本目录的 `canoe_attack.cfg`。数据库和 CAPL 源文件使用同目录的
   `BodyAttack.dbc`、`BodyAttack.can`；配置中仍有旧电脑保存的
   `BodyAttack.cbf` 绝对路径。换电脑后确认 CAPL 引用指向新目录，重新编译
   `BodyAttack.can` 并保存配置，不要直接依赖复制来的旧 `.cbf`。
2. 在新电脑上首次运行时，将 **CAN1** 映射到连接 K3 CAN1 的 Vector VN5640
   实际通道，并把波特率设置为 **500 kbit/s**。只启用 CAN1；CAN2、LIN、
   FlexRay、Ethernet 和 Ath 通道均不启用。
3. 在 Simulation Setup 中加入 `BodyAttack.can`。
4. 创建命名空间 `VShield` 及两个整数系统变量：
   - `AttackRequest`：默认值 `0`。
   - `AttackState`：默认值 `0`。
5. 确认实验台架由 CANoe 单独发送 `0x211`，避免其他节点同时发送同 ID。

CAPL 平时保持静默。收到攻击序号后只发送一帧基线和一帧随机单字节篡改帧，随后结束本次请求。

## 手动启动 CANoe 和代理

先由操作人员打开本目录的 `canoe_attack.cfg`，编译 CAPL，并启动 Measurement。
然后在同一台电脑上运行代理。代理只连接已打开、工程路径相同且正在测量的 CANoe；
不会主动切换工程或启动 Measurement。网页按钮只向在线代理提交一次命令；
代理不在线时网页会给出提示。关闭 CANoe 或停止 Measurement 后，代理退出。

`run_cloud.py` 中保留 `CANOE_ENABLED` 功能开关。同机或分机部署都需要手动运行
代理，云端不会随网页点击自动启动代理。代理可直接运行 Python，也可运行
`start_canoe_agent.cmd`。两种方式都使用 `canoe_attack_agent.py` 顶部的默认值；
已设置的同名环境变量优先，`.cmd` 的第一个参数可覆盖云端地址。

## 换电脑后的首次检查

1. 安装 CANoe、Vector 驱动和 Python 依赖：
   `python -m pip install -r canoe_gateway\requirements.txt`。
2. USB 连接 VN5640，CAN-H、CAN-L、GND 接入 K3 的 CAN1 总线。
3. 打开 `canoe_attack.cfg`，在 Channel Mapping 中仅启用 CAN1，并映射到实际
   VN5640 通道；确认 CAN1 为 500 kbit/s。
4. 编译 ECU1/CAPL，必须显示 0 errors；手动启动 Measurement。
5. 启动 `run_cloud.py`，并在连接 CANoe 的电脑上启动代理；确认网页显示
   “CANoe 代理在线”后点击攻击按钮。若失败，查看代理控制台。

若网页一直显示“等待 CANoe 代理”，检查代理窗口、CANoe 工程路径、Measurement
状态以及云端连通性。若代理在线但点击后没有两帧 `0x211 Tx`，检查 CAPL 编译结果、系统变量
`VShield::AttackRequest/AttackState` 和代理日志。

## 手动启动代理的命令

在安装 CANoe 的 Windows 电脑中，先在代理脚本顶部检查 `CLOUD_HTTP_URL`、
`VEHICLE_ID`、`VEHICLE_INGEST_TOKEN` 和 `CANOE_CONFIG_PATH`。默认云端地址为
ECS HTTPS 443，配置文件默认读取脚本同目录的 `canoe_attack.cfg`。云端更换令牌时，
这里也要改成相同值。然后从项目根目录执行：

```powershell
python -m pip install -r canoe_gateway\requirements.txt
python canoe_gateway\canoe_attack_agent.py
```

也可进入 `canoe_gateway` 目录，使用 `.cmd` 一键运行：

```powershell
cd canoe_gateway
.\start_canoe_agent.cmd
# 仅本次覆盖云端地址时：.\start_canoe_agent.cmd "https://当前的ECS公网IP"
```

云端与 CANoe 同机时，可把脚本顶部地址改成 `http://127.0.0.1:8001`，
或给 `.cmd` 传入该地址；分机部署时使用云端 HTTPS 443 地址。

CANoe 与 `run_cloud.py` 分别运行在两台电脑时，代理必须在接有 VN5640 的
CANoe 电脑上启动。只有板端/Jetson 回传两帧 0x211 后，网页才会显示对比结果。
手动启动的代理日志直接显示在当前窗口。
