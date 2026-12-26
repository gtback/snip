# snip

Run shell commands in a clean bash and copy a plain-text transcript, ready to
paste into docs and PR comments.

Copying from an interactive shell drags in your aliases, prompt and alias hints.
`snip` runs the commands in `bash --noprofile --norc` (keeping your environment
such as `PATH` and `KUBECONFIG`), prints a plain `$ cmd` before each one, and
copies the result to the clipboard.

## Features

- **Clean environment:** commands run in `bash --noprofile --norc`, so no aliases,
  functions or prompt from your shell leak in. Your environment variables are kept.
- **Plain transcript:** a `$ cmd` line before each command, output below it, a
  blank line between commands, and a `# exit N` line after any command that
  fails. No code fence.
- **One session:** all commands share a bash session, so `cd` and `export` carry
  over between steps.
- **Flexible input:** commands as arguments, one per line on stdin, or typed into
  `$VISUAL`/`$EDITOR`. Stdin and the editor support `#` comments and `\`
  continuations.
- **Alias expansion:** aliases from your shell are expanded in the transcript, so
  readers see commands they can run.
- **Edit and re-run:** `snip -e` reopens the previous commands in your editor.
- **Snip what you just ran:** `resnip` and a key binding (`Ctrl-X s`) for zsh and
  bash.
- **Tidy output:** `$HOME` becomes `~`, ANSI escapes are stripped, and the status
  line is colored so it's clearly not part of the transcript.
- **Secret check:** refuses to copy output that looks like a token or private key
  unless you pass `-f`.
- **Portable clipboard:** `pbcopy`, `wl-copy` or `xclip`, or `-n` to print to stdout.

## Install

```sh
pipx install .        # or: uv tool install .
```

### On a remote machine

`snip` has no dependencies and needs Python 3.9 or later. On a bare Ubuntu or
Raspberry Pi OS host, install it straight from GitHub:

```sh
sudo apt install -y pipx git
pipx ensurepath
pipx install git+https://github.com/gtback/snip
echo 'eval "$(snip init bash)"' >> ~/.bashrc
exec bash -l
```

`apt install pipx` needs Ubuntu 22.04 or Raspberry Pi OS Bookworm, or later.
The pipx on older releases (0.12 on Bullseye) can't install from a URL and
crashes on Python 3.9. There, use `uv`, which fetches its own Python and needs
no apt package:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install git+https://github.com/gtback/snip
```

To skip `git`, install the tarball instead:
`pipx install https://github.com/gtback/snip/archive/refs/heads/main.tar.gz`.

Over SSH, `snip` copies with OSC 52 so the transcript lands in your local
clipboard (see Clipboard under Usage). Update with `pipx upgrade snip` or
`uv tool upgrade snip`.

## Usage

```sh
snip 'kubectl get ns' 'kubectl get pods -A'   # each argument is a command
snip < repro.txt                              # one command per line on stdin
snip                                          # opens $VISUAL/$EDITOR
snip -e                                       # edit and re-run the previous snip
```

From stdin or the editor, blank lines and `#` lines are skipped and a trailing
`\` continues a command onto the next line.

All commands share one bash session, so `cd` and `export` carry over. Stdin is
`/dev/null`, pagers are disabled and `NO_COLOR=1` is set. A failing command adds
a `# exit N` line and the run continues.

Output has `$HOME` replaced by `~` and ANSI escapes stripped. If it looks like it
contains a secret (GitHub/AWS/Slack tokens, bearer tokens, JWTs, private keys),
`snip` reports the line numbers, copies nothing and exits non-zero.

Aliases are expanded to their definitions (see Shell integration), so the
transcript shows commands a reader can actually run. The exception is `git`
aliased to `hub`: `hub` runs, but the transcript shows `git`. If a command uses
hub-only syntax (`hub pull-request`, `clone owner/repo`, ...), `snip` warns so
you can check the transcript before sharing it.

| Flag | Effect |
| ---- | ------ |
| `-f` | copy even if a secret pattern matched |
| `-n` | print the transcript to stdout instead of copying |
| `-e` | edit the previous commands in `$VISUAL`/`$EDITOR`, then run |
| `-t[SECS]` | add a `# took 3.2s` line after each command, or only after those that took at least `SECS` |

Output also streams to stderr while the commands run, so slow commands show
progress. With `-n` that means the transcript appears twice in a terminal. That is
intended for the cases `-n` is for:

```sh
snip -n 'make test' > transcript.txt   # progress on screen, transcript in the file
snip -n 'make test' 2>/dev/null        # quiet: transcript only
```

The commands of each run are saved as typed (aliases unexpanded) in
`${XDG_STATE_HOME:-~/.local/state}/snip/last.sh`, readable only by you. A
multi-line command passed as a single argument without `\` continuations comes
back from `-e` as separate lines.

Clipboard: `pbcopy`, else `wl-copy`, else `xclip`, else an OSC 52 escape
sequence written to the terminal. Over SSH (`SSH_TTY` or `SSH_CONNECTION` set)
OSC 52 is used first, so the transcript lands in your local clipboard rather
than the remote one. Your terminal must allow it (iTerm2: "Applications in
terminal may access clipboard"). Inside tmux, set `set-clipboard on` and
`allow-passthrough on`. Some terminals limit the payload size.

## Shell integration

Add to `~/.zshrc` (or `~/.bashrc` with `bash`):

```sh
eval "$(snip init zsh)"
```

This provides:

- `snip`: a wrapper that passes your shell's aliases to snip. An alias is
  expanded at the start of each command: the beginning of the text and after
  `|`, `||`, `&&`, `;`, `&`, a newline, `(`, `$(` or a backtick. Text in quotes
  is left alone. Shell functions can't be expanded.
- `resnip`: snip the previous command.
- `Ctrl-X s`: rewrite the current command line (or the previous command, if the
  line is empty) into `snip '<line>'`, quoted, for review before you press Enter.

The expansion is in `snip/aliases.py` and has no other dependencies. Known gaps:
heredoc bodies are scanned like commands, and shell keywords such as `then` are
not treated as command starts.

## Development

```sh
uv run pytest
uv run ruff check
```
