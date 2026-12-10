"""Shared test fixture: a tiny world in a temporary folder with tiny generated PNGs. Never the real art, never the image service."""
import json, sys
from pathlib import Path

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

ART = {
    "locations": {
        "style": "a test background style.",
        "variants": {"day": {"segments": ["Morning", "Afternoon"], "lighting": "bright daylight"},
                     "night": {"segments": ["Evening"], "lighting": "night lighting"}},
        "menu_location": "castle",
        "entries": {"castle": {"name": "The castle", "description": "A stone castle on a hill."},
                    "garden": {"name": "The garden", "description": "A walled garden."}},
    },
    "characters": {},
}
SEGMENTS = ["Morning", "Afternoon", "Evening"]
CONFIG = {"segments": SEGMENTS, "cards": {"Aa.png": {"as": "character", "id": "aa", "name": "Aa"},
                    "Bb.png": {"as": "character", "id": "bb", "name": "Bb"},
                    "Cc.png": {"as": "character", "id": "cc", "name": "Cc"},
                    "Fold.png": {"as": "fold", "into": "setting"}},
          "games": {"g": {"worldName": "Test World"}}}
EXPRESSIONS = ["neutral", "happy", "sad"]


def png(path: Path, size=(8, 6), colour=(10, 20, 30)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)


def make_world(root: Path, name="w", with_locations=True) -> Path:
    """<root>/worlds/<name> with config.json, art.json and (with locations) every background and prompt record."""
    wdir = root / "worlds" / name
    wdir.mkdir(parents=True)
    art = json.loads(json.dumps(ART))
    if not with_locations:
        del art["locations"]
    (wdir / "art.json").write_text(json.dumps(art), encoding="utf-8")
    (wdir / "config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    if with_locations:
        for slug in ART["locations"]["entries"]:
            for variant in ART["locations"]["variants"]:
                png(wdir / "art" / "locations" / f"{slug}_{variant}.png", (24, 16))
                (wdir / "art" / "locations" / f"{slug}_{variant}.prompt.txt").write_text("p", encoding="utf-8")
        png(wdir / "art" / "locations" / "menu_thumbnail.png", (32, 21))
    return wdir


def make_character(wdir: Path, cid: str, name: str, sprites=True, color="c") -> dict:
    sets = []
    if sprites:
        exprs = {}
        for e in EXPRESSIONS:
            rel = f"art/{'neutrals' if e == 'neutral' else 'expressions'}/{cid}/{cid}_{e}.png"
            png(wdir / rel)
            exprs[e] = rel
        sets = [{"name": "default", "description": "", "expressions": exprs, "appearance": "", "baseImage": exprs["neutral"]}]
    return {"name": name, "lastName": "", "type": "main", "role": "r", "availableFromDay": 1, "appearance": "",
            "baseProfile": "p", "spriteSets": sets, "image": "", "color": color}


def clean_world_json() -> dict:
    """A world file that passes every script check: 14-day seasons, the three declared segments, mid-tone unique colours,
    no genre lines or working-document wording, and only names the cast and the lore hold."""
    pool = {seg: ["clear"] for seg in SEGMENTS}
    return {
        "worldName": "Test World", "worldId": "test_world", "genre": "Fantasy [Genre: only here] drama",
        "settingSummary": "Test World is a kingdom where Aa and Bb live beside the castle.",
        "characters": [
            {"name": "Aa", "lastName": "", "type": "main", "color": "text-red-300", "baseProfile": "Aa guards the castle.",
             "appearance": "a tall woman", "spriteSets": []},
            {"name": "Bb", "lastName": "Cole", "type": "side", "color": "text-blue-400", "baseProfile": "Bb Cole sells bread.",
             "appearance": "a short man", "spriteSets": []}],
        "loreEntries": [{"id": "lore_castle", "keywords": ["Castle"], "content": "The castle stands on a hill.",
                         "availableFromDay": 1, "enabled": True}],
        "calendarConfig": {"seasons": ["Spring", "Summer", "Autumn", "Winter"], "daysPerSeason": 14,
                           "daySegments": list(SEGMENTS), "weatherPools": {s: dict(pool) for s in ("Spring", "Summer", "Autumn", "Winter")}},
        "eventCalendarSummary": "A market opens on day three.",
        "storyTriggers": [{"id": "evt_market", "name": "The market", "triggerOnDay": 3,
                           "promptInjection": "The market opens in the square.", "recurring": False, "recurrence": "once",
                           "playerBlurb": "The market opens in the square.", "kind": "world"}],
        "artStyle": {"background": {"time_contexts": {seg.lower().replace(" ", "_"): "light" for seg in SEGMENTS}}},
        "locations": {seg: [] for seg in SEGMENTS},
    }


def with_coupled_fields(world: dict, segments=SEGMENTS) -> dict:
    """Give a draft the segment-keyed structures the calendar check requires: a weather pool per season and a time context per segment."""
    pool = {seg: ["clear"] for seg in segments}
    cal = world["calendarConfig"]
    cal["weatherPools"] = {s: dict(pool) for s in cal["seasons"]}
    world.setdefault("artStyle", {}).setdefault("background", {})["time_contexts"] = {seg.lower().replace(" ", "_"): "light" for seg in segments}
    if not world.get("locations"):
        world["locations"] = {seg: [] for seg in segments}
    return world


def calendar_config() -> dict:
    return {"seasons": ["Spring", "Summer", "Autumn", "Winter"], "daysPerSeason": 14, "daySegments": list(SEGMENTS)}


def plant_model_report(game_dir: Path, message="NO FINDINGS", name="20260101T000000Z-model.txt") -> Path:
    """A model-read report for the digest of the world file now in game_dir (what a runner's reply would produce)."""
    import hashlib
    digest = hashlib.sha256((game_dir / "world.json").read_bytes()).hexdigest()
    path = game_dir / "audit" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("world-file-sha256: " + digest + "\nfile: test\nrole: auditor\n\n" + message + "\n", encoding="utf-8")
    return path
