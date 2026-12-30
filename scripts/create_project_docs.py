#!/usr/bin/env python3
"""Create the three worldbuilder project documents in one call.

Replaces the multi-step agent-executed prose of worldbuilder-setup Step 4
with a single mechanical invocation.

Everything is checked before the first write, and an existing document is
never written. By default any existing document stops the run (exit 1);
--keep-existing creates only the missing ones. --check writes nothing.
Exit 2: a wrong argument, an unreadable or misshapen body template or type
roster, a document's name or a needed folder taken by something else, a
missing PyYAML or a volume without hard links.
"""

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone

try:
    import yaml
except ImportError:
    print('ERROR PyYAML is not installed; install it with: '
          'python -m pip install --user pyyaml', file=sys.stderr)
    sys.exit(2)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from generate_templates import UNIVERSAL_ORDER  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULTS_DIR = os.path.join(REPO_ROOT, 'defaults')
TYPES_FILE = os.path.join(DEFAULTS_DIR, 'types.json')
TEMPLATES_DIR = os.path.join(DEFAULTS_DIR, 'templates')

PROJECT_DOCS = [
    ('foundation', 'World Foundation', 'World foundation document for'),
    ('plan', 'Worldbuilding Plan', 'Cast plan for'),
    ('direction', 'Story Direction', 'Standing creative brief for'),
]


def read_template(doc_type, types_data):
    template_file = types_data.get(doc_type, {}).get('template_file', '')
    if not template_file:
        return ''
    path = os.path.join(TEMPLATES_DIR, template_file)
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def publish_new(temp_path, final_path):
    """Give a whole file its name. A taken name is never replaced."""
    os.link(temp_path, final_path)
    try:
        os.remove(temp_path)
    except OSError:
        pass  # the caller removes it again


def render_doc(doc_type, title, description, template_content):
    now = datetime.now(timezone.utc)
    values = {
        'type': doc_type,
        'title': title,
        'description': description,
        'tags': [],
        'created': f'[[{now.date().isoformat()}]]',
        'resources': [],
    }
    fm_data = {key: values[key] for key in UNIVERSAL_ORDER}
    fm_text = yaml.safe_dump(fm_data, sort_keys=False, allow_unicode=True).strip()

    body = f'\n# {title}\n\n{template_content}' if template_content else f'\n# {title}\n'

    return f'---\n{fm_text}\n---\n{body}'


class Stop(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def create_doc(path, text):
    """Write a new document; it has its final name only when whole."""
    temp_path = f'{path}.{uuid.uuid4().hex[:8]}.tmp'
    f = open(temp_path, 'x', encoding='utf-8')
    try:
        with f:
            f.write(text)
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


def main():
    parser = argparse.ArgumentParser(
        description='Create the three worldbuilder project documents')
    parser.add_argument('--project-root', required=True,
                        help='Root directory of the worldbuilder project')
    parser.add_argument('--name', required=True,
                        help='Project name (e.g. "Fields of Mistria")')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true',
                      help='Report what a run would do and write nothing')
    mode.add_argument('--keep-existing', action='store_true',
                      help='Keep existing documents and create the missing ones')
    # A name outside the output's code page is escaped, not an error.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')
    args = parser.parse_args()

    # The name goes into each heading; a break would leave text under it.
    if args.name and args.name.splitlines() != [args.name]:
        print('ERROR the project name holds a line break', file=sys.stderr)
        return 2

    project_dir = os.path.join(args.project_root, 'project')
    folder = os.path.abspath(project_dir)
    while folder != os.path.dirname(folder):  # and everything above it
        if os.path.lexists(folder) and not os.path.isdir(folder):
            print(f'ERROR {folder} is not a folder', file=sys.stderr)
            return 2
        folder = os.path.dirname(folder)

    documents, missing, existing = {}, [], []
    try:
        with open(TYPES_FILE, 'r', encoding='utf-8') as f:
            types_data = json.load(f)['types']
        if not (isinstance(types_data, dict) and types_data):
            raise ValueError('`types` is not a non-empty object')
        for name, spec in types_data.items():
            ref = spec.get('template_file')  # AttributeError: not an object
            if 'template_file' in spec and not (isinstance(ref, str) and ref):
                raise ValueError(f'the type {name!r} has a template_file '
                                 'that is not a file name')
        for doc_type, title_suffix, desc_prefix in PROJECT_DOCS:
            path = os.path.join(project_dir, f'{doc_type}.md')
            documents[path] = render_doc(
                doc_type, f'{args.name} {title_suffix}',
                f'{desc_prefix} {args.name}',
                read_template(doc_type, types_data))
            if os.path.lexists(path) and not os.path.isfile(path):
                print(f'ERROR {path} is not a file', file=sys.stderr)
                return 2
            (existing if os.path.lexists(path) else missing).append(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        # The last three: the roster does not have the expected shape.
        print(f'ERROR cannot read a body template or the type roster: {e}',
              file=sys.stderr)
        return 2

    refused = existing and not args.keep_existing
    if args.check or refused:
        out = sys.stderr if refused else sys.stdout
        for path in existing:
            print(f'{"Already exists:" if refused else "Would keep"} {path}',
                  file=out)
        for path in missing:
            print(f'{"Missing:" if refused else "Would create"} {path}',
                  file=out)
        return 1 if refused else 0

    created = []
    try:
        os.makedirs(project_dir, exist_ok=True)
        for path in missing:
            create_doc(path, documents[path])
            created.append(path)
            print(f'Created {path}')
    except (Stop, OSError) as e:
        print(f'ERROR {e}', file=sys.stderr)
        print(f'Written: {", ".join(created) or "no document"}',
              file=sys.stderr)
        print('Not written: '
              f'{", ".join(p for p in missing if p not in created)}',
              file=sys.stderr)
        return e.code if isinstance(e, Stop) else 1
    for path in existing:
        print(f'Kept {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
