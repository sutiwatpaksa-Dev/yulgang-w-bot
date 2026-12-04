"""D55: quest-panel row categories. One row = one category the bot recognises by its green text.

Add a category: cut the text from a real frame (tools/make_guide_text_template.py), add a
`qcat_<name>` TemplateSpec in bot/vision/templates.py, add a task name to bot.config.TASKS and one
row here. Unknown texts are never tapped (D24)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QuestCategory:
    name: str
    task: str  # BotConfig.tasks switch that enables tapping this row

    @property
    def template(self) -> str:
        return f"qcat_{self.name}"


# Order = priority when several rows show at once (the green check of D50 always comes first).
CATEGORIES = (
    QuestCategory("exp_dungeon", "exp_dungeon"),
    QuestCategory("socket_gem", "socket_gem"),
)
