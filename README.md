# MacSlim

Let independent jobs take turns using one local resource. If a test server needs port 8080, every terminal, coding agent and CI runner that uses that port can ask for the same slot. Other jobs keep running.

## Try it

Use a Mac with Python 3.9 or newer. The executable uses only the standard library. From the checkout, run the following commands or copy the single `macslim` file to a directory on your PATH.

```sh
chmod +x ./macslim
./macslim status
./macslim status --json
./macslim run --slot my-slot -- /usr/bin/true
```

In one terminal, hold a slot for ten seconds.

```sh
./macslim run --slot demo -- /bin/sleep 10
```

In another terminal, try to enter the same slot while the first command is running.

```sh
./macslim run --slot demo --wait 0 -- /bin/echo entered
echo "$?"  # 75 while busy
./macslim run --slot demo --wait 15 -- /bin/echo entered
```

## Where to use it

- **One simulator** — wrap each foreground command with `./macslim run --slot simulator --`. This is the default slot. Device selection and ownership stay with the caller. MacSlim neither boots nor shuts down devices and has no dependency on a simulator manager.
- **One constrained build machine** — run `./macslim run --slot compiler --wait 120 -- /usr/bin/nice -n 10 /usr/bin/xcrun swift build --scratch-path .build-a`. Use separate scratch paths for separate jobs. Omit `nice` for normal priority. That setting applies only to this invocation and its children.
- **One caller already controls both jobs** — a plain sequence is simpler. Independent ports and parallel builds can be faster when the resources are available. See the [measurements and tradeoffs](BENCHMARKS.md).

Use the same slot name and local home directory across callers. Different slots, accounts, home directories and unwrapped jobs are independent. To opt out, remove the wrapper from your command. There is no background service, automatic cleanup or global configuration.

## Behavior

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

The tests use disposable jobs, temporary homes and simulated status probes. [BENCHMARKS.md](BENCHMARKS.md) covers the optional contention and compiler fixtures.

## Licensing

[MIT](LICENSE.proposed) is the proposed license. The owner has yet to adopt it for distribution.
