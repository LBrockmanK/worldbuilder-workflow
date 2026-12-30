#!/usr/bin/env python
"""Generate Obsidian Templater templates from this plugin's type roster.

One Templater template per roster type (frontmatter skeleton + type
body) in <out>/_templates/, a suggester type-picker per mixed-type
directory, and (--obsidian) the folder_templates wiring in the vendored
Templater data.json.

The roster is plugin-internal data — `defaults/types.json`, the single
source of truth for worldbuilder's types and status tags. There is no
per-project config file: projects adopt worldbuilder by enabling the
plugin, not by receiving a copy of the registry. Type bodies live as
markdown in `defaults/templates/` and are referenced by each type's
`template_file`; this script resolves those references and embeds the
bodies at generation time (the contract the retired build-okf.py
compile step used to satisfy).
"""
import argparse
import json
import math
import os
import stat
import sys
import time
import unicodedata
import uuid
from decimal import Decimal

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES_JSON = os.path.join(ROOT, 'defaults', 'types.json')
TEMPLATE_DIR = os.path.join(ROOT, 'defaults', 'templates')

MOMENT_DATE = '<% moment.utc().format("YYYY-MM-DD") %>'
UNIVERSAL_ORDER = ('type', 'title', 'description', 'tags', 'created',
                   'resources')
# A failed rename is said so; the title is then the file's real name.
# Templater may or may not offer Obsidian's module.
RENAME_LINES = (
    'let renameFailed = false;',
    'if (name) { try { await tp.file.rename(name); } catch (e) {',
    '  renameFailed = true;',
    '  const Toast = (tp.obsidian && tp.obsidian.Notice) || Notice;',
    '  new Toast("Rename failed: " + ((e && e.message) || e));',
    '} }',
)
# The end of both picker forms.
TITLE_LINES = (
    '// tp.file.title is captured before the rename; stamp the real name',
    'const title = name && !renameFailed ? name : tp.file.title;',
    # A JSON string is a quoted YAML string: "Yes" and "#1" stay text. YAML
    # reads three more characters as line breaks, so they are escaped too.
    r'const quoted = JSON.stringify(title).replace(/[\u0085\u2028\u2029]/g,',
    r'  (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));',
    # In JavaScript `.` and `$` stop at U+2028; the whole line is replaced.
    r'content = content.replace(/^title: [^\r\n]*/m, () => "title: " + quoted);',
    'tR += content;',
)


def load_roster():
    try:
        with open(TYPES_JSON, encoding='utf-8') as f:
            config = json.load(f)
    except (OSError, ValueError) as e:
        fail(2, f'cannot read the type roster {TYPES_JSON}: {e}')
    types = config.get('types') if isinstance(config, dict) else None
    if not (isinstance(types, dict) and types
            and all(isinstance(spec, dict) for spec in types.values())):
        fail(2, f'the type roster {TYPES_JSON} does not hold a non-empty '
                '`types` object of objects')
    for name, spec in types.items():
        ref = spec.get('template_file')
        if 'template_file' in spec and not (isinstance(ref, str) and ref):
            fail(2, f'the type {name!r} in {TYPES_JSON} has a template_file '
                    'that is not a file name')
    return config


def type_body(spec):
    """The type's body content: the referenced template file if there is
    one, else the inline `template` string."""
    ref = spec.get('template_file')
    if ref is None:
        return spec.get('template') or ''
    path = os.path.join(TEMPLATE_DIR, ref)
    if not os.path.isfile(path):
        print(f'error: missing template file: {path}', file=sys.stderr)
        sys.exit(2)
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeError) as e:
        fail(2, f'cannot read the template file {path}: {e}')


def empty_value(ftype):
    return {'list': '[]', 'tags': '[]', 'checkbox': 'false',
            'number': ''}.get(ftype, '""')


def type_template(config, tname):
    spec = config['types'][tname]
    values = {'type': tname,
              'title': '<% tp.file.title %>',
              'description': '""',
              'tags': '[]',
              'created': f'"[[{MOMENT_DATE}]]"',
              'resources': '[]'}
    lines = ['---'] + [f'{key}: {values[key]}' for key in UNIVERSAL_ORDER]
    for fname, fspec in (spec.get('fields') or {}).items():
        if fname in UNIVERSAL_ORDER:
            continue
        lines.append(f'{fname}: {empty_value(fspec.get("type", "text"))}')
    lines.append('---')
    body = type_body(spec).strip()
    return '\n'.join(lines) + '\n' + (('\n' + body + '\n') if body else '')


def entry_template(types, type_dir='_templates'):
    """Entry template a folder attaches to: prompt for the note name,
    rename before the skeleton renders (tp.file.title must resolve to
    the real name, not 'Untitled'), then include the type template.
    Mixed-type dirs get a suggester; single-type dirs skip it."""
    lines = ['<%*']
    if len(types) == 1:
        lines.append(f'const type = {json.dumps(types[0])};')
        # For single-type, build the path directly as a literal string
        template_path = f'{type_dir}/type-{types[0]}'
        lines += [
            'const name = await tp.system.prompt("Note name");',
            *RENAME_LINES,
            f'const tmpl = tp.file.find_tfile({json.dumps(template_path)});',
            'let content = await tp.file.include(tmpl);',
            *TITLE_LINES,
        ]
    else:
        choices = json.dumps(types)
        lines.append(f'const choices = {choices};')
        lines.append('const type = await tp.system.suggester(choices, choices);')
        lines += [
            'if (!type) { return; }',
            'const name = await tp.system.prompt("Note name");',
            *RENAME_LINES,
            f'const tmpl = tp.file.find_tfile({json.dumps(type_dir)} + "/type-" + type);',
            'let content = await tp.file.include(tmpl);',
            *TITLE_LINES,
        ]
    lines.append('%>')
    return '\n'.join(lines)


def dir_slug(path):
    return path.strip('/').replace('/', '-') or 'note'


def parse_dirs(pairs, config):
    """[(path, [types])] from --dir path=a,b; validates type names."""
    out = []
    for pair in pairs:
        path, _, names = pair.partition('=')
        types = [t.strip() for t in names.split(',') if t.strip()]
        if not types:
            print(f'error: no types given in --dir {pair!r}', file=sys.stderr)
            sys.exit(2)
        for t in types:
            if t not in config['types']:
                print(f'error: unknown type {t!r} in --dir {pair!r}',
                      file=sys.stderr)
                sys.exit(2)
        if any(path.strip('/') == other.strip('/') for other, _ in out):
            print(f'error: --dir {pair!r} names a folder a second time',
                  file=sys.stderr)
            sys.exit(2)
        out.append((path, types))
    return out


def fail(code, message):
    print(f'error: {message}', file=sys.stderr)
    sys.exit(code)


def no_link_message(folder, error):
    return (f'cannot publish a file in {folder} (the volume must allow a '
            f'hard link): {error}')


def read_bytes(path):
    """The file's bytes, or None when there is no file."""
    try:
        with open(path, 'rb') as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as e:
        fail(2, f'cannot read {path}: {e}')


def temp_name(path):
    return f'{path}.{uuid.uuid4().hex}.tmp'


def write_temp(path, data):
    """Write `data` to a new file beside `path` and return its name."""
    temp = temp_name(path)
    f = open(temp, 'xb')
    try:
        with f:
            f.write(data)
    except BaseException:
        os.remove(temp)
        raise
    return temp


def publish_new(temp_path, final_path):
    """Give a finished temporary file its name. A link never replaces a
    file, so a name that is taken raises FileExistsError."""
    os.link(temp_path, final_path)
    try:
        os.remove(temp_path)
    except OSError:
        pass  # the caller removes it again


def probe_publish(folder):
    """Try the publication step on two names of this run's own and leave
    nothing behind. Raises OSError when the volume refuses the link."""
    temp = write_temp(os.path.join(folder, 'probe'), b'')
    try:
        linked = temp_name(os.path.join(folder, 'probe'))
        os.link(temp, linked)
        os.remove(linked)
    finally:
        os.remove(temp)


def create_file(path, data):
    """Publish a new file whole, or leave nothing under its name."""
    temp = write_temp(path, data)
    try:
        try:
            publish_new(temp, path)
        except FileExistsError:
            raise
        except OSError as e:
            raise LinkRefused(no_link_message(os.path.dirname(path), e))
    finally:
        if os.path.exists(temp):
            # A failure here must not hide that the file was published.
            try:
                os.remove(temp)
            except OSError as e:
                print(f'left the temporary file {temp}: {e}', file=sys.stderr)


class LinkRefused(Exception):
    pass


class LateFailure(Exception):
    """A failed check at the moment of a replace; the run reports it with
    the account of what was written."""


class RepeatedKey(ValueError):
    pass


def unique_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise RepeatedKey(f'the key {key!r} stands twice in one object')
        out[key] = value
    return out


def kept_number(text):
    """A decimal number of the settings file, if a rewrite keeps its value."""
    value = float(text)
    try:
        same = not math.isinf(value) and Decimal(text) == Decimal(repr(value))
    except ArithmeticError:  # an exponent that Decimal itself refuses
        same = False
    if not same:
        raise ValueError(f'a rewrite would change the number {text}')
    return value


def refused_constant(text):
    raise ValueError(f'{text} is not a JSON number')


def not_usable(path):
    """True when something that is not a file, or a link to nothing, has
    the name."""
    return os.path.lexists(path) and not os.path.isfile(path)


def blocking_file(path):
    """The nearest thing above `path` that stands where a folder is needed,
    or None."""
    folder = os.path.dirname(os.path.abspath(path))
    while folder != os.path.dirname(folder):
        if os.path.lexists(folder) and not os.path.isdir(folder):
            return folder
        folder = os.path.dirname(folder)
    return None


def is_junction(path):
    if hasattr(os.path, 'isjunction'):  # Python 3.12 and later
        return os.path.isjunction(path)
    try:
        tag = os.lstat(path).st_reparse_tag  # only Windows has it
    except (OSError, AttributeError):
        return False
    return tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def link_below(out, path):
    """The first symbolic link or Windows junction on the way from `out` down
    to `path`, `path` itself included, or None. `out` and what lies above it
    may be links."""
    current = out
    for part in os.path.relpath(path, out).split(os.sep):
        current = os.path.join(current, part)
        # os.path.islink is false for a junction
        if os.path.islink(current) or is_junction(current):
            return current
    return None


def plan_settings(path, attachments, replace):
    """Merge this run's wiring into the settings file, in memory.

    Returns (old bytes or None, new bytes or None when nothing changes,
    conflicting values as text). With `replace` the conflicting values
    are set to the generator's; otherwise they keep their value."""
    old = read_bytes(path)
    data = {}
    if old is not None:
        try:
            data = json.loads(old.decode('utf-8'),
                              object_pairs_hook=unique_keys,
                              parse_float=kept_number,
                              parse_constant=refused_constant)
        except ValueError as e:
            fail(2, f'cannot read the settings file {path}: {e}')
        if not isinstance(data, dict):
            fail(2, f'the settings file {path} does not hold an object')
    entries = data.get('folder_templates', [])
    if not isinstance(entries, list) or not all(
            isinstance(e, dict) and isinstance(e.get('folder'), str)
            and isinstance(e.get('template'), str) for e in entries):
        fail(2, f'folder_templates in {path} is not a list of objects that '
                'each hold a text folder and a text template')

    changed, conflicts = False, []
    # Templater <=2.21 uses boolean keys; >=2.22 uses the _mode string.
    # Write both so the config works regardless of the vendored version.
    for key, value in (('templates_folder', '_templates'),
                       ('trigger_on_file_creation_mode', 'folder'),
                       ('trigger_on_file_creation', True),
                       ('enable_folder_templates', True)):
        if key in data:
            if type(data[key]) is type(value) and data[key] == value:
                continue
            conflicts.append(f'{key} = {json.dumps(data[key])} in {path}')
            if not replace:
                continue
        data[key] = value
        changed = True
    added = []
    for folder, template in attachments:
        name = folder.strip('/')
        found = [e for e in entries if e['folder'].strip('/') == name]
        if len(found) > 1:
            fail(2, f'{path} connects the folder {name!r} twice')
        # Templater compares the entry with the folder's path as it stands
        # ("/" for the root), so another spelling never matches.
        plugin_name = name or '/'
        if not found:
            added.append({'folder': plugin_name, 'template': template})
            continue
        spelled = found[0]['folder'] == plugin_name
        if found[0]['template'] != template or not spelled:
            conflicts.append(f'folder {found[0]["folder"]!r} -> '
                             f'{found[0]["template"]} in {path}')
            if replace:
                found[0]['template'] = template
                if not spelled:
                    found[0]['folder'] = plugin_name
                changed = True
    if added:
        data['folder_templates'] = entries + added
        changed = True
    new = None
    if changed or old is None:
        new = (json.dumps(data, indent=2) + '\n').encode('utf-8')
    return old, new, conflicts


def holds(path, data):
    try:
        with open(path, 'rb') as f:
            return f.read() == data
    except OSError:
        return False


def write_settings(path, old, new, copy=None):
    """Create the settings file, or replace it if it still holds `old`,
    the backup `copy`, where one was made, is no link and does too, and the
    temporary file holds `new`."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if old is None:
        try:
            create_file(path, new)
        except FileExistsError:
            fail(1, f'{path} appeared during the run; it was left as it is. '
                    'The templates are written; run again to merge it.')
        return
    # A save by another program between the comparison and the replace is
    # not caught.
    temp = write_temp(path, new)
    try:
        try:
            with open(path, 'rb') as f:
                now = f.read()
        except FileNotFoundError:
            now = None
        except OSError as e:
            raise LateFailure(f'cannot read {path} again, so it was left as '
                              f'it is: {e}')
        if now != old:
            fail(1, f'{path} changed during the run; it was left as it is. '
                    'The templates are written; run again to merge it.')
        # A link in the backup's place could lead to the live file itself.
        if copy and (os.path.islink(copy) or not holds(copy, old)):
            fail(1, f'the backup {copy} no longer holds the old settings; '
                    f'{path} was left as it is. The templates are written; '
                    'run again to merge it.')
        if not holds(temp, new):
            raise LateFailure(f'the temporary file {temp} no longer holds '
                              f'what the run wrote; {path} was left as it is')
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)


def make_replaced_folder(out_root):
    stem = os.path.join(out_root, '_templates-replaced-'
                        + time.strftime('%Y-%m-%d-%H%M%S'))
    folder, number = stem, 1
    while True:
        try:
            os.mkdir(folder)
            return folder
        except FileExistsError:
            number += 1
            folder = f'{stem}-{number}'


def main():
    ap = argparse.ArgumentParser(
        description='Generate Templater templates from the plugin type '
                    'roster. A differing template or setting stops the run. '
                    '--check writes nothing, so it cannot tell whether the '
                    'volume takes a hard link; a writing run finds that out '
                    'before it moves or names any file. A program that saves '
                    'the settings file in the instant before it is replaced '
                    'loses that save. Outside Windows, a file that appears in '
                    'the replaced folder in the instant before a template is '
                    'moved there is overwritten. A template that differs and '
                    'is a symbolic link stops the run. So does a settings file '
                    'that is a symbolic link and would have to change, and a '
                    'symbolic link or Windows junction among the folders below '
                    '--out that leads to a file the run would change.')
    ap.add_argument('--out', required=True)
    ap.add_argument('--dir', action='append', default=[],
                    help='path=type[,type...] — types allowed in that dir')
    ap.add_argument('--obsidian', action='store_true',
                    help='wire folder_templates into the vendored '
                         'Templater data.json')
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true',
                      help='print what a run would do and write nothing')
    mode.add_argument('--keep-existing', action='store_true',
                      help='keep every differing file and value')
    mode.add_argument('--replace-existing', action='store_true',
                      help='move differing templates into a new folder and '
                           'write new ones')
    # A name outside the output's code page is escaped, not an error.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    args = ap.parse_args()

    config = load_roster()
    try:
        emitted, attachments, outputs = plan_outputs(config, args)
    except (KeyError, TypeError, AttributeError) as e:
        fail(2, f'the type roster {TYPES_JSON} does not have the expected '
                f'shape: {e!r}')
    run(args, emitted, attachments, outputs)


def plan_outputs(config, args):
    """(type names, folder attachments, {folded name: (name, bytes)}), all
    built from the roster in memory."""
    if args.dir:
        dirs = parse_dirs(args.dir, config)
    else:
        # No --dir: one picker over the whole roster at the vault root.
        # enforced_paths is retired with the registry, so there is no
        # per-project path list to fan out over.
        dirs = [('', sorted(config['types']))]

    # Every output is built in memory before anything is written. Names are
    # compared after case folding, because a vault moves between systems.
    emitted = set()
    attachments = []
    outputs = {}  # folded file name -> (file name, bytes)
    for path, types in dirs:
        for t in types:
            if t not in emitted:
                name = f'type-{t}.md'
                data = type_template(config, t).encode('utf-8')
                first, first_data = outputs.setdefault(name.casefold(),
                                                       (name, data))
                if first_data != data:
                    fail(2, f'two types give the template names {first!r} '
                            f'and {name!r}, which differ only in case')
                emitted.add(t)
        name = (f'new-{dir_slug(path)}.md' if args.dir else 'new-note.md')
        # A backslash or a colon leads out of _templates on Windows.
        if any(c in '/\\:<>"|?*' or unicodedata.category(c) == 'Cc'
               for c in name):
            fail(2, f'the folder {path!r} gives the picker name {name!r}, '
                    'which is not a plain file name on every system')
        data = entry_template(types).encode('utf-8')
        first, first_data = outputs.setdefault(name.casefold(), (name, data))
        if first_data != data:
            fail(2, f'two folders give the picker name {name!r} '
                    'with different types')
        attachments.append((path, f'_templates/{first}'))
    return emitted, attachments, outputs


def run(args, emitted, attachments, outputs):
    templates = os.path.join(args.out, '_templates')
    settings = os.path.join(args.out, '.obsidian', 'plugins',
                            'templater-obsidian', 'data.json')
    targets = [os.path.join(templates, name) for name, _ in outputs.values()]
    for target in targets + ([settings] if args.obsidian else []):
        blocker = blocking_file(target)
        if blocker:
            fail(2, f'{blocker} is not a folder')
    missing, differing, equal = [], [], []
    for target, (_, data) in zip(targets, outputs.values()):
        if not_usable(target):
            fail(2, f'{target} is not a file')
        old = read_bytes(target)
        if old is None:
            missing.append((target, data))
        elif old != data:
            differing.append((target, data))
        else:
            equal.append(target)

    old_settings = new_settings = None
    conflicts = []
    if args.obsidian:
        if not_usable(settings) and not os.path.islink(settings):
            fail(2, f'{settings} is not a file')
        old_settings, new_settings, conflicts = plan_settings(
            settings, attachments, args.replace_existing)
    changing = [target for target, _ in missing + differing]
    if new_settings is not None:
        changing.append(settings)
    for target in changing:
        link = link_below(args.out, target)
        if link:
            fail(2, f'{link} is a symbolic link to {os.path.realpath(link)} '
                    'and the run would have to change what it leads to; '
                    'nothing was written')
    summary = (f'{len(emitted)} type template(s), '
               f'{len(attachments)} folder attachment(s).')
    differences = [target for target, _ in differing] + conflicts

    if args.check:
        for target, _ in missing:
            print(f'would write {target}')
        for target in equal:
            print(f'would leave {target}')
        if args.obsidian and new_settings is None and not conflicts:
            print(f'would leave {settings}')
        for difference in differences:
            print(f'differs: {difference}')
        if new_settings is not None:
            verb = 'create' if old_settings is None else 'add to'
            print(f'would {verb} {settings}')
        if differences:
            sys.exit(1)
        print(summary)
        return

    if differences and not (args.keep_existing or args.replace_existing):
        for difference in differences:
            print(f'differs: {difference}', file=sys.stderr)
        fail(1, 'nothing was written; use --keep-existing or '
                '--replace-existing')

    writes = missing + (differing if args.replace_existing else [])
    moving = {target for target, _ in writes} & {t for t, _ in differing}
    written = []

    def account():
        left = [t for t, _ in writes if t not in written]
        return (f'written: {", ".join(written) or "nothing"}; '
                f'not written: {", ".join(left + [settings] * bool(new_settings))}')

    try:
        if writes:
            os.makedirs(templates, exist_ok=True)
        if moving:
            try:
                probe_publish(templates)
            except OSError as e:
                fail(2, no_link_message(templates, e))
        replaced = None
        backup = (args.replace_existing and old_settings is not None
                  and new_settings is not None)
        if backup or (args.replace_existing and differences):
            replaced = make_replaced_folder(args.out)
        if backup:
            try:
                create_file(os.path.join(replaced, 'data.json'), old_settings)
            except LinkRefused:
                if not os.listdir(replaced):
                    os.rmdir(replaced)
                raise
        for target, data in writes:
            if target in moving:
                # The folder is new and this run's own: nothing is replaced.
                moved = os.path.join(replaced, os.path.basename(target))
                # Outside Windows a rename replaces a taken name.
                if os.path.lexists(moved):
                    fail(1, f'{moved} appeared during the run; {target} stays '
                            f'in place; {account()}')
                os.rename(target, moved)
                print(f'moved {target} to {moved}')
            create_file(target, data)
            written.append(target)
        if new_settings is not None:
            write_settings(settings, old_settings, new_settings,
                           os.path.join(replaced, 'data.json')
                           if backup else None)
    except LinkRefused as e:
        fail(2, f'{e}; {account()}')
    except LateFailure as e:
        fail(1, f'{e}; {account()}')
    except FileExistsError as e:
        fail(1, f'a name was taken during the run ({e}); {account()}')
    except OSError as e:
        fail(1, f'a write was refused ({e}); {account()}')

    if args.keep_existing:
        for difference in differences:
            print(f'kept: {difference}')
    print(summary)


if __name__ == '__main__':
    main()
