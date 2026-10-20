# SPDX-License-Identifier: MIT
import pytest

from snip.aliases import display_aliases, expand_aliases, parse_aliases, uses_hub_only

A = {"k": "kubectl", "ll": "ls -l", "ls": "ls --color", "g": "k get"}


def test_parse_zsh_and_bash_formats():
    text = (
        "alias k=kubectl\n"
        "alias ll='ls -l'\n"
        "alias -g L='| less'\n"
        "alias q='it'\\''s'\n"
        "not an alias\n"
    )
    assert parse_aliases(text) == {"k": "kubectl", "ll": "ls -l", "q": "it's"}


def test_leading_word():
    assert expand_aliases("k get pods", A) == "kubectl get pods"
    assert expand_aliases("echo k", A) == "echo k"


def test_segments():
    cmd = "k get ns | grep x && ll; k a || ll & k b\nk c"
    want = (
        "kubectl get ns | grep x && ls --color -l; kubectl a || ls --color -l"
        " & kubectl b\nkubectl c"
    )
    assert expand_aliases(cmd, A) == want


def test_redirections_are_not_separators():
    a = {**A, "1": "cd +1", "out": "cd +2"}
    for cmd in ("k x 2>&1", "k x >&1", "k x &>out", "k x &> out", "k x <&1"):
        want = cmd.replace("k x", "kubectl x", 1)
        assert expand_aliases(cmd, a) == want
    assert expand_aliases("k x |& k y", A) == "kubectl x |& kubectl y"


def test_recursive_and_self_reference():
    assert expand_aliases("g ns", A) == "kubectl get ns"
    assert expand_aliases("ls /", A) == "ls --color /"


def test_substitutions():
    assert expand_aliases("echo $(k get ns)", A) == "echo $(kubectl get ns)"
    assert expand_aliases('echo "$(k get ns)"', A) == 'echo "$(kubectl get ns)"'
    assert expand_aliases("echo `k get ns`", A) == "echo `kubectl get ns`"
    assert expand_aliases("(k a; k b)", A) == "(kubectl a; kubectl b)"
    assert expand_aliases('echo "$(echo "x" | k y)"', A) == (
        'echo "$(echo "x" | kubectl y)"'
    )


def test_quotes_and_escapes_untouched():
    for cmd in ("echo 'k | k'", 'echo "k | k"', r"\k get", '"k" get', "echo a\\;k"):
        assert expand_aliases(cmd, A) == cmd
    assert expand_aliases("echo '$(k)'", A) == "echo '$(k)'"


def test_assignments_and_comments():
    assert expand_aliases("FOO=1 BAR='a b' k x", A) == "FOO=1 BAR='a b' kubectl x"
    assert expand_aliases("echo hi # don't k\nk z", A) == "echo hi # don't k\nkubectl z"


def test_verbatim_whitespace_and_continuations():
    cmd = "k   get \\\n    pods  |  k  x"
    assert expand_aliases(cmd, A) == "kubectl   get \\\n    pods  |  kubectl  x"


def test_no_aliases():
    assert expand_aliases("k get", {}) == "k get"


def test_display_aliases_keeps_git_when_hub():
    a = {"git": "hub", "gs": "git status"}
    assert expand_aliases("gs && git log", a) == "hub status && hub log"
    d = display_aliases(a)
    assert expand_aliases("gs && git log", d) == "git status && git log"
    assert display_aliases({"git": "git -c x=y"}) == {"git": "git -c x=y"}


@pytest.mark.parametrize(
    "cmd",
    [
        "hub pull-request -m x",
        "hub browse",
        "hub clone elastic/snip",
        "hub clone -b main elastic/snip dir",
        "hub remote add gtback gtback/snip",
        "echo a && hub fork",
    ],
)
def test_hub_only(cmd):
    assert uses_hub_only(cmd)


@pytest.mark.parametrize(
    "cmd",
    [
        "hub status",
        "hub clone https://github.com/a/b",
        "hub clone git@github.com:a/b.git",
        "hub clone ./a/b",
        "hub remote add origin /srv/repo",
        "echo hub pr",
    ],
)
def test_not_hub_only(cmd):
    assert not uses_hub_only(cmd)
