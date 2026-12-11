"""Bot configuration: load + validate a YAML file into a typed dataclass.

All tunable values live here / in the YAML file, never hard-coded elsewhere (Q3).
No account names, passwords or tokens belong in this file.
"""
from __future__ import annotations

import ntpath
import posixpath
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

import yaml

from bot.ui_points import DEFAULT_POINTS

MODES = ("monster", "level", "quest")
# D52: optional sub-tasks that can be switched per instance (everything else is mandatory)
TASKS = ("side_quests", "reputation", "qi_upgrade", "skills", "bot_page", "boss_challenge", "exp_dungeon",
         "socket_gem", "enhance", "level_farm", "arena")
# defaults when `tasks` does not name one: quest mode does all of them, the farm modes none
# (bot_page also runs in level mode)
# (boss_challenge keeps its old behaviour: the prompt is accepted in quest mode only)
REVIVE_MODES = ("revive_spawn", "revive_in_place", "revive_in_place_free")
# D37: new-account profile (consumed by future account-creation states; the fleet writes these)
CHAR_CLASSES = ("sword", "ninja", "spear", "harp", "saber", "healer", "archer")
CHAR_GENDERS = ("male", "female")
FACTIONS = ("none", "good", "evil", "fate")  # none = the bot stops at the faction screen (user picks)


def ld_tool(ldplayer_path: str, exe: str) -> str:
    """Path to an LDPlayer executable, in the path style of `ldplayer_path`.

    On Windows it is `D:\\LDPlayer\\LDPlayer9`; under WSL2 the bot runs in Linux and calls the
    Windows executables through interop, so the path is `/mnt/d/LDPlayer/LDPlayer9`.
    """
    if ldplayer_path.startswith("/"):
        return posixpath.join(ldplayer_path, exe)
    return ntpath.join(ldplayer_path, exe)


def default_tasks(mode: str) -> dict:
    """The effective task switches of `mode` when `tasks` names nothing (for the panel)."""
    return {t: BotConfig(ldplayer_path="", mode=mode).task_on(t) for t in TASKS}


class ConfigError(ValueError):
    """Raised for any problem with the config file; message names the key."""


@dataclass(frozen=True)
class BotConfig:
    ldplayer_path: str
    mode: str = "monster"
    farm_monster: str | None = None
    adb_path: str = ""  # derived from ldplayer_path when empty
    adb_port: int = 5555
    # A physical device / box phone: its adb serial ("R58M..." for USB, "ip:port" for network). When
    # set it replaces 127.0.0.1:<adb_port>; the driver never reboots it through ldconsole and never
    # `adb connect`s a USB serial.
    adb_serial: str = ""
    ldplayer_index: int = 0  # instance index for ldconsole
    adb_timeout_s: float = 15.0  # per adb command
    boot_timeout_s: float = 120.0  # wait for emulator after reboot
    package: str = "com.efun.aerxjhw.sea.ld"
    activity: str = "com.efun.lqs.android.MainActivity"
    revive_mode: str = "revive_spawn"  # D10 default
    poll_interval_s: float = 1.5
    stall_seconds: float = 120.0
    death_window_s: float = 600.0
    max_deaths_in_window: int = 3
    hp_low_ratio: float = 0.3
    reference_resolution: tuple[int, int] = (1600, 900)
    on_unknown: str = "halt"  # "halt" = stop for a human to look (dev); "recover" = Back/restart
    cutscene_unknown_halt_s: float = 60.0  # unknown screen right after a cutscene (UI-less cinematic) may last this long
    unknown_halt_s: float = 8.0  # unknown screen this long -> halt (skips screen-change flicker)
    unknown_back_s: float = 20.0  # unknown screen this long -> press Back
    unknown_restart_s: float = 90.0  # ... this long -> restart the game
    map_open_max_s: float = 15.0  # map window left open this long -> close it
    guide_unknown_grace_s: float = 30.0  # unknown guide bubble tolerated this long, then halt
    jigsaw_wait_s: float = 120.0  # a jigsaw solves itself when left alone; halt only if it stays this long
    guide_max_repeats: int = 12 # same guide bubble tapped this many times in a row -> halt
    quest_tap_interval_s: float = 15.0  # quest mode: how often to tap the quest tracker
    load_fail_max_retries: int = 3  # "retry" taps on the load-error dialog before restarting the game
    load_fail_retry_wait_s: float = 10.0  # wait after tapping retry
    restart_free_count: int = 2  # first N restarts of a failure streak have no back-off
    restart_backoff_base_s: float = 60.0  # later restarts wait base * 2**(k-1) ...
    restart_backoff_max_s: float = 900.0  # ... capped here
    recovery_give_up_s: float = 10800.0  # failing this long without a healthy screen -> halt
    dungeon_max_s: float = 480.0  # a dungeon run (300 s timer + result) lasting longer -> halt
    event_go_max: int = 10  # "Go" taps on the activity popup within event_go_window_s before halting
    event_go_window_s: float = 900.0
    dungeon_challenge_max_taps: int = 2  # "ท้าทาย" taps without entering = dungeon used up
    auto_idle_wake_s: float = 0.0  # 0 = off; else wake a continuous mode stuck at EXP 0 this long
    # personal boss quest (D27)
    boss_fight_max_s: float = 120.0  # enter tap -> result longer than this -> capture + halt (> 40)
    boss_enter_max_taps: int = 2  # "เข้า" taps that never reach the fight -> halt
    boss_def_margin: int = 0  # enter only when our DEF >= recommended DEF + margin
    boss_def_unsure_max: int = 5  # polls with an unreadable DEF on the boss page before halting
    # auto-equip of the game's "better equipment" popup (D26)
    auto_equip: bool = True
    equip_max_taps: int = 5  # "ใส่อุปกรณ์ทันที" taps within equip_window_s; more -> close the popup instead
    equip_window_s: float = 300.0
    equip_offer_close_max: int = 3  # closes in a row that never remove the popup -> halt
    # D28: chapter title card (wait) and new-weapon-skin reward (tap its confirm button)
    chapter_title_max_s: float = 30.0  # the card normally vanishes in ~5 s; longer -> capture + halt
    skin_reward_max_taps: int = 4  # confirm taps within skin_reward_window_s before halting
    skin_reward_window_s: float = 60.0
    # D29: promo / event windows: the bot taps only the matched close-X, with guards
    promo_close_wait_s: float = 1.5  # wait after tapping the X
    promo_chain_max: int = 12  # closes (and Backs) within promo_chain_window_s before halting
    promo_chain_window_s: float = 180.0
    promo_same_close_max: int = 3  # same X (same template, +-10 px) tapped this often in a row -> halt
    promo_back_max: int = 2  # Back presses on a promo window with no X found, then halt
    promo_unknown_grace_s: float = 10.0  # UNKNOWN this soon after a promo is not an "unknown screen"
    promo_settle_s: float = 3.0  # quest mode: wait this long after a promo before the next panel tap
    # D30: "หลุดจากการเชื่อมต่อ" dialog: the bot taps only its matched "ยืนยัน"
    disconnect_confirm_wait_s: float = 2.5  # wait after a confirm tap (< disconnect_retap_s: the -406 strip shows ~10 s later)
    disconnect_retap_s: float = 12.0  # no second confirm tap sooner than this (<= disconnect_maint_retry_s)
    disconnect_max_confirms: int = 3  # confirm taps in one episode (no -406 strip) before restarting
    disconnect_maint_retry_s: float = 300.0  # -406 maintenance: re-confirm no sooner than this (>= 30)
    disconnect_no_button_s: float = 60.0  # dialog without a matched confirm this long -> restart
    # D32: reward dialogs ("ยินดีด้วยได้รับ") and the offline-reward window: tap only matched buttons
    reward_no_button_s: float = 20.0  # reward dialog without a matched button this long -> capture + halt
    reward_max_taps: int = 6  # button taps within reward_window_s before halting (loop guard)
    reward_window_s: float = 60.0
    offline_no_button_s: float = 15.0  # offline window: no claim button / no close-X matched this long
    offline_max_taps: int = 3  # taps (claim + close) within 120 s on the offline window before halting
    char_create_auto: bool = True  # accept the game's own class/gender/name and press through creation
    char_create_max_taps: int = 3  # taps on one creation page before capture + halt (loop guard)
    char_create_no_button_s: float = 20.0  # a creation page without its button this long -> capture + halt
    faction_fate: bool = True  # faction screen: press "เป็นไปตามชะตากรรม" (game picks) instead of halting
    faction_fate_max: int = 3  # fate-button taps in a row before capture + halt
    reputation_taps_per_visit: int = 2  # presses of one reputation-page button per visit
    arena_challenge_max: int = 5  # "ท้าทาย" presses (and the reputation row's "ไป" presses) per run on the arena page
    reputation_total_max: int = 12  # reputation-page presses over the run before capture + halt
    strong_interval_s: float = 45.0  # "แข็งแกร่ง" button (with a red dot) is pressed at most this often
    strong_total_max: int = 40  # presses of the "แข็งแกร่ง" button over the run (then ignored)
    strong_popup_max: int = 3  # taps of the popup's upgrade row in a row before closing it with Back
    qi_visit_max: int = 60  # upgrade presses in one visit of the "ปราณ" page before capture + Back
    qi_total_max: int = 400  # upgrade presses over the whole run
    gem_max_slot: int = 2  # D56: gem slots to fill per item (1-4; slot 3 succeeds only ~20%)
    gem_visit_max: int = 60  # presses in one visit of the gem page before capture + Back
    gem_pick_max: int = 3  # taps on the gem list per visit with no progress (no gems left)
    enhance_step: int = 5  # D56: tier size: all items to +5, then +10 ...
    enhance_press_max: int = 12  # presses of "ตีบวก" per item per visit
    enhance_visit_max: int = 120  # presses in one visit of the enhance page before capture + Back
    rep_farm_cooldown_s: float = 300.0  # D57: hunting time after "ไป" of the level-farming condition (no quest taps meanwhile)
    event_rows_max: int = 9  # presses of the level-up popup's other rows once the EXP dungeon is used up
    quest_check_max: int = 6  # consecutive taps on green-check quest rows before falling back to the top row
    use_more_max: int = 3  # "ยืนยัน" taps in a row on the use-more dialog before capture + halt
    mount_choice_max: int = 4  # animal + choose cycles on the mount screen before capture + halt
    quickuse_use: bool = True  # quick-use popup: press its matched "ใช้" button (else just close it)
    quickuse_use_max: int = 3  # "ใช้" taps in a row before closing the popup instead
    login_max_taps: int = 10  # consecutive enter-game taps on LOGIN_ENTER before capture + halt (loop guard)
    # D31: local notifications (status file + alerts.log are always on)
    notify_toast: bool = True  # Windows desktop toast
    notify_sound: bool = True
    notify_disconnect: bool = True  # disconnected / maintenance / back-online alerts
    notify_purchase: bool = True  # a page with a real-money buy button was seen
    notify_cooldown_s: float = 900.0  # at most one alert per kind per this long (halt/exit/back_online exempt)
    notify_stall_s: float = 600.0  # EXP/min 0 this long in FARMING/AUTO_MODE -> alert; 0 = off
    notify_no_progress_s: float = 1800.0  # none of farming/dungeon/boss this long -> alert; 0 = off
    no_progress_halt_s: float = 3600.0  # in game but no farming/dungeon/boss screen this long -> Capture + Halt (C4); 0 = off
    notify_no_signal_s: float = 300.0  # P1 progress watch: no EXP > 0 / dungeon / boss this long in-game -> alert; 0 = off
    progress_recover: bool = False  # P3: the recovery ladder on no signal (quest mode only; needs notify_no_signal_s > 0)
    progress_recover_max_per_h: int = 2  # P3: restarts of the game per hour, then halt (> 0)
    progress_quest_cells: int = 3  # progress watch P2: this many quest-panel cells changed = a sign of progress (> 0)
    notify_state_stuck_s: float = 180.0  # the same non-farming screen this long -> alert; 0 = off
    notify_status_interval_s: float = 10.0  # logs/status.json refresh
    notify_timeout_s: float = 10.0  # per toast/sound subprocess (1..60)
    notify_exit_flush_s: float = 15.0  # at exit wait this long for queued toasts to go out
    # structured run log (docs/logging.md): logs/events.jsonl + logs/run-summary.json
    runlog_enabled: bool = True
    read_char_class: bool = True  # D58: open the "ตัวละคร" page once per run and read the class
    heartbeat_interval_s: float = 60.0  # one "heartbeat" event + summary refresh this often (> 0)
    # D37: character profile for account creation only; not used by the farming states yet
    char_class: str | None = None
    char_gender: str | None = None
    char_name: str = "random"
    faction: str = "none"
    tasks: dict = field(default_factory=dict)  # D52: task name -> bool overrides (see TASKS)
    points: dict = field(default_factory=dict)  # overrides for ui_points.DEFAULT_POINTS

    @property
    def serial(self) -> str:
        return self.adb_serial or f"127.0.0.1:{self.adb_port}"

    def task_on(self, name: str) -> bool:
        """Is optional task `name` enabled? Explicit `tasks` entry, else on in quest mode only."""
        if name in self.tasks:
            return bool(self.tasks[name])
        if name == "arena":  # unexplored game mode: only ever on when a config names it
            return False
        if name == "bot_page":
            return self.mode in ("level", "quest")
        return self.mode == "quest"

    def point(self, name: str) -> tuple[int, int]:
        """Tap point by name: config override if present, else the built-in default."""
        return tuple(self.points.get(name, DEFAULT_POINTS[name]))  # type: ignore[return-value]


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_type(key: str, value: Any, expected: type) -> None:
    if expected is bool:
        ok = isinstance(value, bool)
    elif expected is float:
        ok = _is_number(value)
    elif expected is int:
        ok = isinstance(value, int) and not isinstance(value, bool)
    else:
        ok = isinstance(value, expected)
    if not ok:
        raise ConfigError(f"{key}: expected {expected.__name__}, got {value!r}")


def load_config(path: str | Path) -> BotConfig:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"config file not found: {p}")
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"invalid YAML in {p}: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{p}: top level must be a mapping of key: value")

    known = {f.name for f in fields(BotConfig)}
    for key in raw:
        if key not in known:
            raise ConfigError(f"unknown key: {key}")

    values = dict(raw)
    if "ldplayer_path" not in raw:
        # a physical device does not need LDPlayer, but then it must name its own adb
        if not (raw.get("adb_serial") and raw.get("adb_path")):
            raise ConfigError("missing required key: ldplayer_path")
        values["ldplayer_path"] = ""
    str_keys = ("ldplayer_path", "mode", "adb_path", "adb_serial", "package", "activity",
                "revive_mode", "on_unknown", "char_name", "faction")
    for key in str_keys:
        if key in values:
            _check_type(key, values[key], str)
    for key in ("char_class", "char_gender"):
        if values.get(key) is not None:
            _check_type(key, values[key], str)
    if values.get("farm_monster") is not None:
        _check_type("farm_monster", values["farm_monster"], str)
    for key in ("adb_port", "max_deaths_in_window", "ldplayer_index", "guide_max_repeats",
                "load_fail_max_retries", "restart_free_count", "event_go_max",
                "dungeon_challenge_max_taps", "boss_enter_max_taps", "boss_def_margin",
                "boss_def_unsure_max", "equip_max_taps", "equip_offer_close_max",
                "skin_reward_max_taps", "promo_chain_max", "promo_same_close_max",
                "promo_back_max", "disconnect_max_confirms", "reward_max_taps", "offline_max_taps",
                "login_max_taps", "char_create_max_taps", "quickuse_use_max", "faction_fate_max", "use_more_max", "mount_choice_max", "reputation_taps_per_visit",
                "reputation_total_max", "arena_challenge_max", "quest_check_max", "event_rows_max", "gem_max_slot", "gem_visit_max", "gem_pick_max", "enhance_step", "enhance_press_max", "enhance_visit_max", "strong_total_max", "strong_popup_max", "qi_visit_max", "qi_total_max", "progress_quest_cells", "progress_recover_max_per_h"):
        if key in values:
            _check_type(key, values[key], int)
    for key in ("auto_equip", "char_create_auto", "notify_toast", "notify_sound", "notify_disconnect",
                "notify_purchase", "runlog_enabled", "progress_recover", "read_char_class"):
        if key in values:
            _check_type(key, values[key], bool)
    for key in ("poll_interval_s", "stall_seconds", "death_window_s", "hp_low_ratio",
                "adb_timeout_s", "boot_timeout_s", "unknown_back_s", "unknown_restart_s",
                "map_open_max_s", "quest_tap_interval_s", "unknown_halt_s", "cutscene_unknown_halt_s", "strong_interval_s", "rep_farm_cooldown_s",
                "load_fail_retry_wait_s", "restart_backoff_base_s", "restart_backoff_max_s",
                "recovery_give_up_s", "guide_unknown_grace_s", "jigsaw_wait_s", "dungeon_max_s",
                "event_go_window_s", "auto_idle_wake_s", "boss_fight_max_s",
                "equip_window_s", "chapter_title_max_s", "skin_reward_window_s",
                "promo_close_wait_s", "promo_chain_window_s", "promo_unknown_grace_s",
                "promo_settle_s", "disconnect_confirm_wait_s", "disconnect_maint_retry_s",
                "disconnect_retap_s", "disconnect_no_button_s", "reward_no_button_s",
                "reward_window_s", "offline_no_button_s", "char_create_no_button_s", "notify_cooldown_s", "notify_stall_s",
                "notify_no_progress_s", "notify_no_signal_s", "notify_state_stuck_s", "notify_status_interval_s",
                "notify_timeout_s",
                "notify_exit_flush_s", "heartbeat_interval_s"):
        if key in values:
            _check_type(key, values[key], float)
            values[key] = float(values[key])

    if "reference_resolution" in values:
        res = values["reference_resolution"]
        if not (isinstance(res, (list, tuple)) and len(res) == 2
                and all(isinstance(n, int) and n > 0 for n in res)):
            raise ConfigError("reference_resolution: expected [width, height] positive ints")
        values["reference_resolution"] = (res[0], res[1])

    if "tasks" in values:
        tk = values["tasks"]
        if not isinstance(tk, dict):
            raise ConfigError("tasks: expected a mapping of name: true/false")
        for name, on in tk.items():
            if name not in TASKS:
                raise ConfigError(f"tasks: unknown task {name!r} (known: {list(TASKS)})")
            if not isinstance(on, bool):
                raise ConfigError(f"tasks: {name} must be true or false")
    if "points" in values:
        pts = values["points"]
        if not isinstance(pts, dict):
            raise ConfigError("points: expected a mapping of name: [x, y]")
        clean = {}
        for name, xy in pts.items():
            if name not in DEFAULT_POINTS:
                raise ConfigError(f"points: unknown point {name!r} (known: {sorted(DEFAULT_POINTS)})")
            if not (isinstance(xy, (list, tuple)) and len(xy) == 2
                    and all(isinstance(n, int) and not isinstance(n, bool) for n in xy)):
                raise ConfigError(f"points: {name} must be [x, y] integers")
            clean[name] = (xy[0], xy[1])
        values["points"] = clean

    cfg = BotConfig(**values)

    if cfg.mode not in MODES:
        raise ConfigError(f"mode: must be one of {MODES}, got {cfg.mode!r}")
    if cfg.revive_mode not in REVIVE_MODES:
        raise ConfigError(f"revive_mode: must be one of {REVIVE_MODES}, got {cfg.revive_mode!r}")
    if cfg.char_class is not None and cfg.char_class not in CHAR_CLASSES:
        raise ConfigError(f"char_class: must be one of {CHAR_CLASSES}, got {cfg.char_class!r}")
    if cfg.char_gender is not None and cfg.char_gender not in CHAR_GENDERS:
        raise ConfigError(f"char_gender: must be one of {CHAR_GENDERS}, got {cfg.char_gender!r}")
    if cfg.faction not in FACTIONS:
        raise ConfigError(f"faction: must be one of {FACTIONS}, got {cfg.faction!r}")
    if not cfg.char_name or len(cfg.char_name) > 20 or any(ord(c) < 32 for c in cfg.char_name):
        raise ConfigError("char_name: 1..20 characters ('random' = the game's random name)")
    if cfg.mode == "monster" and not cfg.farm_monster:
        raise ConfigError("farm_monster: required when mode is 'monster'")
    for key in ("adb_port", "poll_interval_s", "stall_seconds", "death_window_s",
                "max_deaths_in_window", "adb_timeout_s", "boot_timeout_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if not 1 <= cfg.gem_max_slot <= 4:
        raise ConfigError("gem_max_slot: must be 1-4")
    if cfg.on_unknown not in ("halt", "recover"):
        raise ConfigError(f"on_unknown: must be 'halt' or 'recover', got {cfg.on_unknown!r}")
    for key in ("unknown_back_s", "unknown_restart_s", "map_open_max_s", "quest_tap_interval_s",
                "unknown_halt_s", "guide_unknown_grace_s", "jigsaw_wait_s", "cutscene_unknown_halt_s", "strong_interval_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if cfg.unknown_restart_s <= cfg.unknown_back_s:
        raise ConfigError("unknown_restart_s: must be greater than unknown_back_s")
    if cfg.guide_max_repeats <= 0:
        raise ConfigError("guide_max_repeats: must be > 0")
    if cfg.progress_quest_cells <= 0:
        raise ConfigError("progress_quest_cells: must be > 0")
    if cfg.progress_recover_max_per_h <= 0:
        raise ConfigError("progress_recover_max_per_h: must be > 0")
    if cfg.progress_recover and cfg.notify_no_signal_s <= 0:
        raise ConfigError("progress_recover: needs notify_no_signal_s > 0 (the watch it runs on)")
    for key in ("load_fail_max_retries", "load_fail_retry_wait_s", "restart_backoff_base_s",
                "restart_backoff_max_s", "recovery_give_up_s", "rep_farm_cooldown_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if cfg.restart_free_count < 0:
        raise ConfigError("restart_free_count: must be >= 0")
    if cfg.restart_backoff_max_s < cfg.restart_backoff_base_s:
        raise ConfigError("restart_backoff_max_s: must be >= restart_backoff_base_s")
    if cfg.recovery_give_up_s <= cfg.restart_backoff_max_s:
        raise ConfigError("recovery_give_up_s: must be greater than restart_backoff_max_s")
    for key in ("event_go_max", "event_go_window_s", "dungeon_challenge_max_taps"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if cfg.dungeon_max_s <= 300:
        raise ConfigError("dungeon_max_s: must be > 300 (the dungeon's own timer is 300 s)")
    if cfg.boss_fight_max_s <= 40:
        raise ConfigError("boss_fight_max_s: must be > 40 (a boss fight takes longer than that)")
    for key in ("boss_enter_max_taps", "boss_def_unsure_max", "equip_max_taps",
                "equip_window_s", "equip_offer_close_max", "chapter_title_max_s",
                "skin_reward_max_taps", "skin_reward_window_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    for key in ("promo_close_wait_s", "promo_chain_max", "promo_chain_window_s",
                "promo_same_close_max", "promo_unknown_grace_s", "promo_settle_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    for key in ("disconnect_confirm_wait_s", "disconnect_max_confirms", "disconnect_no_button_s"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    if cfg.disconnect_maint_retry_s < 30:
        raise ConfigError("disconnect_maint_retry_s: must be >= 30")
    if cfg.disconnect_retap_s <= 0:
        raise ConfigError("disconnect_retap_s: must be > 0")
    if cfg.disconnect_confirm_wait_s >= cfg.disconnect_retap_s:
        raise ConfigError("disconnect_confirm_wait_s: must be less than disconnect_retap_s "
                          "(the policy has to re-poll before it may tap again)")
    if cfg.disconnect_retap_s > cfg.disconnect_maint_retry_s:
        raise ConfigError("disconnect_retap_s: must be <= disconnect_maint_retry_s")
    for key in ("reward_no_button_s", "reward_max_taps", "reward_window_s",
                "offline_no_button_s", "offline_max_taps", "login_max_taps",
                "char_create_max_taps", "char_create_no_button_s", "quickuse_use_max", "faction_fate_max", "use_more_max", "mount_choice_max", "reputation_taps_per_visit",
                "reputation_total_max", "arena_challenge_max", "quest_check_max", "gem_visit_max", "gem_pick_max", "enhance_step", "enhance_press_max", "enhance_visit_max", "strong_total_max", "strong_popup_max", "qi_visit_max", "qi_total_max"):
        if getattr(cfg, key) <= 0:
            raise ConfigError(f"{key}: must be > 0")
    for key in ("notify_cooldown_s", "notify_exit_flush_s"):
        if getattr(cfg, key) < 0:
            raise ConfigError(f"{key}: must be >= 0")
    for key in ("notify_stall_s", "notify_no_progress_s", "no_progress_halt_s", "notify_no_signal_s", "notify_state_stuck_s"):
        v = getattr(cfg, key)
        if v != 0 and v < 60:
            raise ConfigError(f"{key}: must be 0 (off) or >= 60")
    if cfg.notify_status_interval_s <= 0:
        raise ConfigError("notify_status_interval_s: must be > 0")
    if cfg.heartbeat_interval_s <= 0:
        raise ConfigError("heartbeat_interval_s: must be > 0")
    if not 1 <= cfg.notify_timeout_s <= 60:
        raise ConfigError("notify_timeout_s: must be between 1 and 60")
    if cfg.promo_back_max < 0:
        raise ConfigError("promo_back_max: must be >= 0")
    if cfg.boss_def_margin < 0:
        raise ConfigError("boss_def_margin: must be >= 0")
    if cfg.auto_idle_wake_s < 0:
        raise ConfigError("auto_idle_wake_s: must be >= 0 (0 = off)")
    if cfg.ldplayer_index < 0:
        raise ConfigError("ldplayer_index: must be >= 0")
    if "adb_serial" in raw and (not cfg.adb_serial or any(c.isspace() for c in cfg.adb_serial)):
        raise ConfigError("adb_serial: must be a non-empty serial without spaces")
    if not 0 < cfg.hp_low_ratio < 1:
        raise ConfigError("hp_low_ratio: must be between 0 and 1 (exclusive)")

    if not cfg.adb_path:
        # LDPlayer path is a Windows path; build it Windows-style on any host.
        object.__setattr__(cfg, "adb_path", ld_tool(cfg.ldplayer_path, "adb.exe"))
    return cfg
