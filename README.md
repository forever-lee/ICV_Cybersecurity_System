# V-SHIELD 云端服务

WiFi B 版新增 TX/RX、周期状态查询和手动攻击模拟。烧录、启动和回退步骤见 [B 版操作说明](B_操作说明.md)。板端源码补丁见 [S32K344 WiFi 下行](firmware/s32k344_wifi_downlink/README.md)。

WiFi 暂停/恢复的本地测试与 Jetson 部署见 [WiFi 下行操作说明](WIFI下行_本地操作说明.md)。本版通过 Jetson、有线 S32K、ESP32 透传将命令送到发送脚本，取得脚本 ACK 后才更新页面执行状态。

电脑 A 运行云端服务和 Web 页面；Jetson 统一运行视频、导航、蓝牙、WiFi 和车身域边缘端。WiFi 与蓝牙发送端可按现场连接条件运行在电脑或 Jetson，蓝牙也可由手机发送；这些发送端需要单独启动。Jetson 的完整操作见 [`jetson_edge/README.md`](jetson_edge/README.md)，部署说明见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。

## 代码目录

云端业务代码位于 `backend/`，Jetson 运行代码位于可整体部署的 `jetson_edge/`。两端各自携带 `video/video_stream_protocol.py`，协议版本需保持一致。CANoe 的 Windows 代理及工程文件保留在独立的 `canoe_gateway/`。完整目录见 [`ARCHITECTURE.md`](ARCHITECTURE.md)。

## 云端文件

- `run_cloud.py`：云端启动入口和运行配置。
- `backend/app.py`：FastAPI、WebSocket、视频中继、车辆遥测、导航和座舱图像比对服务。
- `backend/cockpit/cockpit_hmi_comparison.py`：智能座舱 Expected/Actual 图像比对算法。
- `stream_protocol.py`：云端与 Jetson 共用的二进制帧协议。
- `static/`：管理大屏及免口令 VHC-001 只读视频页面。
- `requirements.txt`：云端 Python 依赖。
- `.env.example`：云端环境变量示例。

## 智能座舱实车一键测试

智能座舱域提供三条 `0x330` 开启用例：解锁主动换气、解锁降窗通风和空调自干燥。选择用例并点击“开始测试”后，平台会同步从头启动实车 MP4 与对应功能的 BLF 回放，在动作完成帧自动采集画面，随后执行 Expected/Actual 与 CAN 信号联合判定，只显示 `PASS / FAIL`。

默认从项目相邻目录读取 `实车测试视频`、`测试expected图片`、`实车log` 和 `实车DBC`。部署目录不同可在 `.env` 配置 `COCKPIT_VIDEO_DIR`、`COCKPIT_EXPECTED_IMAGE_DIR`、`CAN_LOG_DIR`、`CAN_DBC_PATH` 与 `CAN_MATRIX_PATH`。这些接口均为只读能力，不向车辆总线注入报文：

```text
GET /api/cockpit/videos
GET /api/cockpit/can-flow/catalog
GET /api/cockpit/can-flow/replay?log_id=<id>&feature_id=<feature>
```

## 电脑 A：启动云端与 Web

默认上传 Token、网页访问口令和两条 cpolar 地址位于 `run_cloud.py` 中；ECS 部署可通过 `VEHICLE_INGEST_TOKEN` 环境变量覆盖默认上传令牌。默认使用公网模式，电脑 A 可直接启动：

```powershell
D:\Anconda\envs\TM\python.exe run_cloud.py
```

同一局域网直连时，编辑 `run_cloud.py` 顶部的两个变量，将 `CLOUD_NETWORK_MODE = "lan"`，并将 `CLOUD_LAN_IP` 填成笔记本在 Jetson 所在局域网的 IPv4 地址；然后仍直接运行 `python run_cloud.py`。Jetson 的 `start_edge.py` 顶部也要填写相同的模式和 IP。

局域网模式的数据与网页地址为 `http://<笔记本局域网IPv4>:8001`，视频上传和播放地址为 `ws://<笔记本局域网IPv4>:8002`。公网模式将两处的 `CLOUD_NETWORK_MODE` 设为 `"public"`，继续使用 cpolar。笔记本 IP 不写入默认值；局域网模式未填写时会直接报错。

部署到阿里云 ECS 时，在 ECS 的 `run_cloud.py` 和 Jetson 的 `start_edge.py` 中都设置 `CLOUD_NETWORK_MODE = "ecs"`、`CLOUD_ECS_PUBLIC_IP = "<实例公网IPv4>"`，分别运行后端和边缘端。浏览器、Jetson 和远端 CANoe 均通过公网 443 访问 `https://<实例公网IPv4>`，视频使用 `wss://<实例公网IPv4>`；Nginx 在本机转发至 8001/8002。三端可以沿用相同的源码默认上传令牌，也可通过 `VEHICLE_INGEST_TOKEN` 统一更换。后端启动前必须将该公网 IP 的可信证书和私钥放在后端目录 `.tls/fullchain.pem`、`.tls/privkey.pem`。实例停机后公网 IP 可能变化，重新启动时要核对并同步更新两处代码与证书。部署和旧端口迁移步骤见 [`阿里云ECS_Web部署指南.md`](阿里云ECS_Web部署指南.md)。

其他配置位于 [`run_cloud.py`](run_cloud.py) 顶部：

- `PUBLIC_DATA_URL`、`PUBLIC_VIDEO_WS_URL`：cpolar 映射后的公网地址；
- `INGEST_TOKEN`：Jetson 上传数据使用的 Token；ECS 模式可由环境变量 `VEHICLE_INGEST_TOKEN` 覆盖，必须与 Jetson 和远端 CANoe 代理一致；
- `DASHBOARD_ACCESS_TOKEN`：管理大屏访问口令；
- `HOST`、`PORT`、`VIDEO_PORT`：云端监听地址、数据端口和视频端口。

同一个云端进程同时监听数据端口 `8001` 和视频端口 `8002`，共享车辆状态与视频缓冲。

确认电脑 A 本机健康检查正常：

```powershell
curl.exe http://127.0.0.1:8001/healthz
```

cpolar 的 `icvsec` 隧道映射 `127.0.0.1:8001`，`video` 隧道映射
`127.0.0.1:8002`。数据端口提供管理页面、蓝牙、车身、WiFi、导航、
指标和短时视频凭证；视频端口只提供视频上传与播放 WebSocket。

- 管理大屏：`https://icvseclxy.vip.cpolar.cn/`
- 视频上传与播放：`wss://icvsecvideo.vip.cpolar.cn`
- 免口令只读视频页面：`https://icvseclxy.vip.cpolar.cn/public/live/VHC-001`

网页先从数据域领取 60 秒有效的视频连接凭证，再连接视频域播放。

## Jetson：启动统一边缘端

K3/S32K344 程序烧录到 Flash 后，只需给板子上电，不需要每次打开 S32DS。Jetson 端执行：

```bash
cd ~/Desktop/body_1/ICV_Cybersecurity_System/jetson_edge
python3 start_edge.py
```

Jetson 不启动 `run_cloud.py`，也不在 Jetson 打开 Web 页面；Jetson 只需手动运行 `start_edge.py`。它会统一拉起并监管 `WiFi_Module.py`、`bluetooth_edge_agent.py`、`body_edge_agent.py`、GPS 和两路摄像头上传进程，不需要再单独启动这些子进程。

### 单车双摄像头

Jetson 默认车辆编号为 `VHC-001`。摄像头 `camera-001` 使用
`rtsp://192.168.4.88:8554/main`，`camera-002` 使用
`rtsp://192.168.4.86:8554/main`。两路视频分别上传并在网页中并排显示。
摄像头暂时不可达时，只跳过对应视频上传进程，车身、WiFi、蓝牙和导航仍按同一辆车运行。
可通过 `CAMERA_1_RTSP_URL`、`CAMERA_2_RTSP_URL` 覆盖地址，
或通过 `CAMERA_1_ENABLED=0`、`CAMERA_2_ENABLED=0` 单独关闭。

`start_edge.py` 集中配置的公网默认地址为：

```text
CLOUD_HTTP_URL=https://icvseclxy.vip.cpolar.cn
CLOUD_WS_URL=wss://icvsecvideo.vip.cpolar.cn
VEHICLE_INGEST_TOKEN=vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0
```

所有子进程统一继承 `start_edge.py` 顶部代码变量生成的地址。局域网模式将 `CLOUD_NETWORK_MODE = "lan"`，`CLOUD_LAN_IP` 设为笔记本的实际 IPv4 地址；公网模式将 `CLOUD_NETWORK_MODE = "public"`。两种模式都直接运行 `python3 start_edge.py`。以后公网域名或 Token 变化时，修改 [`jetson_edge/start_edge.py`](jetson_edge/start_edge.py) 顶部的 `DEFAULT_CLOUD_HTTP_URL`、`DEFAULT_CLOUD_WS_URL` 和 `DEFAULT_VEHICLE_INGEST_TOKEN`。

## 当前数据链路

```text
摄像头 1（192.168.4.88）/ 摄像头 2（192.168.4.86）RTSP/H.265
  → FFmpeg 零转码 fMP4
  → WebSocket 上传
  → 云端短缓冲
  → 浏览器 MediaSource 播放

智能座舱测试页面
  → 复用当前车辆浏览器视频画面或上传 Actual 图片
  → POST /api/vehicles/{vehicle_id}/cockpit/compare
  → 电脑 A 执行 Expected/Actual 图像比对
  → 返回相似度、MS-SSIM、差异区域和 PASS/FAIL

Jetson GNSS /dev/ttyTHS1
  → navigation_live.json
  → 视频遥测 WebSocket
  → 云端车辆状态
  → 网页地图、速度、轨迹

BMS 报文产生端（电脑 A 或电脑 B，连接 S32K344_WIFI）
  → WiFi / UDP 报文
  → ESP32 热点 192.168.3.1
  → UART
  → S32K344 以太网 192.168.4.201
  → 网线 / UDP
  → 交换机
  → Jetson eno1（192.168.4.100）监听 UDP 6001
  → WiFi_Module.py（由 start_edge.py 自动启动和监管）
  → HTTP POST /api/vehicles/{vehicle_id}/wifi
  → cpolar 公网映射 / 电脑 A 云端 8001
  → WiFi 充电状态、报文历史与 IDS 告警页面

电脑 A 的笔记本运行 bluetooth_sender/ble_s32_sender.py
  → BLE 写入 nRF52840
  → UART 转交蓝牙板（192.168.4.20）
  → 以太网 UDP 5000
  → Jetson bluetooth_edge_agent.py（由 start_edge.py 监管）
  → HTTP POST /api/vehicles/{vehicle_id}/bluetooth
  → 蓝牙正常/异常报文页面

蓝牙网页启停命令经云端 → Jetson → UDP 5001 → S32K344 → UART → nRF52840
→ BLE Notify 到发送进程；执行后 ACK 沿 BLE Write → UDP 5000 → Jetson
返回云端。发送进程不直接访问云端。也可在 CMD 输入 `on`/`off` 仅控制本机；
该本机操作不充当网页命令 ACK。蓝牙端到端延迟须在四时间戳硬件同步成功后
才显示估算值；否则仍显示“待时间同步”。详见
[`bluetooth_sender/README.md`](bluetooth_sender/README.md)。

车身板（192.168.4.31）UDP 7100
  → Jetson body_edge_agent.py
  → HTTP/HTTPS 上传
  → 电脑 A backend/app.py
  → 车身域 Web 页面

车身操作联调按钮
  → 云端命令队列（pending / executing）
  → Jetson HTTP 轮询并通过 UDP 7101 下发
  → S32K344 发送 0x351 / 0x352 / 0x353 真实 CAN 报文
  → CAN0 回读后经 UDP 7100、Jetson、云端确认
  → Web 仅在真实回读成功后改变画面
  → 事件期间屏蔽其他周期门锁/灯光动作，只呈现本次事件
  → 事件保持约 5 秒后恢复原周期演示

车身 CANoe 状态篡改闭环（隔离实验台架）
  → Web 创建唯一的左前门篡改命令
  → CANoe 电脑 Python 代理经 COM 启动 Measurement 并触发 CAPL
  → CAPL 在每 10 个 0x351 中随机将第 5 或第 6 帧替换为 Door_FL=1
  → K3 CAN0 真实接收 CAN ID、DLC、Payload，并通过 UDP 7100 上传
  → Jetson 优先透传 K3 原始帧，云端只在真实回传后判定 detected
  → Web 将异常 0x351、Byte 0 和冲突原因标红；5 秒后 CAPL 自动恢复

CANoe 首次使用时需要按 [`canoe_gateway/README.md`](canoe_gateway/README.md)
创建并保存一次配置工程。之后只需运行 `run_cloud.py`；点击网页攻击按钮时，
后端会自动后台启动 CANoe 代理，代理自动打开配置并开始 Measurement，无需单独
运行代理终端或手动点击 CANoe。K3 工程需要重新
Clean/Build/Debug 烧录；Jetson 需要更新 `body_protocol.py` 与
`body_edge_agent.py`。旧版 16/25/32/40 字节 K3 报文仍可解析，新版 54 字节
报文会额外携带 CAN0 本次真实收到的 CAN ID、DLC 和 8 字节 Payload。

电脑 A 页面控制
  → 云端建立 queued 命令
  → Jetson HTTP 轮询并通过 UDP 7101 下发（2 秒重试，最多 3 次）
  → S32K344 按序列号幂等执行启动/停止
  → S32K344 通过 UDP 7100 回传序列号、动作、结果和真实发送状态
  → 云端严格匹配后才标记 applied；10 秒未确认则显示超时
```

网页不再读取访问者手机定位，仅显示 Jetson 上传的 GNSS/CAN 数据。

`192.168.4.x` 是板端设备、摄像头、交换机和 Jetson `eno1` 所在的固定有线网段：

| 设备 | 固定地址 | 用途 |
| --- | --- | --- |
| Jetson `eno1` | `192.168.4.100/24` | 接收摄像头 RTSP、车身/蓝牙/WiFi UDP 数据 |
| 车身板 | `192.168.4.31` | 车身状态 UDP 7100、控制与对时 UDP 7101 |
| WiFi 板 | `192.168.4.201` | 向 Jetson UDP 6001 转发充电报文 |
| 蓝牙板 | `192.168.4.20` | 向 Jetson UDP 5000 转发蓝牙报文 |
| 摄像头 1 | `192.168.4.88` | camera-001 RTSP 视频流 |
| 摄像头 2 | `192.168.4.86` | camera-002 RTSP 视频流 |

WiFi 链路中的 `192.168.3.x` 仅用于 BMS 报文产生端与 ESP32 热点之间的无线连接。Jetson 收到有线侧 UDP 报文后，再通过可访问电脑 A 或互联网的网络接口上传到云端。

## 核心接口

- `GET /healthz`：进程健康状态。
- `GET /readyz`：服务就绪状态。
- `GET /api/vehicles`：车辆列表。
- `GET /api/vehicles/{vehicle_id}/metrics`：车辆指标与导航数据。
- `WS /ws/ingest-fmp4/{vehicle_id}?camera_id=camera-001|camera-002`：Jetson fMP4 上传入口。
- `WS /ws/live-fmp4/{vehicle_id}?camera_id=camera-001|camera-002`：鉴权浏览器视频入口。
- `WS /ws/public/live-fmp4/VHC-001`：VHC-001 公开只读视频入口。
- `WS /ws/metrics/{vehicle_id}?camera_id=camera-001|camera-002`：网页指标入口。
- `POST /api/vehicles/{vehicle_id}/bluetooth`：BLE 遥测接收接口。
- `POST /api/vehicles/{vehicle_id}/bluetooth/timing`：已停用，发送端不通过 HTTP 直传时间。
- `POST /api/vehicles/{vehicle_id}/bluetooth/control`：网页提交蓝牙发送启停命令。
- `/api/vehicles/{vehicle_id}/bluetooth/control/{next,ack}`：Jetson 轮询硬件命令并上报发送端真实 ACK。
- `POST /api/vehicles/{vehicle_id}/wifi`：WiFi 遥测接收接口。
- `POST /api/vehicles/{vehicle_id}/navigation`：独立导航数据接收接口。
- `POST /api/vehicles/{vehicle_id}/domains/body`：车身域状态上传接口。
- `POST /api/vehicles/{vehicle_id}/body/event`：提交真实车身控制命令；等待 K3 CAN0 回读成功后更新页面。
- `POST /api/vehicles/{vehicle_id}/body/canoe-attack`：创建固定的左前门 CANoe 篡改命令。
- `/api/vehicles/{vehicle_id}/body/canoe-attack/{next,ack}`：CANoe 代理领取命令并上报注入状态；使用现有 ingest token。
- `POST /api/vehicles/{vehicle_id}/domains/body/control`：Jetson 轮询车身域启停控制。
- `POST /api/vehicles/{vehicle_id}/body/transmission`：网页设置车身域上传状态。
- `GET /api/vehicles/{vehicle_id}/body/history`：查询云端内存中最近 80 条车身域报文，服务重启后清空。
- `GET /api/cockpit/comparison/status`：座舱图像比对算法状态。
- `POST /api/vehicles/{vehicle_id}/cockpit/compare`：座舱 Expected/Actual 图像比对。

## 智能座舱图像比对

座舱页面复用现有 Jetson 摄像头视频链路，不需要额外启动座舱边缘进程。浏览器可以采集当前中控画面，也可以上传不超过 4 MB 的 JPEG、PNG 或 WebP 图片，然后由电脑 A 上的 `backend/cockpit/cockpit_hmi_comparison.py` 与本地参考图库进行比对。

云端需要安装 OpenCV 与 NumPy：

```powershell
python -m pip install -r requirements.txt
```

如需从其他位置加载算法文件，可以设置 `HMI_COMPARISON_PATH`；最大图片大小由 `MAX_COMPARISON_IMAGE_BYTES` 控制。图像算法加载失败时 `/readyz` 返回 `degraded`，其他车辆域仍继续服务。

## 安全说明

管理大屏继续使用独立访问口令；车端上传使用 `VEHICLE_INGEST_TOKEN`。公开视频页面只开放 VHC-001 视频，不开放车辆定位、指标或控制接口。

## WiFi 充电报文演示

这一套演示把 WiFi 发送端模拟的 BMS 充电报文，经 ESP32、S32K344 和 Jetson 转发到云端页面。推荐运行 TCP 版 `wifi_sender/bms_wifi_sender.py`；旧版 UDP 脚本只用于旧设备回退。WiFi 接收器位于 [`jetson_edge/wifi/WiFi_Module.py`](jetson_edge/wifi/WiFi_Module.py)，报文产生器位于 [`wifi_sender/`](wifi_sender/README.md)：TCP 版为 `bms_wifi_sender.py`，旧版 UDP 为 `bms_wifi_udp_sender.py`。

### 设备职责

| 设备 | 需要运行的文件 | 作用 |
| --- | --- | --- |
| 电脑 A（后端） | `run_cloud.py` | 接收 Jetson 转发的 HTTP 报文并显示网页 |
| 电脑 B 或 Jetson（BMS 模拟端） | `wifi_sender/bms_wifi_sender.py`（TCP） | 连接 ESP32 热点，持续发送正常/异常充电报文 |
| ESP32 + S32K344 | 已烧录的板端固件 | ESP32 接收 WiFi UDP；S32K344 通过以太网转发 UDP |
| Jetson | `jetson_edge/start_edge.py` | 唯一手动启动入口；自动以子进程运行 `WiFi_Module.py` 等全部边缘组件 |
| 交换机 | 无需运行程序 | 连接板端设备、摄像头和 Jetson `eno1`；电脑 A 可选接入 |

### 推荐网络拓扑

```text
电脑 B（连接 S32K344_WIFI 热点）
  → ESP32 192.168.3.1:8080
  → S32K344
  → 交换机 / 192.168.4.x
  → Jetson eno1（192.168.4.100，UDP 6001）

Jetson WiFi（例：192.168.2.207）
  → 电脑 A WiFi（例：192.168.2.136，HTTP 8001）
  → 浏览器页面
```

Jetson 必须同时具备两条网络：`eno1` 固定为 `192.168.4.100/24`，用于接收板端 UDP 和摄像头 RTSP；另一条可联网接口用于把数据上传给电脑 A。局域网直连时，Jetson 需要访问电脑 A 的 `8001`（数据）和 `8002`（视频）端口；公网方式访问上面两条 cpolar 隧道。

### 启动顺序

1. **电脑 A：启动后端。** 进入仓库根目录，使用已经安装依赖的 Python 环境运行：

   ```powershell
   python run_cloud.py
   ```

   后端默认监听 `0.0.0.0:8001`（数据）和 `0.0.0.0:8002`（视频）。浏览器可打开 `http://127.0.0.1:8001`。若 Jetson 通过局域网直连，需要允许它访问 TCP 8001 和 8002，例如：

   ```powershell
   New-NetFirewallRule -DisplayName "Jetson Cloud 8001-8002" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8001,8002 -RemoteAddress 192.168.2.207
   ```

2. **Jetson：启动统一边缘端。** 确认 `eno1` 已配置为 `192.168.4.100/24`。局域网模式先在 `start_edge.py` 顶部写入与笔记本相同的模式和 IP；公网模式把模式设为 `"public"`。程序会先 Ping 两路摄像头、车身板、WiFi 板和蓝牙板并打印结果，随后自动启动 `WiFi_Module.py` 等所有子进程：

   ```bash
   cd jetson_edge
   python3 start_edge.py
   ```

   `start_edge.py` 会打印每个设备的 `[PING OK]` 或 `[PING FAIL]`，再显示统一启动的组件列表。WiFi 子进程日志位于 `jetson_edge/logs/wifi.log`；成功转发时该日志会记录 `CLOUD : accepted`。

3. **电脑 B 或 Jetson：启动 TCP BMS 报文产生器。** 发送设备先连接 `S32K344_WIFI` 热点，再进入仓库根目录运行：

   ```powershell
   python -m wifi_sender.bms_wifi_sender
   ```

   TCP 发送端的连接和运行参数见 [`wifi_sender/README.md`](wifi_sender/README.md)。`Ctrl+C` 可停止。

#### 使用 cpolar 公网映射

- 数据：`https://icvseclxy.vip.cpolar.cn` → 电脑 A `127.0.0.1:8001`；
- 视频：`wss://icvsecvideo.vip.cpolar.cn` → 电脑 A `127.0.0.1:8002`。

Jetson 的车身、蓝牙、WiFi 和导航经数据域上传，两路摄像头经视频域上传。
浏览器在数据域打开管理页面，播放连接走视频域。两条隧道必须同时在线。
Jetson `eno1` 仍固定为 `192.168.4.100/24`，与板端和摄像头互通。

### 排查顺序

1. Jetson 窗口没有报文：先查看 `start_edge.py` 启动时的 Ping 结果，再检查 `eno1=192.168.4.100/24` 和对应板端地址。
2. Jetson 显示 `Cloud forwarding failed`：先在 Jetson 执行 `curl -i http://电脑A_IP:8001/healthz`，再检查电脑 A 后端和防火墙。
3. Jetson 显示 `CLOUD : accepted`、页面仍无变化：刷新电脑 A 的网页，确认浏览器打开的是本机 `8001` 服务。
