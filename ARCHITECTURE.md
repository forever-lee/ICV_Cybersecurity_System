# 代码目录与部署边界

## 启动入口

- 云端：在项目根目录运行 `python run_cloud.py`。根目录 `server.py` 是旧导入路径的兼容入口，实际应用位于 `backend/app.py`。
- Jetson：只复制整个 `jetson_edge/` 目录，在该目录运行 `python3 start_edge.py`。子进程由它以 `python3 -m <功能包>.<模块>` 启动。
- CANoe：同机和分机部署均需先手动打开 CANoe 工程、启动 Measurement，再在 CANoe 电脑运行 `canoe_gateway/canoe_attack_agent.py` 或 `start_canoe_agent.cmd`；网页只向在线代理提交命令。

| 部署位置 | 启动命令 |
| --- | --- |
| 云端 Web | 项目根目录：`python run_cloud.py` |
| Jetson 边缘端 | `jetson_edge/` 内：`python3 start_edge.py` |
| WiFi TCP 发送端 | 项目根目录：`python -m wifi_sender.bms_wifi_sender`；单独部署 `wifi_sender/` 时：`python3 bms_wifi_sender.py` |
| 蓝牙 BLE 发送端 | 项目根目录：`python bluetooth_sender/ble_s32_sender.py` |
| CANoe 电脑（同机或分机） | 打开工程并启动 Measurement，再运行 `python canoe_gateway/canoe_attack_agent.py`；或在该目录运行 `start_canoe_agent.cmd` |

## 云端

| 目录 | 职责 |
| --- | --- |
| `backend/common/` | 端口路由和跨功能基础设施 |
| `backend/video/` | 视频帧协议、播放凭证及视频链路 |
| `backend/body/` | 车身报文、CAN 信号定义和 BLF 监测 |
| `backend/wifi/` | WiFi 协议、控制、入侵检测、遥测记录及 API 路由 |
| `backend/bluetooth/` | 蓝牙协议和本机 TX 查看器 |
| `backend/cockpit/` | 图像比对和 CAN 日志回放 |
| `backend/navigation/` | 定位报文校验 |
| `backend/canoe/` | 本机 CANoe 代理进程管理及攻击 API 路由 |

`backend/` 各功能目录中的业务模块统一以目录名为前缀，例如 `backend/body/body_constants.py`、`backend/wifi/wifi_routes.py`、`backend/canoe/canoe_agent_manager.py`。`__init__.py` 保留 Python 包约定名称。

`backend/app.py` 保留共享车辆状态、应用装配和尚未迁出的 API；车身校验与告警规则在 `backend/body/body_service.py`，蓝牙文本解析在 `backend/bluetooth/bluetooth_service.py`。后续拆路由时，保持现有 URL、鉴权、共享车辆状态和双端口策略不变，再按功能提取路由。

## Web 前端

`static/index.html` 加载页面资源；`static/app.js` 保留页面导航、共享连接状态和域模块调用，目前仍包含视频流播放及部分车身状态桥接逻辑。功能脚本分别位于 `static/body/`、`static/video/`、`static/wifi/`、`static/bluetooth/`、`static/cockpit/`、`static/navigation/`，跨域显示工具位于 `static/common/`。车身页面模板、WiFi 与蓝牙的状态展示及控制逻辑已经从 `app.js` 拆出。

## Jetson

| 目录 | 职责 |
| --- | --- |
| `jetson_edge/common/` | 网络接口选择 |
| `jetson_edge/video/` | 摄像头采集、上传和视频帧协议 |
| `jetson_edge/body/` | 车身代理和二进制协议 |
| `jetson_edge/wifi/` | WiFi UDP 接收、上传和控制 |
| `jetson_edge/bluetooth/` | 蓝牙代理、控制协议和时钟同步 |
| `jetson_edge/navigation/` | GNSS 采集和独立定位上传 |

座舱图像比对当前只在云端运行，Jetson 没有独立的座舱进程。`backend/video/video_stream_protocol.py` 与 `jetson_edge/video/video_stream_protocol.py` 必须保持相同内容，后者随 Jetson 目录一起部署。

## 可选发送端

WiFi 报文产生器 `wifi_sender/bms_wifi_sender.py`（TCP）或 `wifi_sender/bms_wifi_udp_sender.py`（旧版 UDP）与蓝牙 BLE 发送端 `bluetooth_sender/ble_s32_sender.py` 是独立进程，可按实验网络和硬件连接条件运行在电脑或 Jetson 上，不由 `jetson_edge/start_edge.py` 自动启动。蓝牙报文也可由手机发送；手机端需使用与接收链路兼容的 BLE 服务、报文格式和控制确认流程。将发送端部署到 Jetson 时，需单独复制其脚本与依赖，并保证所需的 WiFi 或 BLE 连接可用。

## CANoe 开关

`run_cloud.py` 中的 `CANOE_ENABLED` 控制攻击 API 是否接受请求。启用后仍需手动运行 CANoe 代理；代理可读取脚本顶部的云端地址、车辆 ID、令牌和配置路径，也可用同名环境变量覆盖。`start_canoe_agent.cmd` 可一键运行代理，并可将云端地址作为第一个参数传入。
