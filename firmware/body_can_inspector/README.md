# S32K344 实车报文解析补丁

`main.patch` 只增加 CAN0 收到 `0x1D1` 或 `0x228`（DLC 8）时的独立 UDP 转发标记，不改变原有车身状态解析、事件控制或 CAN1 发送逻辑。

在 `Body_CAN_Monitor_S32K344` 工程根目录执行 `git apply main.patch`（把补丁复制到该目录后），或按补丁内容修改 `src/main.c`，然后 Clean、Build、烧录。若源码已包含 `BODY_INSPECT_1D1_CAN_ID`，无需再次应用。

Jetson 端需同步 `jetson_edge/body_protocol.py` 与 `jetson_edge/body_edge_agent.py`；云端需同步 `server.py`、`body_blf_monitor.py` 和 `static/app.js`。Web 上传 BLF 模式不依赖板端补丁。

0x211 单次 CANoe 台架篡改演示需在 `attack_211.patch` 后应用 `attack_can1.patch`，把该 ID 的两帧接收转到 CAN1，打上独立的 `0xA2` 标记后回传；CAN0 继续独立监听 0x1D1/0x228。若板端源码已包含 `ATTACK_RX_MB_IDX`，不要重复应用。原有 CAN1 发送和 CAN0 车身状态回读保持不变，台架物理总线仍须连通。修改后重新编译并烧录。

如需展示“板端检测到网页”的延时，在上述补丁后应用 `inspector_capture_timestamp.patch`。CAN0 收到 0x1D1/0x228 时立即记录板端时间，在专用 `0xA3` 报文中发给 Jetson；普通车身报文仍保留原有 UDP 发送时间。Jetson 每 5 秒向板端校时。若尚未校时或板端时间不可信，网页明确退化为“Jetson 到网页”耗时。若源码已包含 `FrameCapturedAtMs`，不要重复应用。更新后重新编译并烧录，并同步更新 Jetson、云端代码。

当 CANoe CAN1 改为 500 kbit/s 时，还需在板端工程应用 `can_500kbps.patch`。补丁同时修改 CAN0/CAN1 的普通 CAN 位时序配置及其 `.mex` 源设置；24 MHz 时钟、16 TQ、分频 3 对应 500 kbit/s。CAN FD 数据位时序和串口波特率不受影响。应用后重新生成配置（若需要）、Clean、Build 并烧录。
