# MacSlim

Coordinate local developer commands from separate terminals, agents and CI runners under one macOS account.

- **Same build, same output** — `macslim share` runs the first request and gives overlapping callers its exit status. All callers use the same artifact.
- **Different tasks, one resource** — `macslim run` gives each command a turn with a simulator, fixed port or test device.

Independent outputs and unrelated slots can run concurrently. The executable needs Python 3.9 or newer and has no package dependencies or resident service.

## Get started

```sh
git clone https://github.com/fal3/MacSlim.git
cd MacSlim
./macslim --help
```

## Share a build

Copy the single executable to your PATH, or use it from the checkout. Run this demo to compare four clients queuing four builds with four clients sharing one build. It uses a temporary directory and verifies the resulting Python application.

```sh
/usr/bin/python3 benchmarks/share.py
```

For a real package, have each caller use the same immutable source checkout and a revision-specific output path. This example assumes a clean Git checkout with the Python application in `src/`. Include toolchain, dependencies, generated sources and any other inputs in your key.

```sh
revision=$(git rev-parse HEAD) || exit 1
key="$revision-$(python3 --version | tr ' ' '-')"
mkdir -p dist
./macslim share --key "$key" --output "dist/$key.pyz" --wait 120 -- \
  python3 -m zipapp src -o "dist/$key.pyz"
```

The first caller runs the foreground command with standard input closed. Its terminal gets the command's output. Other callers see a join message on standard error, wait, and receive the same exit code. Each caller can then run its **own** checks against the shared artifact. With Xcode, share a `build-for-testing` command and its `.xctestrun` file. Keep device-specific `test-without-building` runs separate. Use a named slot only where a device needs exclusive access.

### Matching and failure behavior

- Joining requires the same user home, output path, key, working directory, literal argument list and inherited environment. Even unrelated environment variables can cause a mismatch. A wrapper can set a consistent environment for a dedicated build. Keep all variables that influence that build.
- Different requests targeting an active output return **75**. Different output paths can run together. Use disjoint scratch directories and output trees. MacSlim cannot detect two different commands writing the same undeclared files.
- `--wait` bounds the wait to join. A timed-out follower returns **75** and leaves the build running. The owner controls the foreground process. Its failure reaches all joined callers. A missing result or missing output after a successful command returns **74**.
- The command must publish a complete artifact before returning success. MacSlim checks existence only. Use immutable inputs and paths, and publish atomically if other processes can read during a build. A dirty working tree needs its own content digest. Avoid interactive commands, deployments, signing, or tests that each caller needs to run.
- Sharing lasts only while the request is active. The next caller starts a fresh command, even if the output exists. Your build system retains control of incremental compilation and caching.

The private `~/Library/Application Support/MacSlim/shares/` directory contains a stable registration lock and a temporary file per active output. An active file contains a digest. The exit byte is written after the file is unlinked. No raw arguments, environment strings, source, logs or artifacts are copied there. A caller that loses the owner gets no successful result from the next generation. The child inherits the file lock during execution. A child that closes inherited file descriptors or detaches can outlive a killed wrapper. Use foreground tools in a trusted local account.

## Take turns

```sh
chmod +x ./macslim
./macslim status --json
./macslim run --slot demo -- /bin/sleep 10
```

During the sleep, try entering the same slot in another terminal.

```sh
./macslim run --slot demo --wait 0 -- /bin/echo entered
echo "$?"  # 75 while busy
./macslim run --slot demo --wait 15 -- /bin/echo entered
```

### When a slot helps

- **One simulator** — wrap each foreground command with `./macslim run --slot simulator --`. This is the default slot. Device selection and ownership stay with the caller. MacSlim neither boots nor shuts down devices and has no dependency on a simulator manager.
- **One constrained build machine** — run `./macslim run --slot compiler --wait 120 -- /usr/bin/nice -n 10 /usr/bin/xcrun swift build --scratch-path .build-a`. Use separate scratch paths for separate jobs. Omit `nice` for normal priority. That setting applies only to this invocation and its children.
- **One caller already controls both jobs** — a plain sequence is simpler. Independent ports and parallel builds can be faster when the resources are available. See the [measurements and tradeoffs](BENCHMARKS.md).

Use the same slot name and local home directory across callers. A slot and a shared build are independent, even if their names match. Different slots, accounts, home directories and unwrapped jobs are independent. To opt out, remove the wrapper from your command. There is no background service, automatic cleanup or global configuration.

## Status and slot behavior

`status` counts processes named `xcodebuild`, counts booted simulators visible to the selected Xcode and reads the macOS memory pressure level. A count of processes is only a snapshot. A failed or unavailable probe returns `unknown` or JSON `null`. Each probe has a five-second timeout. The summary omits paths, arguments, device names and identifiers. A job launched with `run` inherits the terminal and can print its own private output.

Slot names are 1–63 lowercase ASCII letters, digits, underscores or hyphens, beginning with a letter or digit. The default wait is unlimited. `--wait` limits only the time spent waiting to enter the slot. A wait of zero tries once. Waiting processes retry about every 50 ms. Admission order is unspecified. Avoid nesting the same slot.

| Exit | Meaning |
| --- | --- |
| 2 | Invalid invocation |
| 73 | Cannot open or lock a private slot |
| 75 | Wait expired before entry |
| 126 / 127 | Could not start the program / executable missing |
| Child status | Once started, the foreground child's exit code passes through. A fatal signal returns 128 plus the signal number. |

The wrapper forwards TERM, INT and HUP to its direct child. Use a foreground command that waits for its work. A detached process or a surviving descendant can outlive the lock. Killing the wrapper with SIGKILL can leave a child running. The tool does not manage other processes.

MacSlim creates private, empty lock files under `~/Library/Application Support/MacSlim/slots/`. The kernel releases the advisory lock when its file descriptor closes. Keep these files in place, including when idle. Removing an in-use file can let a second caller bypass a lock.

## Check it locally

```sh
/usr/bin/python3 -m unittest discover -s tests -v
/usr/bin/python3 benchmarks/report.py
```

The tests use disposable jobs, temporary homes and simulated status probes. The historical report prints a digest mismatch when run against a later executable. [BENCHMARKS.md](BENCHMARKS.md) covers the optional contention and compiler fixtures.

## Licensing

Released under the [MIT License](LICENSE).
