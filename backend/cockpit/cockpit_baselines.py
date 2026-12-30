"""Read-only access to the single-function action library maintained by cockpit-baseline-admin."""
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

PREFIX = "/api/cockpit/baselines"
HVAC_SWITCHES = {"unlock_active_ventilation", "unlock_window_ventilation", "ac_self_drying"}
FAULT_NAMES = {
    "F01": "功能开关状态错误", "F02": "功能开关颜色异常", "F03": "功能控件缺失",
    "F04": "功能数值显示错误", "F05": "滑块位置错误", "F06": "选项高亮错误",
    "F07": "文字乱码及缺失", "F08": "控件位置偏移",
}
ALIASES = {
    "unlock_active_ventilation": ("主动换气",),
    "unlock_window_ventilation": ("降窗通风",),
    "ac_self_drying": ("自干燥",),
    "display_brightness": ("亮度",),
    "driving_video": ("行车播放",),
    "system_language": ("语言",),
    "bluetooth_main": ("蓝牙",),
}
VALUE_ALIASES = {"打开": "开启", "开": "开启", "关": "关闭", "英文": "english", "英语": "english"}


class LibraryUnavailable(Exception):
    pass


@contextmanager
def _read(path):
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db
    except sqlite3.Error as error:
        raise LibraryUnavailable("无法读取座舱基线库，请检查 COCKPIT_BASELINE_DB 和数据库版本") from error


def _file(db_path, uri, folder):
    if not uri:
        return None
    root = (db_path.parent / folder).resolve()
    path = (db_path.parent / uri).resolve()
    if root.parent != db_path.parent or root not in path.parents:
        return None
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".bmp"} or not path.is_file():
        return None
    return path


def valid_image_key(kind, item_id, digest):
    return kind in ("expected", "fault") and 0 < item_id < 2**63 and bool(re.fullmatch(r"[a-fA-F0-9]{64}", digest))


def image_file(db_path, kind, item_id, digest):
    """Only serve registered images. An old case cannot silently switch to a newer picture."""
    with _read(db_path) as db:
        if kind == "expected":
            row = db.execute("SELECT image_uri FROM visual_expected_state WHERE id=? AND sha256=?",
                             (item_id, digest)).fetchone()
            folder = "images"
        elif kind == "fault":
            row = db.execute("""
                SELECT x.image_uri FROM visual_fault_sample x
                JOIN visual_expected_state s ON s.id=x.state_id AND s.sha256=x.source_sha256
                WHERE x.id=? AND x.sha256=? AND x.review!='已停用'
            """, (item_id, digest)).fetchone()
            folder = "fault-images"
        else:
            return None
        return _file(db_path, row["image_uri"], folder) if row else None


def _key(value):
    return re.sub(r"[\s“”「」：:，,=]+", "", str(value)).lower()


def _matches(value, row):
    value = VALUE_ALIASES.get(value, value)
    label = _key(row["semantic_value"])
    if value in (label, _key(row["state"])):
        return True
    if re.fullmatch(r"[+-]?\d+[档级]?", value) and re.fullmatch(r"[+-]?\d+", label):
        return int(value.rstrip("档级")) == int(label)
    return False


def _resolve(text, rows):
    text = _key(text).removeprefix("实车")
    if text in ("全部功能", "全部动作"):
        return rows
    for row in rows:
        if text == _key(row["feature_code"] + "_" + row["state"]):
            return [row]
    prefix = ""
    for word in ("开启", "打开", "关闭"):
        if text.startswith(word):
            text, prefix = text[len(word):], word
            break
    # Prefer the longest feature name to distinguish 蓝牙设置 from 蓝牙开关 and numeric suffixes.
    names = {}
    categories = {}
    for row in rows:
        code = row["feature_code"]
        for name in (row["feature_name"], code, *ALIASES.get(code, ())):
            names.setdefault(_key(name), []).append(row)
        category = _key(row["category"])
        categories.setdefault(category, []).append(row)
        if category.endswith("设置"):
            categories.setdefault(category[:-2] + "控制", []).append(row)
    for name in sorted(set(names) | set(categories), key=len, reverse=True):
        if not name or not text.startswith(name):
            continue
        candidates = names.get(name) or categories[name]
        suffix = re.sub(r"^(?:功能|控制|开关|状态|设置为|设置成|设为|调到|调至|调整为|调节到|调节|设置|为)*", "", text[len(name):])
        if prefix and suffix:
            raise ValueError("请为每个动作指定一个目标状态")
        value = prefix or suffix
        if not value or value in ("全部状态", "开启和关闭", "开关状态"):
            return candidates
        selected = [r for r in candidates if _matches(value, r)]
        if not selected:
            raise ValueError("基线库未收录该状态，请从功能和目标状态列表选择")
        return selected
    return []


def _can(row):
    if row["can_status"] != "CONFIGURED":
        return None
    required = ("byte_index", "can_mask", "expected_raw", "shift_bits", "stable_frames", "timeout_ms")
    if not row["can_id_hex"] or not row["signal_name"] or any(row[k] is None for k in required):
        return None
    mask, shift, raw = row["can_mask"], row["shift_bits"], row["expected_raw"]
    if not (0 < mask <= 255 and 0 <= shift <= 7 and row["byte_index"] >= 0
            and row["stable_frames"] > 0 and row["timeout_ms"] > 0):
        return None
    masked = raw << shift
    if masked & mask != masked or row["expected_masked"] not in (None, masked):
        return None
    return {
        "messageId": row["can_id_hex"], "messageName": row["message_name"],
        "signalName": row["signal_name"], "expectedRaw": raw, "expectedText": row["semantic_value"],
        "byteIndex": row["byte_index"], "bitRange": row["bit_range"], "mask": mask, "shift": shift,
        "expectedMasked": masked, "stableFrames": row["stable_frames"], "timeoutMs": row["timeout_ms"],
        "encoding": "Data[{}] & 0x{:02X} = 0x{:02X}".format(row["byte_index"], mask, masked),
        "frameData": row["frame_data_hex"],
    }


def _faults(db, rows):
    grouped = {}
    if not rows or not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='visual_fault_sample'").fetchone():
        return grouped
    ids = {r["id"] for r in rows}
    for item in db.execute("""
        SELECT x.* FROM visual_fault_sample x JOIN visual_expected_state s
        ON s.id=x.state_id AND s.sha256=x.source_sha256
        WHERE x.review!='已停用' ORDER BY x.state_id, x.kind
    """):
        if item["state_id"] in ids:
            # The F01 annotation identifies the switch on this exact Expected revision.
            region = None
            if item["kind"] == "F01" and "region_json" in item.keys():
                try:
                    region = json.loads(item["region_json"])
                except (TypeError, ValueError):
                    pass
            grouped.setdefault(item["state_id"], []).append({
                "region": region,
                "kind": item["kind"], "name": FAULT_NAMES.get(item["kind"], item["kind"]),
                "description": item["description"], "review": item["review"], "notes": item["notes"],
                "url": f"{PREFIX}/fault/{item['id']}/{item['sha256']}",
            })
    return grouped


def catalog(db_path: Path, query=""):
    """Read the choices and all matched actions from the same SQLite snapshot."""
    with _read(db_path) as db:
        rows = db.execute("""
            SELECT f.code AS feature_code, f.name AS feature_name, f.category, s.*
            FROM visual_feature f JOIN visual_expected_state s ON s.feature_id=f.id
            ORDER BY f.display_order, f.id, s.state_order, s.id
        """).fetchall()
        features = {}
        for row in rows:
            feature = features.setdefault(row["feature_code"], {
                "code": row["feature_code"], "name": row["feature_name"],
                "category": row["category"], "states": [],
            })
            feature["states"].append({"code": row["state"], "value": row["semantic_value"]})
        parts = [p.strip() for p in re.split(r"→|->|[，,、；;\n]", query) if p.strip()]
        result = {"features": list(features.values()), "count": len(rows), "actions": [],
                  "sequence": len(parts) > 1, "error": ""}
        selected = []
        for part in parts:
            try:
                matches = _resolve(part, rows)
            except ValueError as error:
                result["error"] = str(error)
                return result
            if result["sequence"] and len(matches) != 1:
                result["error"] = f"请为“{part}”明确指定一个已收录的状态"
                return result
            selected.extend(matches)
        faults = _faults(db, selected)
        for row in selected:
            image = _file(db_path, row["image_uri"], "images")
            action = {k: row[k] for k in (
                "id", "feature_code", "feature_name", "category", "state", "semantic_value",
                "image_source", "image_file_name", "approval_status", "width", "height", "notes",
            )}
            action.update({
                "code": f"{row['feature_code'].upper()}_{row['state']}",
                "expected": f"{PREFIX}/expected/{row['id']}/{row['sha256']}" if image else None,
                "can": _can(row), "faults": faults.get(row["id"], []),
            })
            if row["feature_code"] in HVAC_SWITCHES and row["state"] in ("ON", "OFF"):
                for fault in action["faults"]:
                    rect = fault["region"]
                    if isinstance(rect, list) and len(rect) == 4 and all(type(x) is int for x in rect):
                        x, y, right, bottom = rect
                        if 0 <= x < right <= (row["width"] or 0) and 0 <= y < bottom <= (row["height"] or 0):
                            action["switch_region"] = rect
                            break
            result["actions"].append(action)
        return result
