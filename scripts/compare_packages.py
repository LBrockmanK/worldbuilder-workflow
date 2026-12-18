"""Regression check for the world builder: compare two world builds, or two archives that already exist.

Usage:
  python -I <plugin>/scripts/compare_packages.py checkouts --old <world folder> --new <world folder>
                                                 [--old-plugin <plugin folder>] [--new-plugin <plugin folder>]
                                                 [--game G] [--scratch DIR] [--keep]
  python -I <plugin>/scripts/compare_packages.py archives <old archive> <new archive>
  python -I <plugin>/scripts/compare_packages.py pictures --world <world folder> --game <game>

checkouts: each side is a world folder (art in place; images are not in git) and the plugin checkout whose tools build it
  (default: the plugin this tool runs from). Neither the world folder nor the plugin is written to: for each side the tool
  makes a scratch copy of the world folder under the scratch folder (default: a new folder in the system temp folder; an
  existing --scratch is refused), with the pictures hard-linked rather than copied and the exports folder and every game's
  built files left out, and works only there. For every game of the world (the games named in config.json, or just --game)
  it runs, for each side, that side's plugin
    scripts/build_world.py --world <scratch copy> --game <game>           (writes world.json, source-extract.json, build-report.txt)
    scripts/build_world.py --world <scratch copy> --game <game> --check   (the built files equal a fresh build, and the script audit passes)
  and compares, old against new, the three built files by sha256. A built file that a builder did not write is a difference.
  Under a game whose world file differs it lists each differing JSON path with the old and the new value, each cut to
  120 characters (at most 200 paths; the rest are counted). Prints one line per game and exits 1 when any game differs or
  a step fails. The scratch copies are removed at the end unless --keep is given.
archives: compares two archive files by content: the world file with every asset reference replaced by the sha256 of the
  asset's bytes (an archive gives each asset a fresh random id), the manifest without the export time and the asset ids, and
  every asset's bytes. Same line and listing, same exit status. Neither file is written.
pictures: prints, for one game of a built world (<world folder>/<game>/world.json), one line per picture of the package: the
  picture's address in the package (the address the release command gives it, such as sprites/aa/default--full/happy.png) and the
  sha256 of the bytes the package holds for it, in address order, two spaces between. A packed build converts each picture that is
  not a WebP to a lossy WebP, so those converted bytes are hashed (the release command's own conversion, which needs Pillow; the
  hash depends on Pillow's WebP encoder, so compare lists made with one Pillow); --unconverted hashes the files' own bytes, as a
  build with --unconverted packs them. Two worlds that package the
  same picture names to the same bytes print the same lines, so the diff of two lists shows each picture that was added, dropped,
  reassigned or changed. Nothing is written. A picture the world file names and the folder lacks is a refusal naming it.
The tool builds no archive: the release command is the only builder of the archive format.
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder; the sibling module is found through it
import fullbody_build

REF = re.compile(r"asset://sandboxWorldAssets/([0-9a-fA-F-]+)")
IMAGE_SUFFIXES = {".png", ".webp", ".jpg", ".jpeg", ".sbworld"}
BUILT_FILES = ("world.json", "source-extract.json", "build-report.txt")
CUT = 120           # characters of an old or new value shown in the listing
MAX_LINES = 200     # listed paths per part (world file, manifest)
PLUGIN = Path(__file__).resolve().parent.parent


def games_of(world: Path) -> list[str]:
    config = world / "config.json"
    if not config.is_file():
        raise SystemExit(f"{world} holds no config.json: name a world folder")
    return list(json.loads(config.read_text(encoding="utf-8"))["games"])


def scratch_copy(world: Path, dest: Path) -> Path:
    """A working copy of one world folder: exports and every game's built files left out, images hard-linked."""
    games = set(games_of(world))            # the folders the games build into
    for path in world.rglob("*"):
        rel = path.relative_to(world)
        if rel.parts[0] == "exports" or "__pycache__" in rel.parts or not path.is_file():
            continue
        if len(rel.parts) == 2 and rel.parts[0] in games and rel.parts[1] in BUILT_FILES:
            continue        # a game's built files are never copied: the side's own builder must write them
                            # (an input of the same name elsewhere, e.g. source/world.json, is copied)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() in IMAGE_SUFFIXES:
            try:
                os.link(path, target)
                continue
            except OSError:
                pass  # another volume: copy instead
        shutil.copyfile(path, target)
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def digest_archive(archive: Path) -> dict:
    """{"world": world.json text with ids replaced by content hashes, "manifest": manifest without ids, "assets": sorted
    (kind, mime, sha256) list}."""
    with zipfile.ZipFile(archive) as z:
        manifest = json.loads(z.read("manifest.json"))
        by_id, assets = {}, []
        for e in manifest["bundledAssets"]:
            h = hashlib.sha256(z.read(e["path"])).hexdigest()
            by_id[e["id"]] = h
            assets.append((e["kind"], e["mime"], h))
        world = REF.sub(lambda m: "asset://sha256/" + by_id.get(m.group(1), "UNKNOWN-" + m.group(1)),
                        z.read("world.json").decode("utf-8"))
    stable = {k: v for k, v in manifest.items() if k not in ("exportedAt", "bundledAssets")}
    stable["assetEntries"] = sorted(assets)
    return {"world": world, "manifest": json.dumps(stable, sort_keys=True), "assets": sorted(assets)}


def tool(plugin: Path, scratch: Path, world: Path, game: str, *extra) -> str:
    """Run the plugin's builder on the scratch world folder; -B keeps it from writing bytecode into the plugin."""
    script = plugin / "scripts" / "build_world.py"
    if not script.is_file():
        raise SystemExit(f"{plugin}: no scripts/build_world.py")
    cmd = [sys.executable, "-I", "-B", str(script), "--world", str(world), "--game", game, *extra]
    p = subprocess.run(cmd, cwd=scratch, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise SystemExit(f"{plugin}: build_world.py --game {game} {' '.join(extra)} failed (exit {p.returncode}):\n"
                         f"{(p.stdout + p.stderr)[-800:]}")
    return p.stdout


def build_and_check(plugin: Path, side_dir: Path, world: Path, game: str) -> dict:
    """Build the game, check the build, both inside the scratch copy. Returns {"built": {file: sha256 of the files
    written}, "world_text": the world file's text or None}."""
    out = world / game
    for f in BUILT_FILES:
        (out / f).unlink(missing_ok=True)       # whatever the copy carried must not stand in for a build
    tool(plugin, side_dir, world, game)
    built = {f: hashlib.sha256((out / f).read_bytes()).hexdigest() for f in BUILT_FILES if (out / f).is_file()}
    if len(built) == len(BUILT_FILES):          # a check of a build that did not happen proves nothing
        tool(plugin, side_dir, world, game, "--check")
    world_file = out / "world.json"
    return {"built": built, "world_text": world_file.read_text(encoding="utf-8") if world_file.is_file() else None}


def compare_built(old: dict, new: dict) -> list[str]:
    """built:<file> for each built file whose digest differs or that a side did not write (a file that neither side wrote
    counts too: a build that did not happen proves nothing)."""
    return [f"built:{f}" for f in BUILT_FILES
            if f not in old["built"] or f not in new["built"] or old["built"][f] != new["built"][f]]


def compare_archives(old: dict, new: dict) -> list[str]:
    """The parts of two digest_archive results that differ: world, manifest, assets."""
    return [k for k in ("world", "manifest", "assets") if old[k] != new[k]]


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _short(value) -> str:
    text = _json(value)
    return text if len(text) <= CUT else text[:CUT - 3] + "..."


def _short_pair(old, new) -> tuple[str, str]:
    """_short of both values; two differing strings that would be cut start shortly before their first difference.
    The window is found on the serialized text, which is the text that is cut."""
    if isinstance(old, str) and isinstance(new, str) and old != new:
        so, sn = _json(old), _json(new)
        if max(len(so), len(sn)) > CUT:
            first = next((i for i, (a, b) in enumerate(zip(so, sn)) if a != b), min(len(so), len(sn)))
            start = max(0, first - 20)
            if start:
                return tuple(_cut("..." + t[start:]) for t in (so, sn))
    return _short(old), _short(new)


def _cut(text: str) -> str:
    return text if len(text) <= CUT else text[:CUT - 3] + "..."


def _short_labels_pair(old: list[str], new: list[str]) -> tuple[str, str]:
    """Two label lists as text; when either would be cut, both start at the first differing label plus as many
    preceding labels as still fit in CUT, and a cut falls after the first differing label, never before it."""
    texts = ["[" + ", ".join(x) + "]" for x in (old, new)]
    if max(map(len, texts)) <= CUT:
        return texts[0], texts[1]
    k = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))

    def head(x, s):
        return ("..." if s else "") + "[" + ", ".join(x[s:k + 1])

    s = k
    while s > 0 and all(len(head(x, s - 1)) <= CUT - 3 for x in (old, new)):
        s -= 1
    out = []
    for x in (old, new):
        h = head(x, s)
        full = h + (", " + ", ".join(x[k + 1:]) if x[k + 1:] else "") + "]"
        out.append(full if len(full) <= CUT else full[:max(len(h), CUT - 3)] + "...")
    return out[0], out[1]


def _label(item, i: int) -> str:
    """How a list element is named in a path: its id (or name) when it has one that is text, else its position."""
    if isinstance(item, dict):
        for k in ("id", "name"):
            if isinstance(item.get(k), str) and item[k]:
                return item[k]
    return str(i)


def json_differences(old, new, path: str = "") -> list[str]:
    """Each differing JSON path of two parsed values, as 'path: old -> new' (a missing side shows as <absent>)."""
    out = []
    if isinstance(old, dict) and isinstance(new, dict):
        for k in sorted(set(old) | set(new)):
            sub = f"{path}.{k}" if path else str(k)
            if k not in old:
                out.append(f"{sub}: <absent> -> {_short(new[k])}")
            elif k not in new:
                out.append(f"{sub}: {_short(old[k])} -> <absent>")
            else:
                out += json_differences(old[k], new[k], sub)
    elif isinstance(old, list) and isinstance(new, list):
        names_o, names_n = [_label(x, i) for i, x in enumerate(old)], [_label(x, i) for i, x in enumerate(new)]
        if len(set(names_o)) == len(names_o) and len(set(names_n)) == len(names_n):   # match elements by label
            common_o, common_n = [n for n in names_o if n in set(names_n)], [n for n in names_n if n in set(names_o)]
            if common_o != common_n:
                shown_o, shown_n = _short_labels_pair(common_o, common_n)
                out.append(f"{path or '<root>'}: order changed: {shown_o} -> {shown_n}")
            by_o, by_n = dict(zip(names_o, old)), dict(zip(names_n, new))
            for n in names_o + [n for n in names_n if n not in by_o]:
                sub = f"{path}[{n}]"
                if n not in by_n:
                    out.append(f"{sub}: {_short(by_o[n])} -> <absent>")
                elif n not in by_o:
                    out.append(f"{sub}: <absent> -> {_short(by_n[n])}")
                else:
                    out += json_differences(by_o[n], by_n[n], sub)
        else:
            for i in range(max(len(old), len(new))):
                sub = f"{path}[{i}]"
                if i >= len(old):
                    out.append(f"{sub}: <absent> -> {_short(new[i])}")
                elif i >= len(new):
                    out.append(f"{sub}: {_short(old[i])} -> <absent>")
                else:
                    out += json_differences(old[i], new[i], sub)
    elif old != new or type(old) is not type(new):
        shown_old, shown_new = _short_pair(old, new)
        out.append(f"{path or '<root>'}: {shown_old} -> {shown_new}")
    return out


def difference_listing(old: dict, new: dict) -> list[str]:
    """The listing of the packaged world file and manifest differences between two digest_archive results."""
    lines = []
    for part in ("world", "manifest"):
        if old["package"][part] == new["package"][part]:
            continue
        diffs = json_differences(json.loads(old["package"][part]), json.loads(new["package"][part]))
        lines.append(f"  {part}: {len(diffs)} differing path(s)")
        lines += [f"    {d}" for d in diffs[:MAX_LINES]]
        if len(diffs) > MAX_LINES:
            lines.append(f"    ... {len(diffs) - MAX_LINES} more")
    return lines


def listing_of(parts: dict[str, tuple[str, str]]) -> list[str]:
    """The listing for named (old text, new text) JSON pairs that differ."""
    lines = []
    for part, (old, new) in parts.items():
        if old == new:
            continue
        diffs = json_differences(json.loads(old), json.loads(new))
        lines.append(f"  {part}: {len(diffs)} differing path(s)")
        lines += [f"    {d}" for d in diffs[:MAX_LINES]]
        if len(diffs) > MAX_LINES:
            lines.append(f"    ... {len(diffs) - MAX_LINES} more")
    return lines


def difference_listing(old: dict, new: dict) -> list[str]:
    """The listing of the packaged world file and manifest differences between two {"package": digest_archive(...)} results."""
    return listing_of({part: (old["package"][part], new["package"][part]) for part in ("world", "manifest")})


def run_archives(a) -> int:
    for f in (a.old, a.new):
        if not f.is_file():
            raise SystemExit(f"{f}: no such archive file")
    old, new = digest_archive(a.old), digest_archive(a.new)
    differ = compare_archives(old, new)
    print(f"{a.old.name} vs {a.new.name}: {'SAME' if not differ else 'DIFFERENT: ' + ', '.join(differ)} "
          f"({len(old['assets'])} assets old, {len(new['assets'])} new)", flush=True)
    for line in difference_listing({"package": old}, {"package": new}):
        print(line, flush=True)
    return 1 if differ else 0


def _check_world_shape(world) -> None:
    """The fields the picture list walks, required and checked by name: a damaged world file is a refusal, never a traceback and
    never a shorter list. The builder writes `characters` (each with `spriteSets`, each set with a `name` and `expressions`) and
    `locations` in every world file; an empty list is legal, a missing structure is not."""
    if not isinstance(world, dict):
        raise SystemExit("the world file is not a JSON object")
    for key in ("characters", "locations"):
        if key not in world:
            raise SystemExit(f"the world file has no `{key}`: it is damaged, or it is not a built game's world.json")
    characters = world["characters"]
    if not isinstance(characters, list) or not all(isinstance(c, dict) for c in characters):
        raise SystemExit("the world file's `characters` must be a list of objects")
    for c in characters:
        if "spriteSets" not in c:
            raise SystemExit(f"character {c.get('name')!r}: `spriteSets` is missing")
        sets = c["spriteSets"]
        if not isinstance(sets, list) or not all(isinstance(x, dict) for x in sets):
            raise SystemExit(f"character {c.get('name')!r}: `spriteSets` must be a list of objects")
        for st in sets:
            for key in ("name", "expressions"):
                if key not in st:
                    raise SystemExit(f"character {c.get('name')!r}: a sprite set has no `{key}`")
            if not (isinstance(st["name"], str) and st["name"]):
                raise SystemExit(f"character {c.get('name')!r}: a sprite set has the name {st['name']!r}, not a name")
            if not isinstance(st["expressions"], dict):
                raise SystemExit(f"character {c.get('name')!r}, set {st.get('name')!r}: `expressions` must be an object")
            for e, path in st["expressions"].items():
                if not (isinstance(e, str) and e):
                    raise SystemExit(f"character {c.get('name')!r}, set {st.get('name')!r}: an expression has the name {e!r}, not a name")
                if not isinstance(path, str) or not path:
                    raise SystemExit(f"character {c.get('name')!r}, set {st.get('name')!r}: the picture of {e!r} is {path!r}, not a path")
    locations = world["locations"]
    if not isinstance(locations, dict) or not all(isinstance(v, list) and all(isinstance(x, dict) for x in v) for v in locations.values()):
        raise SystemExit("the world file's `locations` must map each day segment to a list of objects")


def picture_list(world: dict, world_dir: Path, unconverted: bool = False, game: str | None = None) -> list[tuple[str, str]]:
    """[(address in the package, sha256 of the picture's bytes as the package holds them)] for every picture field of a world file,
    in address order. A packed build converts each picture that is not a WebP to a lossy WebP, so by default the hash is of those
    converted bytes (the same conversion the release command makes); `unconverted` lists the source files' bytes, as a build with
    --unconverted packs them. Two fields that give one address the same picture count once; two different pictures at one address
    are refused (by world_release.picture_slots)."""
    _check_world_shape(world)
    import sprite_layout
    view = sprite_layout.checked_view(world_dir, world, game=game)      # a layout world: every picture path comes from the reader's checked records
    if view is not None:
        world = view
    import world_release
    try:
        slots = world_release.picture_slots(world, world_dir)
    except world_release.ReleaseError as e:
        raise SystemExit(f"the world file's pictures cannot be listed: {e}")
    except (TypeError, KeyError, AttributeError, ValueError) as e:
        raise SystemExit(f"the world file is malformed, so its pictures cannot be listed ({type(e).__name__}: {e})")
    out, hashed = {}, {}
    with tempfile.TemporaryDirectory(prefix="picture-list-") as tmp:
        for slot in slots:
            if not (slot.path and slot.path.is_file()):
                raise SystemExit(f"picture {slot.source} (address {slot.address}) is missing from {world_dir}")
            if slot.path not in hashed:
                if unconverted or slot.path.suffix.lower() == ".webp":
                    hashed[slot.path] = world_release.sha256_file(slot.path)
                else:
                    try:
                        dest = Path(tmp) / f"{len(hashed)}.webp"
                        world_release.convert_to_webp(slot.path, dest)
                    except ImportError:
                        raise SystemExit("listing packed bytes needs Pillow (python -m pip install --user Pillow); --unconverted lists the files' own bytes")
                    except Exception as e:         # a picture Pillow cannot read
                        raise SystemExit(f"picture {slot.source} cannot be converted as the release command converts it ({type(e).__name__}: {e})")
                    hashed[slot.path] = world_release.sha256_file(dest)
            out[slot.address] = hashed[slot.path]
    return sorted(out.items())


def run_pictures(a) -> int:
    world_dir = a.world.resolve()
    path = fullbody_build.game_folder(world_dir, a.game) / "world.json"
    import sprite_layout
    layout = sprite_layout.open_world(world_dir)
    if layout is not None and path.parent.resolve() == layout.folder:
        raise SystemExit(f"{path.parent} is the world's sprite folder, not a game: its world.json holds the sprite tool's settings")
    sprite_layout.refuse_game_local(world_dir, path.parent)      # a layout beside the game file is refused
    if not path.is_file():
        raise SystemExit(f"{path} is missing: build the game first (build_world.py --world <world folder> --game {a.game})")
    try:
        world = json.loads(path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError as e:
        raise SystemExit(f"{path} is not valid UTF-8 text ({e})")
    except ValueError as e:
        raise SystemExit(f"{path} is not valid JSON ({e})")
    for address, digest in picture_list(world, world_dir, a.unconverted, game=a.game):
        print(f"{address}  {digest}", flush=True)
    return 0


def run_checkouts(a) -> int:
    world_old, world_new = a.old.resolve(), a.new.resolve()
    games = games_of(world_new)
    for name in games + ([a.game] if a.game else []):
        fullbody_build.check_game_name(name)   # a game name is a folder name in the scratch copy: refuse before anything is made or deleted
    if a.game and a.game not in games:
        raise SystemExit(f"game {a.game!r} is not a game of {world_new} (games: {games})")
    if a.scratch:
        scratch = a.scratch.resolve()        # the builders run in other folders: a relative path would be read again there
        for name, folder in (("old world folder", world_old), ("new world folder", world_new),
                             ("old plugin checkout", a.old_plugin.resolve()), ("new plugin checkout", a.new_plugin.resolve())):
            if scratch == folder or folder in scratch.parents:
                raise SystemExit(f"{scratch} lies inside the {name} {folder}: the scratch folder must be outside every "
                                 f"checkout, which the comparison never writes to")
        try:
            scratch.mkdir(parents=True)
        except FileExistsError:
            raise SystemExit(f"{scratch} exists: the scratch folder must be new")
    else:
        scratch = Path(tempfile.mkdtemp(prefix="compare-checkouts-"))
    bad = 0
    try:
        sides = {}
        for side, world, plugin in (("old", world_old, a.old_plugin), ("new", world_new, a.new_plugin)):
            side_dir = scratch / side
            sides[side] = (plugin.resolve(), side_dir, scratch_copy(world, side_dir / world.name))
        for game in [a.game] if a.game else games:
            results = {side: build_and_check(plugin, side_dir, world, game) for side, (plugin, side_dir, world) in sides.items()}
            differ = compare_built(results["old"], results["new"])
            print(f"{world_new.name}/{game}: {'SAME' if not differ else 'DIFFERENT: ' + ', '.join(differ)} "
                  f"(built files {len(results['old']['built'])} old, {len(results['new']['built'])} new)", flush=True)
            for side in ("old", "new"):
                for f in BUILT_FILES:
                    if f not in results[side]["built"]:
                        print(f"  {side}: {f} not written by the builder", flush=True)
            if results["old"]["world_text"] is not None and results["new"]["world_text"] is not None:
                for line in listing_of({"world.json": (results["old"]["world_text"], results["new"]["world_text"])}):
                    print(line, flush=True)
            bad += bool(differ)
    finally:
        if not a.keep:
            shutil.rmtree(scratch, ignore_errors=True)
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    c = sub.add_parser("checkouts", help="build and check a world's games on two sides and compare the built files")
    c.add_argument("--old", required=True, type=Path, metavar="WORLD_FOLDER")
    c.add_argument("--new", required=True, type=Path, metavar="WORLD_FOLDER")
    c.add_argument("--old-plugin", type=Path, default=PLUGIN, help="the plugin whose tools build the old side (default: this plugin)")
    c.add_argument("--new-plugin", type=Path, default=PLUGIN, help="the plugin whose tools build the new side (default: this plugin)")
    c.add_argument("--game")
    c.add_argument("--scratch", type=Path)
    c.add_argument("--keep", action="store_true")
    c.set_defaults(run=run_checkouts)
    r = sub.add_parser("archives", help="compare two archive files that already exist, by content")
    r.add_argument("old", type=Path)
    r.add_argument("new", type=Path)
    r.set_defaults(run=run_archives)
    pl = sub.add_parser("pictures", help="print each picture's address in the package with the hash of its bytes, for one game")
    pl.add_argument("--world", required=True, type=Path, metavar="WORLD_FOLDER")
    pl.add_argument("--game", required=True)
    pl.add_argument("--unconverted", action="store_true", help="hash each picture's own file instead of the WebP the packed build ships")
    pl.set_defaults(run=run_pictures)
    a = ap.parse_args(argv)
    return a.run(a)


if __name__ == "__main__":
    sys.exit(main())
