#!/usr/bin/env python3
"""Install the vault chrome of a new worldbuilder project.

The chrome is the Obsidian settings (scraibe's defaults with this plugin's
own laid over them), the dashboard note Home.md, the Bases, four empty
folders and the git ignore lines.

A file that does not exist is created, and one that already holds the same
bytes is left. A file with other bytes stops the run before anything is
written (exit 1); --keep-existing keeps such files and writes the rest.
--check writes nothing. No option replaces a file. .gitignore is merged:
every byte stays and only the lacking ignore lines are added. It is read
again just before it is replaced; a program that saves it in the instant
between that comparison and the replace would lose that save. A .gitignore
that is a symbolic link and lacks a line stops the run.

Exit codes: 0 done; 1 differing files with nothing written, or a failure
while writing; 2 wrong arguments, a broken installation, a name taken by
something that is not a file, a linked .gitignore that would have to change,
or a volume without hard links.
"""

import argparse
import os
import sys
import uuid

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORLDVAULT = os.path.join(REPO_ROOT, 'skills', 'worldbuilder-setup',
                          'worldvault')
FOLDERS = ('notes', 'project', 'reference', '_attachments')
IGNORE_LINES = (
    b'exports/releases/',
    b'exports/trial/',
    b'exports/ainime/extract-*/',
    b'exports/ainime/assets-pruned-*/',
)


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def tree_files(folder):
    """{relative path: bytes} of every file under folder."""
    if not os.path.isdir(folder):
        raise Stop(2, f'no folder {folder}')
    def refuse(error):
        raise error  # a folder that cannot be listed is not an empty one

    found = {}
    for current, _, names in os.walk(folder, onerror=refuse):
        for name in names:
            path = os.path.join(current, name)
            found[os.path.relpath(path, folder)] = read_bytes(path)
    return found


def chrome_files(scraibe, name):
    """Every chrome file of the project, built in memory."""
    files = {}
    for source in (os.path.join(scraibe, 'defaults', 'obsidian'),
                   os.path.join(WORLDVAULT, '.obsidian')):
        for relative, data in tree_files(source).items():
            files[os.path.join('.obsidian', relative)] = data
    home = read_bytes(os.path.join(WORLDVAULT, 'Home.md'))
    files['Home.md'] = home.replace(b'{{PROJECT_NAME}}', name.encode('utf-8'))
    for relative, data in tree_files(os.path.join(WORLDVAULT, '_bases')).items():
        files[os.path.join('_bases', relative)] = data
    return files


def merge_ignore(old):
    """old with the lacking ignore lines added; old itself when none lacks."""
    present = {line.rstrip() for line in old.splitlines()}
    lacking = [line for line in IGNORE_LINES if line not in present]
    if not lacking:
        return old
    end = next((e for e in (b'\r\n', b'\n', b'\r') if e in old), b'\n')
    joint = b'' if not old or old.endswith((b'\n', b'\r')) else end
    return old + joint + b''.join(line + end for line in lacking)


def check_folders(root, relatives):
    """Refuse a file that stands where the run needs a folder."""
    needed = {root} | {os.path.join(root, folder) for folder in FOLDERS}
    for relative in relatives:
        parent = os.path.dirname(relative)
        while parent:
            needed.add(os.path.join(root, parent))
            parent = os.path.dirname(parent)
    above = os.path.dirname(root)
    while above != os.path.dirname(above):
        needed.add(above)
        above = os.path.dirname(above)
    for folder in sorted(needed):
        if os.path.lexists(folder) and not os.path.isdir(folder):
            raise Stop(2, f'{folder} is not a folder')


def write_temporary(final_path, data):
    """Write data into a new file beside final_path and return its path."""
    temp_path = f'{final_path}.{uuid.uuid4().hex[:8]}.tmp'
    f = open(temp_path, 'xb')
    try:
        with f:
            f.write(data)
    except BaseException:
        os.remove(temp_path)
        raise
    return temp_path


def publish_new(temp_path, final_path):
    """Give a whole file its name. A taken name is never replaced."""
    os.link(temp_path, final_path)
    try:
        os.remove(temp_path)
    except OSError:
        pass  # the caller removes it again


def create_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp_path = write_temporary(path, data)
    try:
        try:
            publish_new(temp_path, path)
        except FileExistsError:
            raise Stop(1, f'{path} appeared during the run')
        except OSError as e:
            raise Stop(2, 'cannot publish a new file in '
                          f'{os.path.dirname(path)}: {e}')
    finally:
        if os.path.lexists(temp_path):
            # A failure here must not hide that the file was published.
            try:
                os.remove(temp_path)
            except OSError as e:
                print(f'left the temporary file {temp_path}: {e}',
                      file=sys.stderr)


def replace_if_unchanged(path, old, new):
    """Replace path with new, unless its bytes are no longer old or the
    temporary file no longer holds new."""
    temp_path = write_temporary(path, new)
    try:
        try:
            unchanged = read_bytes(path) == old
        except FileNotFoundError:
            unchanged = False
        if not unchanged:
            raise Stop(1, f'{path} changed during the run')
        if os.name != 'nt':
            os.chmod(temp_path, os.stat(path).st_mode & 0o7777)
        if read_bytes(temp_path) != new:
            raise Stop(1, f'the temporary file {temp_path} no longer holds '
                          f'what the run wrote; {path} was left as it is')
        os.replace(temp_path, path)
    finally:
        if os.path.lexists(temp_path):
            os.remove(temp_path)


def install(args):
    root = os.path.abspath(args.project_root)
    files = chrome_files(args.scraibe, args.name)
    check_folders(root, files)

    missing, same, differing = [], [], []
    for relative in sorted(files):
        path = os.path.join(root, relative)
        if not os.path.lexists(path):
            missing.append(path)
        elif not os.path.isfile(path):
            raise Stop(2, f'{path} is not a file')
        elif read_bytes(path) == files[relative]:
            same.append(path)
        else:
            differing.append(path)

    ignore = os.path.join(root, '.gitignore')
    old_ignore = None
    linked = os.path.islink(ignore)
    # A link to nothing has no bytes to read; it would have to change.
    if os.path.isfile(ignore):
        old_ignore = read_bytes(ignore)
    elif os.path.lexists(ignore) and not linked:
        raise Stop(2, f'{ignore} is not a file')
    new_ignore = merge_ignore(old_ignore or b'')
    if linked and new_ignore != old_ignore:
        raise Stop(2, f'{ignore} is a symbolic link to '
                      f'{os.path.realpath(ignore)} and the run would have to '
                      'change it; nothing was written')
    folders = [os.path.join(root, folder) for folder in FOLDERS
               if not os.path.isdir(os.path.join(root, folder))]

    if args.check:
        for path in folders + missing:
            print(f'Would create {path}')
        if old_ignore is None:
            print(f'Would create {ignore}')
        elif new_ignore != old_ignore:
            print(f'Would add ignore lines to {ignore}')
        for path in same:
            print(f'Unchanged {path}')
        for path in differing:
            print(f'Differs {path}')
        return 1 if differing else 0

    if differing and not args.keep_existing:
        print('ERROR these files exist with other content, so nothing was '
              'written (--keep-existing keeps them and writes the rest):',
              file=sys.stderr)
        for path in differing:
            print(f'Differs {path}', file=sys.stderr)
        return 1

    written = []
    planned = missing + ([ignore] if new_ignore != old_ignore else [])
    try:
        for folder in folders:
            os.makedirs(folder, exist_ok=True)
        for path in missing:
            create_file(path, files[os.path.relpath(path, root)])
            written.append(path)
            print(f'Created {path}')
        if old_ignore is None:
            create_file(ignore, new_ignore)
            written.append(ignore)
            print(f'Created {ignore}')
        elif new_ignore != old_ignore:
            replace_if_unchanged(ignore, old_ignore, new_ignore)
            written.append(ignore)
            print(f'Added ignore lines to {ignore}')
    except (Stop, OSError) as e:
        print(f'ERROR {e}', file=sys.stderr)
        print(f'Written: {", ".join(written) or "no file"}', file=sys.stderr)
        print('Not written: '
              f'{", ".join(p for p in planned if p not in written)}',
              file=sys.stderr)
        return e.code if isinstance(e, Stop) else 1
    for path in differing:
        print(f'Kept {path}')
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Install the vault chrome of a worldbuilder project')
    parser.add_argument('--project-root', required=True,
                        help='Root directory of the worldbuilder project')
    parser.add_argument('--name', required=True,
                        help='Project name, written into Home.md')
    parser.add_argument('--scraibe', required=True,
                        help="The scraibe plugin's folder")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true',
                      help='Report what a run would do and write nothing')
    mode.add_argument('--keep-existing', action='store_true',
                      help='Keep differing files and write the missing ones')
    # A name outside the output's code page is escaped, not an error.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    args = parser.parse_args()
    try:
        return install(args)
    except Stop as e:
        print(f'ERROR {e}', file=sys.stderr)
        return e.code
    except OSError as e:
        print(f'ERROR {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
