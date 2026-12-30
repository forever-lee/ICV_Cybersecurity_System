"""State-only inspection of the EV460 HVAC switches in aligned cockpit photos."""

import cv2
import numpy as np


def locate_switch(reference, actual, action):
    """First frame only. Skip full-frame similarity metrics until an event."""
    from .cockpit_hmi_comparison import align_frames

    cv2.ocl.setUseOpenCL(False)
    alignment = align_frames(reference, actual, switch_photo=True)
    check = inspect_switch(reference, alignment, action)
    if check["actual"]:
        check["tracking"] = tracking_geometry(alignment, check["region"], actual.shape)
    return {"switch_check": check}


def tracking_geometry(alignment, rect, image_shape):
    """Map the validated switch and its row label back into the live camera."""
    x, y, right, bottom = rect
    w = right - x
    height, width = image_shape[:2]
    try:
        transform = np.linalg.inv(alignment.transform)
    except np.linalg.LinAlgError:
        return None

    def project(left, end):
        points = np.float32([[[left, y], [end, y], [end, bottom], [left, bottom]]])
        quad = cv2.perspectiveTransform(points, transform)[0]
        if (not np.isfinite(quad).all() or (quad < 0).any()
                or (quad > [width, height]).any() or not cv2.isContourConvex(quad)):
            return None
        # Average opposite edges to keep the two samples away from the border.
        l, t = (quad[0, 0] + quad[3, 0]) / 2, (quad[0, 1] + quad[1, 1]) / 2
        r, b = (quad[1, 0] + quad[2, 0]) / 2, (quad[2, 1] + quad[3, 1]) / 2
        if r - l < 20 or b - t < 10:
            return None
        return [float(v) for v in (l, t, r - l, b - t)]

    switch, label = project(x, right), project(x - 3*w, x - w)
    if switch and label:
        return {"switch": switch, "label": label, "width": width, "height": height}
    return None


def _read_switch(image, rect):
    x, y, right, bottom = rect
    hsv = cv2.cvtColor(image[y:bottom, x:right], cv2.COLOR_BGR2HSV)
    h, w = hsv.shape[:2]
    # Sample both interiors, leaving out the border, split line and reflections.
    def coverage(start, stop):
        hue, sat, val = cv2.split(hsv[h // 5:4 * h // 5, start * w // 100:stop * w // 100])
        warm = (hue <= 32) & (sat >= 95) & (val >= 125)
        light = (sat < 95) & (val >= 145)
        dark = (sat < 100) & (val < 145)
        return float(warm.mean()), float(light.mean()), float(dark.mean())

    left, right = coverage(10, 40), coverage(60, 90)
    if left[0] >= .65 and right[1] >= .65:
        return "ON"
    if left[1] >= .65 and right[2] >= .65:
        return "OFF"
    return None


def inspect_switch(reference, alignment, action):
    """Use the matching F01 rectangle as geometry only. No fault pixels are read."""
    rect = action["switch_region"]
    x, y, right, bottom = rect
    w, h = right - x, bottom - y
    height, width = reference.shape[:2]
    name = action["feature_name"]
    target = action["state"]
    labels = {"ON": "开启", "OFF": "关闭", None: "未识别"}

    def report(status, detail, actual=None):
        return {"status": status, "feature": name, "expected": target, "actual": actual,
                "region": rect, "detail": detail}

    if not alignment.success:
        return report("INVALID", "照片未对齐，请上传包含完整空调设置页的清晰照片")
    if (w < 20 or h < 10 or x < 3 * w or y < 0 or right > width or bottom > height
            or (width, height) != (action["width"], action["height"])):
        return report("INVALID", "开关标注与基线图片尺寸不符，请复核基线")
    if _read_switch(reference, rect) != target:
        return report("INVALID", "Expected 开关外观与目标状态不一致，请复核基线及标注")
    if np.mean(alignment.valid_mask[y:bottom, x:right] > 0) < .95:
        return report("INVALID", "照片未覆盖完整开关，请重新拍摄")

    # Repeated controls look alike. Guard against matching a neighbouring row
    # or another settings page using the feature label just left of the switch.
    def label_crop(image):
        return cv2.cvtColor(image[y:bottom, x-3*w:x-w], cv2.COLOR_BGR2GRAY)

    label = label_crop(reference)
    score = cv2.matchTemplate(label_crop(alignment.aligned), label, cv2.TM_CCOEFF_NORMED)[0, 0]
    if label.std() < 8 or not score >= .55:
        return report("INVALID", f"未能可靠定位“{name}”所在行，请核对页面、取景与遮挡")
    actual = _read_switch(alignment.aligned, rect)
    if actual is None:
        return report("FAIL", f"{name}的开关颜色或滑块位置异常，期望{labels[target]}，请核对标框区域")
    return report("PASS" if actual == target else "FAIL",
                  f"{name} · 实测{labels[actual]}，期望{labels[target]}", actual)
