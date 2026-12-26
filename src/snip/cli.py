# SPDX-License-Identifier: MIT
"""Run commands in a clean bash and copy a plain-text transcript.

Commands come from arguments, else stdin (one per line), else $EDITOR.
They all run in one `bash --noprofile --norc` session so `cd` and `export`
carry over, with no aliases, functions or prompt from the user's shell.
"""

import argparse
import base64
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from snip import __version__
from snip.aliases import display_aliases, expand_aliases, parse_aliases, uses_hub_only

EDITOR_HEADER = """\
# snip: commands go above, one per line; save and quit to run them.
# Blank lines and lines starting with '#' are skipped.
# A line ending in '\\' continues onto the next line.
"""

ANSI_RE = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b\[[0-?]*[ -/]*[@-~]"  # CSI
)

SECRET_RE = re.compile(
    r"gh[pos]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|Bearer\s+[A-Za-z0-9._~+/=-]{20,}"
    r"|eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY"
)

EXIT_RE = re.compile(r"^# exit \d+$")

# Shell integration: the `snip` function hands the shell's aliases to snip,
# `resnip` snips the previous command, and Ctrl-X s rewrites the current
# (or previous) command line into `snip '<line>'` for review.
INIT = {
    "zsh": """\
snip() { SNIP_ALIASES=$(alias -L) command snip "$@"; }
resnip() { snip "$(fc -ln -1)"; }
_snip_widget() {
  BUFFER="snip ${(qq)${BUFFER:-$history[$((HISTCMD-1))]}}"
  CURSOR=${#BUFFER}
}
zle -N _snip_widget
bindkey '^Xs' _snip_widget
""",
    "bash": """\
snip() { SNIP_ALIASES=$(alias -p) command snip "$@"; }
resnip() { snip "$(fc -ln -1)"; }
_snip_widget() {
  local line=${READLINE_LINE:-$(fc -ln -1)} q="'\\''"
  line=${line#"${line%%[![:space:]]*}"}
  READLINE_LINE="snip '${line//\\'/$q}'"
  READLINE_POINT=${#READLINE_LINE}
}
bind -x '"\\C-xs": _snip_widget'
""",
}


def note(msg, color="36"):
    """Print a `snip:` status line to stderr, colored so it's clearly not output."""
    if sys.stderr.isatty() and "NO_COLOR" not in os.environ:
        msg = f"\x1b[1;{color}m{msg}\x1b[0m"
    print(msg, file=sys.stderr)


def parse_commands(text):
    """Split text into commands: skip blanks/comments, join `\\` continuations."""
    commands, pending = [], []
    for line in text.splitlines():
        if not pending and (not line.strip() or line.lstrip().startswith("#")):
            continue
        pending.append(line)
        if not line.endswith("\\"):
            commands.append("\n".join(pending))
            pending = []
    if pending:
        commands.append("\n".join(pending))
    return commands


def read_editor(initial=""):
    editor = shlex.split(os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "snip.sh")
        with open(path, "w") as f:
            # Commands first, so line 1 is ready for typing or pasting.
            f.write(f"{initial}\n\n{EDITOR_HEADER}")
        subprocess.run([*editor, path], check=True)
        # Reopen by path: many editors save by replacing the file.
        with open(path) as f:
            return f.read()


# Sets _snip_now to microseconds. EPOCHREALTIME needs bash 5; the macOS system
# bash (3.2) falls back to whole seconds.
NOW = (
    '_snip_now() { if [ -n "${EPOCHREALTIME-}" ]; then '
    '_snip_now=${EPOCHREALTIME/[.,]/}; else _snip_now=$((SECONDS * 1000000)); fi; }\n'
)


def build_driver(commands, min_time=None):
    """Bash script that echoes each command, runs it, and reports failures.

    Each command is a (shown, run) pair; they differ when aliases are displayed
    differently from how they run. With `min_time` (seconds), a command that took
    at least that long is followed by a `# took N.Ns` line.
    """
    parts = [NOW] if min_time is not None else []
    limit = int((min_time or 0) * 1_000_000)
    for i, (shown, cmd) in enumerate(commands):
        q, qs = shlex.quote(cmd), shlex.quote(shown)
        # Blank line between commands, none before the first.
        sep = "printf '\\n'\n" if i else ""
        timed = min_time is not None
        parts.append(
            f"{sep}printf '$ %s\\n' {qs}\n"
            + ("_snip_now; _snip_t0=$_snip_now\n" if timed else "")
            + f"eval {q}\n"
            + "rc=$?\n"
            + ("_snip_now; _snip_dt=$((_snip_now - _snip_t0))\n" if timed else "")
            + "[ $rc -eq 0 ] || printf '# exit %d\\n' $rc\n"
            + (
                f"[ $_snip_dt -lt {limit} ] || printf '# took %d.%ds\\n' "
                "$((_snip_dt / 1000000)) $((_snip_dt % 1000000 / 100000))\n"
                if timed
                else ""
            )
        )
    return "".join(parts)


def run(commands, min_time=None):
    """Run commands in one clean bash, streaming output to stderr; return it."""
    skip = ("BASH_ENV", "ENV", "SNIP_ALIASES")
    env = {k: v for k, v in os.environ.items() if k not in skip}
    env.update(PAGER="cat", GIT_PAGER="cat", AWS_PAGER="", NO_COLOR="1")
    proc = subprocess.Popen(
        ["bash", "--noprofile", "--norc", "-c", build_driver(commands, min_time)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    chunks = []
    for chunk in iter(lambda: proc.stdout.read1(65536), b""):
        sys.stderr.buffer.write(chunk)
        sys.stderr.buffer.flush()
        chunks.append(chunk)
    proc.wait()
    return b"".join(chunks).decode(errors="replace")


def sanitize(text):
    home = os.path.expanduser("~")
    if home and home != "/":
        # Only at a path boundary, so /Users/me2 isn't rewritten as ~2.
        text = re.sub(re.escape(home) + r"(?![\w-])", "~", text)
    text = ANSI_RE.sub("", text)
    # Line numbers refer to the generated driver script, not anything the reader has.
    return re.sub(r"^bash: line \d+: ", "bash: ", text, flags=re.M)


def state_path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "snip", "last.sh")


def save_last(commands):
    """Remember the commands as typed, so `snip -e` can edit and re-run them."""
    path = state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(commands) + "\n")


def copy_osc52(text):
    """Set the clipboard of the local terminal with an OSC 52 escape sequence."""
    seq = "\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07"
    if os.environ.get("TMUX"):
        seq = "\x1bPtmux;" + seq.replace("\x1b", "\x1b\x1b") + "\x1b\\"
    try:
        with open("/dev/tty", "w") as tty:
            tty.write(seq)
    except OSError as e:
        raise RuntimeError(f"can't write OSC 52 to the terminal: {e}") from e


def copy(text):
    # Over SSH a clipboard tool would fill the remote clipboard, not yours.
    remote = bool(os.environ.get("SSH_TTY") or os.environ.get("SSH_CONNECTION"))
    if remote:
        return copy_osc52(text)
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, input=text.encode(), check=True)
            return
    try:
        copy_osc52(text)
    except RuntimeError:
        raise RuntimeError(
            "no clipboard tool found (pbcopy, wl-copy, xclip) and no terminal "
            "for OSC 52"
        ) from None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["init"]:
        if len(argv) != 2 or argv[1] not in INIT:
            print(f"usage: snip init {{{','.join(INIT)}}}", file=sys.stderr)
            return 2
        sys.stdout.write(INIT[argv[1]])
        return 0
    ap = argparse.ArgumentParser(
        prog="snip",
        description="Run commands in a clean bash and copy the transcript. "
        "Commands come from arguments, else stdin (one per line), else $EDITOR. "
        "Use -e to edit and re-run the previous commands.",
    )
    ap.add_argument("commands", nargs="*", metavar="CMD", help="a command to run")
    ap.add_argument("-f", action="store_true", help="copy even if a secret matched")
    ap.add_argument("-n", action="store_true", help="print transcript, don't copy")
    ap.add_argument(
        "-e",
        "--edit",
        action="store_true",
        help="edit the previous commands in $EDITOR, then run",
    )
    ap.add_argument(
        "-t",
        "--time",
        nargs="?",
        const="0",
        metavar="SECS",
        help="add a '# took N.Ns' line after each command, or only after those "
        "that took at least SECS (attach the value: -t5 or --time=5)",
    )
    ap.add_argument("-V", "--version", action="version", version=__version__)
    args = ap.parse_args(argv)
    if args.edit and args.commands:
        ap.error("-e can't be combined with commands")
    min_time = None
    if args.time is not None:
        try:
            min_time = float(args.time)
        except ValueError:
            # `snip -t 'make test'`: the optional value was really the first command.
            args.commands.insert(0, args.time)
            min_time = 0.0
        if not 0 <= min_time < 1e9:
            ap.error("-t SECS must be a non-negative number")

    try:
        if args.edit:
            try:
                with open(state_path()) as f:
                    previous = f.read()
            except FileNotFoundError:
                note("snip: no previous commands", "31")
                return 1
            commands = parse_commands(read_editor(previous.rstrip("\n")))
        elif args.commands:
            commands = [c.strip() for c in args.commands]
        else:
            text = read_editor() if sys.stdin.isatty() else sys.stdin.read()
            commands = parse_commands(text)
    except (OSError, subprocess.CalledProcessError) as e:
        note(f"snip: editor failed: {e}", "31")
        return 1
    if not commands:
        note("snip: no commands, aborting", "31")
        return 1
    try:
        save_last(commands)
    except OSError as e:
        note(f"snip: couldn't save commands for -e: {e}", "33")

    aliases = parse_aliases(os.environ.get("SNIP_ALIASES", ""))
    shown = display_aliases(aliases)
    commands = [
        (expand_aliases(c, shown), expand_aliases(c, aliases)) for c in commands
    ]
    hub_cmds = [i for i, (_, actual) in enumerate(commands, 1) if uses_hub_only(actual)]

    out = sanitize(run(commands, min_time))
    if out and not out.endswith("\n"):
        out += "\n"
    lines = out.splitlines()

    if hub_cmds:
        which = (
            f" in command {', '.join(map(str, hub_cmds))}" if len(commands) > 1 else ""
        )
        note(f"snip: hub-only syntax{which}; confirm before sharing", "33")

    hits = [i for i, line in enumerate(lines, 1) if SECRET_RE.search(line)]
    blocked = bool(hits) and not args.f
    if blocked:
        nums = ", ".join(map(str, hits))
        note(f"snip: possible secret on line(s) {nums}", "33")
        if not args.n:
            note("snip: not copied (use -f to override)", "33")

    if args.n:
        sys.stdout.write(out)
    elif not blocked:
        try:
            copy(out)
        except (RuntimeError, subprocess.CalledProcessError) as e:
            note(f"snip: {e}", "31")
            return 1
        failed = sum(1 for line in lines if EXIT_RE.match(line))
        msg = f"snip: copied {len(commands)} command{'s' * (len(commands) != 1)}"
        msg += f", {len(lines)} line{'s' * (len(lines) != 1)}"
        if failed:
            msg += f" ({failed} non-zero exit{'s' * (failed != 1)})"
        note(msg)
    return 1 if blocked else 0
