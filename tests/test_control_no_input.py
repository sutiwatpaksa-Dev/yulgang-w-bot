"""Static guard: the panel must NEVER send input to the game (D39).

Nothing under bot/control/ may import bot.driver, name an adb input verb, or run adb with anything but
the read-only `exec-out screencap -p`.
"""
import ast
import re
from pathlib import Path

CONTROL = Path(__file__).resolve().parents[1] / "bot" / "control"
FORBIDDEN_WORDS = {"input", "tap", "swipe", "keyevent", "sendevent"}
FORBIDDEN_RE = re.compile(r"\b(keyevent|swipe|sendevent|motionevent)\b", re.I)


def py_files():
    files = sorted(CONTROL.rglob("*.py"))
    assert files, "bot/control has no python files?"
    return files


def test_no_driver_import():
    for f in py_files():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""] + [f"{node.module}.{a.name}" for a in node.names]
            else:
                continue
            for n in names:
                assert not n.startswith("bot.driver"), f"{f.name} imports {n}"
        assert "bot.driver" not in f.read_text(encoding="utf-8").replace(
            "bot.driver\"", ""), f"{f.name} mentions bot.driver"


def test_no_input_verbs_as_string_literals():
    for f in py_files():
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert node.value.strip().lower() not in FORBIDDEN_WORDS, \
                    f"{f.name}:{node.lineno} has the string {node.value!r}"


def test_no_input_words_anywhere_in_python_or_static():
    for f in list(py_files()) + sorted((CONTROL / "static").glob("*")):
        text = f.read_text(encoding="utf-8")
        m = FORBIDDEN_RE.search(text)
        assert m is None, f"{f.name} contains {m.group(0)!r}"


def test_adb_is_only_used_for_screencap():
    from bot.control import preview
    assert preview.screencap_argv("adb", "s") == ["adb", "-s", "s", "exec-out", "screencap", "-p"]
    # `exec-out` and `shell` appear nowhere else in the package
    for f in py_files():
        text = f.read_text(encoding="utf-8")
        if f.name != "preview.py":
            assert "exec-out" not in text and '"shell"' not in text, f.name
    assert '"shell"' not in (CONTROL / "preview.py").read_text(encoding="utf-8")


def test_web_layer_exposes_no_game_control_route():
    from bot.control import web
    for target in ("/api/tap", "/api/swipe", "/api/input", "/api/key", "/api/shell"):
        assert web.route("POST", target) is None and web.route("GET", target) is None
