# 阿里云 ECS Web 部署指南（当前版本）

本指南适用于 **Ubuntu/Debian Linux ECS**。浏览器、Jetson 和远端 CANoe 代理统一通过 `https://公网IP/` 或 `wss://公网IP/` 访问公网 443。Nginx 将页面/API/数据上传转给仅监听本机的 8001，将视频播放和上传 WebSocket 转给仅监听本机的 8002。云端只运行一个 Python 进程；示例中的 `ubuntu`、目录和公网 IP 请换成实例实际值。当前实例以 `root` 登录，项目目录为 `/root/icv_backend`，执行命令时应使用该实际目录和用户。

## 1. 确认部署条件

- ECS 已启动，有当前可访问的公网 IPv4，能够通过 SSH 登录。若使用节省停机模式，重新开机后先核对公网 IP 是否变化；变化后需要更新云端/Jetson IP 配置并为新 IP 重新签发证书。
- Python **3.10 或更新版本**。当前 `requirements.txt` 固定的 FastAPI 0.139.0、Uvicorn 0.51.0 均要求 Python ≥3.10。参见 [FastAPI 版本要求](https://pypi.org/project/fastapi/0.139.0/)和 [Uvicorn 版本要求](https://pypi.org/project/uvicorn/0.51.0/)。
- 准备一张**证书主题备用名称（SAN）包含该公网 IP** 的可信 TLS 证书及对应私钥。公网 HTTPS/WSS 均走 443；只有域名的证书与 IP 地址不匹配。下文沿用此前的 **Certbot + Let's Encrypt IP 短期证书**流程，不必购买阿里云的 IP 证书。Let's Encrypt 已支持公网 IP 证书，但要求 `shortlived` 配置，有效期约 6 天，见 [官方说明](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)。
- 云端、Jetson 和远端 CANoe 代理使用相同的上传令牌；云端和 Jetson 未设置环境变量时沿用代码中的默认值，远端 CANoe 代理在脚本顶部配置。它们只需访问 ECS 公网 IP 的 TCP 443。

## 2. 上传文件

保持以下相对目录结构，示例部署目录为 `/home/ubuntu/ICV_Cybersecurity_System`：

```text
ICV_Cybersecurity_System/
├── run_cloud.py
├── server.py
├── requirements.txt
├── backend/                 # 整个目录
├── static/                  # 整个目录，包含各域 JS、CSS 和参考图库
├── deploy/nginx-vshield.conf.example  # 443 反向代理模板
└── icv-assets/              # 按实际功能上传，见下文
```

基础网页、遥测、视频中继及 443 入口需要 `run_cloud.py`、`server.py`、`requirements.txt`、整个 `backend/`、整个 `static/` 和 Nginx 配置模板。使用座舱视频、Expected 图片、BLF 回放或 DBC 解析时，再上传 `icv-assets/videos/`、`expected/`、`blf/`、`dbc/` 中对应内容；`run_cloud.py` 已将这些路径指向项目内的 `icv-assets/`。`static/reference-library/` 随整个 `static/` 上传。

`jetson_edge/`、`wifi_sender/`、`bluetooth_sender/`、`tests/` 不属于 ECS Web 运行文件。CANoe 与 ECS 分机部署时，`canoe_gateway/` 放在安装 CANoe 的 Windows 电脑，不必上传到 ECS。不要上传 `.git/`、缓存目录和本地虚拟环境。

## 3. 修改云端与 Jetson 配置

在 ECS 的 `run_cloud.py` 中设置：

```python
CLOUD_NETWORK_MODE = "ecs"
CLOUD_ECS_PUBLIC_IP = "你的ECS公网IPv4"
```

保持 `PORT = 8001`、`VIDEO_PORT = 8002`；`ecs` 模式会自动将这两个后端端口绑定到 `127.0.0.1`。云端、Jetson 和远端 CANoe 代理未设置 `VEHICLE_INGEST_TOKEN` 时，会使用代码中相同的默认上传令牌，因此可以直接联通。**该默认值已写在源码中；若仓库可被其他人读取，他们也能用它向公网 443 上传或调用持该令牌的接口。**正式对外运行建议用 `openssl rand -hex 32` 生成新值，并在三端通过环境变量统一覆盖。`DASHBOARD_ACCESS_TOKEN` 是独立的网页口令，也应改为不同的长随机值。不要把真实令牌或证书私钥提交到仓库。

若决定更换令牌，可在 ECS 上生成一次，将输出安全地配置到三端：

```bash
openssl rand -hex 32
install -d -m 700 .secrets
nano .secrets/cloud.env  # 写入一行：VEHICLE_INGEST_TOKEN=上一步生成的令牌
chmod 600 .secrets/cloud.env
```

更换令牌时，手动启动云端前执行 `set -a; . ./.secrets/cloud.env; set +a`；Jetson 启动前执行 `export VEHICLE_INGEST_TOKEN='同一令牌'`；远端 CANoe 电脑修改 `canoe_attack_agent.py` 顶部的 `VEHICLE_INGEST_TOKEN`。如果决定沿用默认值，云端和 Jetson 不设置该环境变量，CANoe 代理保留脚本默认值即可。

当前版本在 `ecs` 模式下，会给浏览器和 Jetson 生成 `https://公网IP`、`wss://公网IP`（443）。Jetson 的全部 HTTP/WSS 上传均经过 Nginx，内部仍按 8001/8002 分流。

CANoe 工程、Measurement 和代理均需在安装 CANoe 的电脑上手动启动；ECS 网页按钮只向已在线的代理提交命令。启用该功能时设置 `CANOE_ENABLED=1`，暂时不用可设 `CANOE_ENABLED=0`。代理可运行 `canoe_gateway/canoe_attack_agent.py`，也可使用同目录的 `start_canoe_agent.cmd`。

分机部署的 CANoe 电脑需检查 `canoe_attack_agent.py` 顶部的 `CLOUD_HTTP_URL`、`VEHICLE_ID` 和 `CANOE_CONFIG_PATH`；若云端更换令牌，也要将顶部的 `VEHICLE_INGEST_TOKEN` 改成相同值。代理通过公网 443 访问 ECS，因此该电脑也必须信任上述 IP 证书。

Jetson 的 `jetson_edge/start_edge.py` 也设置为 `ecs` 模式，并填写同一个 ECS 公网 IP。Jetson 仍只以 `python3 start_edge.py` 启动边缘端；WiFi TCP 发送端 `wifi_sender/bms_wifi_sender.py`、蓝牙发送端 `bluetooth_sender/ble_s32_sender.py` 分别在选定设备上单独启动。

当前 Jetson 的 `enP1p1s0`（`192.168.4.100/24`）接交换机和板端设备；`enP8p1s0`（当前 `192.168.1.105/24`）接路由器，承担 ECS 公网上传；`wlP7p1s0` 以后连接 ESP32 热点。连接热点后，检查 `ip route`：默认路由应仍经 `enP8p1s0`。若使用 NetworkManager，可仅对 ESP32 的连接配置设置 `ipv4.never-default yes` 和 `ipv6.never-default yes`；不要把 ESP32 热点配置成与交换机相同的 `192.168.4.0/24` 网段。公网 443 使用令牌鉴权，不再以 Jetson 的动态出口 IP 作为安全组白名单条件。

## 4. 安装后端依赖

以下命令在 ECS SSH 终端执行，假设登录用户为 `ubuntu`：

```bash
cd /home/ubuntu/ICV_Cybersecurity_System
python3 --version
sudo apt update
sudo apt install -y python3-venv python3-pip libgl1
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c "import fastapi, uvicorn, cv2, numpy; import backend.app; print('imports ok')"
```

如果 `python3 --version` 低于 3.10，先安装受支持的 Python 版本并用它创建虚拟环境。依赖以当前仓库的 `requirements.txt` 为准；缺少系统动态库时按报错安装相应 Ubuntu/Debian 包。

## 5. 用 Certbot 签发并安装 HTTPS 证书

这一步沿用此前 ECS 的签发方式。先用 `sudo /snap/bin/certbot certificates` 查看是否已有**覆盖当前公网 IP 且未过期**的证书；有则直接使用，不必重复申请。尚未安装 Certbot 时执行：

```bash
sudo apt install -y snapd
sudo snap install --classic certbot
/snap/bin/certbot --version
```

建议使用 Certbot 5.4 或更新版本。**申请和续期时 TCP 80 必须能从公网访问 ECS**，且没有其他程序占用该端口。将下面示例中的 IP 和邮箱换成当前值；`8.137.118.230` 只是此前实例使用过的地址：

```bash
sudo /snap/bin/certbot certonly --standalone \
  --preferred-challenges http \
  --preferred-profile shortlived \
  --ip-address 8.137.118.230 \
  --agree-tos \
  --email 18983230484@163.com \
  --non-interactive
sudo /snap/bin/certbot certificates
```

这是你此前使用的申请命令。`certbot certificates` 会显示实际的证书和私钥路径；不要假定目录一定恰好叫 IP，重复签发可能产生不同的证书名称。按照输出将 `CERT_LINEAGE` 设为对应的 `/etc/letsencrypt/live/...` 目录，然后把证书复制到当前项目要求的路径：

```bash
cd /home/ubuntu/ICV_Cybersecurity_System
CERT_LINEAGE=/etc/letsencrypt/live/实际证书名称
sudo install -d -m 700 -o ubuntu -g ubuntu .tls
sudo install -m 644 -o ubuntu -g ubuntu "$CERT_LINEAGE/fullchain.pem" .tls/fullchain.pem
sudo install -m 600 -o ubuntu -g ubuntu "$CERT_LINEAGE/privkey.pem" .tls/privkey.pem
openssl x509 -in .tls/fullchain.pem -noout -dates -ext subjectAltName
openssl x509 -in .tls/fullchain.pem -noout -checkip 8.137.118.230
openssl pkey -in .tls/privkey.pem -check -noout
```

`run_cloud.py` 的证书路径固定为 `.tls/fullchain.pem` 和 `.tls/privkey.pem`。核对证书未过期、SAN 包含**当前**公网 IP，并确保 IP 检查命令输出匹配；私钥只允许运行服务的用户读取。证书约 6 天到期，续期办法见第 10 节。

## 6. 放通网络

在 ECS 控制台的实例安全组中，**TCP 443** 对网页、Jetson 和远端 CANoe 开放；Certbot HTTP 验证和后续续期需要 **TCP 80**。**不要保留公网 TCP 8001、8002 的入方向放行规则**；这两个端口只供本机 Nginx 连接。SSH 22 建议只对自己的管理 IP 放通。阿里云的 [安全组操作说明](https://help.aliyun.com/zh/ecs/user-guide/start-using-security-groups)介绍了入方向规则和来源地址设置。已经部署旧版时，须先按第 11 节完成 443 上传验证，再关闭 8001/8002。

若系统启用 UFW，只放通所需的公网端口；已有的 8001、8002 放行规则在迁移验证后移除：

```bash
sudo ufw allow 443/tcp
sudo ufw allow 80/tcp
sudo ufw status
```

不要仅因网页可打开就认为视频已通：Jetson 视频上传和浏览器视频播放都从公网 443 进入，再由 Nginx 转至本机 8002。

## 7. 配置 Nginx 的 443 网页入口

证书已按第 5 节复制到 `.tls/` 后，安装 Nginx 并使用仓库内的 `deploy/nginx-vshield.conf.example` 模板。模板把浏览器页面、API、CANoe 和 Jetson 数据上传转给本机 8001，把浏览器视频播放及 Jetson 视频上传 WebSocket 转给本机 8002。Nginx 的 WebSocket 代理必须传递 `Upgrade`/`Connection` 头，参见 [Nginx 官方文档](https://nginx.org/en/docs/http/websocket.html)。

```bash
cd /home/ubuntu/ICV_Cybersecurity_System
sudo apt install -y nginx
sudo cp deploy/nginx-vshield.conf.example /etc/nginx/conf.d/vshield.conf
sudo nano /etc/nginx/conf.d/vshield.conf
```

在新配置中将 `ECS_PUBLIC_IP` 换成当前公网 IP，并核对证书路径与项目路径。Ubuntu 默认 Nginx 站点可能占用 80，妨碍 Certbot 的 `--standalone` 续期；如 `/etc/nginx/sites-enabled/default` 是默认站点软链接且 `/etc/nginx/default-site.backup` 尚不存在，可将该软链接移出 Nginx 加载目录：

```bash
if [ -L /etc/nginx/sites-enabled/default ] && [ ! -e /etc/nginx/default-site.backup ]; then
  sudo mv /etc/nginx/sites-enabled/default /etc/nginx/default-site.backup
fi
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx  # 安装时 Nginx 若已启动，需主动加载新配置
sudo ss -lntp | grep -E ':80 |:443 '
```

上面的 `mv` 只用于默认站点软链接存在的情况；若机器已有自定义 Nginx 站点，先检查其监听端口并合并配置。最终 Nginx 应监听 443、**不占用 80**，以便 Certbot 自动续期。Jetson 上传路径必须由 Nginx 转发；仅复制旧版播放配置会使视频上传失败。

## 8. 首次启动和验证

先在 SSH 终端前台运行，确认无证书、依赖或端口错误：

```bash
cd /home/ubuntu/ICV_Cybersecurity_System
CANOE_ENABLED=1 .venv/bin/python run_cloud.py
```

另开终端或在本机浏览器检查（将示例 IP 换成实际公网 IP）：

```bash
curl -fsS https://你的ECS公网IPv4/healthz
curl -fsS https://你的ECS公网IPv4/readyz
curl --resolve 你的ECS公网IPv4:8001:127.0.0.1 -fsS https://你的ECS公网IPv4:8001/healthz  # 仅 ECS 本机检查
```

浏览器打开 `https://你的ECS公网IPv4/`，输入网页访问口令；浏览器、Jetson 和 CANoe 的公网 URL 均无需端口号。`/readyz` 返回 `degraded` 时，先查看其中的 `hmi_comparison` 错误；基础 Web 服务可能仍可用。再启动 Jetson `start_edge.py`，确认数据和视频都经公网 443 到达。公网 `curl` **不加 `-k`**，这样才能检查证书信任和 IP 匹配；证书尚未正确签发时不要把跳过校验当作部署完成。

## 9. 配置开机自启

前台验证成功后按 `Ctrl+C` 停止，运行 `sudo nano /etc/systemd/system/vshield-web.service` 并写入以下内容。用户名和目录按实际修改：

```ini
[Unit]
Description=V-SHIELD cloud Web
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/ICV_Cybersecurity_System
Environment=PYTHONUNBUFFERED=1
Environment=CANOE_ENABLED=1
EnvironmentFile=-/home/ubuntu/ICV_Cybersecurity_System/.secrets/cloud.env
ExecStart=/home/ubuntu/ICV_Cybersecurity_System/.venv/bin/python /home/ubuntu/ICV_Cybersecurity_System/run_cloud.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now vshield-web
sudo systemctl status vshield-web
sudo journalctl -u vshield-web -n 100 --no-pager
```

更新代码、配置或证书后运行 `sudo systemctl restart vshield-web`，再检查 `/healthz`、网页和 Jetson 上传。当前实例使用 `/root/icv_backend` 和 `root` 时，`WorkingDirectory`、`EnvironmentFile`、`ExecStart` 与证书归属都要按实际值修改。当前服务使用**单进程内存车辆状态与视频播放凭证**；不要自行改为多个 Uvicorn worker，否则不同连接可能落到不同内存状态。

## 10. IP 证书自动续期与项目同步

当前实例的证书名称为 `47.109.71.25`。Certbot 更新 `/etc/letsencrypt/live/47.109.71.25/` 后，部署钩子把证书和私钥同步到 `/root/icv_backend/.tls/`，检查 Nginx 配置并重载公网 HTTPS 服务。以下命令在 ECS 的 root 终端执行。采用第 5 节的 standalone 验证时，续期期间 ECS 须在线，公网 TCP 80 须可达，并可供 Certbot 绑定。[Certbot 自动续期说明](https://eff-certbot.readthedocs.io/en/stable/using.html#renewing-certificates)

### 一次性配置部署钩子

先执行 `ls -l /etc/letsencrypt/renewal-hooks/deploy/`。目录为空时，运行以下命令。如果已有处理本项目的钩子，请核对并更新已有文件，避免重复部署。

```bash
cat > /etc/letsencrypt/renewal-hooks/deploy/vshield-web.sh <<'EOF'
#!/bin/sh
set -eu

[ "${RENEWED_LINEAGE:-}" = "/etc/letsencrypt/live/47.109.71.25" ] || exit 0

TLS_DIR=/root/icv_backend/.tls
install -m 0644 "$RENEWED_LINEAGE/fullchain.pem" "$TLS_DIR/fullchain.pem"
install -m 0600 "$RENEWED_LINEAGE/privkey.pem"   "$TLS_DIR/privkey.pem"

nginx -t
systemctl reload nginx
EOF

chmod 750 /etc/letsencrypt/renewal-hooks/deploy/vshield-web.sh
```

### 首次同步与验证

如果证书已经续期，可立即运行钩子，将当前正式证书部署到项目并逐项比对。两份文件都一致后才会打印确认信息。

```bash
CERT_DIR=/etc/letsencrypt/live/47.109.71.25
TLS_DIR=/root/icv_backend/.tls

RENEWED_LINEAGE="$CERT_DIR" /etc/letsencrypt/renewal-hooks/deploy/vshield-web.sh &&
cmp "$CERT_DIR/fullchain.pem" "$TLS_DIR/fullchain.pem" &&
cmp "$CERT_DIR/privkey.pem" "$TLS_DIR/privkey.pem" &&
echo "证书和私钥已同步，Nginx 已重载"
```

若四路版共用这份证书，执行 `readlink -f /root/icv_backend_video/.tls` 应得到 `/root/icv_backend/.tls`。两套代码即可通过各自的 `.tls` 路径读取同一份文件。

### 检查定时器并模拟续期

```bash
systemctl list-timers --all | grep -i certbot
/snap/bin/certbot renew --cert-name 47.109.71.25 --dry-run --run-deploy-hooks
```

第一条应显示 `snap.certbot.renew.timer` 的下次检查时间。第二条模拟续期，并用当前有效的正式证书测试部署钩子。若出现 `Hook 'deploy-hook' ran with error output`，请看后续输出。已验证实例中，`nginx -t` 将 `syntax is ok` 和 `test is successful` 写入标准错误流，最终 Certbot 显示 `all simulated renewals succeeded`。若出现其他错误，检查 `/var/log/letsencrypt/letsencrypt.log`。

### 日常续期与服务加载

定时器会定期检查证书，实际续期成功后自动同步文件并重载 Nginx。若 ECS 曾长期关机，可在开机后手动检查并触发到期续期：

```bash
/snap/bin/certbot certificates
/snap/bin/certbot renew --cert-name 47.109.71.25
```

Nginx 重载后会向公网提供新证书。Python 后端在进程启动时加载证书，方便短暂中断视频时，重启当前运行的那一版 `run_cloud.py` 即可。若由 systemd 管理该版本，重启对应服务。

可比较公网 443 和项目证书的到期时间及 SHA-256 指纹：

```bash
openssl s_client -connect 47.109.71.25:443 </dev/null 2>/dev/null |
  openssl x509 -noout -enddate -fingerprint -sha256
openssl x509 -in /root/icv_backend/.tls/fullchain.pem -noout -enddate -fingerprint -sha256
```

若实例公网 IP 变化，应按第 5 节为新 IP 签发证书，并更新钩子中的证书目录、续期命令和部署配置中的公网地址。

## 11. 从公网 8001/8002 迁移到统一 443

以下为此前实例的迁移示例，项目目录为 `/root/icv_backend`、公网 IP `8.137.118.230` 和 `/root/icv_backend/.tls/`。以下按这个实际环境说明切换顺序；若实例 IP 或目录变化，使用新值。

1. 按第 2 节将当前版本的 `run_cloud.py`、`server.py`、`backend/`、`static/` 和 `deploy/nginx-vshield.conf.example` 同步到 ECS；将整个新版 `jetson_edge/` 同步到 Jetson，远端 CANoe 同步新版 `canoe_gateway/`。保持 Jetson 的 `start_edge.py` 入口；CANoe 电脑先手动打开工程和 Measurement，再运行 `canoe_attack_agent.py` 或 `start_canoe_agent.cmd`。同步时保留实例上的 `.tls/`、可选的 `.secrets/` 和运行数据。
2. 在 ECS 的 `run_cloud.py` 中确认 `CLOUD_NETWORK_MODE = "ecs"`、`CLOUD_ECS_PUBLIC_IP = "8.137.118.230"`。若三端沿用源码默认令牌，无需配置 `VEHICLE_INGEST_TOKEN`。若更换令牌，则按第 3 节将同一个新值配置到 ECS、Jetson 和 CANoe。
3. 更新 `/etc/nginx/conf.d/vshield.conf`：保持当前 `server_name 8.137.118.230` 和 `/root/icv_backend/.tls/` 证书路径，将视频 `location` 正则改为 `^/ws/(ingest-fmp4|ingest|live-fmp4|live|public/live-fmp4)/`；该区块代理到 `https://127.0.0.1:8002`，其他请求代理到 `https://127.0.0.1:8001`。可参考新版模板，并运行 `nginx -t && systemctl reload nginx`。确认视频区块带有 WebSocket 的 `Upgrade`、`Connection` 请求头。
4. 停止旧云端进程，启动新版 `run_cloud.py`；确认 `ss -lntp | grep -E ':443 |:8001 |:8002 '` 中 Nginx 监听公网 443，Python **仅监听 `127.0.0.1:8001/8002`**。检查 `curl -fsS https://8.137.118.230/healthz` 和网页；确认没有 502。
5. 重启 Jetson 的 `start_edge.py`。其 ECS 数据和视频 URL 应分别是 `https://8.137.118.230`、`wss://8.137.118.230`；检查车身/WiFi/蓝牙/导航数据和两路实时视频。检查 CANoe 电脑上 `canoe_attack_agent.py` 顶部的 `CLOUD_HTTP_URL` 为 `https://8.137.118.230`，并验证代理连接。
6. **上述链路全部正常后**，在阿里云安全组入方向移除旧的 TCP 8001、8002 放行规则；若 UFW 中也有对应放行规则，查看 `ufw status numbered` 并移除对应规则。保留公网 443、Certbot 验证用的 80，以及受限的管理端口 22。最后从外网检查 8001/8002 无法连接、443 仍可用。

新版 Nginx 模板会关闭视频 WebSocket 的访问日志，避免旧版 Jetson 在迁移期间将 URL 中的上传令牌写入 Nginx 默认日志；新版 Jetson 已把令牌改为请求头。不要在确认 Jetson 和 CANoe 都已切换到 443 前关闭旧端口。

## 常见问题

| 现象 | 检查项 |
| --- | --- |
| 启动时报缺少证书文件 | `.tls/fullchain.pem`、`.tls/privkey.pem` 的文件名、权限、服务用户 |
| 浏览器提示证书不匹配 | 证书 SAN 是否包含访问 URL 中的 ECS 公网 IP |
| SSH 内能访问，公网无法访问 | 安全组入方向、UFW、实例公网 IP、服务监听端口 |
| 网页能打开但视频不显示 | Nginx 的 `/ws/ingest-fmp4/` 与播放路径是否都转发至本机 8002；Jetson 是否使用 `wss://公网IP`；视频上传日志 |
| Jetson 上传失败 | 三端 `VEHICLE_INGEST_TOKEN` 是否一致、证书信任、ECS 公网 443、Jetson 日志 |
| 点击 CANoe 攻击时提示代理未连接 | 确认 `CANOE_ENABLED=1`，在 CANoe 电脑手动启动 Measurement 和代理，并检查代理连接的云端地址 |

## 开机后检查nginx
```bash
apt install -y nginx
cp deploy/nginx-vshield.conf.example /etc/nginx/conf.d/vshield.conf
nginx -t
systemctl enable --now nginx
```
