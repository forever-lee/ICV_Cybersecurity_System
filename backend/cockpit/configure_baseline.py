"""Interactive setup/check for the server. All credentials stay out of shell arguments."""
import argparse
import getpass
import os
import sys
from pathlib import Path

if __package__:
    from .baseline_remote import RemoteBaselines, RemoteError, _save, validated_origin
else:
    from baseline_remote import RemoteBaselines, RemoteError, _save, validated_origin

ROOT = Path(__file__).resolve().parents[2]


def verify(client):
    data = client.catalog("")
    if data.get("origin") != "remote" or not data.get("count") or not data.get("features"):
        raise RemoteError("服务未返回在线基线目录")
    result = client.catalog(data["features"][0]["code"])
    if result.get("origin") != "remote" or not result.get("actions"):
        raise RemoteError("未获取到在线动作")
    ref = result["actions"][0].get("expected")
    if not ref:
        raise RemoteError("首个动作没有可用的 Expected 图片")
    _, kind, idx, digest = ref.rsplit("/", 3)
    if kind != "expected":
        raise RemoteError("返回的图片类型异常")
    client.image(kind, int(idx), digest, refresh=True)
    print(f"连接成功，{len(data['features'])} 个功能，{data['count']} 个状态，Expected 图片校验通过。")


def main():
    parser = argparse.ArgumentParser(description="ICV 服务器基线连接配置")
    parser.add_argument("--check", action="store_true", help="检查已有配置，不修改连接")
    args = parser.parse_args()
    if args.check:
        client = RemoteBaselines.configured(ROOT)
        if not client:
            raise RemoteError("当前使用本地数据库，未启用远程基线")
        verify(client)
        return
    configure()


def configure():
    if any(os.getenv(name) for name in ("COCKPIT_BASELINE_URL", "COCKPIT_BASELINE_TOKEN", "COCKPIT_BASELINE_TOKEN_FILE")):
        raise RemoteError("已设置远程连接环境变量，请修改对应变量并使用 --check 验证")
    print("仅在服务器运行。请确认地址来自你自己当前的 8766 隧道。")
    origin = validated_origin(input("cpolar HTTPS 地址 > ").strip()).geturl()
    token_path = ROOT / ".env.baseline-token"
    if not sys.stdin.isatty():
        raise RemoteError("请在交互式终端输入密钥，或使用环境变量及 --check")
    prompt = "只读 API 密钥（回车保留现有密钥） > " if token_path.is_file() else "只读 API 密钥 > "
    token = getpass.getpass(prompt).strip()
    if not token and token_path.is_file():
        token = token_path.read_text(encoding="ascii").strip()
    id_path = ROOT / ".env.baseline-id"
    library_id = id_path.read_text(encoding="ascii").strip() if id_path.is_file() else None
    client = RemoteBaselines(origin, token, os.getenv("COCKPIT_BASELINE_CACHE") or ROOT / ".baseline-cache", library_id)
    verify(client)
    _save(token_path, token.encode("ascii"))
    _save(ROOT / ".env.baseline-url", origin.encode("utf-8"))
    print("已保存服务器配置。服务启动后在智能座舱域重新生成用例即可。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RemoteError, ValueError, KeyError, EOFError) as exc:
        sys.exit(str(exc) if isinstance(exc, RemoteError) else "连接失败，请检查文件权限、地址和基线数据。")
