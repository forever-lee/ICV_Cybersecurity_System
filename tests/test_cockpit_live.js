// Run with node --test tests/test_cockpit_live.js. No simulated vehicle is required.
const { test } = require("node:test");
const assert = require("node:assert/strict");
global.window = {};
require("../static/cockpit/cockpit-live.js");
const { merge, observe } = window.CockpitLive;
const frame = (n, overrides = {}) => ({
  sequence: n, source_sequence: n, capture_id: "a", can_id: "0x330", channel: "0",
  captured_at_ms: 1000, captured_at_us: 1000000 + n, received_at_ms: 1050, raw: 2, ...overrides,
});
function evaluate(delta, check = { sequenceAfter: 0, startedAt: 1000 }, stream_id = "first") {
  observe(check, {delta, stream_id}, {messageId: "0x330", stableFrames: 2}, {
    maxSkew: 5000, allowTest: false, signalFromFrame: f => f.raw, compareCanSignal: raw => raw === 2,
  });
  return check;
}

test("overlapping snapshot and delta do not deliver the same frame twice", () => {
  const first = merge(null, {frame_count: 2, history: [frame(2), frame(1)]});
  const resumed = merge(first, {frame_count: 3, frames: [frame(2), frame(3)]});
  assert.deepEqual(first.delta.map(f => f.sequence), [1, 2]);
  assert.deepEqual(resumed.delta.map(f => f.sequence), [3]);
  assert.deepEqual(resumed.history.map(f => f.sequence), [3, 2, 1]);
  const gap = merge(resumed, {frame_count: 6, frames: [frame(6)]});
  assert.equal(gap.missed, 2);
});

test("two distinct target samples count across batches with unrelated IDs between", () => {
  const check = evaluate([frame(1), frame(2, {can_id: "0x123"})]);
  assert.equal(check.matchedFrames, 1);
  evaluate([frame(3), frame(4, {raw: 1})], check);
  assert.equal(check.matchedFrames, 2);
  assert.deepEqual(check.liveFrames.map(f => f.sequence), [1, 3]);
});

test("duplicates, other channels, extended frames and simulation cannot complete the pair", () => {
  for (const options of [{source_sequence: 1}, {channel: "1"}, {capture_id: "other"},
    {captured_at_us: 1000001}, {is_extended_id: true}, {test: true}]) {
    assert.equal(evaluate([frame(1), frame(2, options)]).matchedFrames, 1);
  }
});

test("stale samples, counter gaps and wrong values break continuity", () => {
  for (const options of [{received_at_ms: 7000}, {captured_at_ms: 999}, {source_sequence: 4},
    {sequence: 4}, {raw: 1}]) {
    assert.ok(evaluate([frame(1), frame(2, options)]).matchedFrames < 2);
  }
  assert.equal(evaluate([frame(1), frame(2, {raw: 1}), frame(3)]).matchedFrames, 1);
});

test("a server restart resets the cursor and evidence", () => {
  const check = evaluate([frame(1)]);
  evaluate([frame(1)], check, "second");
  assert.equal(check.matchedFrames, 1);
  assert.equal(check.liveFrames.length, 1);
  const restarted = merge({stream_id: "first", frame_count: 512, history: [frame(512)]},
    {stream_id: "second", frame_count: 1, frames: [frame(1)]});
  assert.equal(restarted.restart, true);
  assert.deepEqual(restarted.history.map(f => f.sequence), [1]);
});
