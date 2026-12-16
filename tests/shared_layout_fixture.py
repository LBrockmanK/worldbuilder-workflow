"""A sprite folder in the shared sprite tool's layout, written as files by the tests themselves (Quick Worlds move, Part 5).

The records have the shapes the shared tool writes (world.json, one character record, a set's manifest.json and provenance.json,
with the normalisation records inside the provenance entries). The pictures are tiny PNGs, one distinct picture per file, and
every recorded hash is the hash of the file's bytes. No drawing code, no shared-tool import: the plugin's reader is tested
against records written here, and the shapes follow the shared tool's README (the data layout, the drawn source, the kept-neutral
maps and the backdrop chest-up picture).

`Sprites(wdir, ...)` holds the records as plain dicts (`world`, `character`, `manifest`, `prov`); `write()` puts them on disk, and a
test changes a record or a picture between `write()` calls (or with `edit_prov` / `edit_manifest`) to break one fact.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image

import fixture

EXPRESSIONS = ("neutral", "happy", "sad")
FINAL = {"head_top_row": 291, "neck_row": 566, "head_size": 275, "feet_row": 1990, "centre_column": 576, "extent": 1700}
OTHER_FINAL = {"head_top_row": 300, "neck_row": 570, "head_size": 270, "feet_row": 1980, "centre_column": 576, "extent": 1690}
BACKDROP = {"top_rgb": [250, 222, 226], "bottom_rgb": [254, 248, 234]}


def digest(final: dict) -> str:
    """The digest an expression's normalisation record keeps of the neutral's final measure (the shared tool's measure_digest)."""
    return hashlib.sha256(json.dumps(final, sort_keys=True).encode("utf-8")).hexdigest()


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Sprites:
    def __init__(self, wdir: Path, cid="aa", exprs=EXPRESSIONS, folder="art", set_name="fullbody", chest="cropped",
                 types=("full", "chest", "thigh", "ankle"), sizes=None, look=fixture.LOOK, scale=None, identity=fixture.IDENTITY):
        """`chest`: which sources of the chest type are locked: "cropped", "drawn", "both" or "backdrop" (cropped, plus the
        backdrop picture made from it). `sizes`: {key: size} the set names (the records of those keys carry it)."""
        self.wdir, self.cid, self.exprs, self.folder, self.set_name = Path(wdir), cid, tuple(exprs), folder, set_name
        self.chest, self.types, self.sizes, self.look = chest, tuple(types), dict(sizes or {}), look
        self.root = self.wdir / folder                                   # the sprite folder (data root ".")
        self.set_dir = self.root / "sprites" / cid / set_name
        self.world = {"schema_version": 2, "name": "Test world", "cast": [cid], "expressions": {"names": list(self.exprs)},
                      "style": {"text": "a test style", "pictures": []}, "sprite_types": list(self.types)}
        self.character = {"schema_version": 2, "id": cid, "name": cid.title(), "identity": identity,
                          "references": [], "sets": {set_name: {"outfit": "a coat", "variants": []}}}
        if scale is not None:
            self.character["scale"] = scale
        if self.sizes:
            self.character["sets"][set_name]["picture_sizes"] = dict(self.sizes)
        if chest in ("backdrop",):
            self.character["backdrop"] = dict(BACKDROP)
        if chest == "drawn":
            self.world["shipped_sources"] = {"chest": "drawn"}
        self._counter = 0
        self.manifest = {"schema_version": 2, "character": cid, "set": set_name, "keys": {}, "crops": {}, "no_crop": {}, "drawn": {}}
        self.prov = {"schema_version": 2, "character": cid, "set": set_name, "status": "locked", "updated_on": "2026-12-08",
                     "production": {}, "drawn": {}}
        self.pictures: dict[str, Path] = {}
        for key in self.exprs:
            self._lock_key(key)
        self.link_expressions()

    # -- names -----------------------------------------------------------------------------------------------------
    def stem(self, key: str) -> str:
        return key.replace("-", "_")

    def file_name(self, key: str, kind: str = "") -> str:
        suffix = f"_{kind}" if kind else ""
        return f"{self.cid}_{self.set_name}_{self.stem(key)}{suffix}.png"

    def rel(self, *parts: str) -> str:
        """A path inside the sprite folder, as the provenance records name it (relative to the data root)."""
        return "/".join(("sprites", self.cid, self.set_name, *parts))

    def roll(self, key: str, label="fb") -> str:
        return f"diagnostics/{self.cid}/{self.set_name}/{self.cid}_{self.set_name}_{self.stem(key)}_candidate_{label}-r1.png"

    def processed(self, key: str, label="fb") -> str:
        return self.roll(key, label)[:-len(".png")] + "_norm.png"

    def record(self, key: str, label="fb") -> str:
        return self.processed(key, label)[:-len(".png")] + ".norm.json"

    # -- pictures ----------------------------------------------------------------------------------------------------
    def picture(self, rel_in_root: str, square: bool = False) -> str:
        """Write a distinct tiny picture at a path of the sprite folder (square for a drawn one); return its hash."""
        self._counter += 1
        path = self.root / rel_in_root
        path.parent.mkdir(parents=True, exist_ok=True)
        width = 4 + self._counter % 7
        Image.new("RGB", (width, width if square else 4 + self._counter // 7),
                  (self._counter * 7 % 256, self._counter * 13 % 256, 90)).save(path)
        self.pictures[rel_in_root] = path
        return sha(path)

    # -- one key ---------------------------------------------------------------------------------------------------
    def _lock_key(self, key: str) -> None:
        neutral = key == "neutral"
        sprite = self.rel(self.file_name(key))
        entry = {"sprite": sprite, "sha256": self.picture(sprite), "pose": "standing", "approved_by": "Kevin",
                 "approved_on": "2026-12-08", "source_roll": self.roll(key), "source_roll_sha256": "a" * 64,
                 "generator": "codex exec $imagegen via sprite.py draw, one generation, 1 attempt", "mode": "fullbody",
                 "route": "codex", "image_model": "not reported by Codex", "attempts": 1,
                 "input_images": ["references/portrait.png"], "input_sha256": ["b" * 64],
                 "prompt": fixture.prompt_record(self.look, fixture.acting_for(key), key),
                 "post_processing": {"processed_file": self.processed(key)}}
        entry["post_processing"]["processed_sha256"] = entry["sha256"]
        norm = {"record_version": 1, "roll": self.roll(key), "sizing": "neutral-factor", "centring": "visible-box",
                "canvas": [1152, 2048], "figure_height": 1700, "floor_row": 1990, "working_width": 1152,
                "head_width_threshold": 140, "mode": "neutral" if neutral else "expression", "scale": 1.25, "resample_scale": 1.25,
                "final": dict(FINAL), "wide_roll": "height"}
        if not neutral and key in self.sizes:
            norm["picture_size"] = self.sizes[key]
        entry["normalisation"] = norm
        crops = {}
        self.manifest["keys"][key] = self.file_name(key)
        for t in ("chest", "thigh", "ankle"):
            if t not in self.types or (t == "chest" and self.chest == "drawn"):
                continue
            name = f"{t}/{self.file_name(key, t)}"
            crops[t] = {"sprite": self.rel(name), "sha256": self.picture(self.rel(name)),
                        "source_file": f"diagnostics/{self.cid}/{self.set_name}/crops/{t}/{self.cid}_{self.set_name}_{self.stem(key)}_norm.png",
                        "approved_by": "Kevin", "approved_on": "2026-12-08"}
            self.manifest["crops"].setdefault(t, {})[key] = name
        entry["crops"] = crops
        if self.chest == "backdrop" and "chest" in crops:
            name = f"chest/backdrop/{self.file_name(key, 'chest')}"
            entry["backdrop"] = {"sprite": self.rel(name), "sha256": self.picture(self.rel(name)),
                                 "source_file": crops["chest"]["sprite"], "source_sha256": crops["chest"]["sha256"],
                                 **json.loads(json.dumps(BACKDROP)), "approved_by": "Kevin", "approved_on": "2026-12-08"}
        self.prov["production"][key] = entry
        if self.chest in ("drawn", "both") and "chest" in self.types:
            name = f"chest/drawn/{self.file_name(key, 'chest')}"
            drawn = {"sprite": self.rel(name), "sha256": self.picture(self.rel(name), square=True), "pose": "", "approved_by": "Kevin",
                     "approved_on": "2026-12-08", "source_roll": self.roll(key, "sq"), "source_roll_sha256": "c" * 64,
                     "mode": "drawn", "route": "codex", "image_model": "not reported by Codex", "attempts": 1,
                     "input_images": [], "input_sha256": [], "prompt": f"$imagegen\nSubject: {key}\n"}
            self.prov["drawn"].setdefault("chest", {})[key] = drawn
            self.manifest["drawn"].setdefault("chest", {})[key] = name

    def link_expressions(self) -> None:
        """Make every expression's records name the locked neutral of its type and source: the full-body normalisation record
        names the neutral's processed record and the digest of its final measure; a drawn expression's inputs name the drawn
        neutral's sprite with its hash."""
        neutral = self.prov["production"].get("neutral")
        for key, entry in self.prov["production"].items():
            if key != "neutral" and neutral:
                entry["normalisation"]["neutral"] = {"record": self.record("neutral"), "digest": digest(neutral["normalisation"]["final"])}
        dn = self.prov["drawn"].get("chest", {}).get("neutral")
        for key, entry in self.prov["drawn"].get("chest", {}).items():
            if key != "neutral" and dn:
                entry["input_images"], entry["input_sha256"] = [dn["sprite"]], [dn["sha256"]]

    # -- the kept-neutral maps ----------------------------------------------------------------------------------------
    def replace_neutral(self, drawn=False, keep=("happy",)) -> dict:
        """Replace the neutral with a new one (a new picture, a new roll and, for the full-body neutral, a new measure); the
        entry it replaces moves into the new entry's `superseded` list, and `keep` expressions (still drawn from the earlier
        neutral) are written into the new neutral's kept map. Returns the earlier entry."""
        block = self.prov["drawn"]["chest"] if drawn else self.prov["production"]
        earlier = json.loads(json.dumps(block["neutral"]))
        new = json.loads(json.dumps(block["neutral"]))
        new["sha256"] = self.picture(new["sprite"], square=drawn)
        new["source_roll"] = new["source_roll"].replace("fb-r1", "b-r1").replace("sq-r1", "b-r1")
        new["decision"] = "Kevin, round 4 question 19"
        if not drawn:
            new["post_processing"] = {"processed_file": self.processed("neutral", "b"), "processed_sha256": new["sha256"]}
            new["normalisation"]["roll"] = new["source_roll"]
            new["normalisation"]["final"] = dict(OTHER_FINAL)
        new["superseded"] = [earlier]
        new["kept_from_earlier_neutral"] = {k: {"source_roll": earlier["source_roll"], "sha256": earlier["sha256"], "position": 0}
                                           for k in keep}
        block["neutral"] = new
        for key in self.exprs:
            if key == "neutral" or key in keep:
                continue                                       # a kept key stays as it was drawn, from the earlier neutral
            if drawn:
                block[key]["input_images"], block[key]["input_sha256"] = [new["sprite"]], [new["sha256"]]
            else:
                block[key]["normalisation"]["neutral"] = {"record": self.record("neutral", "b"), "digest": digest(OTHER_FINAL)}
        return earlier

    # -- writing -----------------------------------------------------------------------------------------------------
    def entries(self, manifest=None) -> dict:
        """The manifest's `entries` block as the shared tool derives it from the keys, crops and drawn blocks."""
        m = manifest or self.manifest
        out = {}
        for key in self.exprs:
            e = {"full": m["keys"].get(key)}
            for t in ("chest", "thigh", "ankle"):
                e[t] = {"cropped": m["crops"].get(t, {}).get(key), "drawn": m["drawn"].get(t, {}).get(key)}
            out[key] = e
        return out

    def write(self) -> "Sprites":
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "world.json").write_text(json.dumps(self.world, indent=2), encoding="utf-8")
        (self.root / "characters").mkdir(exist_ok=True)
        (self.root / "characters" / f"{self.cid}.json").write_text(json.dumps(self.character, indent=2), encoding="utf-8")
        self.set_dir.mkdir(parents=True, exist_ok=True)
        (self.set_dir / "manifest.json").write_text(json.dumps({**self.manifest, "entries": self.entries()}, indent=2), encoding="utf-8")
        (self.set_dir / "provenance.json").write_text(json.dumps(self.prov, indent=2), encoding="utf-8")
        return self

    # -- changing one fact after writing -------------------------------------------------------------------------------
    def edit_prov(self, change) -> None:
        path = self.set_dir / "provenance.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def edit_manifest(self, change, rederive: bool = True) -> None:
        """Change the manifest on disk. By default `entries` is derived again from the changed indexes, as the tool writes it, so the
        change is one fact; `rederive=False` leaves `entries` as it is (damage to the block itself, or a contradiction with it)."""
        path = self.set_dir / "manifest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        if rederive:
            data["entries"] = self.entries(data)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def block(**more) -> dict:
    """The world's config.json block that selects the reader."""
    return {"folder": "art", "sprite_type": "full_body", **more}


def make_world(root: Path, name="w", block_settings=None, with_art_json=False, locations=False, **kw):
    """A world folder (config.json with the layout block, a card entry for `aa`) and its sprite folder, written. Returns
    (world folder, the Sprites that wrote the sprite folder)."""
    wdir = fixture.make_world(root, name=name, with_locations=False)
    (wdir / "art.json").unlink()
    cfg = json.loads((wdir / "config.json").read_text(encoding="utf-8"))
    cfg["sprite_layout"] = block(**{"folder": kw.get("folder", "art"), **(block_settings or {})})
    (wdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    if with_art_json:
        (wdir / "art.json").write_text(json.dumps({"characters": {}}), encoding="utf-8")
    s = Sprites(wdir, **kw).write()
    if locations:
        write_locations(s.root)
    return wdir, s


LOCATIONS = {
    "style": "a test background style.",
    "variants": {"day": {"segments": ["Morning", "Afternoon"], "lighting": "bright daylight"},
                 "night": {"segments": ["Evening"], "lighting": "night lighting"}},
    "menu_location": "castle",
    "entries": {"castle": {"name": "The castle", "description": "A stone castle on a hill."},
                "garden": {"name": "The garden", "description": "A walled garden."}},
}


def write_locations(root: Path, pictures=True) -> None:
    """locations.json in the sprite folder and the pictures, prompts and menu thumbnail `backgrounds` leaves beside them."""
    (root / "locations.json").write_text(json.dumps(LOCATIONS), encoding="utf-8")
    if pictures:
        for slug in LOCATIONS["entries"]:
            for variant in LOCATIONS["variants"]:
                fixture.png(root / "backgrounds" / f"{slug}_{variant}.png", (24, 16))
                (root / "backgrounds" / f"{slug}_{variant}.prompt.txt").write_text("p", encoding="utf-8")
        fixture.png(root / "backgrounds" / "menu_thumbnail.png", (32, 21))
