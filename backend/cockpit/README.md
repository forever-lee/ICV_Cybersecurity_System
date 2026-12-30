# 智能座舱域

在项目根目录安装 `requirements.txt` 并运行 `python run_cloud.py`，使用启动日志中的“数据与网页”地址打开智能座舱域。页面和样式在 `static/cockpit/`，服务在 `backend/cockpit/`。共享入口继续负责网页鉴权、车辆选择和视频播放。

## 数据库

- 本地部署优先使用 `COCKPIT_BASELINE_DB` 指定的 SQLite 文件，默认查找 `E:/ChatGPT/ZL/cockpit-baseline-admin/data/cockpit_expected_can.db`。服务器没有本地库时，请勿设置无效的数据库路径。
- 远程部署使用本目录的 `cockpit_gateway.json`。环境变量 `COCKPIT_BASELINE_URL` 和工程根目录下的 `.env.baseline-url` 可覆盖网关。数据库电脑保持 `start_baseline_api.cmd` 启动的只读服务和映射 8766 端口的 HTTPS 隧道在线。固定地址无需定期刷新。
- 新服务器首次连接时，在网页“中控用例生成”中复制连接码。仅在数据库电脑双击本目录的 `authorize_icv.cmd`，粘贴连接码，再回到网页生成用例。已有授权的服务器请保留工程根目录中的 `.env.baseline-device`。切换到新服务器可能替换原授权。
- 应用只读取图片和动作基线。数据库、访问凭据、缓存和实车素材均不随 Git 分发。手工复核记录与本次测试的判定分开显示。无报文配置的状态不能据此判定报文通过。

## 实车与回放

1. 将 [Vector 目录](vector/COCKPIT_VECTOR.md) 复制到采集电脑，运行 `start_cockpit_vector.cmd`。选择与网页相同的车辆。座舱使用主摄像头 `camera-001`，保持原视频上传链路。
2. 在“功能报文流”切换至实时模式，选择目标开关并开始测试。确认初态稳定后操作实车，等待界面检测到状态改变。Web 动态补偿按显示时间和当前画面延迟估算动作时间，再与 Vector 采集时间对齐。测试结束时冻结当前证据，操作和时间窗说明见 [实车指南](vector/COCKPIT_VECTOR.md)。
3. 离线回放使用项目上一级目录的“实车测试视频”“实车log”和“实车DBC”。动作时间窗只适用于匹配的素材。缺少这些文件不影响实时报文接口。

## 验证

在项目根目录运行 `python -m pytest tests` 和 `node --test tests/test_cockpit_event.js tests/test_cockpit_live.js`。测试依赖 pytest 和 Node.js。实车验证时需另行确认各设备时钟和视频延迟、采集通道及车辆 ID。
