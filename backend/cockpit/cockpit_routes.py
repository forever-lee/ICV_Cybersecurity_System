"""Cockpit HTTP and WebSocket endpoints bound to the existing cloud runtime."""
import asyncio
import json
import logging
import os
from pathlib import Path

import cv2
from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.websockets import WebSocketState
from websockets.exceptions import ConnectionClosed

from . import cockpit_baselines, cockpit_can, cockpit_replay
from .cockpit_switch import inspect_switch, locate_switch
from .baseline_remote import ApprovalNeeded, RemoteBaselines, RemoteError

LOGGER = logging.getLogger("vehicle-cloud.cockpit")


class CockpitRoutes:
    def __init__(self, cloud):
        self.cloud = cloud
        self.baseline_db = Path(
            os.getenv("COCKPIT_BASELINE_DB") or "E:/ChatGPT/ZL/cockpit-baseline-admin/data/cockpit_expected_can.db"
        ).resolve()

    def register(self, app):
        app.get("/api/cockpit/baselines")(self.cockpit_baseline_catalog)
        app.get("/api/cockpit/baselines/{kind}/{item_id}/{digest}")(self.cockpit_baseline_image)
        app.post("/api/vehicles/{vehicle_id}/cockpit/compare")(self.compare_cockpit_images)
        app.get("/api/vehicles/{vehicle_id}/cockpit/can")(self.cockpit_can_snapshot)
        app.post("/api/vehicles/{vehicle_id}/cockpit/can")(self.ingest_cockpit_can)
        app.websocket("/ws/cockpit-can/{vehicle_id}")(self.cockpit_can_socket)

    async def attach_action_window(self, replay, feature_id):
        if feature_id in cockpit_baselines.HVAC_SWITCHES:
            window = await asyncio.to_thread(
                cockpit_replay.action_window, replay, feature_id,
                self.cloud.COCKPIT_VIDEO_DIR, self.cloud.CAN_LOG_SERVICE.log_dir,
            )
            if window:
                replay["action_window"] = window

    def _baseline_file(self, kind, item_id, digest):
        try:
            remote = RemoteBaselines.configured(self.cloud.BASE_DIR, self.baseline_db)
            if remote:
                return remote.image(kind, item_id, digest)
            path = cockpit_baselines.image_file(self.baseline_db, kind, item_id, digest)
        except RemoteError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error
        except cockpit_baselines.LibraryUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        if not path:
            raise HTTPException(status_code=404, detail="基线图片缺失或已更新，请重新生成用例")
        return path


    def _read_cockpit_catalog(self, query):
        if not isinstance(query, str) or len(query) > 512:
            raise HTTPException(status_code=400, detail="动作列表过长")
        remote = RemoteBaselines.configured(self.cloud.BASE_DIR, self.baseline_db)
        return remote.catalog(query) if remote else cockpit_baselines.catalog(self.baseline_db, query)


    def _cockpit_reviews(self, data, vehicle_id):
        """Return recorded human reviews separately from the active test inputs."""
        path = Path(__file__).parent / "cockpit_results" / "ev460-hvac-review.json"
        if not vehicle_id or data.get("sequence") or not data.get("actions"):
            return {}
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if report["vehicle_id"] != vehicle_id:
                return {}
            actions = {a["code"]: a for a in data["actions"]}
            reviews = {}
            for result in report["results"]:
                action = actions.get(result["code"])
                if (not action or result["verdict"] not in ("PASS", "FAIL")
                        or result["case_id"] != f"TC-DB-{action['id']:03d}"
                        or not action.get("expected") or result["expected"] != action["expected"]
                        or not action.get("can") or result["can_rule"] != action["can"]):
                    continue
                reviews[action["code"]] = {
                    "verdict": result["verdict"], "recorded_at": report["recorded_at"],
                    "source": report["source"],
                }
            return reviews
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, KeyError, TypeError):
            LOGGER.warning("cockpit_review_unavailable", exc_info=True)
            return {}


    def cockpit_baseline_catalog(self, query: str = "", vehicle_id: str = ""):
        try:
            data = self._read_cockpit_catalog(query)
        except ApprovalNeeded as error:
            return JSONResponse({"detail": str(error), "device_code": error.code}, status_code=503,
                                headers={"Cache-Control": "no-store"})
        except RemoteError as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error
        except cockpit_baselines.LibraryUnavailable as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        reviews = self._cockpit_reviews(data, vehicle_id)
        if reviews:
            data = {**data, "manual_reviews": reviews}
        return JSONResponse(data, headers={"Cache-Control": "no-store"})


    def cockpit_baseline_image(self, kind: str, item_id: int, digest: str):
        if not cockpit_baselines.valid_image_key(kind, item_id, digest):
            raise HTTPException(status_code=404, detail="无效的基线图片编号")
        return FileResponse(self._baseline_file(kind, item_id, digest), headers={"Cache-Control": "private, no-cache"})


    async def compare_cockpit_images(self, vehicle_id: str, request: Request):
        """Compare one local Expected image with a captured Actual HMI frame."""

        state = self.cloud.registry.get(vehicle_id)
        maximum_json_bytes = ((self.cloud.MAX_COMPARISON_IMAGE_BYTES + 2) // 3) * 4 + 65536
        try:
            content_length = int(request.headers.get("content-length", "0"))
        except ValueError:
            content_length = 0
        if content_length > maximum_json_bytes:
            raise HTTPException(status_code=413, detail="comparison payload is too large")
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="invalid JSON payload")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="comparison payload must be an object")

        expected_path, expected_image = await asyncio.to_thread(self.cloud.resolve_reference_image, payload.get("expected_image"))
        actual_image = self.cloud.decode_comparison_image(payload.get("actual_image"))
        switch_action = None
        if "switch_query" in payload:
            # Resolve geometry from the same library revision, never from client coordinates.
            try:
                catalog = await asyncio.to_thread(self._read_cockpit_catalog, payload["switch_query"])
            except RemoteError as error:
                raise HTTPException(status_code=error.status, detail=str(error)) from error
            except cockpit_baselines.LibraryUnavailable as error:
                raise HTTPException(status_code=503, detail=str(error)) from error
            switch_action = next((a for a in catalog["actions"] if a.get("expected") == payload["expected_image"]
                                  and a.get("feature_code") in cockpit_baselines.HVAC_SWITCHES
                                  and a.get("switch_region")), None)
            if not switch_action:
                raise HTTPException(status_code=409, detail="当前图片没有匹配的开关标注，请重新生成用例或选择整图比对")
        try:
            if switch_action and payload.get("locate_switch") is True:
                return await asyncio.to_thread(locate_switch, expected_image, actual_image, switch_action)
            compare_function = self.cloud._HMI_COMPARE_FUNCTION or self.cloud.initialize_hmi_comparison()
            if compare_function is None:
                raise RuntimeError(self.cloud.HMI_COMPARISON_RUNTIME["error"] or "图像对比算法未就绪")
            options = {"switch_photo": True} if switch_action else {}
            result = await asyncio.to_thread(compare_function, expected_image, actual_image, **options)
        except HTTPException:
            raise
        except (RuntimeError, ImportError) as error:
            LOGGER.error("hmi_comparison_unavailable error=%s", error)
            raise HTTPException(status_code=503, detail=str(error))
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error))
        except Exception as error:
            LOGGER.exception("hmi_comparison_failure vehicle_id=%s", state.vehicle_id)
            raise HTTPException(status_code=500, detail="图像对比失败：{}".format(error))

        alignment = result.alignment
        switch = inspect_switch(expected_image, alignment, switch_action) if switch_action else None
        preview = result.annotated
        if switch:
            preview = alignment.aligned.copy()
            x, y, right, bottom = switch["region"]
            color = (60, 220, 80) if switch["status"] == "PASS" else (0, 70, 255)
            cv2.rectangle(preview, (x, y), (right, bottom), color, 4)
        status = switch["status"] if switch else result.status
        reasons = list(result.critical_failures)
        if not alignment.success:
            reasons.insert(0, alignment.message or "图像自动配准失败")
        elif result.status == "FAIL":
            reasons.extend(getattr(result, "threshold_failures", ()))
        return {
            "vehicle_id": state.vehicle_id,
            "case_id": str(payload.get("case_id", ""))[:80],
            "step_index": payload.get("step_index"),
            "algorithm": "hmi_comparison.compare_frames",
            "status": status,
            "passed": status == "PASS",
            "switch_check": switch,
            "full_frame_status": result.status,
            "full_frame_reasons": reasons,
            "color_difference_ratio": round(float(result.color_difference_ratio), 4),
            "similarity": round(float(result.similarity), 4),
            "ms_ssim": round(float(result.structural_similarity), 4),
            "color_similarity": round(float(result.color_similarity), 4),
            "difference_ratio": round(float(result.difference_ratio), 4),
            "valid_ratio": round(float(result.valid_ratio), 4),
            "mean_delta_e": round(float(result.mean_delta_e), 4),
            "p95_delta_e": round(float(result.p95_delta_e), 4),
            "alignment": {
                "success": bool(alignment.success),
                "status": alignment.status,
                "method": alignment.method,
                "confidence": round(float(alignment.confidence), 4),
            },
            "difference_boxes": [list(map(int, box)) for box in result.boxes],
            "critical_failures": list(result.critical_failures),
            "annotated_actual": self.cloud.encode_comparison_preview(preview),
            "expected": {
                "src": (payload["expected_image"] if payload["expected_image"].startswith(cockpit_baselines.PREFIX + "/expected/")
                        else self.cloud.public_reference_image_url(expected_path)),
                "width": int(expected_image.shape[1]),
                "height": int(expected_image.shape[0]),
            },
            "actual": {"width": int(actual_image.shape[1]), "height": int(actual_image.shape[0])},
        }


    async def cockpit_can_snapshot(self, vehicle_id: str):
        state = self.cloud.registry.get(vehicle_id)
        return {"vehicle_id": state.vehicle_id, "cockpit_can": state.cockpit_can_snapshot()}


    async def ingest_cockpit_can(self, vehicle_id: str, request: Request):
        if not self.cloud.token_matches(self.cloud.bearer_token(request.headers), self.cloud.INGEST_TOKEN):
            raise HTTPException(status_code=401, detail="invalid ingest token")
        try:
            content_length = int(request.headers.get("content-length", "0"))
        except (TypeError, ValueError):
            content_length = 0
        if content_length > cockpit_can.MAX_CAN_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail="CAN payload is too large")
        body = await request.body()
        if len(body) > cockpit_can.MAX_CAN_PAYLOAD_BYTES:
            raise HTTPException(status_code=413, detail="CAN payload is too large")
        try:
            payload = json.loads(body)
        except (TypeError, ValueError, UnicodeDecodeError):
            raise HTTPException(status_code=400, detail="invalid JSON payload")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="CAN payload must be an object")

        if "frames" in payload:
            if set(payload) != {"frames"}:
                raise HTTPException(status_code=400, detail="batch CAN payload may only contain frames")
            frames = payload.get("frames")
            if not isinstance(frames, list) or not frames:
                raise HTTPException(status_code=400, detail="frames must be a non-empty array")
            if len(frames) > cockpit_can.MAX_CAN_BATCH_FRAMES:
                raise HTTPException(status_code=413, detail="CAN batch exceeds {} frames".format(cockpit_can.MAX_CAN_BATCH_FRAMES))
        else:
            frames = [payload]

        received_at_ms = cockpit_can.now_ms()
        normalized_frames = [
            cockpit_can.normalize_cockpit_can_frame(frame, received_at_ms=received_at_ms)
            for frame in frames
        ]
        state = self.cloud.registry.get(vehicle_id)
        records = [cockpit_can.record_cockpit_can_frame(state, frame) for frame in normalized_frames]
        async with state.cockpit_can_condition:
            state.cockpit_can_condition.notify_all()
        if request.headers.get("prefer") == "return=minimal":
            return {"accepted": True, "accepted_count": len(records), "last_sequence": records[-1]["sequence"]}
        return {
            "accepted": True,
            "vehicle_id": state.vehicle_id,
            "accepted_count": len(records),
            "latest": records[-1],
            "cockpit_can": state.cockpit_can_snapshot(),
        }


    async def cockpit_can_socket(self, websocket: WebSocket, vehicle_id: str):
        if self.cloud.DASHBOARD_ACCESS_TOKEN and not self.cloud.token_matches(
            websocket.cookies.get("vcl_access", ""), self.cloud.DASHBOARD_ACCESS_TOKEN
        ):
            await websocket.close(code=4401, reason="dashboard authentication required")
            return
        state = self.cloud.registry.get(vehicle_id)
        await websocket.accept()
        streaming = websocket.query_params.get("stream") == "1"
        last_sequence = -1
        if streaming:
            # A new viewer gets a short warm start. A reconnect can resume the same server stream.
            last_sequence = max(0, state.cockpit_can_sequence - 120)
            after = websocket.query_params.get("after", "")
            if (websocket.query_params.get("stream_id") == state.cockpit_can_stream_id
                    and after.isascii() and after.isdigit() and len(after) <= 16):
                last_sequence = min(int(after), state.cockpit_can_sequence)

        async def wait_for_disconnect():
            # The CAN feed is push-only. Notice a closed tab even when the bus is silent.
            try:
                while (await websocket.receive())["type"] != "websocket.disconnect":
                    pass
            finally:
                async with state.cockpit_can_condition:
                    state.cockpit_can_condition.notify_all()

        receiver = asyncio.create_task(wait_for_disconnect())
        last_status = None
        try:
            while not receiver.done() and websocket.client_state == WebSocketState.CONNECTED:
                snapshot = (state.cockpit_can_delta(last_sequence) if streaming
                            else state.cockpit_can_snapshot(history_limit=24))
                sequence = snapshot["frame_count"]
                status = snapshot["status"]
                if sequence != last_sequence or status != last_status:
                    await websocket.send_json(dict(snapshot, vehicle_id=state.vehicle_id))
                    last_sequence = sequence
                    last_status = status
                    if streaming and snapshot["backlog"]:
                        await asyncio.sleep(0)
                        continue

                if status == "online":
                    offline_at_ms = (
                        state.cockpit_can_last_seen_ms + cockpit_can.CAN_OFFLINE_AFTER_SECONDS * 1000
                    )
                    wait_seconds = max(0.05, (offline_at_ms - cockpit_can.now_ms()) / 1000.0)
                else:
                    wait_seconds = 30.0
                async with state.cockpit_can_condition:
                    try:
                        await asyncio.wait_for(
                            state.cockpit_can_condition.wait_for(
                                lambda: receiver.done() or state.cockpit_can_sequence != last_sequence
                            ),
                            timeout=wait_seconds,
                        )
                    except asyncio.TimeoutError:
                        pass
        except (WebSocketDisconnect, ConnectionClosed, OSError, RuntimeError):
            pass
        except Exception:
            LOGGER.exception("cockpit_can_socket_failure vehicle_id=%s", state.vehicle_id)
        finally:
            receiver.cancel()
            await asyncio.gather(receiver, return_exceptions=True)
