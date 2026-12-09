# V-SHIELD ECS 后端

本分支是 V-SHIELD 的阿里云 ECS 后端部署包，用于接收 Jetson 上传的车辆数据和两路视频，并向浏览器提供监控页面。Jetson 端程序不包含在本分支中。

## 目录

- `run_cloud.py`：启动入口；配置 ECS 公网 IP、访问令牌、HTTPS 证书路径和端口。
- `server.py`：网页、数据接口与视频 WebSocket 服务。
- `static/`：网页和两路视频播放器。
- `icv-assets/`：后端运行所需的 DBC、BLF、视频和页面参考资源。
- `requirements.txt`：Python 依赖。
- `DEPLOY.md`：首次部署、证书签发、安全组、手动启动与测试的完整步骤。

## 快速开始

在 Ubuntu 22.04 ECS 上获取本分支，并按 [DEPLOY.md](DEPLOY.md) 完成安全组、依赖和 HTTPS 证书配置：

```bash
git clone --branch ecs-backend --single-branch https://gitee.com/forever-lee/ICV_Cybersecurity_System.git icv_backend_ecs
cd icv_backend_ecs
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

在 `run_cloud.py` 中填写当前 ECS 公网 IP、Jetson 上传令牌和网页访问口令，将有效证书放入 `.tls/`，然后手动启动：

```bash
.venv/bin/python run_cloud.py
```

网页与数据服务使用 `https://<ECS公网IP>:8001/`；视频上传与播放使用 `wss://<ECS公网IP>:8002/`。Jetson 端须使用相同的公网 IP 和上传令牌。访问页面前，确保 ECS 安全组允许相应端口。

## 配置与更新

- 本分支不包含 `.tls/` 证书私钥、`.venv/` 虚拟环境或运行日志。
- 提交前检查 `run_cloud.py` 等已暂存文件，避免将真实令牌、网页口令或地图安全密钥推送到仓库；`.gitignore` 无法隐藏已经被 Git 跟踪的文件内容。
- 使用节省停机模式后，固定公网 IP 可能变化。再次启动时检查公网 IP、证书和 Jetson 连接配置。
- 后端按需手动启动，不配置开机自启。