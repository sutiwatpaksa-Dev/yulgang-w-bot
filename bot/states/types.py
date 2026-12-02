"""Shared types for the state machine: states, the per-frame Snapshot, and Actions."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto

from bot.vision.exp_box import ExpReading
from bot.vision.templates import Match


class State(Enum):
    NOT_RUNNING = auto()    # game app is not in the foreground
    ANNOUNCEMENT = auto()   # "ประกาศ" box after launch
    LOGIN_ENTER = auto()    # login screen with the enter-game button
    CHAR_SELECT = auto()    # character-select screen
    DEAD = auto()           # "ตัวเลือกคืนชีพ" dialog
    POPUP_QUICKUSE = auto()  # "ใช้ด่วน" popup
    MAP_OPEN = auto()       # world-map window
    CUTSCENE = auto()       # story scene with the skip button
    AUTO_MODE = auto()      # game's own "continuous mode" (dimmed screen + EXP/min): healthy
    LOADING = auto()        # flat-colour screen: scene load / fade
    QUEST_DETAIL = auto()   # quest-detail window with the "ไล่ตาม" button
    BOSS_PROMPT = auto()    # "ท้าทาย / ยกเลิก" boss challenge prompt (not an anti-bot challenge)
    GUIDE_HINT = auto()     # the game's pink tutorial bubble ("แตะ...") pointing at the next press
    JIGSAW = auto()         # quest jigsaw puzzle: the bot stops and the user solves it
    TAP_TO_CONTINUE = auto()  # "แตะหน้าจอเพื่อดำเนินการต่อ" reward scene: tap anywhere
    MENU_SCREEN = auto()    # a full-screen menu (character, bag...) that opened by itself: Back
    BOT_PAGE = auto()       # the game's "บอท" page: press "ไปเดี๋ยวนี้" of the row tagged green "แนะนำ"
    SKILLS_PAGE = auto()    # "วรยุทธ์" page: quest mode follows the game's red dots (tab, slot, train)
    EVENT_POPUP = auto()    # promo/event banner drawn over the HUD (close with its X)
    QUIT_CONFIRM = auto()   # "ยืนยันออกจากเกมหรือไม่?": a Back press on the main screen opens it
    MOUNT_CHOICE = auto()   # free 30-min trial mount pick: tap the game's own "choose for me"
    CHOICE_REQUIRED = auto()  # permanent choice (e.g. faction): the bot never decides it
    LOAD_FAILED = auto()    # "กำลังโหลดทรัพยากร" load-error dialog: tap retry (never exit)
    DUNGEON_PAGE = auto()   # EXP-dungeon page ("ดันเจี้ยน EXP" header) with the challenge button
    IN_DUNGEON = auto()     # inside the dungeon (countdown + "เวลาดันเจี้ยน"): never tap anything
    DUNGEON_RESULT = auto()  # any "ยินดีด้วยได้รับ" reward dialog (dungeon, offline reward, pet...), D32
    OFFLINE_REWARD = auto()  # "บอท" offline-reward window ("รับ" button), D32
    BOSS_PAGE = auto()      # personal-boss page ("DEF ที่แนะนำ" banner) with the enter button
    IN_BOSS_FIGHT = auto()  # inside the boss fight (white "บอสส่วนตัว" panel): never tap anything
    BOSS_RESULT = auto()    # "ชัยชนะ" result dialog after the boss fight
    EQUIP_OFFER = auto()    # the game's "better equipment" popup ("ใส่อุปกรณ์ทันที"), D26
    CHAPTER_TITLE = auto()  # full-screen "บทที่ N" chapter card: wait, it goes away by itself (D28)
    SKIN_REWARD = auto()    # "ได้รับสกินอาวุธใหม่" reward: tap its own "ยืนยัน" button (D28)
    PROMO_WINDOW = auto()   # shop/event/reward window with a close-X: tap ONLY that X (D29)
    FARMING = auto()        # plain HUD, nothing blocking
    DISCONNECTED = auto()   # "หลุดจากการเชื่อมต่อ" dialog (D30): tap only its matched "ยืนยัน"; -406 strip = maintenance
    CHALLENGE = auto()      # puzzle / human check, not detectable yet (never solved by the bot)
    STALLED = auto()        # farming but nothing changes (decided by the brain, not the detector)
    UNKNOWN = auto()


# D32: "in game" = the game client is connected and showing its world (or a dialog of the world),
# so a disconnect episode is over; everything that is a login/loading/error/overlay screen or
# unknown is "out of game". Every State is in exactly one of the two sets.
OUT_OF_GAME_STATES = frozenset({
    State.NOT_RUNNING, State.ANNOUNCEMENT, State.LOGIN_ENTER, State.CHAR_SELECT, State.LOADING,
    State.DISCONNECTED, State.LOAD_FAILED, State.QUIT_CONFIRM, State.POPUP_QUICKUSE,
    State.PROMO_WINDOW, State.CHALLENGE, State.STALLED, State.UNKNOWN,
})
IN_GAME_STATES = frozenset(set(State) - OUT_OF_GAME_STATES)


def is_in_game(state: State) -> bool:
    return state in IN_GAME_STATES


@dataclass(frozen=True)
class Snapshot:
    state: State
    app: str | None = None
    hp: float | None = None
    mp: float | None = None
    matches: dict[str, Match] = field(default_factory=dict)
    # EXP/min + damage/s box (D25): only read in AUTO_MODE / IN_DUNGEON / FARMING; a field is
    # None while unsure (needs two equal readings in a row)
    exp: ExpReading | None = None
    # (recommended DEF, our DEF) of the boss page (D27): only read in BOSS_PAGE; a value is None
    # while unsure (needs two equal readings in a row); None as a whole = not on the boss page
    boss_def: tuple[int | None, int | None] | None = None


# ---- actions: what the policy asks the executor to do --------------------------

@dataclass(frozen=True)
class Tap:
    x: int
    y: int
    label: str = ""


@dataclass(frozen=True)
class Back:
    pass


@dataclass(frozen=True)
class StartApp:
    pass


@dataclass(frozen=True)
class StopApp:
    pass


@dataclass(frozen=True)
class Wait:
    seconds: float


@dataclass(frozen=True)
class Capture:
    reason: str


@dataclass(frozen=True)
class Halt:
    """Stop the bot and tell the user (e.g. death loop, human-check challenge)."""
    reason: str


Action = Tap | Back | StartApp | StopApp | Wait | Capture | Halt
