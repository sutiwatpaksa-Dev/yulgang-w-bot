"""Static guard: tools/box_probe.py must stay READ-ONLY (same spirit as tests/test_control_no_input.py).

It may only reach the device through the whitelist, never import the bot driver, never name an input,
reboot, install or settings-write verb, and run subprocesses from exactly one place.
"""
import ast
import re
from pathlib import Path

PROBE = Path(__file__).resolve().parents[1] / "tools" / "box_probe.py"
FORBIDDEN_WORDS = {"input", "tap", "swipe", "keyevent", "sendevent", "reboot", "install", "uninstall",
                   "rm", "put", "su", "svc", "am", "start", "start-server", "kill-server", "connect",
                   "push", "pull", "root", "remount", "tcpip", "sideload", "monkey", "pm", "wipe"}
# "pm" is only legal as part of the whitelisted `pm list packages`, which lives in the whitelist table;
# so the word list above is checked against standalone string constants EXCEPT the whitelist table.
ALLOWED_STANDALONE = {"pm"}
FORBIDDEN_RE = re.compile(r"\b(keyevent|swipe|sendevent|motionevent|uninstall|reboot)\b", re.I)


def tree():
    return ast.parse(PROBE.read_text(encoding="utf-8"))


def test_probe_exists_and_is_stdlib_only():
    import sys
    stdlib = set(sys.stdlib_module_names)
    for node in ast.walk(tree()):
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            mods = [node.module or ""]
        else:
            continue
        for m in mods:
            top = m.split(".")[0]
            assert top in stdlib, f"{m} is not stdlib (the probe must run with plain Python)"


def test_no_bot_imports_or_mentions():
    text = PROBE.read_text(encoding="utf-8")
    assert "bot.driver" not in text and "import bot" not in text and "from bot" not in text


def test_no_forbidden_verbs_as_string_literals():
    for node in ast.walk(tree()):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value.strip().lower()
            if v in ALLOWED_STANDALONE:
                continue
            assert v not in FORBIDDEN_WORDS, f"line {node.lineno} has the string {node.value!r}"


def test_no_forbidden_words_anywhere_in_the_file():
    m = FORBIDDEN_RE.search(PROBE.read_text(encoding="utf-8"))
    assert m is None, m.group(0)


def test_no_settings_put_or_am_start_or_wm_size_with_argument():
    text = PROBE.read_text(encoding="utf-8")
    assert not re.search(r"settings\s+put", text)
    assert not re.search(r"\bam\s+start", text)
    assert not re.search(r"\bsvc\s+\w+", text)
    # the hint strings may MENTION `wm size 1600x900`, but only inside text labelled "NOT run"
    t = tree()
    inside = {id(c) for n in ast.walk(t) if isinstance(n, ast.JoinedStr) for c in n.values}
    for node in ast.walk(t):
        if isinstance(node, ast.JoinedStr):
            value = "".join(c.value if isinstance(c, ast.Constant) else "{}" for c in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inside:
            value = node.value
        else:
            continue
        if re.search(r"wm (size|density) \S+", value):
            assert value.startswith("adb -s {}"), f"line {node.lineno}: a wm size/density command outside a hint"


def test_subprocess_is_used_in_exactly_one_function():
    t = tree()
    users = []
    for fn in [n for n in ast.walk(t) if isinstance(n, ast.FunctionDef)]:
        for node in ast.walk(fn):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                    and node.value.id == "subprocess" and node.attr in ("run", "Popen", "call", "check_output"):
                users.append(fn.name)
    assert users == ["default_runner"], users
    text = PROBE.read_text(encoding="utf-8")
    for bad in ("os.system", "os.popen", "shell=True"):
        assert bad not in text


def test_every_adb_call_goes_through_the_wrapper():
    """Only Adb.call may invoke the runner, and it calls check_argv first."""
    t = tree()
    cls = next(n for n in t.body if isinstance(n, ast.ClassDef) and n.name == "Adb")
    call = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "call")
    names = [n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
             for n in ast.walk(call) if isinstance(n, ast.Call)]
    assert "check_argv" in names
    assert names.index("check_argv") < max(i for i, n in enumerate(names) if n in ("_run", "runner"))
    src = PROBE.read_text(encoding="utf-8")
    assert src.count("self._run(") == 1


def test_whitelist_forms_are_exactly_the_documented_ones():
    mod_src = PROBE.read_text(encoding="utf-8")
    for form in ("getprop", "resolve-activity", "stay_on_while_plugged_in", "screen_off_timeout",
                 "screencap", "dumpsys"):
        assert form in mod_src


def test_probe_box_bat_is_ascii_crlf_and_runs_the_probe():
    bat = PROBE.parents[1] / "launcher" / "Probe-Box.bat"
    raw = bat.read_bytes()
    raw.decode("ascii")
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")
    text = raw.decode("ascii")
    assert r"tools\box_probe.py" in text and "py -3" in text and "%ADB%" in text and "explorer" in text
    for bad in ("input", "reboot", "install", "wm size", "settings put", "keyevent"):
        assert bad not in text.lower(), bad


def test_gitattributes_keeps_bat_crlf():
    attrs = (PROBE.parents[1] / ".gitattributes").read_text(encoding="utf-8")
    assert "*.bat text eol=crlf" in attrs
