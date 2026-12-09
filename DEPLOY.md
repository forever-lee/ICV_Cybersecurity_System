# ECS 后端部署（FileZilla + 公网 IP HTTPS）

本包供 Ubuntu 22.04 ECS 使用，包含后端代码、cloud_protocol.py、网页静态资源、iPhone 发送页、蓝牙 TX 展示程序和筛选后的 icv-assets。没有 Jetson 目录。ECS 模式的数据与网页地址是 https://<公网IP>:8001，视频地址是 wss://<公网IP>:8002。iPhone Web Bluetooth 需要浏览器信任该 HTTPS 证书。

## 1. 启动 ECS、SSH 和安全组

在阿里云控制台启动成都地域的 ECS，等待运行中，记下当前公网 IPv4。172.28.19.142 是私网 IP。节省停机模式后固定公网 IP 会变化，必须重新检查。

安全组入方向：TCP 22 只允许笔记本出口 IP；TCP 8001/8002 允许 Jetson 和网页访问端；证书签发时临时允许 TCP 80 来源 0.0.0.0/0，签发完成后可删除该规则。FileZilla 使用 SFTP/22，不使用 FTP/21。

先用控制台 Workbench 登录，执行 whoami 和 echo $HOME，确认用户与主目录；再用笔记本 PowerShell 测试 ssh <用户>@<ECS公网IP>。

## 2. FileZilla 上传

文件 → 站点管理器 → 新站点：协议选 SFTP - SSH File Transfer Protocol，主机填 ECS 当前公网 IPv4，端口 22，用户为 whoami 的结果，登录类型选询问密码或密钥文件。连接后，左侧进入 D:\300_Develop\Code_Projects\Ethernet，右侧进入 echo $HOME 显示的目录。将整个 icv_backend_ecs 文件夹拖到右侧，确认 ~/icv_backend_ecs/run_cloud.py 与 ~/icv_backend_ecs/icv-assets 存在，且失败传输为 0。

## 3. 首次安装依赖与 Certbot

在 ECS SSH/Workbench/VS Code 终端：

    cd ~/icv_backend_ecs
    sudo apt update
    sudo apt install -y python3-venv python3-pip libgl1 libglib2.0-0 tmux snapd
    python3 -m venv .venv
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install -r requirements.txt
    sudo snap install --classic certbot
    /snap/bin/certbot --version

Certbot 版本应不低于 5.4。确保 TCP 80 暂时对公网开放，执行（替换 IP、邮箱）：

    sudo /snap/bin/certbot certonly --standalone --preferred-profile shortlived --ip-address <当前ECS公网IP> --agree-tos --email <你的邮箱> --non-interactive
    sudo /snap/bin/certbot certificates

确认输出中的证书路径。若显示 /etc/letsencrypt/live/<当前ECS公网IP>/，把证书复制到后端私有目录：

    sudo install -d -m 700 -o "$USER" -g "$USER" "$HOME/icv_backend_ecs/.tls"
    sudo install -m 600 -o "$USER" -g "$USER" /etc/letsencrypt/live/<当前ECS公网IP>/fullchain.pem "$HOME/icv_backend_ecs/.tls/fullchain.pem"
    sudo install -m 600 -o "$USER" -g "$USER" /etc/letsencrypt/live/<当前ECS公网IP>/privkey.pem "$HOME/icv_backend_ecs/.tls/privkey.pem"

签发后可撤销安全组中临时的 TCP 80 规则。不要通过 FileZilla 下载或公开私钥。Let's Encrypt 的 IP 证书有效期约 6 天；过期前需要再次开放 80、续签、复制证书并重启后端。若节省停机后公网 IP 变化，需要为新 IP 重新签发。

## 4. 修改代码变量

编辑 ~/icv_backend_ecs/run_cloud.py：

    CLOUD_NETWORK_MODE = "ecs"
    CLOUD_ECS_PUBLIC_IP = "<当前ECS公网IP>"
    INGEST_TOKEN = "<新设置的长随机上传令牌>"
    DASHBOARD_ACCESS_TOKEN = "<新设置的网页口令>"

证书文件固定为 .tls/fullchain.pem 与 .tls/privkey.pem。Jetson 的 start_edge.py 必须设置同一个 IP、ecs 模式，且 DEFAULT_VEHICLE_INGEST_TOKEN 与后端 INGEST_TOKEN 完全一致。

## 5. 手动启动和测试

    tmux new -s icv-backend
    cd ~/icv_backend_ecs
    .venv/bin/python run_cloud.py

按 Ctrl+B 再按 D 离开 tmux。重新进入：tmux attach -t icv-backend。另一个终端测试：

    curl -fsS https://<当前ECS公网IP>:8001/healthz

笔记本打开 https://<当前ECS公网IP>:8001/，Jetson 测试同一个 healthz 地址，然后运行 Jetson 上的 python3 start_edge.py。视频使用 wss://<当前ECS公网IP>:8002。若证书报错，不要用 -k 或关闭证书验证；应检查 IP、证书有效期和 fullchain.pem。

用完进入 tmux 按 Ctrl+C 停止后端，再在 ECS 控制台选择节省停机模式。只停止 Python 进程而保持 ECS 运行，计算资源仍会计费；系统盘在节省停机模式下也可能计费。