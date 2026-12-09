# iPhone BLE 发送页（Bluefy）

此页用于三台 iPhone 依次连接同一个 nRF52840 模组 B，进行可标注的蓝牙射频采样。它通过 BLE GATT `1000/1001/1002` 与模组通信，不需要 Mac 或编译 iOS App。

## 打开

1. 在三台 iPhone 上从 App Store 安装 Bluefy – Web BLE Browser。
2. 在笔记本启动本仓库的 `run_cloud.py`，并保持 cpolar 的 HTTPS 隧道指向本机 8001 端口。
3. 在 **Bluefy** 地址栏打开 `https://<当前 cpolar 域名>/static/iphone_ble_sender/index.html`。必须使用 HTTPS；普通 Safari 不提供本页需要的 Web Bluetooth。
4. 点击“选择并连接模组”，选择名称为 `EWE292FA3D0E40` 的模组 B。连接前关闭笔记本 sender，并让另一台手机断开 B。
5. 先在“仅正常报文”模式下点“发送一次”，确认 K3、Jetson 和云端收到。随后点“开始连续发送”。

网页默认每 2 秒发送一次，分 20 字节 BLE Write，订阅 Notify，处理 `BTDATA` 回执、`BTCTL` 云端启停、`BTMSG` 云端下发与 `BTSYNC|2` 对时。发送窗口、页面和手机屏幕需保持前台；iOS 浏览器可能暂停后台定时任务，因此此页不适合作为无人值守发送器。

## 三台手机的物理层实验

三台手机轮流连接 B：手机 1 采集完断开，再采手机 2，最后手机 3。每次使用同一报文模式、发送间隔、距离、朝向和 SDR 增益。采集标签只写入本地实验记录，不要把“合法/非法”字样放进报文，否则分类模型可能学到报文差异而非发射机特征。每台手机跨多个时段重复采样；训练和测试按采集时段隔开。

HackRF One 可在 2.4 GHz 接收 iPhone 的 BLE 射频信号。SDR++ 用于观察频谱及录制 IQ；它本身不解析完整 BLE 跳频会话。单台 HackRF 的瞬时带宽小于整个 BLE 频段，因此若要对连接数据帧逐包归属、做稳健射频指纹，需要额外的 BLE 同步/解码和标注流程。先按一台手机一段采集，可避免三台射频信号混在一起。

## 当前验证范围

已对页面脚本做语法检查；尚未在 Bluefy、实物模组或 K3/Jetson 链路上验证。若连接选择器找不到 B，先用 nRF Connect 确认 B 正在广播并且没有被别的手机占用。若 Bluefy 不支持某个 GATT API，页面运行记录会显示具体错误。
