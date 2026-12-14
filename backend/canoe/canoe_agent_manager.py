"""Manage the optional CANoe bridge on a Windows cloud host."""

import os
import subprocess
import sys
import threading


class CanoeAgentManager:
    def __init__(self):
        self.process = None
        self.log_handle = None
        self.lock = threading.Lock()

    def running(self):
        return bool(self.process is not None and self.process.poll() is None)

    def start(self, *, base_dir, config_path, log_path, cloud_url, vehicle_id, token, logger):
        if os.name != "nt":
            raise RuntimeError("CANoe自动启动仅支持安装CANoe的Windows主机")
        if not config_path.is_file():
            raise RuntimeError("找不到CANoe配置：{}".format(config_path))
        script_path = base_dir / "canoe_gateway" / "canoe_attack_agent.py"
        if not script_path.is_file():
            raise RuntimeError("找不到CANoe代理：{}".format(script_path))
        with self.lock:
            if self.running():
                return {"started": False, "already_running": True, "pid": self.process.pid}
            if self.log_handle is not None:
                self.log_handle.close()
                self.log_handle = None
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self.log_handle = log_path.open("a", encoding="utf-8", buffering=1)
            environment = os.environ.copy()
            environment.update({
                "CLOUD_HTTP_URL": cloud_url,
                "VEHICLE_ID": vehicle_id,
                "VEHICLE_INGEST_TOKEN": token,
                "CANOE_CONFIG_PATH": str(config_path),
                "PYTHONUNBUFFERED": "1",
            })
            try:
                self.process = subprocess.Popen(
                    [sys.executable, str(script_path)],
                    cwd=str(base_dir), env=environment, stdin=subprocess.DEVNULL,
                    stdout=self.log_handle, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except Exception:
                self.log_handle.close()
                self.log_handle = None
                raise
            logger.info("canoe_agent_started pid=%s config=%s log=%s", self.process.pid, config_path, log_path)
            return {"started": True, "already_running": False,
                    "pid": self.process.pid, "log_path": str(log_path)}

    def stop(self):
        with self.lock:
            if self.running():
                self.process.terminate()
                try:
                    self.process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            self.process = None
            if self.log_handle is not None:
                self.log_handle.close()
                self.log_handle = None
