(function (root) {
  "use strict";

  function distanceMeters(a, b) {
    const latitude = (Number(a.latitude) + Number(b.latitude)) * Math.PI / 360;
    const dx = (Number(a.longitude) - Number(b.longitude)) * 111320 * Math.cos(latitude);
    const dy = (Number(a.latitude) - Number(b.latitude)) * 110540;
    return Math.hypot(dx, dy);
  }

  class NavigationFilter {
    constructor() { this.reset(); }

    reset() { this.last = null; this.lastKey = null; }

    accept(sample) {
      if (!sample) return null;
      const latitude = Number(sample.latitude);
      const longitude = Number(sample.longitude);
      const time = Number(sample.captured_at_ms);
      if (!Number.isFinite(latitude) || !Number.isFinite(longitude)
        || Math.abs(latitude) > 90 || Math.abs(longitude) > 180
        || (latitude === 0 && longitude === 0)
        || !Number.isFinite(time) || time <= 0) return null;
      const key = `${time}:${longitude}:${latitude}`;
      if (key === this.lastKey) return this.last;
      const accuracy = Number(sample.accuracy_m);
      // A bad reported fix must not move the map marker or extend the trail.
      if (sample.accuracy_m != null && (!Number.isFinite(accuracy) || accuracy > 30)) return null;
      if (!this.last || this.last.coordinate_system !== sample.coordinate_system) {
        this.last = { ...sample, latitude, longitude };
        this.lastKey = key;
        return this.last;
      }
      const dt = (time - Number(this.last.captured_at_ms)) / 1000;
      if (dt <= 0) return null;
      const distance = distanceMeters(sample, this.last);
      const reportedSpeed = Number(sample.speed_kph);
      const speedMps = Number.isFinite(reportedSpeed) ? Math.max(0, reportedSpeed) / 3.6 : 0;
      const allowedMps = Math.max(35, speedMps + 15);
      if (distance > allowedMps * dt + 15) return null;
      const stationary = Number.isFinite(reportedSpeed) && reportedSpeed < 3;
      const noiseRadius = Math.max(5, Math.min(15, Number.isFinite(accuracy) && accuracy > 0 ? accuracy : 8));
      // Short, large movements while the reported vehicle speed is zero are
      // usually multipath drift. Wait for a credible moving fix before shifting.
      if (stationary && distance > Math.max(15, noiseRadius * 2) && dt < 10) return null;
      let filtered;
      if (stationary && distance < noiseRadius) {
        filtered = { ...sample, latitude: this.last.latitude, longitude: this.last.longitude };
      } else {
        // Accuracy-aware smoothing. A moving vehicle remains responsive while
        // isolated GNSS noise contributes less to the displayed position.
        const alpha = Math.max(0.35, Math.min(0.8, 8 / Math.max(8, accuracy || 8)));
        filtered = {
          ...sample,
          latitude: Number(this.last.latitude) + (latitude - Number(this.last.latitude)) * alpha,
          longitude: Number(this.last.longitude) + (longitude - Number(this.last.longitude)) * alpha,
        };
      }
      this.last = filtered;
      this.lastKey = key;
      return filtered;
    }
  }

  root.VShieldNavigationFilter = { NavigationFilter, distanceMeters };
})(typeof window !== "undefined" ? window : globalThis);
