# SPDX-License-Identifier: MIT
import os

import pytest

from snip import cli


@pytest.fixture
def clip(monkeypatch, tmp_path):
    """Capture clipboard writes instead of touching the real clipboard."""
    monkeypatch.delenv("SNIP_ALIASES", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    got = []
    monkeypatch.setattr(cli, "copy", got.append)
    return got


def test_parse_commands():
    text = "# c\n\necho a\nprintf '%s' \\\n  b\n  # note\nls\n"
    assert cli.parse_commands(text) == ["echo a", "printf '%s' \\\n  b", "ls"]


def test_args_exit_and_home(clip, capsys):
    rc = cli.main(["echo hi", "false", "echo $HOME"])
    assert rc == 0
    out = clip[0]
    assert out.startswith("$ echo hi\nhi\n\n$ false\n# exit 1\n\n$ echo $HOME\n")
    assert out.endswith("\n~\n")
    assert "copied 3 commands, 8 lines (1 non-zero exit)" in capsys.readouterr().err


def test_status_hides_zero_exits_and_singulars(clip, capsys):
    cli.main(["echo hi"])
    assert capsys.readouterr().err.endswith("snip: copied 1 command, 2 lines\n")


def test_status_colored_on_tty(clip, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(
        "sys.stderr",
        type(
            "E",
            (),
            {
                "isatty": lambda self: True,
                "write": lambda self, s: got.append(s),
                "flush": lambda self: None,
                "buffer": None,
            },
        )(),
    )
    got = []
    cli.note("snip: hi")
    assert "".join(got).startswith("\x1b[1;36msnip: hi\x1b[0m")


def test_time_all_commands(clip):
    cli.main(["-t", "sleep 0.2", "true"])
    assert clip[0] == "$ sleep 0.2\n# took 0.2s\n\n$ true\n# took 0.0s\n"


def test_time_threshold_and_exit(clip):
    cli.main(["--time=0.2", "sleep 0.3; false", "true"])
    assert clip[0] == "$ sleep 0.3; false\n# exit 1\n# took 0.3s\n\n$ true\n"


def test_time_value_must_be_numeric_else_command(clip):
    cli.main(["-t", "echo hi"])
    assert clip[0].startswith("$ echo hi\nhi\n# took ")


def test_time_off_by_default(clip):
    cli.main(["true"])
    assert "took" not in clip[0]


def test_time_rejects_negative(clip):
    with pytest.raises(SystemExit):
        cli.main(["--time=-1", "true"])


def test_state_persists(clip):
    cli.main(["cd /", "pwd"])
    assert clip[0] == "$ cd /\n\n$ pwd\n/\n"


def test_no_aliases_or_rc(clip, monkeypatch, tmp_path):
    rc_file = tmp_path / "env.sh"
    rc_file.write_text("alias k=kubectl\nexport LEAKED=1\n")
    monkeypatch.setenv("BASH_ENV", str(rc_file))
    cli.main(["type k", "echo ${LEAKED:-unset}"])
    assert "bash: type: k: not found" in clip[0]
    assert clip[0].endswith("unset\n")


def test_stdin_is_devnull(clip):
    cli.main(["cat"])
    assert clip[0] == "$ cat\n"


def test_continuation_from_stdin(clip, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("printf '%s-%s\\n' \\\n  a b\n"))
    cli.main([])
    assert clip[0] == "$ printf '%s-%s\\n' \\\n  a b\na-b\n"


def test_ansi_stripped(clip):
    cli.main([r"printf '\033[31mred\033[0m\n'"])
    assert clip[0].endswith("red\n")
    assert "\x1b" not in clip[0].split("\n", 1)[1]


def test_secret_blocks_copy(clip, capsys):
    rc = cli.main(["echo ghp_abcdefghijklmnopqrstuvwxyz0123456789"])
    assert rc == 1
    assert clip == []
    assert "line(s) 1, 2" in capsys.readouterr().err


def test_secret_force(clip):
    assert cli.main(["-f", "echo ghp_abcdefghijklmnopqrstuvwxyz0123456789"]) == 0
    assert len(clip) == 1


def test_n_prints_without_copy(clip, capsys):
    assert cli.main(["-n", "echo hi"]) == 0
    assert clip == []
    assert capsys.readouterr().out == "$ echo hi\nhi\n"


def test_empty_stdin_aborts(clip, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("# nothing\n\n"))
    assert cli.main([]) == 1
    assert clip == []


def test_home_replacement_is_literal(clip, monkeypatch):
    monkeypatch.setenv("HOME", "/h.me")
    assert os.path.expanduser("~") == "/h.me"
    cli.main(["echo /hxme /h.me/x"])
    assert clip[0].endswith("/hxme ~/x\n")


def test_home_replacement_needs_path_boundary(clip, monkeypatch):
    monkeypatch.setenv("HOME", "/home/me")
    cli.main(["echo /home/me2/x /home/me-old /home/me/x /home/me: /home/me"])
    assert clip[0].endswith("/home/me2/x /home/me-old ~/x ~: ~\n")


def test_alias_expansion(clip, monkeypatch):
    monkeypatch.setenv("SNIP_ALIASES", "alias say='echo hello'\n")
    cli.main(["say there | tr a-z A-Z"])
    assert clip[0] == "$ echo hello there | tr a-z A-Z\nHELLO THERE\n"


def test_git_aliased_to_hub_shows_git(clip, monkeypatch, tmp_path, capsys):
    (tmp_path / "bin").mkdir()
    hub = tmp_path / "bin" / "hub"
    hub.write_text('#!/bin/sh\necho hub-ran "$@"\n')
    hub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("SNIP_ALIASES", "alias git=hub\nalias gs='git status'\n")
    cli.main(["git log", "gs", "git clone elastic/snip", "git add x"])
    assert clip[0].startswith(
        "$ git log\nhub-ran log\n\n$ git status\nhub-ran status\n"
    )
    assert "$ git clone elastic/snip\nhub-ran clone elastic/snip\n" in clip[0]
    err = capsys.readouterr().err
    assert err.count("hub-only syntax") == 1
    assert "hub-only syntax in command 3; confirm before sharing\n" in err


def test_hub_warning_omits_number_for_one_command(clip, monkeypatch, capsys):
    monkeypatch.setenv("SNIP_ALIASES", "alias git=hub\n")
    monkeypatch.setattr(cli, "run", lambda commands, min_time=None: "")
    cli.main(["git pr"])
    assert "snip: hub-only syntax; confirm before sharing\n" in capsys.readouterr().err


def test_args_are_stripped(clip):
    cli.main(["\techo hi \n"])
    assert clip[0] == "$ echo hi\nhi\n"


def test_editor_replacing_file(clip, monkeypatch, tmp_path):
    # Mimic editors (vim) that save by renaming a new file over the original.
    editor = tmp_path / "editor.sh"
    editor.write_text(
        '#!/bin/sh\nprintf "echo edited\\n" > "$1.new" && mv "$1.new" "$1"\n'
    )
    editor.chmod(0o755)
    monkeypatch.setenv("VISUAL", str(editor))
    monkeypatch.setattr("sys.stdin", type("TTY", (), {"isatty": lambda self: True})())
    assert cli.main([]) == 0
    assert clip[0] == "$ echo edited\nedited\n"


def test_editor_buffer_starts_blank(clip, monkeypatch, tmp_path):
    seen = tmp_path / "seen"
    editor = tmp_path / "editor.sh"
    editor.write_text(f'#!/bin/sh\ncp "$1" {seen}\n')
    editor.chmod(0o755)
    monkeypatch.setenv("VISUAL", str(editor))
    monkeypatch.setattr("sys.stdin", type("TTY", (), {"isatty": lambda self: True})())
    cli.main([])
    assert seen.read_text() == "\n\n" + cli.EDITOR_HEADER


def test_editor_unchanged_aborts(clip, monkeypatch):
    monkeypatch.setenv("VISUAL", "true")
    monkeypatch.setattr("sys.stdin", type("TTY", (), {"isatty": lambda self: True})())
    assert cli.main([]) == 1
    assert clip == []


def test_last_commands_saved_unexpanded(clip, monkeypatch):
    monkeypatch.setenv("SNIP_ALIASES", "alias say='echo hello'\n")
    cli.main(["say there", "true"])
    with open(cli.state_path()) as f:
        assert f.read() == "say there\ntrue\n"
    assert os.stat(cli.state_path()).st_mode & 0o777 == 0o600


def test_edit_reruns_unchanged(clip, monkeypatch):
    cli.main(["echo one"])
    monkeypatch.setenv("VISUAL", "true")
    assert cli.main(["-e"]) == 0
    assert clip[1] == "$ echo one\none\n"


def test_edit_applies_changes(clip, monkeypatch, tmp_path):
    cli.main(["echo one"])
    editor = tmp_path / "editor.sh"
    editor.write_text(
        '#!/bin/sh\nsed "s/one/two/" "$1" > "$1.new" && mv "$1.new" "$1"\n'
    )
    editor.chmod(0o755)
    monkeypatch.setenv("VISUAL", str(editor))
    assert cli.main(["-e"]) == 0
    assert clip[1] == "$ echo two\ntwo\n"


def test_edit_without_previous(clip):
    assert cli.main(["-e"]) == 1
    assert clip == []


def test_edit_with_commands_is_usage_error(clip):
    with pytest.raises(SystemExit) as e:
        cli.main(["-e", "echo hi"])
    assert e.value.code == 2


@pytest.mark.parametrize("shell", ["zsh", "bash"])
def test_init(shell, capsys):
    assert cli.main(["init", shell]) == 0
    assert "resnip()" in capsys.readouterr().out


def test_init_bad_shell():
    assert cli.main(["init", "fish"]) == 2


def _fake_tty(monkeypatch, tmp_path):
    tty = tmp_path / "tty"
    tty.write_text("")
    real_open = open
    monkeypatch.setattr(
        "builtins.open",
        lambda p, *a, **k: real_open(tty if p == "/dev/tty" else p, *a, **k),
    )
    monkeypatch.setenv("SSH_TTY", "/dev/pts/1")
    return tty


def test_copy_osc52_over_ssh(monkeypatch, tmp_path):
    tty = _fake_tty(monkeypatch, tmp_path)
    monkeypatch.delenv("TMUX", raising=False)
    cli.copy("hi")
    assert tty.read_text() == "\x1b]52;c;aGk=\x07"


def test_copy_osc52_tmux_wraps(monkeypatch, tmp_path):
    tty = _fake_tty(monkeypatch, tmp_path)
    monkeypatch.setenv("TMUX", "/tmp/tmux-1/default,1,0")
    cli.copy("hi")
    assert tty.read_text() == "\x1bPtmux;\x1b\x1b]52;c;aGk=\x07\x1b\\"
