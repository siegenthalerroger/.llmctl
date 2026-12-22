---
metadata:
  provenance:
    authoritativeSpec:
      - "https://pkg.go.dev/os/exec"
      - "https://pkg.go.dev/os/signal"
      - "https://pkg.go.dev/os#ProcessState.ExitCode"
      - "https://pkg.go.dev/flag"
      - "https://pubs.opengroup.org/onlinepubs/9799919799/basedefs/V1_chap11.html"
      - "https://opentelemetry.io/docs/specs/otel/context/env-carriers/"
    adaptedFrom:
      - url: "https://github.com/samber/cc-skills-golang/blob/545e9d9aaf00df6a5ac8ff6c7bb3f977a6621bbf/skills/golang-cli/SKILL.md#L151-L163"
        license: MIT
        fidelity: inspiration-only
        took: "The shell exit-code conventions 126, 127 and 128+N."
---

# Commands

The lifecycle of every Go program run as a command: `cmd/<name>/main.go`, a single-file program, a container entrypoint, a controller's manager. Code compiles, and every "verified" note was observed on go1.27.5, darwin/arm64. Single-file mechanics (`go run`, the polyglot line, moving into a module) are in [go-scripts](../../go-scripts/SKILL.md).

**Contents:** [Entry point](#entry-point) · [Flags](#flags) · [Streams](#streams) · [Signals](#signals) · [Exit codes](#exit-codes) · [Child processes](#child-processes) · [Destructive commands](#destructive-commands) · [Observability](#observability)

## Entry point

- **`main` only calls `os.Exit(run(...))`, in a one-off tool as much as in a service.** `os.Exit` and `log.Fatal` skip deferred calls, so a flush, a cleanup or a telemetry export in a defer never runs, and `log.Fatal` always exits 1.
- **`run` takes the process's inputs as parameters:** `func run(ctx context.Context, args []string, stdin io.Reader, stdout, stderr io.Writer) int`, minus the streams it does not use. `main` passes `context.Background()`, `os.Args[1:]` and the `os` streams; a test passes buffers and a context it cancels ([testing.md](../../go-tooling/references/testing.md#commands-and-child-processes)).
- **Nothing below `run` calls `os.Exit`, `log.Fatal` or `flag.Parse`, or reads `os.Args`.** Errors travel up as values, and `run` maps them to a code in one place.
- A complete minimal command: [script-template.md](../../go-scripts/references/script-template.md).

## Flags

- **Parse with `flag.NewFlagSet(name, flag.ContinueOnError)` and `SetOutput(stderr)`.** The parser then returns its error and `run` picks the code: 0 for `flag.ErrHelp`, the usage code for anything else. The global `flag.Parse` exits from inside the parser.
- **`flag` stops at the first non-flag argument or at `--`;** the rest is `fs.Args()`. A command that forwards arguments to another tool passes `fs.Args()` on unchanged, and its callers put `--` before forwarded arguments that start with `-` (verified: `wrap -tool sh -c x` fails as an unknown flag `-c`; `wrap -tool sh -- -c x` runs).
- **Read secrets from the environment or a file, never from a flag:** flags appear in the process list and in shell history.

## Streams

- **stdout carries the result; everything else goes to stderr:** logs, progress, prompts, usage. A piped command must not interleave diagnostics into its output.
- **A supervising command gives the child its own `os.Stdin`, `os.Stdout` and `os.Stderr`.** `os/exec` connects an `*os.File` directly as the child's descriptor, including one passed through an `io.Writer` parameter, so the child keeps the terminal. Any other reader or writer becomes a pipe: the child sees no terminal, and `Wait` waits for the copy (verified).
- **The supervisor's own diagnostics go to stderr only,** so the child's stdout reaches the caller unaltered.

## Signals

- **Cancel on SIGINT and SIGTERM with `signal.NotifyContext`,** `defer stop()`, and pass the context to everything that blocks. A supervisor whose child shares its process group cancels on SIGTERM only ([Child processes](#child-processes)).
- **Add `context.AfterFunc(ctx, stop)` to a command that does its own work.** After the first signal `NotifyContext` keeps catching, so a second Ctrl-C or SIGTERM is swallowed while a shutdown hangs. Calling `stop` on cancellation restores the default, and the second signal ends the process (verified: exit 143 at once instead of waiting out the shutdown). A supervisor leaves this out: dying on the second signal orphans the child.
- **`context.Cause` of a signal context is only text** ("terminated signal received"; the type is unexported and carries no `os.Signal`). A command that forwards the signal, maps it to an exit code or logs which one arrived uses `signal.Notify` with a channel.
- **Never `signal.Ignore` a signal a child must receive.** An ignored disposition survives exec, so the child ignores it too (verified: SIGINT no longer stopped the child). Catch it with `signal.Notify` instead; a caught signal reverts to the default in the child.

## Exit codes

- **A command that reports only its own result:** 0 success, 1 failure, 2 usage error.
- **A command that supervises a child returns the child's status:**
  - the child's `ExitCode()` unchanged;
  - 128 + N when signal N killed the child (`ExitCode()` is -1 then);
  - its own failures, usage errors included, get codes the child does not use: 127 when the child is missing, 126 when it cannot be executed, and 125, as [`docker run`](https://docs.docker.com/engine/containers/run/#exit-status) uses for its own errors, for anything else. A wrapper's usage error must not exit 2 when the child gives 2 a meaning.
- **A non-zero child exit is a result, not a supervisor failure.** Do not wrap it in an error or log it at error level as if the supervisor failed; record it in the run's end record ([Observability](#observability)).
- **Check codes on a built binary.** `go run` exits 1 for every non-zero code.

## Child processes

The default supervisor (Unix):

```go
func runChild(ctx context.Context, name string, args []string, stdin io.Reader, stdout, stderr io.Writer) int {
	cmd := exec.CommandContext(ctx, name, args...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = stdin, stdout, stderr
	cmd.Cancel = func() error { return cmd.Process.Signal(syscall.SIGTERM) }
	cmd.WaitDelay = 20 * time.Second // SIGKILL after this, inside the platform's grace period
	return exitStatus(cmd, cmd.Run())
}

func exitStatus(cmd *exec.Cmd, err error) int {
	if ps := cmd.ProcessState; ps != nil { // the child ran: its status wins over err
		if ws, ok := ps.Sys().(syscall.WaitStatus); ok && ws.Signaled() {
			return 128 + int(ws.Signal())
		}
		return ps.ExitCode()
	}
	switch {
	case errors.Is(err, exec.ErrNotFound), errors.Is(err, fs.ErrNotExist):
		return 127
	case errors.Is(err, fs.ErrPermission), errors.Is(err, syscall.ENOEXEC):
		return 126
	default:
		return 125
	}
}
```

| Child (observed with `WaitDelay` = 300 ms) | Code |
|---|---|
| `exit 7` | 7 |
| killed by the SIGTERM from `Cancel` | 143 |
| ignores SIGTERM | 137, after `WaitDelay` |
| traps SIGTERM and exits 0 | 0, while `Run` returns `context canceled` |
| not found, by name or by path | 127 |
| not executable, a directory, or an executable file in no runnable format | 126 |

- **`exec.CommandContext` alone sends SIGKILL on cancel,** so a supervisor stopped by SIGTERM kills its child with no chance to clean up. Set `cmd.Cancel` to send SIGTERM, and `cmd.WaitDelay` to how long the child may take before SIGKILL.
- **Fit `WaitDelay`, plus the supervisor's own flush, inside the platform's grace period:** Kubernetes sends SIGKILL `terminationGracePeriodSeconds` after SIGTERM, 30 s by default ([pod termination](https://kubernetes.io/docs/concepts/workloads/pods/pod-termination/)); [`docker stop`](https://docs.docker.com/reference/cli/docker/container/stop/) waits 10 s for a Linux container.
- **Set `WaitDelay` whenever a stream is not an `*os.File`** (`Output`, `StdoutPipe`, a buffer). Otherwise `Wait` blocks until every grandchild holding the pipe exits (verified: `sh -c 'sleep 2 & echo hi'` with `Output()` took 2 s; with a 200 ms `WaitDelay` it returned `exec.ErrWaitDelay` after 200 ms).
- **Read `cmd.ProcessState`, not only the error.** After `Cancel`, a child that exits 0 still makes `Wait` return the context's error.
- **Deliver each signal to the child once.** A terminal sends Ctrl-C's SIGINT to its whole foreground process group ([POSIX](https://pubs.opengroup.org/onlinepubs/9799919799/basedefs/V1_chap11.html)), so the child already has it; forwarding it as well delivers a second interrupt, which some tools treat as a hard cancel. A SIGTERM from `kill`, `docker stop` or the kubelet reaches only the supervisor. Pick one path:
  - **Shared group (the default):** forward SIGTERM through `cmd.Cancel` as above. Catch SIGINT with `signal.Notify` so the supervisor outlives the child, and forward it only when the process has no controlling terminal (opening `/dev/tty` fails, as it does in a container started without a TTY).
  - **Own group, when the child's descendants must be signalled too:** `cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}`, and forward every signal with `syscall.Kill(-cmd.Process.Pid, sig)`. Signalling the child alone leaves its background children running (verified). A child in its own group that reads the terminal is stopped by SIGTTIN, so use this only when the child does not read the terminal.
- **Exec instead of supervising when nothing has to run after the child.** `syscall.Exec` (after `exec.LookPath`) replaces the process: the child keeps the PID, receives signals directly, and its status is the command's (verified). Defers and telemetry flushes never run, so log and flush first.
- **As PID 1 in a container,** the supervisor also inherits every orphaned grandchild, and `os/exec` reaps only its own child. When the child starts processes that can outlive it, run under a minimal init (`docker run --init`, `tini`). Do not reap with a `syscall.Wait4(-1, …)` loop: it can collect the child before `cmd.Wait` does (verified: `Wait` then fails with "no child processes" and the status is lost).
- **`--` before operands taken from input, and only for a tool that accepts it.** A command that forwards a subcommand and its flags passes them as given: a `--` in front turns the child's flags into operands.

## Destructive commands

- **Default to a dry run** when the command itself deletes, overwrites, moves or publishes. Require an explicit `-apply` (or `-yes`) to act.
- **Validate every argument before the first side effect.**
- **Report each item, and stop on the first failure** unless the operator asked to continue. A half-finished run must show where it stopped.

## Observability

The telemetry stack is the project's choice; these rules hold for any of them. Logger setup: [runtime.md#logging](./runtime.md#logging).

- **Flush logs, traces and metrics inside `run` before it returns,** on a fresh bounded context: `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)`. The signal context is already cancelled at shutdown, so a flush on it fails at once.
- **Log the start and the end of each run;** the end record carries the duration, the exit code and the signal received, if any.
- **A short-lived command pushes its metrics before exit.** A pull-based scraper arrives after the process is gone.
- **Pass trace context to a child in its environment** (`TRACEPARENT`, `TRACESTATE`, by the [OpenTelemetry environment carrier spec](https://opentelemetry.io/docs/specs/otel/context/env-carriers/)) when the child reads it.
- **Never log a child's arguments or environment;** they carry credentials. Log the tool's name.
- **Add no OpenTelemetry dependency the project does not already have.**
