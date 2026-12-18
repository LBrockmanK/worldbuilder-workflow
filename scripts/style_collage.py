"""Style reference collages for one game: the pictures a world's `artStyle.background.style_reference` and
`artStyle.sprite.style_reference` point at.

Usage: python -I <plugin>/scripts/style_collage.py --world <world folder> [--game <game>]

Reads <world folder>/<game>/world.json (built by build_world.py) and writes up to two pictures into
<world folder>/art/style/. Every picture in a collage is picked by the fixed rules below; nothing looks at a picture to
choose, rank or judge it. The same inputs give the same bytes.

  <game>-background.png  up to four location pictures, each scaled to fill (cover, centred) a 768 x 512 cell. The first is the
                         main menu background when it is also one of the world's location pictures (a title screen is
                         not, and is left out), then the next distinct pictures of the world file's first `locations`
                         segment in file order (distinct by path; a path that names no file is skipped). Four pictures make a
                         2 x 2 grid (1536 x 1024); fewer make one row (three: 2304 x 512, two: 1536 x 512, one: 768 x 512);
                         none makes no file.
  <game>-sprite.png      only for a world file that carries a `stage` object (a full-body world): the `neutral` of the
                         full-body sprite set (the set whose name ends `--full`) of up to six main characters (`type` "main",
                         in world-file order) that have one, each trimmed to its opaque area, scaled to 1024 px high and set
                         side by side on white with a 32 px gap (no outer margin). None makes no file.

The art folder is ignored by git, so the pictures are made again by this tool in every checkout that needs them. The world
folder may sit under any name and in any folder. A world whose config.json holds the `sprite_layout` block keeps the collages in
the style/ folder of its sprite folder (read through sprite_layout.py); any other world keeps them in art/style/.
"""
import argparse, json, sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script folder; the sibling module is found through it
import fullbody_build
import sprite_layout

CELL = (768, 512)
BACKGROUNDS = 4
SPRITES = 6
SPRITE_HEIGHT = 1024
GAP = 32
FULL_SUFFIX = "--full"


def style_folder(world_dir: Path) -> str:
    """The folder the collages go to, relative to the world folder: style/ in the sprite folder of a world with the
    `sprite_layout` block, art/style otherwise."""
    layout = sprite_layout.open_world(world_dir)
    return layout.style_folder if layout is not None else "art/style"


def _file(world_dir: Path, rel, plain: bool = False) -> Path:
    """The picture a stored path names, read by the stored-path rule: a `worlds/<name>/` prefix is dropped, and an absolute
    path or one that leaves the world folder is refused. With `plain` (the checked paths of a layout world) the path is opened as
    given, resolved against the world folder: a sprite folder named worlds/foo/art keeps its prefix."""
    if plain:
        path = Path(world_dir) / rel
        if not path.resolve().is_relative_to(Path(world_dir).resolve()):
            raise SystemExit(f"picture {rel!r} resolves outside the world folder")
        return path
    return fullbody_build.stored_path(world_dir, rel, f"picture {rel!r}")


def _load(world_dir: Path, rel, plain: bool, mode: str) -> Image.Image:
    """The picture a stored path names, decoded in full and converted: a picture that cannot be decoded (a truncated body behind an
    intact header, which the reader's header-only check passes) is a refusal naming it, never a traceback."""
    path = _file(world_dir, rel, plain)
    try:
        with Image.open(path) as im:
            return im.convert(mode)
    except Exception as e:
        raise SystemExit(f"picture {rel!r} cannot be decoded for the collage ({type(e).__name__}: {e}); restore the picture")


def _exists(world_dir: Path, rel, plain: bool = False) -> bool:
    return isinstance(rel, str) and rel != "" and _file(world_dir, rel, plain).is_file()


def background_sources(world: dict, world_dir: Path, plain: bool = False) -> list[str]:
    """The menu background when it is one of the world's location pictures (a title screen is not), then the first
    segment's pictures in file order, distinct by path, at most four."""
    out: list[str] = []
    segments = world.get("locations") or {}
    location_urls = {e.get("url") for entries in segments.values() for e in entries}
    menu = world.get("mainMenuBackground")
    candidates = [menu] if menu in location_urls else []
    if segments:
        candidates += [e.get("url") for e in segments[next(iter(segments))]]
    for rel in candidates:
        if len(out) == BACKGROUNDS:
            break
        if _exists(world_dir, rel, plain) and rel not in out:
            out.append(rel)
    return out


def sprite_sources(world: dict, world_dir: Path, plain: bool = False) -> list[str]:
    """The neutral of the `--full` sprite set of up to six main characters that have one; empty without a `stage`."""
    if not isinstance(world.get("stage"), dict):
        return []
    out: list[str] = []
    for c in world.get("characters", []):
        if len(out) == SPRITES:
            break
        if c.get("type") != "main":
            continue
        for s in c.get("spriteSets") or []:
            rel = (s.get("expressions") or {}).get("neutral")
            if str(s.get("name", "")).endswith(FULL_SUFFIX) and _exists(world_dir, rel, plain):
                out.append(rel)
                break
    return out


def _cover(im: Image.Image, size: tuple[int, int]) -> Image.Image:
    w, h = size
    scale = max(w / im.width, h / im.height)
    nw, nh = max(w, round(im.width * scale)), max(h, round(im.height * scale))
    im = im.resize((nw, nh), Image.LANCZOS)
    left, top = (nw - w) // 2, (nh - h) // 2
    return im.crop((left, top, left + w, top + h))


def background_collage(sources: list[str], world_dir: Path, plain: bool = False) -> Image.Image | None:
    if not sources:
        return None
    cols = 2 if len(sources) == 4 else len(sources)
    rows = 2 if len(sources) == 4 else 1
    sheet = Image.new("RGB", (cols * CELL[0], rows * CELL[1]), (255, 255, 255))
    for i, rel in enumerate(sources):
        cell = _cover(_load(world_dir, rel, plain, "RGB"), CELL)
        sheet.paste(cell, ((i % cols) * CELL[0], (i // cols) * CELL[1]))
    return sheet


def sprite_collage(sources: list[str], world_dir: Path, plain: bool = False) -> Image.Image | None:
    figures = []
    for rel in sources:
        im = _load(world_dir, rel, plain, "RGBA")
        box = im.getchannel("A").getbbox()
        if box is None:     # nothing opaque: nothing to show
            continue
        im = im.crop(box)
        figures.append(im.resize((max(1, round(im.width * SPRITE_HEIGHT / im.height)), SPRITE_HEIGHT), Image.LANCZOS))
    if not figures:
        return None
    width = sum(f.width for f in figures) + GAP * (len(figures) - 1)
    sheet = Image.new("RGB", (width, SPRITE_HEIGHT), (255, 255, 255))
    x = 0
    for f in figures:
        sheet.paste(f, (x, 0), f)
        x += f.width + GAP
    return sheet


def write_collages(world: dict, world_dir: Path, game: str) -> dict:
    """Write the collages of one game and return, per kind written, its path relative to the world folder, its size and the
    source pictures in the order picked. A kind with nothing to show is absent, and a file an earlier run wrote for it is
    removed, so no stale collage outlives its sources."""
    out = {}
    sprite_layout.refuse_game_local(world_dir, Path(world_dir) / game)      # a layout beside the game file is refused
    view = sprite_layout.checked_view(world_dir, world, game=game)      # a layout world: the pictures are the reader's checked ones
    plain = view is not None                                  # opened as given: the checked paths are not stored paths
    if plain:
        world = view
    folder = style_folder(world_dir)
    style = world_dir / folder
    for kind, sources, make in (("background", background_sources(world, world_dir, plain), background_collage),
                                ("sprite", sprite_sources(world, world_dir, plain), sprite_collage)):
        sheet = make(sources, world_dir, plain)
        target = style / f"{game}-{kind}.png"
        if sheet is None:
            target.unlink(missing_ok=True)
            continue
        style.mkdir(parents=True, exist_ok=True)
        sheet.save(target, format="PNG", compress_level=6)
        out[kind] = {"path": f"{folder}/{game}-{kind}.png", "size": sheet.size, "sources": sources}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--world", required=True, metavar="FOLDER", help="the world folder (it holds one folder per game)")
    ap.add_argument("--game", help="one game (default: every game of the world that has a built world.json)")
    args = ap.parse_args(argv)
    world_dir = Path(args.world).resolve()
    layout = sprite_layout.open_world(world_dir)
    games = [args.game] if args.game else sorted(p.parent.name for p in world_dir.glob("*/world.json")
                                                 if layout is None or p.parent.resolve() != layout.folder)   # not the sprite folder's world.json
    for game in games:
        fullbody_build.game_folder(world_dir, game)
    if not games:
        raise SystemExit(f"{world_dir.name}: no built world.json under {world_dir}")
    for game in games:
        path = world_dir / game / "world.json"
        if not path.is_file():
            raise SystemExit(f"{world_dir.name}/{game}: {path} is missing; run build_world.py first")
        if layout is not None and path.parent.resolve() == layout.folder:
            raise SystemExit(f"{world_dir.name}/{game}: {path.parent} is the sprite folder, not a game")
        try:
            document = json.loads(path.read_bytes().decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise SystemExit(f"{path} is not a valid JSON text file ({e})")
        result = write_collages(document, world_dir, game)
        if not result:
            print(f"{world_dir.name}/{game}: no collage (no pictures to show)")
        for kind, r in result.items():
            print(f"{world_dir.name}/{game}: {r['path']} {r['size'][0]}x{r['size'][1]} from {len(r['sources'])} picture(s)")
            for s in r["sources"]:
                print(f"    {s}")


if __name__ == "__main__":
    main()
