# WiFi 充电发送端

本目录是已经本机验证的 TCP1 发送端。同目录的 `bms_wifi_udp_sender.py` 是旧 UDP 发送端，保留用于旧设备回退；TCP 部署使用 `bms_wifi_sender.py`。

## 按 Jetson 教程启动

先将本仓库的完整 `wifi_sender` 文件夹放到 `/home/nvidia/Code/wifi_sender`，替换该位置的旧发送端。仅更新其他位置的仓库副本不会更新这个目录。

保留教程的边缘接收启动方式，在一个终端运行：

```bash
cd /home/nvidia/Code/jetson_edge
python start_edge.py
```

确认边缘端使用正确的后端地址、启用了 WiFi 接收，并且有线地址 `192.168.4.100` 能连通 K3 `192.168.4.201`。只运行一份接收端，避免 UDP 6001 被重复占用。

另一个终端按原教程连接热点并运行发送端：

```bash
sudo nmcli device wifi rescan ifname wlP7p1s0
nmcli device wifi list ifname wlP7p1s0
sudo nmcli device wifi connect "S32K344_WIFI" password "autocan4023" ifname wlP7p1s0
cd /home/nvidia/Code
python -m wifi_sender.bms_wifi_sender
```

`wlP7p1s0` 必须是该 Jetson 的实际无线网卡名，可以用 `nmcli device status` 核对。
连接热点可能影响互联网或 SSH，远程连接状态取决于该设备的其他网络通道。

发送程序只使用 Python 标准库，不绑定电脑固定 IP 或本地 6001 端口。
Python 3.6 及以上可用。也可在本仓库根目录运行同一条模块启动命令。

## ESP32 前提与链路

ESP32 必须已经配置为热点 `192.168.3.1`、TCP 服务端口 `8080`，并能在上电和客户端接入后自动进入双向原始串口透传。旧 UDP 配置不能直接使用此程序。

这次仅将电脑/Jetson 到 ESP32 改成 TCP；ESP32 到 K3 仍是串口，K3 到边缘接收端仍是 UDP，充电 GBT74 与 CTRL/ACK 行格式保持原样。
串口仍按现有 115200、8N1 配置，本次不包含吞吐率升级。

运行时先看到 `[TCP CONNECTED]`，再出现 `[NORMAL] GBT74,...`。
`[CONTROL] ... status/pause/resume` 表示发送端收到控制命令；是否完成操作应看云端确认状态。
断线后程序自动重连，同一进程保留暂停状态；重新启动进程默认开始充电。
按 Ctrl+C 停止发送端。

模块启动检查（不连接硬件）：

```bash
python -m wifi_sender.bms_wifi_sender --help
```
