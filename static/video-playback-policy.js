(() => {
  "use strict";

  // Shared fMP4 playback policy for both browser cameras.
  window.VShieldVideoPlaybackPolicy = Object.freeze({
    TARGET_BUFFER_SECONDS: 1,
    RESUME_BUFFER_SECONDS: 1,
    MAX_PENDING_SECONDS: 20,
    MAX_SEQUENCE_LAG: 20,
    SEQUENCE_LAG_GRACE_MS: 15000,
    RECOVERY_COOLDOWN_MS: 6000,
    CONNECT_GRACE_MS: 7000,
    CATCHUP_BUFFER_SECONDS: 6,
    CATCHUP_PLAYBACK_RATE: 1.04,
    MAX_BUFFER_AHEAD_SECONDS: 20,
    BUFFER_LAG_GRACE_MS: 15000,
    SEEK_RECOVERY_MS: 5000,
    MAX_END_TO_END_LATENCY_MS: 10000,
    LATENCY_RECOVERY_GRACE_MS: 5000,
    LATENCY_RECOVERY_COOLDOWN_MS: 30000,
    startTime(start, end) {
      return Math.max(start, end - Math.min(this.TARGET_BUFFER_SECONDS, end - start - 0.2));
    },
    sequenceLag(newest, current) {
      if (!Number.isInteger(newest) || !Number.isInteger(current)) return 0;
      const distance = (newest - current) >>> 0;
      return distance < 0x80000000 ? distance : 0;
    },
  });
})();
