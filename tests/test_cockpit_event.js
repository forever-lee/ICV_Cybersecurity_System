const { test } = require("node:test");
const assert = require("node:assert/strict");
global.window = {};
require("../static/cockpit/cockpit-event.js");
require("../static/cockpit/cockpit-time.js");
require("../static/cockpit/cockpit-calibration.js");
require("../static/cockpit/cockpit-tracker.js");
const { CanWindow, Vision, validate } = window.CockpitEvent;
const cfg = { early: 500, late: 500, error: 50 };
const bounds = { a: 1950, b: 2050 };
const rule = { messageId: "0x330", byteIndex: 2, mask: 3, shift: 0, expectedRaw: 2, stableFrames: 2 };
function data(at, byte) {
  return { source: "Vector XL", channel: "0", is_rx: true, can_id: "0x330", capture_id: "one",
    source_sequence: at, captured_at_us: at * 1000, received_at_ms: 4700, dlc: 8,
    data_hex: "00 20 " + byte.toString(16).padStart(2, "0") + " 00 02 3E 40 71" };
}
function fixture(change = 2000, r = rule) {
  return Array.from({ length: 25 }, (_, i) => {
    const t = 800 + i * 100;
    const value = t >= change ? r.expectedRaw : 3 - r.expectedRaw;
    return data(t, (value << r.shift) | ((i % 2 ? 0xaa : 0x55) & ~r.mask));
  });
}
function check(delta, r = rule, visual = bounds, options = cfg) {
  const bus = new CanWindow(r, "0");
  bus.ingest({ delta }, 4800);
  return bus.evaluate(visual, options, 1200);
}

test("six HVAC actions select exactly their own bits on the acquisition timeline", () => {
  for (const [feature_code, shift] of [["unlock_active_ventilation", 0], ["unlock_window_ventilation", 2], ["ac_self_drying", 4]]) {
    for (const expectedRaw of [1, 2]) {
      const can = { ...rule, mask: 3 << shift, shift, expectedRaw };
      const action = { feature_code, state: expectedRaw === 1 ? "OFF" : "ON", can, expected: "photo", switch_region: [1,2,3,4] };
      validate(action);
      assert.throws(() => validate({ ...action, can: { ...can, shift: 6 } }));
      const result = check(fixture(2000, can), can);
      assert.equal(result.state, "pass");
      assert.equal(result.c, 2000);
      assert.deepEqual(result.range, [-100, 100]);
      assert.deepEqual(result.liveFrames.map(f => f.source_sequence), [1800, 1900, 2000, 2100]);
    }
  }
});

test("bidirectional tolerance has inclusive edges and an uncertainty zone", () => {
  assert.equal(check(fixture(1600)).state, "pass");
  assert.equal(check(fixture(2400)).state, "pass");
  assert.equal(check(fixture(2500)).state, "invalid");
  assert.equal(check(fixture(2700)).state, "fail");
  assert.equal(check(fixture(1300)).state, "fail");
  assert.equal(check(fixture(1800), rule, bounds, { ...cfg, early: 50 }).state, "fail");
  assert.equal(check(fixture(), rule, { a: 1200, b: 2060 }).state, "invalid");
  assert.equal(check(fixture(), rule, { a: 2100 }).state, "invalid");
});

test("pre-existing state, loss, session change and incomplete windows are not matches", () => {
  assert.equal(check(fixture(0)).state, "invalid");
  assert.equal(check(fixture(10000)).state, "fail");
  const one = fixture(10000);
  one[12] = data(2000, 2);
  assert.equal(check(one).state, "fail");
  assert.equal(check(fixture().slice(0, 14)).state, "invalid");
  assert.equal(check(fixture().filter(f => f.source_sequence !== 2000)).state, "invalid");
  const mixed = fixture();
  mixed[13].capture_id = "other";
  assert.equal(check(mixed).state, "invalid");
  const twice = fixture();
  twice[14] = data(2200, 1);
  twice[15] = data(2300, 1);
  assert.equal(check(twice).state, "invalid");
});

test("only the selected real Rx source contributes, duplicates cannot confirm an edge", () => {
  for (const overrides of [{is_extended_id: true}, {is_rx: false}, {is_fd: true}, {test: true},
    {channel: "1"}, {can_id: "0x123"}, {source: "Replay"}, {captured_at_us: null}, {dlc: 4}]) {
    assert.equal(check(fixture().map(f => ({ ...f, ...overrides }))).state, "invalid");
  }
  const bus = new CanWindow(rule, "0");
  const delta = fixture().slice(0, 13);
  bus.ingest({ delta }, 2250);
  bus.ingest({ delta }, 2350);
  assert.equal(bus.edges(1000).length, 0);
  bus.ingest({ delta: fixture().slice(13) }, 3300);
  assert.equal(bus.edges(1000).length, 1);
  bus.ingest({ restart: true }, 3300);
  assert.equal(bus.evaluate(bounds, cfg, 1200).state, "invalid");
});

test("distinct frames only, obstruction resets streak, event retains first new frame", () => {
  const v = new Vision("ON");
  for (const t of [0, 50, 100]) v.add(t, "OFF");
  assert.equal(v.a, 100);
  for (const t of [150, 150, 150, 200]) v.add(t, "ON");
  assert.equal(v.b, undefined);
  v.add(250, null);
  for (const t of [350, 400, 450]) v.add(t, "ON");
  assert.equal(v.a, 100);
  assert.equal(v.b, 350);
  const current = new Vision("OFF");
  for (const t of [50, 100]) current.add(t, "OFF");
  assert.equal(current.add(150, "OFF"), "already");
  assert.equal(current.b, undefined);
});

test("the two switch interiors must agree, with a separate unknown state", () => {
  const sample = (left, right) => {
    const bytes = new Uint8ClampedArray(48 * 24 * 4);
    for (let i = 0; i < 48 * 24; i++) bytes.set(i % 48 < 24 ? left : right, 4 * i);
    return window.CockpitTracker.classify(bytes);
  };
  const white = [245,245,230], dark = [48,50,70];
  assert.equal(sample([245,100,6], white), "ON");
  assert.equal(sample(white,dark), "OFF");
  assert.equal(sample(white,white), null);
  assert.equal(sample(dark,dark), null);
  assert.equal(sample(white,[40,50,70]), null); // Saturation above the OpenCV dark threshold.
});

test("optical calibration handles minute rollover and rejects ambiguous input", () => {
  const { offset } = window.CockpitCalibration;
  assert.equal(offset(61000, "58.500"), 2500);
  assert.equal(offset(35020, "32.920"), 2100);
  assert.throws(() => offset(61000, "12.000"));
  assert.throws(() => offset(61000, "60.000"));
});

test("the live runner waits for an observable change and uses Vector time, not delivery time", async t => {
  require("../static/cockpit/cockpit-auto.js");
  const base = Date.now();
  let tick, now = base, value = "OFF";
  t.mock.method(Date, "now", () => now);
  t.mock.method(performance, "now", () => now - base);
  t.mock.method(global, "setInterval", fn => { tick = fn; return 0; });
  const tracker = window.CockpitTracker;
  t.mock.method(tracker, "create", () => () => value);
  global.document = {
    hidden: false,
    createElement: () => ({ getContext: () => ({ drawImage() {} }), toDataURL: () => value }),
  };
  t.after(() => { delete global.document; });
  const setup = async (mode = "capture") => {
    const images = [];
    now = base;
    value = "OFF";
    const run = window.CockpitAuto.start({
      action: { feature_name: "解锁主动换气", state: "ON", can: rule },
      config: { ...cfg, mode, anchor: base, delay: 2500, channel: 0, wait: 5 },
      progress() {}, current: () => true,
      compare: async (image, locate) => {
        images.push(image);
        return locate ? { switch_check: { actual: "OFF", tracking: { width: 640, height: 360 } } }
          : { status: image === "ON" ? "PASS" : "FAIL", switch_check: { actual: image } };
      },
    });
    function frame(pts, state, delayMs = 2500) {
      value = state;
      now = base + pts + delayMs;
      run.frame({}, { pts, width: 640, height: 360, shown: now, stream: 1,
        ...(mode === "web" ? { source: "分片估算", delayMs, segmentAt: base + pts + 300 }
          : { source: "Jetson 逐帧接收", capturedAt: base + pts }) });
    }
    frame(-2500, "OFF");
    await Promise.resolve();
    const feed = (from, to) => {
      const delta = [];
      for (let i = from; i <= to; i += 100) delta.push(data(base + i, i < 2000 ? 1 : 2));
      run.ingest({ delta });
    };
    now = base + 1050;
    feed(0, 1000);
    for (const pts of [-1450,-1400,-1350]) frame(pts, "OFF");
    return { frame, feed, run, images };
  };
  const trial = await setup();
  for (const pts of [1850,1900,1950]) trial.frame(pts, "OFF");
  trial.frame(2000, null);
  for (const pts of [2050,2100,2150]) trial.frame(pts, "ON");
  assert.deepEqual(trial.images, ["OFF"]); // No verdict until the delayed CAN window is complete.
  trial.feed(1100, 3000);
  tick();
  const result = await trial.run.done;
  assert.equal(result.check.state, "pass", result.check.reason);
  assert.equal(result.check.b, base + 2050);
  assert.equal(result.check.c, base + 2000);
  assert.equal(result.check.shotAt, base + 2150);
  assert.equal(result.check.clockSource, "Jetson 逐帧接收");
  assert.equal(result.check.frameAge, 2500);
  assert.deepEqual(trial.images, ["OFF", "ON"]);

  const web = await setup("web");
  for (const pts of [1850,1900,1950]) web.frame(pts, "OFF");
  web.frame(2050, "ON", 2700);
  web.frame(2100, "ON", 2750);
  web.frame(2150, "ON", 2800);
  web.feed(1100, 3000);
  tick();
  const { check } = await web.run.done;
  assert.equal(check.state, "pass", check.reason);
  assert.equal(check.webAt, base + 4750);
  assert.equal(check.frameAge, 2700);
  assert.equal(check.b, base + 2050);
  assert.equal(check.c - check.b, -50);
  assert.equal(check.shotAt, base + 2150);
  assert.equal(check.estimated, true);

  const stuck = await setup("calibrated");
  now = base + 3100;
  stuck.feed(1100, 3000);
  for (const pts of [3100,3150,3200]) stuck.frame(pts, "OFF");
  const failure = await stuck.run.done;
  assert.equal(failure.comparison.result.status, "FAIL");
  assert.equal(failure.check.state, "invalid");

  const missed = await setup();
  missed.frame(9000, "OFF");
  tick();
  assert.equal((await missed.run.done).check.state, "invalid");
  assert.deepEqual(missed.images, ["OFF"]);
});

test("per-frame PTS lookup never substitutes another frame, a segment or presentation time", () => {
  const { Timeline, resolve } = window.CockpitTime;
  const clock = new Timeline();
  const item = { payload: new ArrayBuffer(52), createdAt: 9000 };
  const view = new DataView(item.payload);
  view.setUint32(0, 44);
  view.setUint32(4, 0x66726565);
  view.setUint32(8, 0x49435631);
  view.setBigUint64(12, 0n);
  view.setBigUint64(20, 5000n);
  view.setBigUint64(28, 33333n);
  view.setBigUint64(36, 5034n);
  view.setUint32(48, 0x6d6f6f66);
  clock.unpack(item);
  assert.equal(item.payload.byteLength, 8);
  clock.appended(item, 0, 66.666);
  assert.equal(clock.at(0).capturedAt, 5000);
  assert.equal(clock.at(33.334).capturedAt, 5034);
  assert.deepEqual(clock.at(35), {});
  const cfg = { mode: "capture", delay: 2500 };
  assert.equal(resolve({ ...clock.at(0), shown: 7800 }, cfg).t, 5000);
  assert.throws(() => resolve({ ...clock.at(35), shown: 7800 }, cfg), /缺少逐帧/);
  assert.throws(() => resolve({ ...clock.at(0), shown: 4700 }, cfg), /同步/);
  assert.throws(() => resolve({ ...clock.at(0), shown: 16000 }, cfg), /积压/);
});

test("Web delay comes from the displayed segment even when newer segments have arrived", () => {
  const { Timeline, resolve, delay } = window.CockpitTime;
  const clock = new Timeline();
  clock.appended({ createdAt: 10000 }, 0, 1000);
  clock.appended({ createdAt: 11050 }, 0, 2000);
  const meta = { ...clock.at(650), shown: 12000 };
  meta.delayMs = delay(meta);
  assert.equal(meta.delayMs, 2350);
  assert.equal(delay({ ...clock.at(1000), shown: 12000 }), 1950);
  assert.throws(() => resolve(meta, { mode: "capture" }), /缺少逐帧/);
  assert.equal(resolve(meta, { mode: "web" }).t, 9650);
  assert.equal(resolve(meta, { mode: "calibrated", delay: 2400 }, meta).t, 9600);
});

test("Web subtracts the current delay exactly once and rejects absent or invalid readings", () => {
  const { resolve, delay } = window.CockpitTime;
  const noon = Date.UTC(2026, 11, 30, 4);
  const cfg = { mode: "web", delay: 2500 };
  for (const lag of [0, 2000, 2980]) {
    const meta = { shown: noon + lag, capturedAt: noon, source: "JPEG 逐帧接收" };
    meta.delayMs = delay(meta);
    assert.equal(resolve(meta, cfg).t, noon);
  }
  assert.ok(Number.isNaN(delay({ shown: noon, segmentAt: 0, remainingMs: 0 })));
  for (const delayMs of [undefined, NaN, -1, 10001]) {
    assert.throws(() => resolve({ shown: noon + 2000, delayMs }, cfg), /延迟/);
  }
});

test("wide window admits a real 1 s offset, still rejects out-of-window, missing and ambiguous edges", () => {
  const cfg = { early: 1500, late: 1500, error: 200 };
  const verdict = change => {
    const bus = new CanWindow(rule, "0");
    const delta = Array.from({ length: 48 }, (_, i) => data(100 + 100*i, 100 + 100*i >= change ? 2 : 1));
    bus.ingest({ delta }, 4900);
    return bus.evaluate({ a: 2300, b: 2400 }, cfg, 100).state;
  };
  assert.equal(verdict(1400), "pass");
  assert.equal(verdict(3400), "pass");
  assert.equal(verdict(3900), "invalid");
  assert.equal(verdict(4300), "fail");
  assert.equal(verdict(Infinity), "fail");
  assert.equal(verdict(0), "invalid");
});
