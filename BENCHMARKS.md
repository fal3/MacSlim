# MacSlim benchmarks

Use `share` for duplicate requests and `run` for exclusive access to a resource. The measurements below separate the time saved by skipping duplicate commands from the cost of waiting for a turn.

## Four requests for one iOS build

![Four simultaneous requests for a warm Wisply iOS build took a median of 26.23 seconds queued and 6.84 seconds shared on an M4 Mac mini.](docs/warm-builds.png)

Four processes requested the same Wisply iOS test build at once. Each trial started the clock before launching the first caller and stopped when the last one finished. Both modes used the same source tree, environment, DerivedData and output path.

| Warm build | Xcode launches per trial | Joined per trial | All four finished, median | Observed range |
| --- | ---: | ---: | ---: | ---: |
| Queued with `run --slot` | 4 | 0 | 26.23 s | 20.45–31.52 s |
| Shared with `share` | 1 | 3 | 6.84 s | 5.67–11.12 s |

All 32 requests in the eight warm trials succeeded. The app’s debug library and test manifest each had the same SHA-256 across those trials. Xcode compiled zero Swift files. The difference measures the cost of launching Xcode repeatedly for an up-to-date build. A single caller or four unrelated builds would have no duplicate requests to join.

**What happened on a rebuild?** After clearing just the app and test intermediates, each mode compiled the same 1,644 Swift files. The queued group finished in 152.145 s and the shared group in 121.750 s. These are single observations. The first queued build alone took 139.46 s, so the three later invocations account for only about 12.69 s of the queued time. The test manifests matched, but the rebuilt debug libraries had different hashes. These trials cannot establish a typical rebuild speedup or equivalent binaries.

### How we measured it

- **Host** — shared M4 Mac mini with 16 GiB of memory, macOS 26.2 and Xcode 26.6, December 14, 2026. Other CI work could affect elapsed time.
- **Workload** — `xcodebuild build-for-testing -jobs 3` for an arm64 Debug build targeting a generic iOS Simulator. This generated the app and test manifest. No UI tests ran in these trials.
- **Checks** — we recorded Xcode starts, joins, Swift compile lines and each exit status, then parsed the test manifest. The [ten trial rows](benchmarks/data/ios-builds.csv) contain counts and elapsed seconds. The measured executable matches [the published sharing implementation](https://github.com/fal3/MacSlim/blob/46c7a5c095cb97d006d808e6c83cd278eabdcbf3/macslim).
- **Replay** — run `/usr/bin/python3 benchmarks/report.py` to recompute medians. The [public demo](benchmarks/share.py) verifies sharing without the private Wisply checkout. Its timings cannot reproduce the app benchmark.

To redraw both charts, run `python3 benchmarks/charts.py` in a Python environment with Matplotlib installed. The optional [chart script](benchmarks/charts.py) reads the CSV files and writes PNGs to `docs/`. MacSlim itself uses only the standard library.

## Try sharing with a small Python app

Run `/usr/bin/python3 benchmarks/share.py` from the checkout. Four processes request one Python zipapp with a shared working directory, output, environment and input key. The script counts actual producer invocations and runs the resulting archive. A one-second delay on the first invocation creates a window for all callers to overlap. This fixture tests correctness only.

| Command | Requests | Producer launches | Joined an existing build |
| --- | ---: | ---: | ---: |
| `run --slot example` | 4 | 4 | 0 |
| `share --key … --output demo.pyz` | 4 | 1 | 3 |

For a workload trial, count the number of simultaneous requests for exactly the same artifact before measuring speed. Keep the working directory, inputs, output path and environment fixed. Compare the time from submission until the last caller exits, including queue time. Check outputs and failures. Separate unchanged builds from rebuilds and keep existing incremental caches enabled in both modes. A shared request reduces the number of tool invocations. If the build system already skips compilation, the time saved is limited to repeated startup and validation work.

A useful team trial should also count how often eligible requests actually overlap. A developer who runs isolated builds on different revisions may see no benefit. Wrap only the shared build stage. Keep independent test results and device reservations separate.

The historical measurements below describe the earlier slot command. The report retains the original executable digest to make that distinction visible.

## Slot benchmarks on the Mac mini

Apple M4, 16 GiB, macOS 26.2, Xcode 26.6, Apple Swift 6.3.3, Apple Python 3.9.6. The tested executable was [`macslim`](https://github.com/fal3/MacSlim/blob/c442d70ac7cb70551374b130f336b60fdb743465/macslim) at `c442d70ac7cb70551374b130f336b60fdb743465`, SHA-256 `5f0cc6bb2761a54f63258927334e228f4023e0004cd87d79200d7e4ae15e2a4a`. Start and end snapshots showed normal memory pressure, zero booted simulators and three other `xcodebuild` processes. The host was shared.

### Simultaneous first use

Two fresh Python processes loaded `slot()`, waited at a barrier, then requested the same new name in a fresh home. Each created an exclusive marker inside the slot, held it for 30 ms and removed it before release. A pass requires both processes to finish successfully.

| Version | Successful pairs | Observation |
| --- | ---: | --- |
| `9c72450` | 0/20 | A racing open returned ENOENT. |
| `c442d70` | 100/100 | No failed starts or overlapping markers. |

The fix retries only an ENOENT on the first lock-file open against the same verified directory descriptor. There are at most four attempts. The separate CLI checks returned 75 on a busy slot, 143 on SIGTERM, 17 for a child exiting 17, then 0 on immediate reuse.

### A fixed loopback port

A barrier released two processes per pair. Each bound the same ephemeral port on `127.0.0.1`, served and checked 25 HTTP GETs to `/health`, then exited. Conditions alternated order over ten rounds. The wrapper used `run --slot demo-http --wait 5 --`.

| Mode | Tasks completing 25 checks | Port collisions | Pairs with both tasks passing |
| --- | ---: | ---: | ---: |
| Unwrapped | 10/20 | 10 | 0/10 |
| Shared slot | 20/20 | 0 | 10/10 |

The resource conflict was deliberate. The result demonstrates mutual exclusion for cooperating callers. It says nothing about how often real projects collide. Separate ports can avoid the wait.

### Two Swift compiler processes

![Peak process memory and time for two Swift compiles. Parallel used 221.2 MiB in 1.236 seconds, a shared slot used 128.0 MiB in 2.422 seconds, and a plain sequence used 110.5 MiB in 2.335 seconds.](docs/swift-pairs.png)

A slot kept the two compilers from running together. When one caller controlled both jobs, a plain sequence used the least memory and finished slightly sooner than a slot. Parallel execution finished fastest.

Each pair compiled the same eight public Swift files into separate object files. Six blocks covered all six orders of parallel, shared-slot and sequential execution. Each row reports the median of six pairs. All 36 measured commands succeeded. For each output filename, the full SHA-256 was constant across all 18 pairs.

| Mode | Sampled peak footprint of both process trees | Time for both jobs | Peak simultaneous Swift frontends |
| --- | ---: | ---: | ---: |
| Parallel | 221.16 MiB | 1.236 s | 2 |
| Shared slot | 128.025 MiB | 2.422 s | 1 |
| Plain sequential | 110.545 MiB | 2.335 s | 1 |

Each pair began at normal memory pressure. The sampler walked the live roots and descendants, counted each PID once per sample, summed `ri_phys_footprint` from `proc_pid_rusage` v2 and kept the largest sum. Samples included the wrappers and used a 20 ms sleep between walks. Short peaks can be missed and process memory may overlap. This measures the selected process trees only. System-wide memory savings, interactive responsiveness, battery life and UI test reliability were outside the experiment.

### Two incremental Xcode builds

Two callers shared the same scratch `DerivedData` directory and an unsigned local Swift package. A single source constant changed once before each pair. Both jobs used `-jobs 1`. Each mode ran three pairs. All six unwrapped builds and all six wrapped builds succeeded. Neither mode reported a database lock. Median pair times were **1.933 s unwrapped** and **2.869 s wrapped**. These runs provide no evidence for an Xcode conflict fix or a general speedup.

## Reproduce

Run from the repository root. No simulator, UI test, network service, production checkout or user recording is needed. The synthetic fixtures create a fresh temporary home per pair. Timing and race frequency vary by host.

```sh
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 benchmarks/report.py
/usr/bin/python3 benchmarks/port.py
/usr/bin/python3 benchmarks/contention.py --exclusive --races 100 --pairs 3
```

[report.py](benchmarks/report.py) recomputes medians and checks trial order from the saved [Swift](benchmarks/data/swift.csv) and [Xcode](benchmarks/data/xcode.csv) tables. It also checks the CLI digest. [inputs.json](benchmarks/data/inputs.json) records the source and object hashes. Raw host logs and third-party source files are excluded.

For the before/after stress test, use a Git checkout containing both commits. The older run deliberately exercises a defect and exits nonzero if a failure occurs. A clean run on a particular machine is also possible.

```sh
work="$(mktemp -d)"
git show 9c72450:macslim > "$work/before"
git show c442d70:macslim > "$work/after"
/usr/bin/python3 benchmarks/contention.py --cli "$work/before" --exclusive --races 20 --pairs 0
/usr/bin/python3 benchmarks/contention.py --cli "$work/after" --exclusive --races 100 --pairs 0
```

### Optional real build replay

Use an Apple silicon test Mac with Xcode, adequate scratch space and an existing checkout of [the pinned public source](https://github.com/openclaw/openclaw/tree/09be5d45d5ccd3c891d5dbefd98665ecc1c92fda/Swabble). Set `CHECKOUT` to that repository's root. The following commands export only the eight inputs. The replay copies checked bytes to a temporary directory and uses a generated package manifest. It does not run the source checkout's own build scripts.

```sh
src="$(mktemp -d)"
revision=09be5d45d5ccd3c891d5dbefd98665ecc1c92fda
git -C "$CHECKOUT" archive "$revision:Swabble" Sources/SwabbleCore | tar -xf - -C "$src"
/usr/bin/python3 benchmarks/builds.py check "$src"
/usr/bin/python3 benchmarks/builds.py swift "$src"
/usr/bin/python3 benchmarks/builds.py xcode "$src"
```

[builds.py](benchmarks/builds.py) uses utility QoS and nice level 10 for the measured jobs. Swift uses version 6, target `arm64-apple-macosx26.0`, the selected macOS SDK, `-O -whole-module-optimization -parse-as-library -module-name Swabble -emit-object`, a shared warm module cache and distinct output paths. It warms one serial and one shared-slot pair before measuring all orders. Object hashes can change with the toolchain and paths. Compare each output to itself within a run.

Xcode warms the package twice, then runs parallel, shared, shared, parallel, parallel, shared. The replay uses its own temporary home and launches the build tool directly. The original mini Xcode harness used a thin shell script that executed the same build command and a separate slot in the tester's home. Minor differences in startup and sampling are expected. The script emits one JSON row per measured pair and leaves the saved tables alone.

## Separate local cross-check

Apple silicon, macOS 27.2.1, Apple Python 3.9.6. The simpler 50-pair barrier test without a marker (`--races 50 --pairs 0`) saw 19 ENOENT failures in 100 processes on `9c72450`, then 0 in 100 on `c442d70`. With the exclusive marker, 100/100 fresh pairs passed. The loopback test again completed 10/20 jobs unwrapped and 20/20 wrapped.

Three pairs of 300 ms sleeps overlapped by 309.900, 310.028 and 309.399 ms unwrapped, then 0, 0 and 0 ms wrapped. Median wall times were 382.296 and 803.092 ms respectively. The fixture uses the system `CLOCK_MONOTONIC` clock to compare children. An earlier run used process-relative Python 3.9 clocks and was discarded.

The replay was also exercised locally with Xcode 27.3 and Swift 6.4.4 at reduced priority. All 36 measured compiles produced stable per-filename hashes and all 12 incremental builds succeeded. The local replay checks the instructions. These observations are separate from the mini tables above.
