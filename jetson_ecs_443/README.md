# Jetson ECS 443 独立部署

从任意目录执行以下命令。两个发送端均默认关闭，可以只指定其中一个开关。

```bash
python3 /home/nvidia/Code/jetson_ecs_443/start_edge.py --wifi-sender --ble-sender
```

Wi-Fi 使用同级的 `wifi_sender/bms_wifi_sender.py`，默认在接口 `wlP7p1s0` 上连接 `S32K344_WIFI`，可通过 `--wifi-interface` 和 `--wifi-ssid` 更改。已有连接直接复用，否则由 NetworkManager 连接。请预先保存热点凭据，或在本次启动环境中设置 `EDGE_WIFI_PASSWORD`。运行账号需要有管理该无线接口的权限。

BLE 使用同级的 `ble_sender/ble_s32_sender.py`，可通过 `BLE_SENDER_PYTHON` 指向已经能单独运行该脚本并安装 bleak 的 Python。启动器支持 Python 3.6；仓库中的外部 BLE 脚本使用 Python 3.7 起提供的 asyncio API，若主程序运行在 3.6，请给 BLE 单独指定兼容的解释器。

发送端的输出分别在本目录的 `logs/wifi_sender.log` 和 `logs/ble_sender.log`。可选发送端失败后其余组件继续运行；停止启动器时会一并停止本次启动的发送进程。

# Jetson 边缘端代码

该目录是从 Jetson Orin NX Super 实际运行环境整理出的最小可运行包，只包含：

- 四路 H.265 摄像头采流与云端上传；
- Jetson UART GNSS 定位与车速采集；
- WiFi 充电遥测转发；
- S32K344 蓝牙域 UDP 遥测转发；
- S32K344 车身域 UDP 状态、控制与时间同步；
- fMP4/WebSocket 协议；
- 一个统一的进程管理入口。

## 文件

- `start_edge.py`：唯一推荐入口，同时监管车身域、蓝牙域、WiFi、GPS、camera-001 至 camera-004。
- `body/body_edge_agent.py`：接收 S32K344 UDP/串口数据、对时、控制和云端上传。
- `body/body_protocol.py`：车身域二进制协议编解码。
- `wifi/WiFi_Module.py`：WiFi 充电遥测接收和云端转发。
- `bluetooth/bluetooth_edge_agent.py`：监听 S32K344 的 UDP 5000 报文，校验、去重并可靠上传云端。
- `bluetooth_control_protocol.py`：蓝牙网页启停帧与 ACK 的 CRC 协议。
- `bluetooth/bluetooth_time_sync.py`：蓝牙四时间戳对时协议和短时单调时钟映射。
- `video/run_vehicle_jetson.py`：单路摄像头环境检查与参数组装。
- `video/h264_vehicle_agent.py`：RTSP/fMP4 采流上传实现（同时支持 H.264/H.265）。
- `video/video_stream_protocol.py`：边缘端与云端二进制协议。
- `navigation/navigation_gps.py`：读取 `/dev/ttyTHS1` NMEA 并更新定位 JSON。
- `navigation/navigation_uploader.py`：独立上传定位 JSON；没有可用摄像头时地图仍可接收车辆位置。
- `requirements_jetson.txt`：Python 依赖。

`logs/`、`*.pid`、`navigation_live.json` 均为运行时自动生成，不属于源码。

## 默认设备配置

| 设备 | 固定地址 | 端口/用途 |
|---|---|---|
| Jetson 有线网口（按 `192.168.4.100` 自动识别） | `192.168.4.100/24` | 板端和摄像头有线网络 |
| 车身板 | `192.168.4.31` | UDP 7100；控制/对时 UDP 7101 |
| WiFi 板 | `192.168.4.201` | 向 Jetson UDP 6001 转发报文 |
| 蓝牙板 | `192.168.4.20` | 向 Jetson UDP 5000 转发报文 |
| 摄像头 1 / camera-001 | `192.168.4.88` | `rtsp://192.168.4.88:8554/main` |
| 摄像头 2 / camera-002 | `192.168.4.86` | `rtsp://192.168.4.86:8554/main` |
| 摄像头 3 / camera-003 | `192.168.4.87` | `rtsp://192.168.4.87:8554/main` |
| 摄像头 4 / camera-004 | `192.168.4.89` | `rtsp://192.168.4.89:8554/main` |

GPS 默认使用 `/dev/ttyTHS1`，波特率 `38400`。四路摄像头共享同一块 Jetson 的 GPS 数据。

Jetson 的有线网口地址为 `192.168.4.100/24`，网卡名由代码按地址自动识别；当前机器显示为 `enP1p1s0`。`start_edge.py` 启动时会先 Ping 上表中的四路摄像头、车身板、WiFi 板和蓝牙板，并逐项打印 `[PING OK]` 或 `[PING FAIL]`。设备暂时不可达不会阻止其他组件启动。如需指定网卡，可设置 `BODY_NETWORK_INTERFACE`。

当前 Jetson 的三张业务网卡分工：

| 网卡 | 当前地址 | 用途 |
|---|---|---|
| `enP1p1s0` | `192.168.4.100/24` | 接交换机，访问车身板、摄像头等 `192.168.4.0/24` 设备 |
| `enP8p1s0` | `192.168.1.105/24` | 接路由器，作为到 ECS 公网 IP 的默认出口 |
| `wlP7p1s0` | 当前 `192.168.1.187/24` | 以后接 ESP32 热点，供 WiFi 域通信 |

截图中的默认路由优先走 `enP8p1s0`（metric 100），当前 WiFi 路由 metric 600。切换到 ESP32 热点后，应使**该 WiFi 连接**不安装默认路由，避免断开 Jetson 到 ECS 的上传链路；在 NetworkManager 中可对 ESP32 的连接配置执行 `nmcli connection modify "<ESP32连接名>" ipv4.never-default yes ipv6.never-default yes`，然后重新连接并用 `ip route` 核对默认路由仍为 `enP8p1s0`。ESP32 热点网段也应与交换机的 `192.168.4.0/24` 不同，避免路由冲突。Jetson 通过公网 443 主动连接云端，ECS 安全组无需维护 Jetson 的动态公网出口 IP。

车身域状态报文使用 UDP 7100，控制和对时使用 UDP 7101。
网页车身联调命令也经 UDP 7101 下发；K3 在 CAN0 回读后，通过 UDP 7100
返回带命令序号的确认状态。更新该功能时，需将新版 `body/body_protocol.py` 和
`body/body_edge_agent.py` 一并复制到 Jetson，并重新启动 `start_edge.py`。

## 安装和运行

```bash
cd ~/Code/jetson_edge
python3 -m pip install --user -r requirements_jetson.txt
python3 start_edge.py
```

Jetson 只需手动运行上述 `start_edge.py`。它会自动以子进程启动并监管 `wifi/WiFi_Module.py`、`bluetooth/bluetooth_edge_agent.py`、`body/body_edge_agent.py`、`navigation/navigation_gps.py`、`navigation/navigation_uploader.py` 和四路摄像头上传进程；不要再分别启动这些脚本。导航上传独立于摄像头上传器，因此设置 `EDGE_VEHICLE_ID` 后，即使所有摄像头均禁用或不可达，GPS 位置仍会上传云端。

串口 GNSS 暂时不可用时，可显式启用公网 IP 粗略定位。该功能默认关闭；启用后，NMEA 数据超过 15 秒未更新才会使用 IP 定位，默认每 10 分钟刷新一次 GeoIP、每 5 秒向云端续传一次粗略位置，NMEA 恢复后自动切回：

```bash
export NAVIGATION_IP_FALLBACK_ENABLED=1
export NAVIGATION_IP_GEO_URL=https://ipinfo.io/json
export NAVIGATION_IP_FALLBACK_AFTER_SECONDS=15
export NAVIGATION_IP_GEO_REFRESH_SECONDS=600
export NAVIGATION_IP_FALLBACK_UPLOAD_SECONDS=5
export NAVIGATION_IP_GEO_ACCURACY_M=50000
# 正式使用建议设置；未鉴权接口可能限流：
export IPINFO_TOKEN=your-ipinfo-token
```

IP定位仅代表 Jetson 公网出口的大致区域，日志和网页数据源会标记为 `EDGE-IP-GEO`，不得作为车辆精确位置使用。

后台运行：

```bash
nohup python3 start_edge.py > edge_supervisor.log 2>&1 &
```

日志保存在 `logs/`。导航采集和上传日志分别为 `logs/gps.log` 与 `logs/navigation_uploader.log`。正常停止统一进程时，车身、蓝牙、WiFi、GPS、导航上传器、两个摄像头上传进程和 FFmpeg 子进程会一起退出。

## 源码默认配置与修改位置

默认公网模式可直接运行 `python3 start_edge.py`。云端地址和上传 Token 统一在 `start_edge.py` 顶部配置，公网默认值为：

```text
CLOUD_HTTP_URL=https://icvseclxy.vip.cpolar.cn
CLOUD_WS_URL=wss://icvsecvideo.vip.cpolar.cn
VEHICLE_INGEST_TOKEN=vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0
```

车身、蓝牙、WiFi、GPS 和摄像头子进程都会继承 `start_edge.py` 顶部代码变量生成的地址。局域网直连时，在笔记本的 `run_cloud.py` 和 Jetson 的 `start_edge.py` 中分别写入：

```python
CLOUD_NETWORK_MODE = "lan"
CLOUD_LAN_IP = "192.168.1.10"  # 示例；改成笔记本的实际局域网 IPv4
```

两台设备写入相同的 IP 后，仍直接运行 `python run_cloud.py` 和 `python3 start_edge.py`。数据上传使用 `http://<笔记本局域网IPv4>:8001`，四路视频上传使用 `ws://<笔记本局域网IPv4>:8002`。`CLOUD_LAN_IP` 不设默认值，IP 变化后须在两台设备上同步修改。将 `CLOUD_NETWORK_MODE` 设为 `"public"` 时继续使用两条 cpolar 隧道：Jetson 连接原有的 HTTPS/WSS 域名（公网 URL 不附加端口），由 cpolar 分别转发到本机 `127.0.0.1:8001` 和 `127.0.0.1:8002`。以后 cpolar 域名或 Token 变化时，修改 `start_edge.py` 顶部的 `DEFAULT_CLOUD_HTTP_URL`、`DEFAULT_CLOUD_WS_URL` 和 `DEFAULT_VEHICLE_INGEST_TOKEN`。

阿里云 ECS 模式在 ECS 的 `run_cloud.py` 和 Jetson 的 `start_edge.py` 中都设置 `CLOUD_NETWORK_MODE = "ecs"`、`CLOUD_ECS_PUBLIC_IP = "<实例公网IPv4>"`。浏览器和 Jetson 均通过 Nginx 的公网 443 访问：数据上传为 `https://<实例公网IPv4>`，视频上传为 `wss://<实例公网IPv4>`；云端内部的 8001、8002 仅监听本机。ECS 后端必须配置该 IP 的可信 TLS 证书。云端与 Jetson 都不设置 `VEHICLE_INGEST_TOKEN` 时沿用相同的源码默认值；如需更换，在两端和远端 CANoe 代理设置同一个新值。ECS 实例重启后先核对公网 IP；如有变化，更新两处变量和证书并重启进程。

板端与摄像头地址的源码默认值位于 `start_edge.py` 的 `device_ping_targets()` 和 `build_components()`：

- `CAMERA_1_RTSP_URL` 默认指向 `rtsp://192.168.4.88:8554/main`；
- `CAMERA_2_RTSP_URL` 默认指向 `rtsp://192.168.4.86:8554/main`；
- `CAMERA_3_RTSP_URL` 默认指向 `rtsp://192.168.4.87:8554/main`；
- `CAMERA_4_RTSP_URL` 默认指向 `rtsp://192.168.4.89:8554/main`；
- `BODY_BOARD_HOST` 默认为 `192.168.4.31`；
- 启动/停止发送采用 K3 真实确认闭环：默认每 `2` 秒重发一次、最多 `3` 次、`10` 秒超时。可用 `BODY_CONTROL_RETRY_INTERVAL`、`BODY_CONTROL_MAX_ATTEMPTS`、`BODY_CONTROL_TIMEOUT` 覆盖；
- `WIFI_DEVICE_HOST` 默认为 `192.168.4.201`；
- `BLUETOOTH_DEVICE_HOST` 默认为 `192.168.4.20`；
- GPS 默认设备和波特率分别为 `/dev/ttyTHS1`、`38400`。

WiFi 子进程默认按以下链路监听数据：

```text
S32K344 192.168.4.201
  → 网线 / UDP
  → 交换机
  → Jetson 有线网口 192.168.4.100:6001
```

`logs/wifi.log` 会输出 `[WiFi LINK]`、`[WiFi RX WAIT]`、`[WiFi RX OK]`
和 `[WiFi RX WARN]`，用于判断 UDP 6001 是否收到报文以及来源 IP 是否为
`192.168.4.201`。默认每 5 秒输出一次无报文提示，可通过
`WIFI_DIAGNOSTIC_INTERVAL_SECONDS` 调整；网卡和 Jetson 地址可通过
`WIFI_NETWORK_INTERFACE`、`WIFI_JETSON_ADDRESS` 覆盖。查看实时日志：

```bash
tail -f logs/wifi.log
```

车身域和蓝牙域也会输出同类链路诊断。`start_edge.py` 启动时直接在终端打印
`[BODY LINK]`、`[BODY CTRL]`、`[BT LINK]`、`[BT CTRL]` 以及对应日志查看命令；
子进程在 `logs/body.log`、`logs/bluetooth.log` 中周期输出：

- `[BODY RX WAIT]`、`[BT RX WAIT]`：指定时间内没有收到 UDP 报文；
- `[BODY RX OK]`、`[BT RX OK]`：已收到报文，并显示来源、长度、时间和累计序号；
- `[BODY RX WARN]`、`[BT RX WARN]`：报文来源不是配置的 K3 地址。

默认每 5 秒输出一次等待提示，可分别通过 `BODY_DIAGNOSTIC_INTERVAL_SECONDS`、
`BLUETOOTH_DIAGNOSTIC_INTERVAL_SECONDS` 调整。默认链路为：

```text
 车身：192.168.4.31 -> Jetson 有线网口 192.168.4.100:7100
 控制：Jetson 有线网口 192.168.4.100 -> 192.168.4.31:7101

 蓝牙：192.168.4.20 -> Jetson 有线网口 192.168.4.100:5000
 控制/对时：Jetson 有线网口 192.168.4.100 -> 192.168.4.20:5001
```

蓝牙域默认监听 `0.0.0.0:5000`，车辆默认为 `VHC-001`。可通过
`BLUETOOTH_UDP_HOST`、`BLUETOOTH_UDP_PORT` 和 `BLUETOOTH_VEHICLE_ID`
覆盖。日志位于 `logs/bluetooth.log`。

蓝牙网页启停由云端保存命令；Jetson 蓝牙代理轮询后通过 UDP 5001 下发至
`192.168.4.20`，并在 UDP 5000 等待发送笔记本沿 BLE Write、K344 回传的
`BTACK`。只有真实设备 ACK 经 Jetson 上传云端，网页才显示执行成功。
`sendto()` 成功不等于执行成功。其他域仍由 `start_edge.py` 正常监管。

蓝牙对时也使用 UDP 5001 下行、UDP 5000 上行，但独立于网页启停命令；
即使业务发送处于 OFF，也每 5 秒下发 `BTSYNC`。`logs/bluetooth.log` 出现
`[蓝牙对时成功]` 后，带匹配 `SYNC_ID` 的业务报文才能换算成发送电脑的发送
时间。RTT 最大 500 ms，映射最多保留 30 秒；不满足条件时云端不显示延迟。
当前对时使用不超过 40 字节的 CRC 校验紧凑帧，降低 BLE 分包导致的往返耗时；
旧版帧仍能解析。更换此版本时，发送电脑的 `ble_s32_sender.py` 也要同步更新并
重启；已支持 `BTSYNC|` 透传的 K344 固件无需仅为紧凑帧重新烧录。
Jetson 蓝牙代理会独立使用云端 `/healthz` 测量两机时钟偏差，避免系统时钟
有小幅偏差时把“至 Jetson”误认为“端到端”；校时失败只影响端到端显示，
不阻断报文转发。两台主机仍应保持各自的 NTP 同步。可选环境变量：
`BLUETOOTH_TIME_SYNC_INTERVAL_SECONDS`、`BLUETOOTH_TIME_SYNC_MAX_AGE_SECONDS`、
`BLUETOOTH_TIME_SYNC_MAX_RTT_MS`、`BLUETOOTH_TIME_SYNC_REQUEST_TIMEOUT_SECONDS`、
`BLUETOOTH_TIME_SYNC_MAX_OFFSET_JUMP_MS`。复制代码到 Ubuntu 时，务必同时更新
`bluetooth/bluetooth_edge_agent.py`、`bluetooth/bluetooth_time_sync.py` 和 `start_edge.py`，再重启
统一边缘进程；S32K344 也须烧录支持 `BTSYNC` 转发的新固件。

设置 `BODY_ENABLED=0`、`BLUETOOTH_ENABLED=0`、`WIFI_ENABLED=0`、`GPS_ENABLED=0`、
`CAMERA_<编号>_ENABLED=0`（编号 1 至 4） 可单独关闭组件。

## 单车四摄像头

`start_edge.py` 默认使用一辆车 `VHC-001` 和四路摄像头：

- `camera-001`：`rtsp://192.168.4.88:8554/main`；
- `camera-002`：`rtsp://192.168.4.86:8554/main`。
- `camera-003`：`rtsp://192.168.4.87:8554/main`。
- `camera-004`：`rtsp://192.168.4.89:8554/main`。

启动时最多探测 5 次 RTSP TCP 端口，只为可达摄像头启动上传进程。
四路视频按摄像头编号分别保存在云端，网页智能驾驶域可同时观看四路画面。
车身、WiFi、蓝牙和导航均使用同一个车辆编号；摄像头不可达不影响这些组件。
可用 `CAMERA_<编号>_RTSP_URL`（编号 1 至 4） 覆盖 RTSP 地址，
用 `CAMERA_<编号>_ENABLED=0`（编号 1 至 4） 关闭单路摄像头。


## 已排除的旧文件

- `gps_monitor.py`：只打印串口状态，不生成云端使用的导航数据，已由 `navigation/navigation_gps.py` 完整替代。
- 旧日志、PID、临时 JSON：运行产物，不进入源码包。
- 电脑测试启动器和云端服务代码：不属于 Jetson 边缘端。
