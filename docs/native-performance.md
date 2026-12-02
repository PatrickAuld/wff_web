# Native Wear OS performance

The native performance tool measures the Wear OS renderer, without Canvas or
a WebView on the watch. WFF face APKs are resource-only: their package is not
necessarily the process to profile. On Pixel Watch this can be
`com.google.wear.watchface.runtime`. Discover the actual process and surface.

Requires Python 3, local ADB, an installed and selected face, and the official
[Perfetto trace processor](https://perfetto.dev/docs/quickstart/trace-analysis).

```sh
pnpm perf:native inspect-face ../watches/faces/thread-portrait --output /tmp/thread-costs.json
adb devices -l
pnpm perf:native discover --serial WATCH_SERIAL
```

Discovery prints wallpaper state, process names and SurfaceFlinger surfaces.
`--package` identifies the resource APK; `--process` identifies its renderer;
`--layer` must identify the watch-face surface rather than editor/launcher UI.

Static inventory lists millisecond sources, costly expressions, SOURCE/MASK
layers and decompressed PNG sizes across all branches. It does not simulate
visibility, native caching, cropping or subscriptions. Condition nesting does
not prove native subscriptions stop updating. The inventory is not a calibrated
performance model or the official
[WFF memory evaluator](https://developer.android.com/training/wearables/wff/memory-usage).

## Pixel Watch 4 preflight

Use Java 17+, Android SDK Platform 36 and Build Tools 36.0.0. Download the [Google evaluator and validator JARs](https://github.com/google/watchface/releases/tag/latest). The example uses the standard Android Studio debug key. For a fresh key, use the keytool command in the repository CI workflow. The build stages watchface.xml, assets, fonts, strings and an optional picker preview into a resource-only APK.

```sh
pnpm perf:preflight ../watches/faces/thread-portrait --version 4 \
  --profile pixel-watch-4-45mm --validator ./wff-validator.jar \
  --memory-evaluator ./memory-footprint.jar \
  --android-jar "$ANDROID_HOME/platforms/android-36/android.jar" \
  --build-tools "$ANDROID_HOME/build-tools/36.0.0" \
  --keystore "$HOME/.android/debug.keystore" --output /tmp/thread-preflight
```

The output directory contains face.apk and preflight.json. Use a fresh directory for each build. For a production package, supply `--apk FILE` in place of the keystore and platform JAR. The check verifies the APK's WFF version, embedded XML, and Google's active and ambient memory estimates. The default budgets are 100 and 10 MiB. Failure produces a report and a nonzero exit.

The two [Pixel Watch 4](https://store.google.com/product/pixel_watch_4_specs) presets use [426 pixels](https://www.att.com/buy/wearables/google-pixel-watch-4-41mm.html) and [480 pixels](https://www.att.com/buy/wearables/google-pixel-watch-4-45mm.html), both with a 60 Hz target. A custom JSON profile takes integer width, height and targetHz. These settings determine the pixel surface size and nominal frame budget. Google's memory estimate uses APK resources. The expression count is a workload scenario assuming every millisecond-dependent expression evaluates once per frame. Actual visibility, runtime cadence, allocation and scheduling require measurement.

Install the preflight APK on the paired watch, select its **face directory name** in the picker, and use the capture commands below with `--package dev.wffweb.preview` and `--apk /tmp/thread-preflight/face.apk`. Use distinct `--package` names to keep multiple preflight faces installed.

## Compare the selected watch face to Chromium

```sh
pnpm build
pnpm preview:compare-device ../watches/faces/thread-portrait --serial WATCH_SERIAL \
  --package dev.wffweb.preview --output /tmp/thread-live
```

The command checks the installed XML, captures a native PNG between two watch-clock readings, and replays the midpoint at the capture's resolution and timezone. It writes the native and browser images, a pixel diff, the measured time interval, installed APK hash, and display/wallpaper evidence. It leaves the watch settings alone. Select the face before capture, supply matching complication, language, elapsed-time and configuration inputs via `--preview inputs.json`, and specify `--ambient` for an ambient capture. Review the screenshots for the active face and check the clock interval for an animation boundary. Live differences include capture timing, system overlays and any mismatch in supplied inputs. Use controlled fixture captures for conformance baselines.

## Estimate another revision from native traces

```sh
pnpm perf:estimate ../watches/faces/thread-portrait /path/to/runs/* --feature millisecondExpressionCount
```

Each run directory must contain report.json from a reviewed capture and static-costs.json from the same face revision. Use the same face directory name across calibration checkouts. An exact source match returns the median and observed range across repeated native runs. For an unseen revision the estimator interpolates across a single selected cost metric, reports leave-one-cost-out prediction errors for interior revisions, and rejects extrapolation. It requires three traces per revision, four distinct calibration costs, consistent measured frame budgets, and matching physical device, build, package and scenario. Choose the cost metric for the change under investigation. XML byte count in particular says little about a change of algorithm. An estimate with large held-out errors has little predictive value.

## Capture production behavior

Keep the same spool, brightness, refresh rate, thermal state and display mode
across versions. Exclude editor and package-install work. The tool never
installs an APK, changes the clock or persistent settings, or selects a face.
`--wake` wakes an interactive capture immediately before recording. Omit it
for ambient measurements. A locked/off-wrist watch may remain in ambient mode
despite a wake command; absent animation frames invalidate the measurement.

```sh
pnpm perf:native capture --serial WATCH_SERIAL \
  --package com.patrickauld.watches.companion.watchfacepush.thread_portrait \
  --process com.google.wear.watchface.runtime --layer Wallpaper \
  --face ../watches/faces/thread-portrait --label before \
  --scenario settled --mode interactive --spool 0 --refresh-hz 60 \
  --duration 8 --wake --output /tmp/thread-before-1
pnpm perf:native analyze /tmp/thread-before-1 --trace-processor /path/to/trace_processor_shell
# After reviewing the captured artifacts, repeat with --reviewed-artifacts.
```

Runs retain the Perfetto trace/config, installed APK, screenshots, source hash,
device fingerprint, clock times, wallpaper/display/power/thermal state and
renderer memory snapshots. Capture verifies that installed APK XML matches
`--face`; `--apk` optionally verifies the entire installed APK hash. Screenshots
are contextual snapshots, not proof of display state throughout the recording.

Analysis includes selected SurfaceFlinger FrameTimeline frames, jank, p95
duration, native expected budgets, scheduler CPU time by renderer thread and
PSS. FrameTimeline duration includes scheduling/presentation, not just draw
time. The analysis excludes post-recording producer-flush time. No frames,
missing scheduler slices, a restarted runtime, trace loss or a wrong surface
invalidate comparisons. Analysis requires `--reviewed-artifacts` to attest that
the active face, mode and thermal evidence have been checked before comparison.
Installing the face alone does not prove it was selected. Missing evidence is never zero jank or zero CPU.

## Force the expensive rollover without changing the watch clock

Thread Portrait fixtures freeze only hour/minute and optionally spool inputs.
`[SECOND]` and `[MILLISECOND]` retain native sources and evaluation cadence.
The chosen rollover repeats each minute. Output must be a separate directory;
canonical XML is not edited. The optional Gradle init script overrides the
existing watches StageWatchFace task inputs, including assets.

```sh
pnpm perf:native stage-scenario ../watches/faces/thread-portrait \
  --scenario three-slots --spool 0 --output /tmp/thread-three-slots \
  --gradle-init /tmp/thread-three-slots.init.gradle
```

From the watches checkout:

```sh
./gradlew :watchface:assembleDebug -PfaceSlug=thread-portrait \
  -I /tmp/thread-three-slots.init.gradle --no-configuration-cache
adb -s WATCH_SERIAL install -r watchface/build/outputs/apk/debug/watchface-debug.apk
```

Confirm that the selected watch shows the fixture (12:59 for three slots), let
startup settle, and capture with `--face /tmp/thread-three-slots`,
`--scenario three-slots`, `--start-second 55`, `--duration 8` and `--wake`.
Analyze with `--second-window 58 59.95`. This isolates the motion and excludes
the artificial reset at :00. Bounds use REALTIME trace clock snapshots, rather
than host/ADB timestamp estimates. Incomplete windows are rejected.

`one-slot` freezes 10:08; `two-slots` freezes 10:09. These are diagnostic
workloads, not production battery tests. Restore the production APK by building
without the init script and reinstalling it. No accelerated-time expression
is shipped in production XML.

## Compare repeated native runs

Collect at least three independent captures per version; alternate versions
when practical. Use new directories and review active face, display/thermal
state and other runtime activity in the retained artifacts.

```sh
pnpm perf:native compare \
  --before /tmp/b1/report.json /tmp/b2/report.json /tmp/b3/report.json \
  --after /tmp/a1/report.json /tmp/a2/report.json /tmp/a3/report.json \
  --output /tmp/thread-native-comparison.json
```

Comparison rejects browser reports, invalid runs, duplicate traces, mixed face
versions, differing devices/builds/scenarios/spools/frame budgets or analysis
windows. It reports medians and ranges, without claiming significance. Renderer
CPU/PSS can include shared runtime work. CPU is a battery-relevant proxy, not
measured energy or battery life. Emulator results remain labeled and do not
establish physical-watch performance.

`pnpm test:native` tests evidence rejection, frame calculations, fixture staging
and static inventory without a device.

## Development without an Android SDK or emulator

Install Python 3 and Pillow (`python3 -m pip install 'Pillow>=10,<14'`). Run the source check directly from a checkout. A Node installation is optional for this step.

```sh
python3 scripts/source_profile.py faces/thread-portrait --output before.json
# After editing the same face
python3 scripts/source_profile.py faces/thread-portrait --baseline before.json --fail-on-growth --output after.json
```

The JSON identifies each XML field that directly reads a modeled clock or ambient source whose value changes at a fixed UTC transition. It counts a field once per transition, including inactive branches. An expression can produce the same result when an input changes. Implicit clock hands, templates, references and unmodeled sources need browser replay or native evaluation. The report lists unmodeled sources. Asset checks decode every frame of packaged PNG, JPEG, GIF and WebP inputs, including qualified resources, and check literal image resource names. Decoded RGBA totals sum all frames and resource variants. Native peak residency depends on caching and visibility.

Supply `--validator JAR --version 5` for Google's XML schema check with Java alone. The optional strict growth gate fails on any positive metric delta. Review intentional increases against the relevant scenario. Profiles must match for comparisons. Source counts are independent of panel resolution.

For actual preview behavior, build the renderer and replay a persistent browser scene across a second tick, 09:59:59 → 10:00:00, animation settling, ambient entry and an ambient minute:

```sh
pnpm build
pnpm exec playwright install chromium
pnpm preview:face --workload --size 480 --output /tmp/wff-workload faces/thread-portrait
```

Use 426 for the smaller Pixel Watch 4 or pass another panel size. Each frame reports main-thread Canvas 2D paint calls (including separately labeled offscreen calls), changed RGBA pixels, nontransparent pixels and host-side update duration excluding pixel readback. Counts include overdraw. A black pixel can be opaque. Use `--scenario` to replay a particular configuration, starting time or complication state. The default replay fixes randomness, elapsed time and UTC. Host milliseconds are diagnostic and depend on browser, host and instrumentation. Use `--budget path/to/workload-budget.json` to gate frame metrics with inclusive integer ranges, e.g. `{"rollover":{"paintCalls":[1,100],"changedPixels":[1,20000]}}`. CI saves both reports for every fixture. Confirm native first-frame success, frame pacing and power on the target watch.
