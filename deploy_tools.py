"""Helper for deploy.sh: reads the uncommitted changes and writes the release.

Not part of the package (it is not inside tcwindprofile/, so it is never built
into the wheel). Subcommands, all run from the repo root:

  python3 deploy_tools.py plan [--major|--minor|--patch|--no-release|--release]
        Decide whether this push is a release and what the new version is.
        Prints shell assignments: RELEASE=0|1, OLD=x.y.z, NEW=x.y.z

  python3 deploy_tools.py apply NEW MSGFILE NOTESFILE
        Write NEW into setup.py and tcwindprofile/__init__.py (if NEW is not
        empty), write the CHANGELOG.md section for NEW, and write the commit
        message and the GitHub release notes to MSGFILE / NOTESFILE.

The commit message is generated from the actual changes against HEAD: for each
Python file, which functions/classes were added, removed or changed and how
their arguments changed; for setup.py, which setup() settings changed; for
notebooks, how many cells changed; for everything else, added/updated/removed.
Python 3.8+, standard library only.
"""
import ast
import datetime
import json
import os
import re
import subprocess
import sys
import textwrap
import urllib.error
import urllib.request

PKG = 'tcwindprofile'
INIT = f'{PKG}/__init__.py'
# Changing any of these changes what users get from `pip install`, so it needs
# a new version. Anything else (tests, notebooks, scripts) is pushed only.
RELEASE_PATHS = (f'{PKG}/', 'setup.py', 'pyproject.toml', 'README.md', 'LICENSE', 'MANIFEST.in')
NOT_SUMMARISED = ('CHANGELOG.md',)


# ------------------------------------------------------------------ git
def git(*args, check=True):
    r = subprocess.run(['git', *args], capture_output=True)
    if check and r.returncode:
        sys.exit(f'git {" ".join(args)} failed: {r.stderr.decode(errors="replace")}')
    return r.stdout


def head_text(path):
    r = subprocess.run(['git', 'show', f'HEAD:{path}'], capture_output=True)
    return r.stdout.decode('utf-8', 'replace') if r.returncode == 0 else None


def work_text(path):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def changes():
    """[(status, path)] with status in A/M/D, as `git add -A` would commit it."""
    out = git('status', '--porcelain=v1', '-z', '--untracked-files=all').decode('utf-8', 'replace')
    items, parts, i = [], out.split('\0'), 0
    while i < len(parts):
        e = parts[i]; i += 1
        if len(e) < 4:
            continue
        xy, path = e[:2], e[3:]
        if 'R' in xy or 'C' in xy:          # rename: next field is the old path
            old = parts[i]; i += 1
            items.append(('D', old))
            items.append(('A', path))
            continue
        if xy == '??':
            items.append(('A', path))
        elif 'D' in xy and not os.path.lexists(path):
            items.append(('D', path))
        elif xy[0] == 'D':                  # removed from git, still on disk (now ignored)
            items.append(('D', path))
        elif xy[0] == 'A':
            items.append(('A', path))
        else:
            items.append(('M', path))
    return items


def is_junk(path):
    base = os.path.basename(path)
    return base == '.DS_Store' or base.startswith('Icon\r') or '__pycache__/' in path or path.endswith('.pyc')


# ------------------------------------------------------------------ version
def read_versions():
    s = work_text('setup.py') or ''
    m = re.search(r"""^\s*version\s*=\s*['"]([^'"]+)['"]""", s, re.M)
    v_setup = m.group(1) if m else None
    m = re.search(r"""^__version__\s*=\s*['"]([^'"]+)['"]""", work_text(INIT) or '', re.M)
    return v_setup, (m.group(1) if m else None)


def on_pypi(version):
    """True if the version is on PyPI, False if not, None if PyPI could not be checked.

    Uses curl first: it uses the operating system's certificates, while Python
    from python.org on a Mac has none until "Install Certificates.command" is
    run, so urllib fails there with CERTIFICATE_VERIFY_FAILED.
    """
    url = f'https://pypi.org/pypi/{PKG}/{version}/json'
    global PYPI_ERROR
    try:
        r = subprocess.run(['curl', '-sS', '-o', os.devnull, '-w', '%{http_code}', '--max-time', '15', url],
                           capture_output=True, text=True)
        code = r.stdout.strip()
        if code == '200':
            return True
        if code == '404':
            return False
        PYPI_ERROR = f'curl: HTTP {code or "none"} {r.stderr.strip()}'
    except FileNotFoundError:
        PYPI_ERROR = 'curl not found'
    try:
        urllib.request.urlopen(url, timeout=15)
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        PYPI_ERROR += f'; urllib: HTTP {e.code}'
    except Exception as e:
        PYPI_ERROR += f'; urllib: {e}'
    return None


PYPI_ERROR = ''


def tag_exists(version):
    r = subprocess.run(['git', 'ls-remote', '--tags', 'origin', f'refs/tags/v{version}'], capture_output=True)
    return bool(r.stdout.strip())


def bump(version, part):
    nums = [int(x) for x in re.findall(r'\d+', version)[:3]] + [0, 0, 0]
    major, minor, patch = nums[:3]
    if part == 'major':
        return f'{major + 1}.0.0'
    if part == 'minor':
        return f'{major}.{minor + 1}.0'
    return f'{major}.{minor}.{patch + 1}'


def cmd_plan(args):
    part = 'patch'
    force = None
    skip_check = False
    for a in args:
        if a in ('--major', '--minor', '--patch'):
            part = a[2:]; force = force if force is not None else True
        elif a == '--release':
            force = True
        elif a == '--no-release':
            force = False
        elif a == '--no-pypi-check':
            skip_check = True
    v_setup, v_init = read_versions()
    if not v_setup:
        sys.exit('could not read the version from setup.py')
    if v_init and v_init != v_setup:
        sys.exit(f'version mismatch: setup.py={v_setup} but {INIT}={v_init}; make them agree first')
    ch = [(s, p) for s, p in changes() if not is_junk(p)]
    pkg_changed = [p for s, p in ch if p.startswith(RELEASE_PATHS)]
    release = bool(pkg_changed) if force is None else force
    new = v_setup
    if release and skip_check:
        if tag_exists(v_setup):
            sys.exit(f'v{v_setup} is already tagged on GitHub; bump the version or drop --no-pypi-check')
    elif release:
        released = on_pypi(v_setup)
        if released is None:
            sys.exit('could not reach PyPI to check whether the current version is released\n'
                     f'        ({PYPI_ERROR})\n'
                     '        If you set the version in setup.py yourself and know it is not on PyPI,\n'
                     '        run again with --no-pypi-check')
        if released or tag_exists(v_setup):
            new = bump(v_setup, part)
        # else: the version was already bumped by hand and is unreleased; keep it
    print(f'RELEASE={int(release)}')
    print(f'OLD={v_setup}')
    print(f'NEW={new}')
    print(f'PKG_FILES={len(pkg_changed)}')


# ------------------------------------------------------------------ describe changes
def src(node):
    try:
        return ast.unparse(node)
    except Exception:
        return ast.dump(node)


def signature(fn):
    a = fn.args
    pos = a.posonlyargs + a.args
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    out = {}
    for arg, d in zip(pos, defaults):
        out[arg.arg] = None if d is None else src(d)
    if a.vararg:
        out['*' + a.vararg.arg] = None
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        out[arg.arg] = None if d is None else src(d)
    if a.kwarg:
        out['**' + a.kwarg.arg] = None
    return out


def definitions(tree):
    """{qualified name: node} for top-level functions/classes and methods."""
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = node
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out[f'{node.name}.{sub.name}'] = sub
    return out


def body_key(node):
    """Compare code, ignoring docstrings, comments and formatting."""
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], 'value', None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return ast.dump(ast.Module(body=body, type_ignores=[]))


def docstring(node):
    try:
        return ast.get_docstring(node)
    except TypeError:
        return None


def top_assignments(tree):
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = src(node.value)
    return out


def imports(tree):
    out = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out.add(node.module or '.')
    return out


def describe_python(old, new):
    try:
        t_old = ast.parse(old) if old else ast.Module(body=[], type_ignores=[])
        t_new = ast.parse(new) if new else ast.Module(body=[], type_ignores=[])
    except SyntaxError:
        return ['changed (could not parse)']
    notes = []
    d_old, d_new = definitions(t_old), definitions(t_new)
    for name in d_new:
        if name not in d_old:
            kind = 'class' if isinstance(d_new[name], ast.ClassDef) else 'function'
            notes.append(f'new {kind} {name}()' if kind == 'function' else f'new class {name}')
    for name in d_old:
        if name not in d_new:
            notes.append(f'removed {name}()')
    for name in d_new:
        if name not in d_old:
            continue
        a, b = d_old[name], d_new[name]
        parts = []
        if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)):
            sa, sb = signature(a), signature(b)
            for arg in sb:
                if arg not in sa:
                    parts.append(f'new argument {arg}' + (f'={sb[arg]}' if sb[arg] is not None else ''))
            for arg in sa:
                if arg not in sb:
                    parts.append(f'removed argument {arg}')
            for arg in sb:
                if arg in sa and sa[arg] != sb[arg]:
                    parts.append(f'default of {arg}: {sa[arg]} -> {sb[arg]}')
        if body_key(a) != body_key(b) and not (isinstance(a, ast.ClassDef)):
            parts.append('code changed')
        elif docstring(a) != docstring(b):
            parts.append('docstring changed')
        if parts:
            notes.append(f'{name}(): ' + '; '.join(parts))
    va, vb = top_assignments(t_old), top_assignments(t_new)
    for k in vb:
        if k not in va:
            notes.append(f'new {k} = {vb[k]}')
        elif va[k] != vb[k]:
            notes.append(f'{k}: {va[k]} -> {vb[k]}')
    for k in va:
        if k not in vb:
            notes.append(f'removed {k}')
    ia, ib = imports(t_old), imports(t_new)
    if ib - ia:
        notes.append('new imports: ' + ', '.join(sorted(ib - ia)))
    if ia - ib:
        notes.append('dropped imports: ' + ', '.join(sorted(ia - ib)))
    if not notes:
        if old is not None and new is not None and ast.dump(t_old) == ast.dump(t_new):
            notes.append('comments/formatting only')
        else:
            notes.append('module-level code changed')
    return notes


def setup_kwargs(text):
    try:
        tree = ast.parse(text or '')
    except SyntaxError:
        return {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == 'setup':
            out = {}
            for kw in node.keywords:
                try:
                    out[kw.arg] = repr(ast.literal_eval(kw.value))
                except Exception:
                    out[kw.arg] = src(kw.value)
            return out
    return {}


def describe_setup(old, new):
    a, b = setup_kwargs(old), setup_kwargs(new)
    notes = []
    for k in b:
        if k not in a:
            notes.append(f'new setting {k}={b[k]}')
        elif a[k] != b[k]:
            if k == 'long_description':
                continue
            notes.append(f'{k}: {a[k]} -> {b[k]}')
    for k in a:
        if k not in b:
            notes.append(f'removed setting {k}')
    return notes or ['comments/formatting only']


def describe_notebook(old, new):
    import difflib

    def cells(t):
        try:
            return [(c.get('cell_type'), ''.join(c.get('source', []))) for c in json.loads(t)['cells']]
        except Exception:
            return None
    a, b = cells(old), cells(new)
    if a is None or b is None:
        return ['updated']
    edited = {'code': 0, 'markdown': 0}
    added = removed = 0
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == 'equal':
            continue
        n = min(i2 - i1, j2 - j1)
        for x in b[j1:j1 + n]:
            edited[x[0] if x[0] in edited else 'code'] += 1
        added += max(0, (j2 - j1) - n)
        removed += max(0, (i2 - i1) - n)
    bits = []
    for kind, label in (('code', 'code'), ('markdown', 'text')):
        if edited[kind]:
            bits.append(f'{edited[kind]} {label} cell{"s" * (edited[kind] != 1)} edited')
    if added:
        bits.append(f'{added} cell{"s" * (added != 1)} added')
    if removed:
        bits.append(f'{removed} cell{"s" * (removed != 1)} removed')
    return [', '.join(bits) + f' ({len(a)} -> {len(b)} cells)' if bits else 'outputs/metadata only']


def numstat(path):
    out = git('diff', '--numstat', 'HEAD', '--', path, check=False).decode(errors='replace').split()
    if len(out) >= 2 and out[0].isdigit():
        return int(out[0]), int(out[1])
    return None


def summarise():
    """(subject_words, sections) where sections = [(path, [notes])], plus other lines."""
    items = [(s, p) for s, p in changes() if p not in NOT_SUMMARISED]
    junk = [p for s, p in items if is_junk(p)]
    items = [(s, p) for s, p in items if not is_junk(p)]
    detailed, other = [], []
    for status, path in sorted(items, key=lambda x: (not x[1].startswith(RELEASE_PATHS), x[1])):
        old = head_text(path) if status != 'A' else None
        new = work_text(path) if status != 'D' else None
        if path == 'setup.py' and status == 'M':
            detailed.append((path, describe_setup(old, new)))
        elif path.endswith('.py') and status == 'M':
            detailed.append((path, describe_python(old, new)))
        elif path.endswith('.py') and status == 'A' and path.startswith(PKG + '/'):
            detailed.append((path, ['new module'] + describe_python(None, new)))
        elif path.endswith('.ipynb') and status == 'M':
            other.append(f'{path}: ' + '; '.join(describe_notebook(old, new)))
        else:
            verb = {'A': 'added', 'D': 'removed', 'M': 'updated'}[status]
            ns = numstat(path) if status == 'M' else None
            other.append(f'{verb} {path}' + (f' (+{ns[0]}/-{ns[1]} lines)' if ns else ''))
    if junk:
        other.append(f'stopped tracking {len(junk)} OS/cache file{"s" * (len(junk) != 1)} '
                     '(.DS_Store, Icon, __pycache__)')
    return detailed, other


def subject_for(detailed, other, version, release):
    names = []
    for path, notes in detailed:
        base = os.path.basename(path)
        if base == '__init__.py' and all(n.startswith(('new __version__', '__version__')) for n in notes):
            continue
        if base == 'setup.py' and all(n.startswith('version:') for n in notes):
            continue
        names.append(base)
    if not names:
        kinds = []
        for line in other:
            if '.ipynb' in line: kinds.append('notebook')
            elif 'tests/' in line: kinds.append('tests')
            elif 'README' in line: kinds.append('README')
            elif 'OS/cache' in line: kinds.append('repo cleanup')
            else: kinds.append('repo files')
        names = list(dict.fromkeys(kinds))
    what = ', '.join(names[:3]) + (f' +{len(names) - 3} more' if len(names) > 3 else '')
    return (f'Release {version}: {what}' if release else f'Update {what}')[:72]


def body_text(detailed, other):
    lines = []
    for path, notes in detailed:
        ns = numstat(path)
        lines.append(path + (f' (+{ns[0]}/-{ns[1]} lines)' if ns else ''))
        for n in notes:
            lines.append(textwrap.fill(n, 72, initial_indent='- ', subsequent_indent='  '))
    if other:
        if lines:
            lines.append('')
        lines.append('Other files')
        for n in other:
            lines.append(textwrap.fill(n, 72, initial_indent='- ', subsequent_indent='  '))
    return '\n'.join(lines)


# ------------------------------------------------------------------ apply
def set_version(new):
    s = open('setup.py', encoding='utf-8').read()
    s2 = re.sub(r"""^(\s*version\s*=\s*)(['"])[^'"]+\2""", lambda m: f'{m.group(1)}{m.group(2)}{new}{m.group(2)}', s, count=1, flags=re.M)
    open('setup.py', 'w', encoding='utf-8').write(s2)
    init = work_text(INIT) or ''
    if re.search(r'^__version__\s*=', init, re.M):
        init = re.sub(r"""^__version__\s*=\s*(['"])[^'"]+\1""", f'__version__ = "{new}"', init, count=1, flags=re.M)
    else:
        init = f'__version__ = "{new}"\n\n' + init
    open(INIT, 'w', encoding='utf-8').write(init)


def update_changelog(new, auto_section):
    """Turn [Unreleased] into [new] - today, or insert an auto-written section.
    Returns the section text (used as the GitHub release notes)."""
    today = datetime.date.today().isoformat()
    path = 'CHANGELOG.md'
    text = work_text(path) or '# Changelog\n\n'
    m = re.search(r'^## \[Unreleased\][^\n]*\n(.*?)(?=^## \[|\Z)', text, re.M | re.S)
    if m and m.group(1).strip():
        notes = m.group(1).strip()
        text = text[:m.start()] + f'## [{new}] - {today}\n\n{notes}\n\n' + text[m.end():]
    else:
        notes = auto_section
        block = f'## [{new}] - {today}\n\n{notes}\n\n'
        if m:                                   # empty Unreleased heading
            text = text[:m.start()] + block + text[m.end():]
        else:
            first = re.search(r'^## \[', text, re.M)
            pos = first.start() if first else len(text)
            text = text[:pos] + block + text[pos:]
    open(path, 'w', encoding='utf-8').write(text.rstrip() + '\n')
    return notes


def auto_changelog(detailed, other):
    lines = ['### Changed', '']
    for path, notes in detailed:
        for n in notes:
            if n.startswith(('version:', '__version__')):
                continue
            lines.append(textwrap.fill(f'`{path}`: {n}', 78, initial_indent='- ', subsequent_indent='  '))
    if len(lines) == 2:
        lines.append('- Documentation and repository updates.')
    if other:
        lines += ['', '### Other', ''] + [textwrap.fill(o, 78, initial_indent='- ', subsequent_indent='  ') for o in other]
    return '\n'.join(lines)


def cmd_apply(args):
    new, msg_file, notes_file = args
    release = bool(new)
    if release:
        set_version(new)
    detailed, other = summarise()          # after the bump, so it shows in the message
    msg = subject_for(detailed, other, new, release)
    body = body_text(detailed, other)
    notes = ''
    if release:
        notes = update_changelog(new, auto_changelog(detailed, other))
        body += '\n\nSee CHANGELOG.md for the release notes.'
    with open(msg_file, 'w', encoding='utf-8') as f:
        f.write(msg + ('\n\n' + body if body.strip() else '') + '\n')
    with open(notes_file, 'w', encoding='utf-8') as f:
        f.write(notes + '\n')


def cmd_preview(args):
    detailed, other = summarise()
    version = args[0] if args and args[0] else ''
    print(subject_for(detailed, other, version, bool(version)))
    print()
    print(body_text(detailed, other))


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    cmd, rest = sys.argv[1], sys.argv[2:]
    {'plan': cmd_plan, 'apply': cmd_apply, 'preview': cmd_preview}[cmd](rest)
