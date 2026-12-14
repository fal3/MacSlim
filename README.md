# MacSlim

MacSlim coordinates foreground jobs that share a Mac. Two processes using the same slot and home directory take turns. Other jobs keep running.

## Try it

macOS with Python 3.9 or later. The executable is self-contained and uses the Python standard library. Copy just `macslim` to another machine or run from this directory. No package installation or background service is required.

```sh
chmod +x ./macslim
./macslim status
./macslim status --json
./macslim run --slot my-slot -- /usr/bin/true
./macslim run --slot compiler -- swift build --scratch-path .build-a
```

Run both competing commands through `./macslim run --slot compiler -- …` in separate terminals. Use a different scratch path for each. With no `--slot` the name is `simulator`. Use `--wait 0` to fail fast or `--wait 60` to wait up to a minute for entry. The default waits indefinitely. Exit 75 means a busy slot on timeout. A started job's exit code is returned unchanged.

The wrapper waits for its direct foreground child. Keep the wrapper running and avoid detached jobs. Slot files are private, persistent and empty under `~/Library/Application Support/MacSlim/slots/`. The kernel releases the advisory lock on close. Do not delete live lock files. Separate accounts, different home directories and unwrapped jobs do not coordinate. Admission order is unspecified. No processes or devices are cleaned up by this tool.
