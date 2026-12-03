"""The box-phone skill lives in two places on purpose: `skills/` (to copy into Claude Code's ignored
`.claude/skills/`) and `.agents/skills/` (where Google Antigravity looks inside the workspace). They must
never drift, and the file must stay inside the documented Agent Skills limits."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "skills" / "box-phone-run" / "SKILL.md"
AGY = ROOT / ".agents" / "skills" / "box-phone-run" / "SKILL.md"


def read(p):
    return p.read_text(encoding="utf-8")


def test_both_copies_are_identical():
    assert read(SRC) == read(AGY), "copy skills/box-phone-run/SKILL.md to .agents/skills/box-phone-run/"


def test_frontmatter_and_limits_follow_the_agent_skills_spec():
    text = read(SRC)
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "needs YAML frontmatter"
    fm = dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fm["name"]) and len(fm["name"]) <= 64
    assert fm["name"] == SRC.parent.name                      # the folder name is the default name
    assert 0 < len(fm["description"]) <= 1024
    assert text.count("\n") < 500


def test_the_skill_keeps_its_safety_rules():
    text = read(SRC).lower()
    for must in ("never send input", "no remote access", "never commit", "main account"):
        assert must in text, must
