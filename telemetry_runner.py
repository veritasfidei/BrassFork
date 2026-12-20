"""Secret monochrome pixel-art endless runner Easter egg for BrassFork's
Live Telemetry graph when downloads are idle (0.0 MB/s flatline).

Automatically switches theme based on the system clock:
  - December (month == 12): Christmas Snowman with a Brass Fork, pine trees,
    candy canes, wrapped gifts, flying reindeer, and drifting pixel snow.
  - All other months: Medieval Knight with a Brass Fork, castle turrets,
    spiked barricades, wooden barrels, anvils, flying dragons, and parallax
    monochrome pixel clouds.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime
import io
import math
import os
import random
import struct
import sys
import tempfile
from typing import Callable, Dict, List, Optional, Sequence, Tuple
import wave

# ---------------------------------------------------------------------------
# Pixel-Art Sprite Bitmaps
#   '.' = transparent
#   '#' = primary ink (off-white on dark themes, charcoal on light themes)
#   '+' = secondary muted ink (light gray on dark themes, mid gray on light)
#   'B' = bright brass (for the fork!)
#   'b' = antique/shadow brass (for the fork shaft/shading!)
# ---------------------------------------------------------------------------

# === DECEMBER PLAYER: Snowman with Brass Fork (22 wide x 19 tall) ===
SNOWMAN_IDLE: Tuple[str, ...] = (
    "....#####.............",
    "....#####......B.B.B..",
    "....+++++......B.B.B..",
    "..#########....BBBBB..",
    "....#####........b....",
    "...##.#.##.......b....",
    "...#######++.....b....",
    "....#####........b....",
    "...+++++++.......b....",
    "..##.###.#++....bB....",
    "..###.#.###+++++B.....",
    "...#######......b.....",
    "....#####.......b.....",
    "...#######......b.....",
    "..#########.....b.....",
    "..#########...........",
    "...#######............",
    "...##...##............",
    "..###...###...........",
)

SNOWMAN_RUN_1: Tuple[str, ...] = (
    "...#####..............",
    "...#####.......B.B.B..",
    "...+++++.......B.B.B..",
    ".#########.....BBBBB..",
    "....#####........b....",
    "...##.#.##.......b....",
    "...#######++.....b....",
    "....#####........b....",
    "...+++++++.......b....",
    "..##.###.#++....bB....",
    "..###.#.###+++++B.....",
    "...#######......b.....",
    "....#####.......b.....",
    "...#######......b.....",
    "..#########.....b.....",
    "..#########...........",
    "...#######............",
    "..###...##............",
    ".##......###..........",
)

SNOWMAN_RUN_2: Tuple[str, ...] = (
    ".....#####............",
    ".....#####......B.B.B.",
    ".....+++++......B.B.B.",
    "...#########....BBBBB.",
    "....#####.........b...",
    "...##.#.##........b...",
    "...#######++......b...",
    "....#####.........b...",
    "...+++++++........b...",
    "..##.###.#++.....bB...",
    "..###.#.###++++++B....",
    "...#######.......b....",
    "....#####........b....",
    "...#######.......b....",
    "..#########......b....",
    "..#########...........",
    "...#######............",
    "....##.##.............",
    "...##...###...........",
)

SNOWMAN_JUMP: Tuple[str, ...] = (
    "....#####......B.B.B..",
    "....#####......B.B.B..",
    "....+++++......BBBBB..",
    "..#########......b....",
    ".................b....",
    "....#####........b....",
    "...##.#.##.......b....",
    "...#######++....bB....",
    "....#####......bB.....",
    "...+++++++....bB......",
    "..###.#.###++bB.......",
    "...#######...b........",
    "....#####...b.........",
    "...#######..b.........",
    "..#########...........",
    "...#######............",
    "..###...###...........",
    "......................",
    "......................",
)

SNOWMAN_HIT: Tuple[str, ...] = (
    "..#####...............",
    "..#####.........B.B...",
    "..+++++.........B.B...",
    "#########.......BBBB..",
    "....#####........b....",
    "...#.#.#.#.......b....",
    "...#######++.....b....",
    "....#####.......b.....",
    "...+++++++......b.....",
    "..###.#.###++++B......",
    "...#######.....b......",
    "....#####.....b.......",
    "...#######....b.......",
    "..#########...........",
    "..#########...........",
    "...#######............",
    "..##.....##...........",
    ".##.......##..........",
    "......................",
)

SNOWMAN_DUCK_1: Tuple[str, ...] = (
    "...#####...............",
    ".#########.............",
    "...##.#.##.........BBB.",
    "...#######++.......b...",
    "..++++++++++bbbbbbBBBB.",
    "..###.#.####+++++++b...",
    ".###########.......BBB.",
    "..#########............",
    "...#######.............",
    "..###...##.............",
    ".##......###...........",
)

SNOWMAN_DUCK_2: Tuple[str, ...] = (
    "....#####..............",
    "..#########............",
    "...##.#.##..........BBB",
    "...#######++........b..",
    "..++++++++++bbbbbbbBBBB",
    "..###.#.####++++++++b..",
    ".###########........BBB",
    "..#########............",
    "...#######.............",
    "....##.##..............",
    "...##...###............",
)

# === CLASSIC (NON-DECEMBER) PLAYER: Medieval Knight with Brass Fork (22 wide x 19 tall) ===
# Plumed visored helmet, cape/pauldrons, breastplate, greaves, gleaming Brass Fork!
KNIGHT_IDLE: Tuple[str, ...] = (
    "...+++................",
    "..++####.......B.B.B..",
    "...######......B.B.B..",
    "...##...#......BBBBB..",
    "...######........b....",
    "....####.........b....",
    "..########.......b....",
    ".++##++###......bB....",
    ".++##++####+++++B.....",
    ".++#######......b.....",
    "..+#######......b.....",
    "...######.......b.....",
    "....####........b.....",
    "...##..##.......b.....",
    "...##..##.............",
    "...##..##.............",
    "...##..##.............",
    "..###..###............",
    "......................",
)

KNIGHT_RUN_1: Tuple[str, ...] = (
    "..+++.................",
    ".++#####.......B.B.B..",
    "...######......B.B.B..",
    "...##...#......BBBBB..",
    "...######........b....",
    "....####.........b....",
    "..########.......b....",
    ".++##++###......bB....",
    ".++##++####+++++B.....",
    ".++#######......b.....",
    "..+#######......b.....",
    "...######.......b.....",
    "....####........b.....",
    "..###..##.......b.....",
    ".##.....##............",
    ".##......###..........",
    "..#...................",
    "......................",
    "......................",
)

KNIGHT_RUN_2: Tuple[str, ...] = (
    "....+++...............",
    "...+####........B.B.B.",
    "...######.......B.B.B.",
    "...##...#.......BBBBB.",
    "...######.........b...",
    "....####..........b...",
    "..########........b...",
    ".++##++###.......bB...",
    ".++##++####++++++B....",
    ".++#######.......b....",
    "..+#######.......b....",
    "...######........b....",
    "....####.........b....",
    "....#####........b....",
    "...##...##............",
    "..###....##...........",
    ".........###..........",
    "......................",
    "......................",
)

KNIGHT_JUMP: Tuple[str, ...] = (
    ".++++..........B.B.B..",
    "..######.......B.B.B..",
    "...##...#......BBBBB..",
    "...######........b....",
    "....####.........b....",
    "..########......bB....",
    ".++##++###+++++bB.....",
    ".++#######....bB......",
    ".++#######....b.......",
    "..+######....b........",
    "...######...b.........",
    "..###..###..b.........",
    ".###....##............",
    "......................",
    "......................",
    "......................",
    "......................",
    "......................",
    "......................",
)

KNIGHT_HIT: Tuple[str, ...] = (
    ".+.++.................",
    "..######........B.B...",
    "..##.###........B.B...",
    "..#.#.##........BBBB..",
    "..######.........b....",
    "...####..........b....",
    ".+#######.......b.....",
    ".++##++###+++++B......",
    "..########.....b......",
    "...######.....b.......",
    "....####.....b........",
    "...##..##.............",
    "..##....##............",
    ".##......##...........",
    "......................",
    "......................",
    "......................",
    "......................",
    "......................",
)

KNIGHT_DUCK_1: Tuple[str, ...] = (
    ".+++...................",
    "..######...............",
    "..##...#...........BBB.",
    "..######...........b...",
    ".++######+bbbbbbbbBBBB.",
    ".++##++###+++++++++b...",
    ".++#######.........BBB.",
    "..#######..............",
    "..###..##..............",
    ".##.....###............",
    ".......................",
)

KNIGHT_DUCK_2: Tuple[str, ...] = (
    "..+++..................",
    "..######...............",
    "..##...#............BBB",
    "..######............b..",
    ".++######+bbbbbbbbbBBBB",
    ".++##++###++++++++++b..",
    ".++#######..........BBB",
    "..#######..............",
    "...###.##..............",
    "..###...##.............",
    ".......................",
)

# ---------------------------------------------------------------------------
# December (Christmas) Obstacles
# ---------------------------------------------------------------------------

OBS_TREE_SMALL: Tuple[str, ...] = (
    ".....+.....",
    ".....#.....",
    "....###....",
    "...#####...",
    "....###....",
    "...##+##...",
    "..#######..",
    ".#########.",
    "...#####...",
    "..##+####..",
    ".#########.",
    "###########",
    "....###....",
    "....###....",
    "....###....",
)

OBS_TREE_TALL: Tuple[str, ...] = (
    "......+......",
    ".....+#+.....",
    "......#......",
    ".....###.....",
    "....#####....",
    ".....###.....",
    "....##+##....",
    "...#######...",
    "..#########..",
    "....#####....",
    "...##+####...",
    "..#########..",
    ".###########.",
    "...#######...",
    "..###+#####..",
    ".###########.",
    "#############",
    ".....###.....",
    ".....###.....",
    ".....###.....",
)

OBS_TREE_DOUBLE: Tuple[str, ...] = (
    "....+..............",
    "....#........+.....",
    "...###.......#.....",
    "..#####.....###....",
    "...###.....#####...",
    "..##+##.....###....",
    ".#######...##+##...",
    "#########.#+#####..",
    "..#####..#########.",
    ".#######...#####...",
    "#########.##+#####.",
    "###################",
    "...###.......###...",
    "...###.......###...",
    "...###.......###...",
)

OBS_CANDY_CANE: Tuple[str, ...] = (
    "...####...",
    "..##++##..",
    ".##....##.",
    ".++....##.",
    ".##....++.",
    ".......##.",
    ".......##.",
    ".......++.",
    ".......##.",
    ".......##.",
    ".......++.",
    ".......##.",
    ".......##.",
    ".......++.",
    ".......##.",
    ".......##.",
)

OBS_GIFT: Tuple[str, ...] = (
    "..##....##..",
    ".#..#..#..#.",
    "..###++###..",
    "############",
    "#####++#####",
    "############",
    ".####++####.",
    ".####++####.",
    ".####++####.",
    ".####++####.",
    ".####++####.",
    ".####++####.",
    ".##########.",
)

OBS_REINDEER_1: Tuple[str, ...] = (
    ".#..#.............",
    "..##..............",
    "..#...............",
    ".####.............",
    "+#.###............",
    "...##########..#..",
    "....############..",
    "....###########...",
    ".....#########....",
    "....##......##....",
    "...##........##...",
    "..................",
)

OBS_REINDEER_2: Tuple[str, ...] = (
    ".#..#.............",
    "..##..............",
    "..#...............",
    ".####.............",
    "+#.###............",
    "...##########..#..",
    "....############..",
    "....###########...",
    ".....#########....",
    ".....##....##.....",
    "......##..##......",
    "..................",
)

# ---------------------------------------------------------------------------
# Classic (Non-December) Medieval Obstacles & Parallax Clouds
# ---------------------------------------------------------------------------

# Crenellated Stone Castle Turret (Short, 11 wide x 15 tall)
OBS_TOWER_SHORT: Tuple[str, ...] = (
    "##..###..##",
    "##..###..##",
    "###########",
    ".+++++++++.",
    ".#########.",
    ".####.####.",
    ".####.####.",
    ".####.####.",
    ".#########.",
    ".+++++####.",
    ".#########.",
    ".####+++++.",
    ".#########.",
    "###########",
    "###########",
)

# Tall Watchtower (13 wide x 20 tall)
OBS_TOWER_TALL: Tuple[str, ...] = (
    "###..###..###",
    "###..###..###",
    "#############",
    ".+++++++++++.",
    ".###########.",
    ".#####.#####.",
    ".#####.#####.",
    ".#####.#####.",
    ".###########.",
    ".++++#######.",
    ".###########.",
    ".#######++++.",
    ".###########.",
    ".#####.#####.",
    ".#####.#####.",
    ".###########.",
    ".+++++######.",
    ".###########.",
    "#############",
    "#############",
)

# Wooden Medieval Barrel (12 wide x 13 tall)
OBS_BARREL: Tuple[str, ...] = (
    "..########..",
    ".##++##++##.",
    "++++++++++++",
    "##+#+##+#+##",
    "##+#+##+#+##",
    "##+#+##+#+##",
    "++++++++++++",
    "##+#+##+#+##",
    "##+#+##+#+##",
    "##+#+##+#+##",
    "++++++++++++",
    ".##++##++##.",
    "..########..",
)

# Spiked Wooden Palisade / Barricade (18 wide x 14 tall)
OBS_SPIKES: Tuple[str, ...] = (
    "..#.....#.....#...",
    "..##....##....##..",
    ".###...###...###..",
    ".###...###...###..",
    "####..####..####..",
    "++++++++++++++++++",
    "####..####..####..",
    "####..####..####..",
    "####..####..####..",
    "++++++++++++++++++",
    "####..####..####..",
    "####..####..####..",
    "####..####..####..",
    "####..####..####..",
)

# Blacksmith Anvil (15 wide x 11 tall)
OBS_ANVIL: Tuple[str, ...] = (
    "..#############",
    ".##############",
    "###############",
    "..+++++++++++..",
    ".....#####.....",
    ".....#####.....",
    "....#######....",
    "...#########...",
    "..###########..",
    ".#############.",
    "###############",
)

# Aerial Medieval Obstacle: Flapping Dragon (19 wide x 12 tall, 2 frames)
OBS_DRAGON_1: Tuple[str, ...] = (
    "........###........",
    ".......#####.......",
    "......#######......",
    ".##...########.....",
    "####..##########...",
    "+###############+##",
    "..#############..##",
    "....#########......",
    ".....###..##.......",
    "...................",
    "...................",
    "...................",
)

OBS_DRAGON_2: Tuple[str, ...] = (
    "...................",
    "...................",
    "...................",
    ".##................",
    "####..##########...",
    "+###############+##",
    "..#############..##",
    "....#########......",
    "......#######......",
    ".......#####.......",
    "........###........",
    "...................",
)

# Minimalist Chrome-Dino-style Pixel Cloud (20 wide x 7 tall)
BG_CLOUD_1: Tuple[str, ...] = (
    "......++++++........",
    "....++++++++++......",
    "..++++++++++++++....",
    ".+++++++++++++++++..",
    "++++++++++++++++++++",
    ".++++++++++++++++++.",
    "....................",
)

BG_CLOUD_2: Tuple[str, ...] = (
    "....+++++...........",
    "..+++++++++.........",
    ".+++++++++++++......",
    "+++++++++++++++++...",
    ".+++++++++++++++....",
    "....................",
    "....................",
)

# Seasonal Catalogs
CHRISTMAS_GROUND_OBSTACLES: Tuple[Tuple[str, Tuple[Tuple[str, ...], ...]], ...] = (
    ("tree_small", (OBS_TREE_SMALL,)),
    ("tree_tall", (OBS_TREE_TALL,)),
    ("tree_double", (OBS_TREE_DOUBLE,)),
    ("candy_cane", (OBS_CANDY_CANE,)),
    ("gift", (OBS_GIFT,)),
)

CHRISTMAS_AERIAL_OBSTACLES: Tuple[Tuple[str, Tuple[Tuple[str, ...], ...]], ...] = (
    ("reindeer", (OBS_REINDEER_1, OBS_REINDEER_2)),
)

CLASSIC_GROUND_OBSTACLES: Tuple[Tuple[str, Tuple[Tuple[str, ...], ...]], ...] = (
    ("tower_short", (OBS_TOWER_SHORT,)),
    ("tower_tall", (OBS_TOWER_TALL,)),
    ("barrel", (OBS_BARREL,)),
    ("spikes", (OBS_SPIKES,)),
    ("anvil", (OBS_ANVIL,)),
)

CLASSIC_AERIAL_OBSTACLES: Tuple[Tuple[str, Tuple[Tuple[str, ...], ...]], ...] = (
    ("dragon", (OBS_DRAGON_1, OBS_DRAGON_2)),
)

# Backward-compatible aliases
GROUND_OBSTACLES = CHRISTMAS_GROUND_OBSTACLES
AERIAL_OBSTACLES = CHRISTMAS_AERIAL_OBSTACLES

CHRISTMAS_PUNS: Tuple[str, ...] = (
    "FORKTASTIC!",
    "FORK YEAH!",
    "NO FORKIN' WAY",
    "SNOW PROBLEM",
    "ICE COLD",
    "FORKED IT!",
    "STAY FROSTY",
    "STICK A FORK IN IT",
    "TINE AFTER TINE",
    "GOOD FORK!",
    "NICE PRONGS",
    "MELTDOWN AVOIDED",
    "CHILL OUT",
)

CLASSIC_PUNS: Tuple[str, ...] = (
    "FORKTASTIC!",
    "FORK YEAH!",
    "NO FORKIN' WAY",
    "FORKED IT!",
    "STICK A FORK IN IT",
    "TINE AFTER TINE",
    "GOOD FORK!",
    "NICE PRONGS",
    "KNIGHTY NICE!",
    "SIR FORKS-A-LOT",
    "JOUST IN TIME!",
    "ROYAL PRONGS",
)

CLEAR_PUNS = CHRISTMAS_PUNS + tuple(p for p in CLASSIC_PUNS if p not in CHRISTMAS_PUNS)


def is_christmas_season(today: Optional[datetime.date] = None) -> bool:
    """Return True during December based on the local system clock."""
    d = today if today is not None else datetime.date.today()
    return d.month == 12


def sprite_size(sprite: Sequence[str]) -> Tuple[int, int]:
    """Return (width, height) in logical pixels for a sprite bitmap."""
    if not sprite:
        return (0, 0)
    return (max(len(row) for row in sprite), len(sprite))


# ---------------------------------------------------------------------------
# Pure-Python 8-Bit Chiptune Sound Synthesizer (Temp-File winsound on Windows)
# ---------------------------------------------------------------------------

def _synth_wav_bytes(
    segments: Sequence[Tuple[float, float, float, str]],
    sample_rate: int = 22050,
    volume: float = 0.36,
) -> bytes:
    """Synthesize a crisp retro 8-bit PCM WAV in memory."""
    frames = bytearray()
    phase = 0.0
    noise_rng = random.Random(1337)
    max_amp = int(32767 * max(0.0, min(0.85, volume)))

    for f0, f1, dur, kind in segments:
        n_samples = max(1, int(sample_rate * dur))
        for i in range(n_samples):
            t = i / n_samples
            env = 1.0
            if i < 45:
                env = i / 45.0
            elif t > 0.72:
                env = max(0.0, (1.0 - t) / 0.28)

            if kind == "silence":
                sample = 0.0
            elif kind == "noise":
                sample = noise_rng.uniform(-1.0, 1.0) * env
            else:
                freq = f0 + (f1 - f0) * t
                phase += (2.0 * math.pi * freq) / sample_rate
                if kind == "triangle":
                    norm = (phase / (2.0 * math.pi)) % 1.0
                    sample = (4.0 * abs(norm - 0.5) - 1.0) * env
                else:
                    sample = (1.0 if math.sin(phase) >= 0.0 else -1.0) * env

            val = max(-32767, min(32767, int(sample * max_amp)))
            frames.extend(struct.pack("<h", val))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class RunnerSoundBank:
    """Synthesizes tiny 8-bit WAVs and plays them reliably on Windows via
    winsound.PlaySound(path, SND_FILENAME | SND_ASYNC | SND_NODEFAULT)."""

    def __init__(self):
        self.muted: bool = False
        self._sounds: Dict[str, bytes] = {
            "jump": _synth_wav_bytes(
                [(350.0, 740.0, 0.080, "square")],
                volume=0.35,
            ),
            "start": _synth_wav_bytes(
                [(440.0, 440.0, 0.050, "square"), (660.0, 660.0, 0.075, "square")],
                volume=0.32,
            ),
            "milestone": _synth_wav_bytes(
                [
                    (880.0, 880.0, 0.065, "square"),
                    (0.0, 0.0, 0.025, "silence"),
                    (1318.5, 1318.5, 0.120, "square"),
                ],
                volume=0.36,
            ),
            "pun": _synth_wav_bytes(
                [
                    (587.3, 587.3, 0.045, "triangle"),
                    (880.0, 1046.5, 0.070, "triangle"),
                ],
                volume=0.34,
            ),
            "hit": _synth_wav_bytes(
                [
                    (250.0, 145.0, 0.075, "square"),
                    (135.0, 68.0, 0.125, "noise"),
                ],
                volume=0.40,
            ),
        }
        self._wav_paths: Dict[str, str] = {}
        self._materialize_temp_wavs()

    def _materialize_temp_wavs(self) -> None:
        try:
            sfx_dir = os.path.join(tempfile.gettempdir(), "brassfork_sfx_v2")
            os.makedirs(sfx_dir, exist_ok=True)
            for name, data in self._sounds.items():
                p = os.path.join(sfx_dir, f"{name}.wav")
                if not os.path.isfile(p) or os.path.getsize(p) != len(data):
                    with open(p, "wb") as fh:
                        fh.write(data)
                self._wav_paths[name] = p
        except OSError:
            self._wav_paths = {}

    def get_wav(self, name: str) -> Optional[bytes]:
        return self._sounds.get(name)

    def get_wav_path(self, name: str) -> Optional[str]:
        return self._wav_paths.get(name)

    def play(self, name: str) -> None:
        if self.muted or sys.platform != "win32":
            return
        path = self._wav_paths.get(name)
        if not path or not os.path.isfile(path):
            self._materialize_temp_wavs()
            path = self._wav_paths.get(name)
        if not path:
            return
        try:
            import winsound
            winsound.PlaySound(
                path,
                winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
            )
        except Exception:
            pass


@dataclass
class RunnerObstacle:
    kind: str
    x: float
    y_from_ground: float
    width: int
    height: int
    frames: Tuple[Tuple[str, ...], ...]
    is_aerial: bool = False
    anim_phase: float = 0.0
    cleared: bool = False

    def current_sprite(self) -> Tuple[str, ...]:
        if len(self.frames) <= 1:
            return self.frames[0]
        idx = int(self.anim_phase) % len(self.frames)
        return self.frames[idx]


@dataclass
class Snowflake:
    x: float
    y: float
    vx: float
    vy: float
    size: int = 1


@dataclass
class ParallaxCloud:
    x: float
    y: float
    speed_factor: float
    sprite: Tuple[str, ...]


@dataclass
class SkyStar:
    x: float
    y: float
    phase: float


@dataclass
class FloatingPun:
    text: str
    x: float
    y_from_ground: float
    ttl: float = 1.15
    max_ttl: float = 1.15


class TelemetryRunnerEngine:
    """Pure-Python secret endless runner engine with system-clock seasonal mode.

    States:
      - ``dormant``: Normal telemetry flatline (invisible until an arrow key is pressed).
      - ``playing``: Active run.
      - ``game_over``: Collision occurred; pressing any arrow key or clicking restarts.
    """

    GRAVITY = 440.0
    FAST_FALL_GRAVITY = 1150.0
    JUMP_VELOCITY = 158.0
    BASE_SPEED = 84.0
    MAX_SPEED = 245.0
    SPEED_ACCEL = 4.8
    MILESTONE_SPEED_BOOST = 6.0
    OBSTACLE_CLEAR_BONUS = 10
    MOVE_SPEED_X = 72.0
    MIN_X = 12.0
    GROUND_MARGIN_BOTTOM = 6.0

    def __init__(
        self,
        rng: Optional[random.Random] = None,
        sound_bank: Optional[RunnerSoundBank] = None,
        now_fn: Optional[Callable[[], datetime.date]] = None,
    ):
        self._rng = rng or random.Random()
        self.sounds = sound_bank if sound_bank is not None else RunnerSoundBank()
        self._now_fn = now_fn or datetime.date.today
        self.season: str = "christmas" if is_christmas_season(self._now_fn()) else "classic"
        self.state: str = "dormant"
        self.logical_w: float = 220.0
        self.logical_h: float = 52.0

        # Player state
        self.knight_x: float = 22.0
        self.knight_y: float = 0.0
        self.knight_vy: float = 0.0
        self.is_ducking: bool = False
        self.move_left_held: bool = False
        self.move_right_held: bool = False
        self.jump_buffer_timer: float = 0.0
        self.coyote_timer: float = 0.0
        self.run_anim_timer: float = 0.0

        # World & score state
        self.speed: float = self.BASE_SPEED
        self.distance: float = 0.0
        self.bonus_points: int = 0
        self.obstacles_cleared: int = 0
        self.score: int = 0
        self.high_score: int = 0
        self.milestone_flash_timer: float = 0.0
        self._last_milestone: int = 0
        self.ground_scroll: float = 0.0
        self.obstacles: List[RunnerObstacle] = []
        self._spawn_cooldown: float = 0.85
        self.snowflakes: List[Snowflake] = []
        self.clouds: List[ParallaxCloud] = []
        self.stars: List[SkyStar] = []
        self._game_over_lockout: float = 0.0
        self.last_events: List[str] = []

        # Spaced-out silly pun callouts
        self.active_pun: Optional[FloatingPun] = None
        self._pun_cooldown_sec: float = 0.0
        self._clears_until_next_pun: int = 2
        self._last_pun_text: str = ""

    @property
    def is_christmas(self) -> bool:
        return self.season == "christmas"

    @property
    def is_active(self) -> bool:
        return self.state in ("playing", "game_over")

    @property
    def needs_tick(self) -> bool:
        return self.state in ("playing", "game_over")

    def refresh_season(self) -> str:
        new_season = "christmas" if is_christmas_season(self._now_fn()) else "classic"
        if new_season != self.season:
            self.season = new_season
            self._seed_ambient()
        return self.season

    def _emit_sound(self, event_name: str) -> None:
        self.last_events.append(event_name)
        if len(self.last_events) > 20:
            self.last_events = self.last_events[-20:]
        self.sounds.play(event_name)

    def toggle_mute(self) -> bool:
        self.sounds.muted = not self.sounds.muted
        return self.sounds.muted

    def set_viewport(self, width_px: int, height_px: int) -> int:
        h = max(32, int(height_px))
        w = max(80, int(width_px))
        scale = max(1, min(4, h // 50))
        self.logical_w = max(120.0, w / scale)
        self.logical_h = max(44.0, h / scale)
        max_x = max(self.MIN_X + 10.0, self.logical_w * 0.42)
        self.knight_x = max(self.MIN_X, min(self.knight_x, max_x))
        if self.is_christmas and not self.snowflakes:
            self._seed_ambient()
        elif not self.is_christmas and not self.clouds:
            self._seed_ambient()
        return scale

    def _seed_ambient(self) -> None:
        self.snowflakes.clear()
        self.clouds.clear()
        self.stars.clear()
        max_sky_y = max(12.0, self.logical_h - self.GROUND_MARGIN_BOTTOM - 16.0)
        if self.is_christmas:
            count = max(10, min(28, int(self.logical_w / 14)))
            for _ in range(count):
                self.snowflakes.append(
                    Snowflake(
                        x=self._rng.uniform(0.0, self.logical_w),
                        y=self._rng.uniform(0.0, max(10.0, self.logical_h - self.GROUND_MARGIN_BOTTOM)),
                        vx=-self._rng.uniform(8.0, 22.0),
                        vy=self._rng.uniform(6.0, 15.0),
                        size=1,
                    )
                )
        else:
            cloud_count = max(3, min(7, int(self.logical_w / 55)))
            for i in range(cloud_count):
                sp = BG_CLOUD_1 if (i % 2 == 0) else BG_CLOUD_2
                self.clouds.append(
                    ParallaxCloud(
                        x=self._rng.uniform(0.0, self.logical_w),
                        y=self._rng.uniform(4.0, max(10.0, max_sky_y * 0.65)),
                        speed_factor=self._rng.uniform(0.12, 0.24),
                        sprite=sp,
                    )
                )
            star_count = max(6, min(16, int(self.logical_w / 22)))
            for _ in range(star_count):
                self.stars.append(
                    SkyStar(
                        x=self._rng.uniform(4.0, self.logical_w - 4.0),
                        y=self._rng.uniform(2.0, max(10.0, max_sky_y * 0.85)),
                        phase=self._rng.uniform(0.0, 6.28),
                    )
                )

    def disarm(self) -> None:
        """Exit cleanly back to normal telemetry graph (preserves high score)."""
        self.state = "dormant"
        self.is_ducking = False
        self.move_left_held = False
        self.move_right_held = False
        self.obstacles.clear()
        self.active_pun = None

    def start_run(self, initial_action: Optional[str] = None) -> None:
        """Start (or restart) an active run immediately."""
        self.refresh_season()
        self.state = "playing"
        self.knight_x = 22.0
        self.knight_y = 0.0
        self.knight_vy = 0.0
        self.is_ducking = False
        self.jump_buffer_timer = 0.0
        self.coyote_timer = 0.08
        self.run_anim_timer = 0.0
        self.speed = self.BASE_SPEED
        self.distance = 0.0
        self.bonus_points = 0
        self.obstacles_cleared = 0
        self.score = 0
        self._last_milestone = 0
        self.milestone_flash_timer = 0.0
        self.obstacles.clear()
        self._spawn_cooldown = 0.72
        self._game_over_lockout = 0.0
        self.active_pun = None
        self._pun_cooldown_sec = 0.0
        self._clears_until_next_pun = self._rng.randint(2, 4)
        self._seed_ambient()

        if initial_action == "up":
            self._trigger_jump()
        else:
            self._emit_sound("start")
            if initial_action == "down":
                self.is_ducking = True
            elif initial_action == "left":
                self.move_left_held = True
            elif initial_action == "right":
                self.move_right_held = True

    def _trigger_jump(self) -> None:
        if self.knight_y <= 0.5 or self.coyote_timer > 0.0:
            self.knight_vy = self.JUMP_VELOCITY
            self.knight_y = max(self.knight_y, 0.1)
            self.coyote_timer = 0.0
            self.jump_buffer_timer = 0.0
            self.is_ducking = False
            self._emit_sound("jump")
        else:
            self.jump_buffer_timer = 0.12

    def handle_arrow_press(self, direction: str) -> bool:
        if direction not in ("up", "down", "left", "right"):
            return False

        if self.state == "dormant":
            self.start_run(initial_action=direction)
            return True

        if self.state == "game_over":
            if self._game_over_lockout <= 0.0:
                self.start_run(initial_action=direction)
            return True

        if direction == "up":
            self._trigger_jump()
        elif direction == "down":
            self.is_ducking = True
            if self.knight_y > 0.0 and self.knight_vy > -95.0:
                self.knight_vy = -125.0
        elif direction == "left":
            self.move_left_held = True
        elif direction == "right":
            self.move_right_held = True
        return True

    def handle_arrow_release(self, direction: str) -> None:
        if direction == "down":
            self.is_ducking = False
        elif direction == "left":
            self.move_left_held = False
        elif direction == "right":
            self.move_right_held = False
        elif direction == "up":
            if self.knight_vy > 78.0:
                self.knight_vy *= 0.62

    def knight_sprite(self) -> Tuple[str, ...]:
        if self.is_christmas:
            if self.state == "game_over":
                return SNOWMAN_HIT
            if self.state == "dormant":
                return SNOWMAN_IDLE
            if self.knight_y > 0.5:
                return SNOWMAN_JUMP
            if self.is_ducking:
                return SNOWMAN_DUCK_1 if (int(self.run_anim_timer * 10.0) % 2 == 0) else SNOWMAN_DUCK_2
            return SNOWMAN_RUN_1 if (int(self.run_anim_timer * 10.0) % 2 == 0) else SNOWMAN_RUN_2

        # Classic (non-December): Medieval Knight with Brass Fork
        if self.state == "game_over":
            return KNIGHT_HIT
        if self.state == "dormant":
            return KNIGHT_IDLE
        if self.knight_y > 0.5:
            return KNIGHT_JUMP
        if self.is_ducking:
            return KNIGHT_DUCK_1 if (int(self.run_anim_timer * 10.0) % 2 == 0) else KNIGHT_DUCK_2
        return KNIGHT_RUN_1 if (int(self.run_anim_timer * 10.0) % 2 == 0) else KNIGHT_RUN_2

    def knight_hitbox(self) -> Tuple[float, float, float, float]:
        """Forgiving AABB hitbox (excludes fork prongs)."""
        if self.is_ducking and self.knight_y <= 0.5:
            return (
                self.knight_x + 2.0,
                self.knight_y,
                self.knight_x + 12.0,
                self.knight_y + 9.0,
            )
        return (
            self.knight_x + 3.0,
            self.knight_y + 1.0,
            self.knight_x + 11.0,
            self.knight_y + 17.0,
        )

    def _spawn_obstacle(self) -> None:
        ground_pool = CHRISTMAS_GROUND_OBSTACLES if self.is_christmas else CLASSIC_GROUND_OBSTACLES
        aerial_pool = CHRISTMAS_AERIAL_OBSTACLES if self.is_christmas else CLASSIC_AERIAL_OBSTACLES

        allow_aerial = self.score >= 25
        if allow_aerial and self._rng.random() < 0.28:
            kind, frames = self._rng.choice(aerial_pool)
            w, h = sprite_size(frames[0])
            y_above_ground = 12.0 if self._rng.random() < 0.72 else 3.0
            self.obstacles.append(
                RunnerObstacle(
                    kind=kind,
                    x=self.logical_w + 6.0,
                    y_from_ground=y_above_ground,
                    width=w,
                    height=h,
                    frames=frames,
                    is_aerial=True,
                )
            )
        else:
            kind, frames = self._rng.choice(ground_pool)
            w, h = sprite_size(frames[0])
            self.obstacles.append(
                RunnerObstacle(
                    kind=kind,
                    x=self.logical_w + 6.0,
                    y_from_ground=0.0,
                    width=w,
                    height=h,
                    frames=frames,
                    is_aerial=False,
                )
            )

        speed_ratio = (self.speed - self.BASE_SPEED) / max(1.0, self.MAX_SPEED - self.BASE_SPEED)
        min_gap_sec = max(0.46, 0.98 - 0.44 * speed_ratio)
        max_gap_sec = max(0.85, 1.62 - 0.62 * speed_ratio)
        self._spawn_cooldown = self._rng.uniform(min_gap_sec, max_gap_sec)

    def _maybe_trigger_pun(self) -> None:
        if self._pun_cooldown_sec > 0.0:
            return
        self._clears_until_next_pun -= 1
        if self._clears_until_next_pun > 0:
            return
        pool = CHRISTMAS_PUNS if self.is_christmas else CLASSIC_PUNS
        choices = [p for p in pool if p != self._last_pun_text] or list(pool)
        pun_text = self._rng.choice(choices)
        self._last_pun_text = pun_text
        self.active_pun = FloatingPun(
            text=pun_text,
            x=self.knight_x + 6.0,
            y_from_ground=min(self.logical_h - 14.0, self.knight_y + 22.0),
            ttl=1.20,
            max_ttl=1.20,
        )
        self._pun_cooldown_sec = 4.5
        self._clears_until_next_pun = self._rng.randint(3, 6)
        self._emit_sound("pun")

    def _check_collisions(self) -> bool:
        kx1, ky1, kx2, ky2 = self.knight_hitbox()
        for obs in self.obstacles:
            pad_x = 2.0
            pad_y = 2.0
            ox1 = obs.x + pad_x
            ox2 = obs.x + obs.width - pad_x
            oy1 = obs.y_from_ground + (1.0 if obs.is_aerial else 0.0)
            oy2 = obs.y_from_ground + obs.height - pad_y
            if kx1 < ox2 and kx2 > ox1 and ky1 < oy2 and ky2 > oy1:
                return True
        return False

    def step(self, dt: float) -> None:
        dt = max(0.0, min(0.05, float(dt)))
        if self.state == "game_over":
            if self._game_over_lockout > 0.0:
                self._game_over_lockout = max(0.0, self._game_over_lockout - dt)
            self._step_ambient(dt * 0.35)
            return

        if self.state != "playing":
            return

        self.speed = min(self.MAX_SPEED, self.speed + self.SPEED_ACCEL * dt)
        dx = self.speed * dt
        self.distance += dx
        self.ground_scroll = (self.ground_scroll + dx) % 24.0
        self.run_anim_timer += dt * (self.speed / self.BASE_SPEED)

        if self._pun_cooldown_sec > 0.0:
            self._pun_cooldown_sec = max(0.0, self._pun_cooldown_sec - dt)
        if self.active_pun is not None:
            self.active_pun.ttl -= dt
            self.active_pun.y_from_ground += 7.0 * dt
            if self.active_pun.ttl <= 0.0:
                self.active_pun = None

        max_x = max(self.MIN_X + 10.0, self.logical_w * 0.42)
        if self.move_left_held and not self.move_right_held:
            self.knight_x = max(self.MIN_X, self.knight_x - self.MOVE_SPEED_X * dt)
        elif self.move_right_held and not self.move_left_held:
            self.knight_x = min(max_x, self.knight_x + self.MOVE_SPEED_X * dt)

        if self.knight_y > 0.0 or self.knight_vy > 0.0:
            grav = self.FAST_FALL_GRAVITY if self.is_ducking else self.GRAVITY
            self.knight_vy -= grav * dt
            self.knight_y += self.knight_vy * dt
            if self.knight_y <= 0.0:
                self.knight_y = 0.0
                self.knight_vy = 0.0
                self.coyote_timer = 0.08
                if self.jump_buffer_timer > 0.0:
                    self._trigger_jump()
        else:
            self.coyote_timer = 0.08

        if self.jump_buffer_timer > 0.0:
            self.jump_buffer_timer = max(0.0, self.jump_buffer_timer - dt)

        for obs in self.obstacles:
            obs.x -= dx * (1.12 if obs.is_aerial else 1.0)
            if obs.is_aerial:
                obs.anim_phase += dt * 7.5
            if not obs.cleared and (obs.x + obs.width) < (self.knight_x + 2.0):
                obs.cleared = True
                self.obstacles_cleared += 1
                self.bonus_points += self.OBSTACLE_CLEAR_BONUS
                self._maybe_trigger_pun()

        self.obstacles = [o for o in self.obstacles if (o.x + o.width) > -10.0]

        new_score = int(self.distance / 10.0) + self.bonus_points
        if new_score > self.score:
            self.score = new_score
            if self.score > self.high_score:
                self.high_score = self.score
            milestone = self.score // 100
            if milestone > self._last_milestone and self.score >= 100:
                self._last_milestone = milestone
                self.milestone_flash_timer = 0.85
                self.speed = min(self.MAX_SPEED, self.speed + self.MILESTONE_SPEED_BOOST)
                self._emit_sound("milestone")

        if self.milestone_flash_timer > 0.0:
            self.milestone_flash_timer = max(0.0, self.milestone_flash_timer - dt)

        self._spawn_cooldown -= dt
        if self._spawn_cooldown <= 0.0:
            self._spawn_obstacle()

        self._step_ambient(dt)

        if self._check_collisions():
            self.state = "game_over"
            self.move_left_held = False
            self.move_right_held = False
            self._game_over_lockout = 0.28
            self._emit_sound("hit")

    def _step_ambient(self, dt: float) -> None:
        if self.is_christmas:
            max_y = max(12.0, self.logical_h - self.GROUND_MARGIN_BOTTOM)
            for fl in self.snowflakes:
                fl.x += (fl.vx - self.speed * 0.22) * dt
                fl.y += fl.vy * dt
                if fl.x < -2.0:
                    fl.x = self.logical_w + self._rng.uniform(0.0, 12.0)
                if fl.y > max_y:
                    fl.y = -1.0
                    fl.x = self._rng.uniform(0.0, self.logical_w)
        else:
            max_sky_y = max(12.0, self.logical_h - self.GROUND_MARGIN_BOTTOM - 16.0)
            for cl in self.clouds:
                cl.x -= (self.speed * cl.speed_factor) * dt
                cw, _ = sprite_size(cl.sprite)
                if cl.x + cw < -4.0:
                    cl.x = self.logical_w + self._rng.uniform(6.0, 28.0)
                    cl.y = self._rng.uniform(4.0, max(10.0, max_sky_y * 0.65))
            for st in self.stars:
                st.x -= (self.speed * 0.05) * dt
                st.phase += dt * 3.2
                if st.x < -2.0:
                    st.x = self.logical_w + self._rng.uniform(2.0, 10.0)


# ---------------------------------------------------------------------------
# Lightweight QPainter Renderer (Monochrome + Gleaming Brass Fork)
# ---------------------------------------------------------------------------

def paint_telemetry_runner(painter, rect, engine: TelemetryRunnerEngine, is_dark: bool) -> None:
    """Render the seasonal pixel-art runner onto an existing QPainter."""
    from PyQt6.QtCore import Qt, QRectF
    from PyQt6.QtGui import QColor, QFont, QPen

    w = rect.width()
    h = rect.height()
    if w <= 0 or h <= 0:
        return

    scale = engine.set_viewport(w, h)
    primary = QColor(235, 240, 246) if is_dark else QColor(36, 41, 47)
    secondary = QColor(148, 158, 170) if is_dark else QColor(110, 119, 129)
    subtle = QColor(235, 240, 246, 72) if is_dark else QColor(36, 41, 47, 68)
    cloud_ink = QColor(235, 240, 246, 46) if is_dark else QColor(36, 41, 47, 42)
    brass_bright = QColor(226, 180, 90) if is_dark else QColor(184, 134, 11)
    brass_dark = QColor(174, 128, 46) if is_dark else QColor(133, 94, 20)

    palette_map = {
        "#": primary,
        "+": secondary,
        "B": brass_bright,
        "b": brass_dark,
    }

    ground_y = int(h - max(5, int(engine.GROUND_MARGIN_BOTTOM * scale)))

    painter.save()
    painter.setRenderHint(painter.RenderHint.Antialiasing, False)

    def _draw_sprite(sprite: Sequence[str], lx: float, bottom_y_px: int, override_color=None):
        sw, sh = sprite_size(sprite)
        base_x = int(round(lx * scale))
        top_y = bottom_y_px - sh * scale
        for r_idx, row in enumerate(sprite):
            py = top_y + r_idx * scale
            if py + scale < 0 or py > h:
                continue
            for c_idx, ch in enumerate(row):
                if ch == ".":
                    continue
                col = override_color if override_color is not None else palette_map.get(ch)
                if col is None:
                    continue
                px = base_x + c_idx * scale
                if px + scale < 0 or px > w:
                    continue
                painter.fillRect(px, py, scale, scale, col)

    # 1. Seasonal ambient sky effect (Snow in December; Parallax Clouds + Stars otherwise)
    if engine.is_christmas:
        for fl in engine.snowflakes:
            sx = int(round(fl.x * scale))
            sy = int(round(fl.y * scale))
            if 1 <= sx < w - 1 and 1 <= sy < ground_y - 1:
                painter.fillRect(sx, sy, scale, scale, subtle)
    else:
        for st in engine.stars:
            if math.sin(st.phase) > -0.2:
                sx = int(round(st.x * scale))
                sy = int(round(st.y * scale))
                if 1 <= sx < w - 1 and 1 <= sy < ground_y - 10:
                    painter.fillRect(sx, sy, scale, scale, subtle)
        for cl in engine.clouds:
            _, ch = sprite_size(cl.sprite)
            _draw_sprite(cl.sprite, cl.x, int(round((cl.y + ch) * scale)), override_color=cloud_ink)

    # 2. Flatline ground + scrolling terrain ticks
    painter.fillRect(2, ground_y, max(0, w - 4), max(1, scale // 2), secondary)
    offset = int(round(engine.ground_scroll * scale))
    stride = 24 * scale
    x_pos = -offset
    while x_pos < w:
        px1 = x_pos + 4 * scale
        px2 = x_pos + 14 * scale
        if 2 <= px1 < w - 4:
            painter.fillRect(px1, ground_y + scale, 2 * scale, max(1, scale // 2), subtle)
        if 2 <= px2 < w - 4:
            painter.fillRect(px2, ground_y + max(1, scale // 2) * 2, scale, max(1, scale // 2), subtle)
        x_pos += stride

    # 3. Obstacles
    for obs in engine.obstacles:
        obs_bottom_y = ground_y - int(round(obs.y_from_ground * scale))
        _draw_sprite(obs.current_sprite(), obs.x, obs_bottom_y)

    # 4. Player (Snowman in December, Knight in all other months — always with Brass Fork)
    player_bottom_y = ground_y - int(round(engine.knight_y * scale))
    _draw_sprite(engine.knight_sprite(), engine.knight_x, player_bottom_y)

    # 5. Floating silly pun callout (brass-tinted!)
    if engine.active_pun is not None and engine.state == "playing":
        pun = engine.active_pun
        alpha = max(0, min(255, int(round(255 * min(1.0, pun.ttl / (pun.max_ttl * 0.45))))))
        pun_font = QFont("Consolas")
        pun_font.setPixelSize(max(9, min(12, 8 + scale)))
        pun_font.setBold(True)
        painter.setFont(pun_font)
        pun_col = QColor(brass_bright.red(), brass_bright.green(), brass_bright.blue(), alpha)
        painter.setPen(QPen(pun_col))
        px_x = max(6, min(w - 130, int(round(pun.x * scale))))
        px_y = max(3, min(ground_y - 16, ground_y - int(round(pun.y_from_ground * scale))))
        painter.drawText(
            QRectF(px_x, px_y, max(120, w - px_x - 6), 16),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            pun.text,
        )

    # 6. Monochrome pixel HUD
    hud_font = QFont("Consolas")
    hud_font.setPixelSize(max(10, min(13, 8 + scale * 2)))
    hud_font.setBold(True)
    painter.setFont(hud_font)

    if engine.state in ("playing", "game_over"):
        show_score = True
        if engine.milestone_flash_timer > 0.0:
            show_score = (int(engine.milestone_flash_timer * 10) % 2) == 0
        if show_score:
            mute_tag = " [MUTE]" if engine.sounds.muted else ""
            score_text = (
                f"HI {engine.high_score:05d}  {engine.score:05d}{mute_tag}"
                if engine.high_score > 0
                else f"{engine.score:05d}{mute_tag}"
            )
            painter.setPen(QPen(primary))
            painter.drawText(
                QRectF(6, 3, w - 12, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                score_text,
            )

    if engine.state == "game_over":
        painter.setPen(QPen(primary))
        painter.drawText(
            QRectF(0, max(12, h // 2 - 14), w, 16),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            "GAME OVER",
        )
        sub_font = QFont("Consolas")
        sub_font.setPixelSize(max(9, min(11, 7 + scale)))
        painter.setFont(sub_font)
        painter.setPen(QPen(secondary))
        painter.drawText(
            QRectF(0, max(26, h // 2 + 1), w, 14),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            "↑ ↓ ← → RETRY  ·  M MUTE  ·  ESC EXIT",
        )

    painter.restore()
