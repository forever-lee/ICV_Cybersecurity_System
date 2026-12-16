#!/usr/bin/env python3
"""Poll cloud attack commands and trigger the local CANoe CAPL node via COM."""

import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib import error, request
from pathlib import Path


try:
    import win32com.client
except ImportError:
    print("缺少 pywin32，请在 canoe_gateway 目录执行：python -m pip install -r requirements.txt")
    raise SystemExit(2)


POLL_SECONDS = 0.5
INJECTION_START_TIMEOUT_SECONDS = 3.0
INJECTION_FINISH_TIMEOUT_SECONDS = 8.0

CLOUD_HTTP_URL = "https://icvseclxy.vip.cpolar.cn"
CONFIG_PATH = Path(__file__).resolve().parent / "canoe_attack.cfg"
DEFAULT_VEHICLE_INGEST_TOKEN = "vcl_687Nfse29GsoYlX0j8hPaK4ctMv_5g4nXBeYpy1Obu0"


def required_env(name, default=""):
    value = os.environ.get(name, default).strip()
    if not value:
        raise RuntimeError("请设置环境变量 {}".format(name))
    return value


def post_json(url, token, payload, timeout=5.0):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    http_request = request.Request(
        url,
        data=body,
        headers={
            "Authorization": "Bearer {}".format(token),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with request.urlopen(http_request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def canoe_variable(application, variable_name):
    namespace = application.System.Namespaces("VShield")
    return namespace.Variables(variable_name)


def running_canoe_pids():
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq CANoe64.exe", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        check=True,
    )
    pids = set()
    for row in csv.reader(result.stdout.splitlines()):
        if len(row) >= 2 and row[0].casefold() == "canoe64.exe":
            pids.add(int(row[1]))
    return pids


def attach_canoe(config_path):
    existing_pids = running_canoe_pids()
    if not existing_pids:
        raise RuntimeError("CANoe 未打开；请先手动打开工程并启动 Measurement")
    try:
        application = win32com.client.GetActiveObject("CANoe.Application")
    except Exception:
        # Some CANoe versions do not register the running COM object in the ROT.
        application = win32com.client.Dispatch("CANoe.Application")
    if not running_canoe_pids().intersection(existing_pids):
        raise RuntimeError("原有 CANoe 已关闭；代理不会连接新启动的实例")
    current_config = ""
    try:
        current_config = str(application.Configuration.FullName or "")
    except Exception:
        pass
    same_config = (
        current_config
        and os.path.normcase(os.path.abspath(current_config))
        == os.path.normcase(os.path.abspath(str(config_path)))
    )
    if not same_config:
        raise RuntimeError(
            "当前 CANoe 工程与 CANOE_CONFIG_PATH 不一致：{}".format(
                current_config or "未知配置"
            )
        )
    if not application.Measurement.Running:
        raise RuntimeError("CANoe Measurement 未运行；请先手动点击黄色闪电按钮")
    request_variable = canoe_variable(application, "AttackRequest")
    state_variable = canoe_variable(application, "AttackState")
    return application, request_variable, state_variable


def verify_canoe_connection(application, request_variable, state_variable):
    """Raise when CANoe was closed/restarted and the COM proxies are stale."""
    if not bool(application.Measurement.Running):
        raise RuntimeError("CANoe 测量已停止")
    _ = int(request_variable.Value)
    _ = int(state_variable.Value)


def acknowledge(ack_url, token, sequence, status, message=""):
    return post_json(ack_url, token, {
        "sequence": sequence,
        "status": status,
        "error": message,
    })


def main():
    if os.name != "nt":
        raise RuntimeError("CANoe 代理必须运行在安装 CANoe 的 Windows 电脑上")
    # cloud_url = required_env("CLOUD_HTTP_URL").rstrip("/")
    cloud_url = CLOUD_HTTP_URL.rstrip("/")
    vehicle_id = required_env("VEHICLE_ID", "VHC-001")
    token = required_env("VEHICLE_INGEST_TOKEN", DEFAULT_VEHICLE_INGEST_TOKEN)
    # config_path = Path(required_env("CANOE_CONFIG_PATH")).expanduser().resolve()
    config_path = CONFIG_PATH
    if not config_path.is_file():
        raise RuntimeError("找不到 CANoe 配置：{}".format(config_path))

    base_url = "{}/api/vehicles/{}/body/canoe-attack".format(cloud_url, vehicle_id)
    next_url = base_url + "/next"
    ack_url = base_url + "/ack"
    print("正在连接已打开的 CANoe：{}".format(config_path))
    application, attack_request, attack_state = attach_canoe(config_path)
    print("已连接运行中的 CANoe Measurement，开始轮询云端命令")
    last_sequence = 0

    try:
        while True:
            try:
                try:
                    verify_canoe_connection(application, attack_request, attack_state)
                except Exception as exc:
                    print("CANoe 已关闭或测量已停止，代理退出：{}".format(exc))
                    break

                reply = post_json(next_url, token, {"last_sequence": last_sequence})
                command = reply.get("command") if reply.get("pending") else None
                if not command:
                    time.sleep(POLL_SECONDS)
                    continue

                sequence = int(command["sequence"])
                if sequence == last_sequence:
                    time.sleep(POLL_SECONDS)
                    continue
                print("领取攻击命令 SEQ={}，写入 VShield::AttackRequest".format(sequence))
                try:
                    attack_state.Value = 0
                    attack_request.Value = sequence
                    wait_until(
                        lambda: int(attack_state.Value) == 1,
                        INJECTION_START_TIMEOUT_SECONDS,
                        "CAPL 进入注入状态",
                    )
                    acknowledge(ack_url, token, sequence, "injecting")
                    print("SEQ={} 已开始真实 CAN 注入".format(sequence))
                    wait_until(
                        lambda: int(attack_state.Value) in {2, -1},
                        INJECTION_FINISH_TIMEOUT_SECONDS,
                        "CAPL 完成注入并恢复正常报文",
                    )
                    if int(attack_state.Value) == -1:
                        raise RuntimeError("CAPL 返回失败状态")
                    last_sequence = sequence
                    print("SEQ={} 已完成，CAPL 已恢复正常报文".format(sequence))
                except Exception as exc:
                    last_sequence = sequence
                    try:
                        acknowledge(ack_url, token, sequence, "failed", str(exc))
                    except Exception:
                        pass
                    print("SEQ={} 执行失败：{}".format(sequence, exc))
            except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                print("云端轮询暂时失败：{}".format(exc))
                time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nCANoe 代理已停止；CANoe CAPL 会自行完成5秒恢复。")
    finally:
        # Do not stop Measurement here: CAPL owns the five-second safety restore.
        _ = application


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("CANoe 代理启动失败：{}".format(exc))
        sys.exit(1)
