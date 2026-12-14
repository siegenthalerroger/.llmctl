## Docker Container Debugging

### Avoid Getting Stuck Inside a Container
A foreground terminal call that runs `docker run -it` (or `docker exec -it`) leaves the shell inside the container for all subsequent calls — `ls`, `docker`, and host paths then resolve inside the container, where the host filesystem and Docker daemon are unavailable.
- **Never use `-it` in foreground terminal calls.** For one-shot execution (most cases), omit `-it` entirely and capture stdout/stderr.
- For interactive exploration, run the container via a background terminal call and poll its output.
- Detection: `docker: not found` or missing host paths (`/Users/...`) means the terminal is inside the container — run `exit` to return to the host shell.

### Write Complex Logic to a Script File
Never pass multi-line logic via `-c "..."` arguments — nested quoting causes `dquote>` terminal state and command corruption. Write a script into the directory you mount, then execute it:

```bash
cat > /path/to/workspace/run_tests.sh << 'EOF'
#!/bin/sh
# ... commands ...
EOF
docker run --rm --entrypoint sh \
  -v /path/to/workspace:/work -w /work \
  image:tag /work/run_tests.sh
```

### Entrypoint Overrides
Images with a custom entrypoint (e.g. `ENTRYPOINT ["openssl"]`) treat any argument as a subcommand, not a shell command. Override it to run scripts non-interactively:

```bash
docker run --rm --entrypoint sh image:tag /mounted/script.sh
```

### Host vs. Container Tool Differences
- **Busybox (Alpine) applets are reduced implementations.** When one misbehaves on piped input (e.g. `fold -w`), switch to `awk` instead of debugging the applet.
- **Don't let host syntax leak into container commands.** macOS BSD `sed -i ''` fails in GNU/busybox sed — inside Linux containers use `sed -i` with no backup argument.
