import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from flask import Blueprint, jsonify, request, send_from_directory
from core.xConfig import get_config
from core.xPath import PROJECT_ROOT

git_bp = Blueprint('git', __name__, url_prefix='/git')

CACHE_VERSION = 1
RECORD_SEP = '\x1e'
FIELD_SEP = '\x1f'
MAX_DIFF_BYTES = 220 * 1024

_cache_lock = threading.Lock()
_memory_cache = {}


def get_repo_directory():
    """
    获取目标 Git 仓库目录：
    优先读取 git.dir，其次 codestatus.dir，最后回退到 PROJECT_ROOT。
    """
    root_dir = str(PROJECT_ROOT)
    for key in ("git.dir", "codestatus.dir"):
        try:
            configured = get_config(key)
        except Exception:
            configured = None
        if configured and isinstance(configured, str):
            target = configured if os.path.isabs(configured) else os.path.normpath(os.path.join(root_dir, configured))
            if os.path.exists(target) and os.path.isdir(target):
                return os.path.abspath(target)
    return os.path.abspath(root_dir)


def _run_git(args, repo_dir=None, timeout=60, env_extra=None):
    """
    统一执行 git 命令，确保 UTF-8 编码、不转义中文路径、Windows 下不弹窗。
    """
    if repo_dir is None:
        repo_dir = get_repo_directory()
    cmd = ['git', '-c', 'core.quotepath=false', '-c', 'i18n.logOutputEncoding=utf-8', '-c', 'i18n.commitEncoding=utf-8'] + list(args)
    env = os.environ.copy()
    env['LC_ALL'] = 'C.UTF-8'
    env['LANG'] = 'C.UTF-8'
    env['GIT_TERMINAL_PROMPT'] = '0'
    if env_extra:
        env.update(env_extra)

    kwargs = {
        'cwd': repo_dir,
        'capture_output': True,
        'text': True,
        'encoding': 'utf-8',
        'errors': 'replace',
        'timeout': timeout,
        'env': env,
    }
    if os.name == 'nt':
        kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)

    try:
        proc = subprocess.run(cmd, **kwargs)
        return proc.returncode, proc.stdout or '', proc.stderr or ''
    except subprocess.TimeoutExpired:
        return -1, '', f'Git 命令执行超时 ({timeout}s)'
    except FileNotFoundError:
        return -1, '', '系统未找到 git 可执行文件，请检查 PATH 配置'
    except Exception as e:
        return -1, '', str(e)


def _is_git_repo(repo_dir):
    rc, out, _ = _run_git(['rev-parse', '--is-inside-work-tree'], repo_dir=repo_dir, timeout=10)
    return rc == 0 and out.strip().lower() == 'true'


def _get_cache_file_path(repo_dir):
    cache_dir = os.path.join(str(PROJECT_ROOT), 'servercache')
    os.makedirs(cache_dir, exist_ok=True)
    repo_key = hashlib.md5(os.path.abspath(repo_dir).lower().encode('utf-8')).hexdigest()[:12]
    return os.path.join(cache_dir, f'git_history_{repo_key}.json')


def _load_disk_cache(repo_dir):
    cache_path = _get_cache_file_path(repo_dir)
    if not os.path.isfile(cache_path):
        return None
    try:
        with open(cache_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if (
            isinstance(data, dict)
            and data.get('version') == CACHE_VERSION
            and os.path.abspath(data.get('repo_path', '')).lower() == os.path.abspath(repo_dir).lower()
            and isinstance(data.get('commits'), list)
        ):
            return data
    except Exception:
        return None
    return None


def _save_disk_cache(repo_dir, cache_data):
    cache_path = _get_cache_file_path(repo_dir)
    tmp_path = cache_path + '.tmp'
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, ensure_ascii=False)
        os.replace(tmp_path, cache_path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except Exception:
            pass


def _parse_git_log_output(stdout):
    """
    解析 git log --numstat 输出为结构化 commit 列表。
    """
    commits = []
    if not stdout:
        return commits

    records = stdout.split(RECORD_SEP)
    for rec in records:
        if not rec.strip():
            continue
        parts = rec.split(FIELD_SEP, 9)
        if len(parts) < 9:
            continue

        full_hash = parts[0].strip()
        if not full_hash:
            continue
        short_hash = parts[1].strip()
        parents_raw = parts[2].strip()
        parents = parents_raw.split() if parents_raw else []
        author_name = parts[3].strip()
        author_email = parts[4].strip()
        try:
            timestamp = int(parts[5].strip())
        except ValueError:
            timestamp = 0
        author_date = parts[6].strip()
        subject = parts[7].strip()
        body = parts[8].strip()
        numstat_block = parts[9] if len(parts) > 9 else ''

        files = []
        insertions = 0
        deletions = 0
        for line in numstat_block.splitlines():
            line = line.strip('\r\n')
            if not line or '\t' not in line:
                continue
            cols = line.split('\t', 2)
            if len(cols) != 3:
                continue
            add_s, del_s, fpath = cols
            is_binary = (add_s == '-' or del_s == '-')
            added = 0 if is_binary else int(add_s) if add_s.isdigit() else 0
            deleted = 0 if is_binary else int(del_s) if del_s.isdigit() else 0
            insertions += added
            deletions += deleted
            files.append({
                'path': fpath,
                'added': added,
                'deleted': deleted,
                'binary': is_binary,
            })

        commits.append({
            'hash': full_hash,
            'short_hash': short_hash,
            'parents': parents,
            'is_merge': len(parents) > 1,
            'author_name': author_name,
            'author_email': author_email,
            'timestamp': timestamp,
            'author_date': author_date,
            'subject': subject,
            'body': body,
            'files_changed': len(files),
            'insertions': insertions,
            'deletions': deletions,
            'total_changes': insertions + deletions,
            'files': files,
        })
    return commits


def _fetch_commits_range(repo_dir, rev_range='HEAD'):
    fmt = '%x1e%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%aI%x1f%s%x1f%b%x1f'
    rc, out, err = _run_git(
        ['log', rev_range, '--numstat', f'--format={fmt}'],
        repo_dir=repo_dir,
        timeout=120
    )
    if rc != 0:
        raise RuntimeError(err.strip() or '读取 git log 失败')
    return _parse_git_log_output(out)


def get_cached_commits(repo_dir=None, force_refresh=False):
    """
    读取并缓存仓库提交历史，支持增量更新与 rebase/amend 后的部分复用。
    """
    if repo_dir is None:
        repo_dir = get_repo_directory()
    repo_abs = os.path.abspath(repo_dir)
    start_ts = time.perf_counter()

    if not _is_git_repo(repo_abs):
        return None, {'error': '目标目录不是有效的 Git 仓库'}

    rc_head, head_out, _ = _run_git(['rev-parse', 'HEAD'], repo_dir=repo_abs, timeout=10)
    rc_br, br_out, _ = _run_git(['rev-parse', '--abbrev-ref', 'HEAD'], repo_dir=repo_abs, timeout=10)
    branch = br_out.strip() if rc_br == 0 else 'HEAD'

    if rc_head != 0 or not head_out.strip():
        # 空仓库（尚无提交）
        return [], {
            'mode': 'empty',
            'head_hash': '',
            'branch': branch,
            'added_count': 0,
            'total_commits': 0,
            'elapsed_ms': round((time.perf_counter() - start_ts) * 1000, 1),
            'updated_at': datetime.now().isoformat(timespec='seconds'),
        }

    head_hash = head_out.strip()

    with _cache_lock:
        cached = _memory_cache.get(repo_abs)
        if cached is None:
            cached = _load_disk_cache(repo_abs)
            if cached is not None:
                _memory_cache[repo_abs] = cached

        # 1. 缓存完全命中
        if not force_refresh and cached and cached.get('head_hash') == head_hash:
            elapsed_ms = round((time.perf_counter() - start_ts) * 1000, 1)
            return cached['commits'], {
                'mode': 'cache_hit',
                'head_hash': head_hash,
                'branch': branch,
                'added_count': 0,
                'total_commits': len(cached['commits']),
                'elapsed_ms': elapsed_ms,
                'updated_at': cached.get('updated_at', ''),
            }

        mode = 'full_rebuild'
        commits = None
        added_count = 0

        # 2. 尝试增量更新
        if not force_refresh and cached and cached.get('head_hash') and cached.get('commits'):
            old_head = cached['head_hash']
            rc_anc, _, _ = _run_git(['merge-base', '--is-ancestor', old_head, head_hash], repo_dir=repo_abs, timeout=15)
            if rc_anc == 0:
                # 纯前向新增提交
                new_commits = _fetch_commits_range(repo_abs, f'{old_head}..{head_hash}')
                commits = new_commits + cached['commits']
                added_count = len(new_commits)
                mode = 'incremental'
            else:
                # 历史发生 amend/rebase 或切换分支，尝试从 merge-base 复用旧历史
                rc_mb, mb_out, _ = _run_git(['merge-base', old_head, head_hash], repo_dir=repo_abs, timeout=15)
                merge_base = mb_out.strip() if rc_mb == 0 else ''
                if merge_base:
                    old_commits = cached['commits']
                    mb_idx = next((i for i, c in enumerate(old_commits) if c.get('hash') == merge_base), None)
                    if mb_idx is not None:
                        new_commits = _fetch_commits_range(repo_abs, f'{merge_base}..{head_hash}')
                        commits = new_commits + old_commits[mb_idx:]
                        added_count = len(new_commits)
                        mode = 'incremental_rebased'

        # 3. 全量重建
        if commits is None:
            commits = _fetch_commits_range(repo_abs, 'HEAD')
            added_count = len(commits)
            mode = 'full_rebuild'

        now_iso = datetime.now().isoformat(timespec='seconds')
        cache_obj = {
            'version': CACHE_VERSION,
            'repo_path': repo_abs,
            'branch': branch,
            'head_hash': head_hash,
            'updated_at': now_iso,
            'commits': commits,
        }
        _memory_cache[repo_abs] = cache_obj
        _save_disk_cache(repo_abs, cache_obj)

        elapsed_ms = round((time.perf_counter() - start_ts) * 1000, 1)
        return commits, {
            'mode': mode,
            'head_hash': head_hash,
            'branch': branch,
            'added_count': added_count,
            'total_commits': len(commits),
            'elapsed_ms': elapsed_ms,
            'updated_at': now_iso,
        }


def _get_unpushed_hashes(repo_dir):
    rc, out, _ = _run_git(['rev-list', '@{u}..HEAD'], repo_dir=repo_dir, timeout=10)
    if rc != 0:
        return None  # 无上游跟踪分支
    return set(line.strip() for line in out.splitlines() if line.strip())


def _get_ahead_behind(repo_dir):
    rc_up, up_out, _ = _run_git(['rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}'], repo_dir=repo_dir, timeout=10)
    if rc_up != 0 or not up_out.strip():
        return '', 0, 0
    remote_branch = up_out.strip()
    rc_ab, ab_out, _ = _run_git(['rev-list', '--left-right', '--count', f'{remote_branch}...HEAD'], repo_dir=repo_dir, timeout=10)
    if rc_ab == 0 and ab_out.strip():
        parts = ab_out.strip().split()
        if len(parts) == 2:
            try:
                return remote_branch, int(parts[1]), int(parts[0])
            except ValueError:
                pass
    return remote_branch, 0, 0


def _parse_working_status(repo_dir):
    rc, out, err = _run_git(['status', '--porcelain=v1', '-uall'], repo_dir=repo_dir, timeout=15)
    if rc != 0:
        raise RuntimeError(err.strip() or '读取 git status 失败')

    staged = []
    unstaged = []
    untracked = []
    conflicts = []

    for line in out.splitlines():
        if len(line) < 4:
            continue
        x = line[0]
        y = line[1]
        raw_path = line[3:]

        # 去掉可能存在的引号
        if raw_path.startswith('"') and raw_path.endswith('"'):
            raw_path = raw_path[1:-1]

        orig_path = None
        path = raw_path
        if ' -> ' in raw_path and (x in ('R', 'C') or y in ('R', 'C')):
            orig_path, path = raw_path.split(' -> ', 1)

        if x == '?' and y == '?':
            untracked.append({'path': path, 'status': '??'})
            continue

        if 'U' in (x, y) or (x == 'A' and y == 'A') or (x == 'D' and y == 'D'):
            conflicts.append({'path': path, 'status': x + y})
            continue

        if x != ' ':
            item = {'path': path, 'status': x}
            if orig_path:
                item['orig_path'] = orig_path
            staged.append(item)

        if y != ' ':
            unstaged.append({'path': path, 'status': y})

    return {
        'staged': staged,
        'unstaged': unstaged,
        'untracked': untracked,
        'conflicts': conflicts,
        'is_clean': not (staged or unstaged or untracked or conflicts),
    }


def _safe_repo_paths(repo_dir, paths):
    """
    校验前端传入的文件路径位于仓库内部，防止路径穿越。
    """
    repo_abs = os.path.abspath(repo_dir)
    safe = []
    for p in paths:
        if not isinstance(p, str) or not p.strip():
            continue
        norm = p.replace('\\', '/').lstrip('/')
        abs_p = os.path.abspath(os.path.join(repo_abs, norm))
        if abs_p == repo_abs or abs_p.startswith(repo_abs + os.sep):
            safe.append(norm)
    return safe


def get_git_overview_summary(repo_dir=None):
    """
    供 zCodeStatusApi 和前端概览使用的轻量 Git 摘要信息。
    """
    if repo_dir is None:
        repo_dir = get_repo_directory()
    repo_abs = os.path.abspath(repo_dir)

    if not _is_git_repo(repo_abs):
        return {
            'is_git_repo': False,
            'repo_path': repo_abs,
        }

    rc_br, br_out, _ = _run_git(['rev-parse', '--abbrev-ref', 'HEAD'], repo_dir=repo_abs, timeout=10)
    branch = br_out.strip() if rc_br == 0 else 'HEAD'

    rc_cnt, cnt_out, _ = _run_git(['rev-list', '--count', 'HEAD'], repo_dir=repo_abs, timeout=10)
    total_commits = int(cnt_out.strip()) if rc_cnt == 0 and cnt_out.strip().isdigit() else 0

    rc_head, head_out, _ = _run_git(
        ['log', '-1', '--format=%H%x1f%h%x1f%s%x1f%an%x1f%aI'],
        repo_dir=repo_abs,
        timeout=10
    )
    head_hash = head_short = head_subject = head_author = head_date = ''
    if rc_head == 0 and head_out.strip():
        hp = head_out.strip().split(FIELD_SEP)
        if len(hp) >= 5:
            head_hash, head_short, head_subject, head_author, head_date = hp[:5]

    remote_branch, ahead, behind = _get_ahead_behind(repo_abs)
    ws = _parse_working_status(repo_abs)

    return {
        'is_git_repo': True,
        'repo_path': repo_abs,
        'branch': branch,
        'remote_branch': remote_branch,
        'ahead': ahead,
        'behind': behind,
        'total_commits': total_commits,
        'head_hash': head_hash,
        'head_short': head_short,
        'head_subject': head_subject,
        'head_author': head_author,
        'head_date': head_date,
        'staged_count': len(ws['staged']),
        'unstaged_count': len(ws['unstaged']),
        'untracked_count': len(ws['untracked']),
        'conflict_count': len(ws['conflicts']),
        'is_clean': ws['is_clean'],
    }


def _compute_git_stats(commits, exclude_merges=False, top_n=20):
    merge_commits = sum(1 for c in commits if c.get('is_merge'))
    filtered = [c for c in commits if not (exclude_merges and c.get('is_merge'))]

    total_commits = len(filtered)
    total_insertions = 0
    total_deletions = 0
    total_files_touched = 0

    daily_map = defaultdict(lambda: {'commits': 0, 'insertions': 0, 'deletions': 0})
    weekly_map = defaultdict(lambda: {'commits': 0, 'insertions': 0, 'deletions': 0})
    monthly_map = defaultdict(lambda: {'commits': 0, 'insertions': 0, 'deletions': 0})
    hourly = [0] * 24
    weekday = [0] * 7  # 0=Mon .. 6=Sun

    authors_map = {}
    files_map = defaultdict(lambda: {'commits': 0, 'insertions': 0, 'deletions': 0})

    for c in filtered:
        ins = c.get('insertions', 0)
        dels = c.get('deletions', 0)
        f_cnt = c.get('files_changed', 0)

        total_insertions += ins
        total_deletions += dels
        total_files_touched += f_cnt

        ts = c.get('timestamp', 0)
        if ts:
            dt = datetime.fromtimestamp(ts)
            day_key = dt.strftime('%Y-%m-%d')
            iso_year, iso_week, _ = dt.isocalendar()
            week_key = f'{iso_year}-W{iso_week:02d}'
            month_key = dt.strftime('%Y-%m')

            daily_map[day_key]['commits'] += 1
            daily_map[day_key]['insertions'] += ins
            daily_map[day_key]['deletions'] += dels

            weekly_map[week_key]['commits'] += 1
            weekly_map[week_key]['insertions'] += ins
            weekly_map[week_key]['deletions'] += dels

            monthly_map[month_key]['commits'] += 1
            monthly_map[month_key]['insertions'] += ins
            monthly_map[month_key]['deletions'] += dels

            hourly[dt.hour] += 1
            weekday[dt.weekday()] += 1
        else:
            day_key = (c.get('author_date') or '')[:10]

        # Author stats
        a_name = c.get('author_name') or 'Unknown'
        a_email = c.get('author_email') or ''
        a_key = a_name.lower()
        if a_key not in authors_map:
            authors_map[a_key] = {
                'name': a_name,
                'email': a_email,
                'commits': 0,
                'insertions': 0,
                'deletions': 0,
                'days': set(),
                'first_ts': ts,
                'last_ts': ts,
                'first_date': c.get('author_date', ''),
                'last_date': c.get('author_date', ''),
            }
        a = authors_map[a_key]
        a['commits'] += 1
        a['insertions'] += ins
        a['deletions'] += dels
        if day_key:
            a['days'].add(day_key)
        if ts and (not a['first_ts'] or ts < a['first_ts']):
            a['first_ts'] = ts
            a['first_date'] = c.get('author_date', '')
        if ts and ts > a['last_ts']:
            a['last_ts'] = ts
            a['last_date'] = c.get('author_date', '')

        # File hotspots
        for f in c.get('files', []):
            fp = f.get('path')
            if not fp:
                continue
            files_map[fp]['commits'] += 1
            files_map[fp]['insertions'] += f.get('added', 0)
            files_map[fp]['deletions'] += f.get('deleted', 0)

    daily = [{'date': k, **v} for k, v in sorted(daily_map.items())]
    weekly = [{'week': k, **v} for k, v in sorted(weekly_map.items())]
    monthly = [{'month': k, **v} for k, v in sorted(monthly_map.items())]

    # 近一年热力图数据
    today = datetime.now().date()
    one_year_ago = today - timedelta(days=364)
    heatmap = []
    cur = one_year_ago
    while cur <= today:
        ds = cur.strftime('%Y-%m-%d')
        heatmap.append([ds, daily_map[ds]['commits'] if ds in daily_map else 0])
        cur += timedelta(days=1)

    authors = []
    for a in authors_map.values():
        authors.append({
            'name': a['name'],
            'email': a['email'],
            'commits': a['commits'],
            'insertions': a['insertions'],
            'deletions': a['deletions'],
            'net_lines': a['insertions'] - a['deletions'],
            'active_days': len(a['days']),
            'first_date': a['first_date'],
            'last_date': a['last_date'],
        })
    authors.sort(key=lambda x: x['commits'], reverse=True)

    file_hotspots = [
        {
            'path': fp,
            'commits': st['commits'],
            'insertions': st['insertions'],
            'deletions': st['deletions'],
            'total_changes': st['insertions'] + st['deletions'],
        }
        for fp, st in files_map.items()
    ]
    file_hotspots.sort(key=lambda x: (x['commits'], x['total_changes']), reverse=True)
    file_hotspots = file_hotspots[:40]

    def _compact_commit(c):
        return {
            'hash': c['hash'],
            'short_hash': c['short_hash'],
            'subject': c['subject'],
            'author_name': c['author_name'],
            'author_date': c['author_date'],
            'timestamp': c['timestamp'],
            'insertions': c['insertions'],
            'deletions': c['deletions'],
            'total_changes': c['total_changes'],
            'files_changed': c['files_changed'],
            'is_merge': c['is_merge'],
        }

    rankings = {
        'by_total_changes': [_compact_commit(c) for c in sorted(filtered, key=lambda x: x['total_changes'], reverse=True)[:top_n]],
        'by_insertions': [_compact_commit(c) for c in sorted(filtered, key=lambda x: x['insertions'], reverse=True)[:top_n]],
        'by_deletions': [_compact_commit(c) for c in sorted(filtered, key=lambda x: x['deletions'], reverse=True)[:top_n]],
        'by_files_changed': [_compact_commit(c) for c in sorted(filtered, key=lambda x: (x['files_changed'], x['total_changes']), reverse=True)[:top_n]],
    }

    first_commit_date = filtered[-1]['author_date'] if filtered else ''
    last_commit_date = filtered[0]['author_date'] if filtered else ''

    summary = {
        'total_commits': total_commits,
        'all_commits_including_merges': len(commits),
        'merge_commits': merge_commits,
        'total_authors': len(authors),
        'total_insertions': total_insertions,
        'total_deletions': total_deletions,
        'net_lines': total_insertions - total_deletions,
        'total_files_touched': total_files_touched,
        'active_days': len(daily_map),
        'first_commit_date': first_commit_date,
        'last_commit_date': last_commit_date,
        'avg_changes_per_commit': round((total_insertions + total_deletions) / total_commits, 1) if total_commits else 0,
        'avg_files_per_commit': round(total_files_touched / total_commits, 1) if total_commits else 0,
    }

    return {
        'summary': summary,
        'timeline': {
            'daily': daily,
            'weekly': weekly,
            'monthly': monthly,
        },
        'heatmap': {
            'range': [one_year_ago.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')],
            'data': heatmap,
        },
        'hourly': hourly,
        'weekday': weekday,
        'authors': authors,
        'file_hotspots': file_hotspots,
        'rankings': rankings,
    }


# ==================== API 路由 ====================

@git_bp.route('/api/summary', methods=['GET'])
def api_summary():
    try:
        info = get_git_overview_summary()
        return jsonify({'status': 'success', **info})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@git_bp.route('/api/stats', methods=['GET'])
def api_stats():
    repo_dir = get_repo_directory()
    force_refresh = request.args.get('refresh', '0').lower() in ('1', 'true', 'yes')
    exclude_merges = request.args.get('exclude_merges', '0').lower() in ('1', 'true', 'yes')
    try:
        top_n = max(5, min(100, int(request.args.get('top', 20))))
    except ValueError:
        top_n = 20

    try:
        commits, cache_info = get_cached_commits(repo_dir, force_refresh=force_refresh)
        if commits is None:
            return jsonify({'status': 'error', 'message': cache_info.get('error', '非 Git 仓库')}), 400

        stats = _compute_git_stats(commits, exclude_merges=exclude_merges, top_n=top_n)
        return jsonify({
            'status': 'success',
            'repo_path': repo_dir,
            'cache_info': cache_info,
            **stats,
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@git_bp.route('/api/commits', methods=['GET'])
def api_commits():
    repo_dir = get_repo_directory()
    force_refresh = request.args.get('refresh', '0').lower() in ('1', 'true', 'yes')
    exclude_merges = request.args.get('exclude_merges', '0').lower() in ('1', 'true', 'yes')
    search = (request.args.get('search') or '').strip().lower()
    author = (request.args.get('author') or '').strip().lower()
    try:
        page = max(1, int(request.args.get('page', 1)))
        page_size = max(10, min(100, int(request.args.get('page_size', 30))))
    except ValueError:
        page, page_size = 1, 30

    try:
        commits, cache_info = get_cached_commits(repo_dir, force_refresh=force_refresh)
        if commits is None:
            return jsonify({'status': 'error', 'message': cache_info.get('error', '非 Git 仓库')}), 400

        all_authors = sorted({c['author_name'] for c in commits if c.get('author_name')})
        unpushed_set = _get_unpushed_hashes(repo_dir)
        head_hash = cache_info.get('head_hash', '')

        filtered = []
        for c in commits:
            if exclude_merges and c.get('is_merge'):
                continue
            if author and c.get('author_name', '').lower() != author:
                continue
            if search:
                hay = f"{c['hash']} {c['short_hash']} {c['subject']} {c['body']} {c['author_name']}".lower()
                if search not in hay:
                    continue
            filtered.append(c)

        total = len(filtered)
        start = (page - 1) * page_size
        end = start + page_size
        page_items = []
        for c in filtered[start:end]:
            page_items.append({
                'hash': c['hash'],
                'short_hash': c['short_hash'],
                'parents': c['parents'],
                'is_merge': c['is_merge'],
                'is_head': c['hash'] == head_hash,
                'is_unpushed': (c['hash'] in unpushed_set) if unpushed_set is not None else True,
                'has_upstream': unpushed_set is not None,
                'author_name': c['author_name'],
                'author_email': c['author_email'],
                'author_date': c['author_date'],
                'timestamp': c['timestamp'],
                'subject': c['subject'],
                'body': c['body'],
                'files_changed': c['files_changed'],
                'insertions': c['insertions'],
                'deletions': c['deletions'],
                'total_changes': c['total_changes'],
            })

        return jsonify({
            'status': 'success',
            'repo_path': repo_dir,
            'head_hash': head_hash,
            'branch': cache_info.get('branch', ''),
            'cache_info': cache_info,
            'total': total,
            'page': page,
            'page_size': page_size,
            'total_pages': (total + page_size - 1) // page_size if total else 1,
            'authors': all_authors,
            'commits': page_items,
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@git_bp.route('/api/commit/<commit_hash>', methods=['GET'])
def api_commit_detail(commit_hash):
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    rc_v, resolved, err_v = _run_git(['rev-parse', '--verify', f'{commit_hash}^{{commit}}'], repo_dir=repo_dir, timeout=10)
    if rc_v != 0 or not resolved.strip():
        return jsonify({'status': 'error', 'message': f'未找到提交: {commit_hash}'}), 404
    full_hash = resolved.strip()

    fmt = '%x1e%H%x1f%h%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%aI%x1f%s%x1f%b%x1f'
    rc, out, err = _run_git(['show', full_hash, '--numstat', f'--format={fmt}'], repo_dir=repo_dir, timeout=30)
    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or '读取提交详情失败'}), 500

    parsed = _parse_git_log_output(out)
    if not parsed:
        return jsonify({'status': 'error', 'message': '解析提交详情失败'}), 500
    commit = parsed[0]

    # 获取 diff
    rc_d, diff_out, _ = _run_git(['show', full_hash, '--format=', '--patch'], repo_dir=repo_dir, timeout=30)
    diff_text = diff_out if rc_d == 0 else ''
    diff_truncated = False
    if len(diff_text.encode('utf-8', errors='ignore')) > MAX_DIFF_BYTES:
        diff_text = diff_text[:MAX_DIFF_BYTES] + '\n\n... [Diff 内容过大，已截断显示] ...'
        diff_truncated = True

    rc_head, head_out, _ = _run_git(['rev-parse', 'HEAD'], repo_dir=repo_dir, timeout=10)
    head_hash = head_out.strip() if rc_head == 0 else ''
    unpushed_set = _get_unpushed_hashes(repo_dir)

    commit['is_head'] = (full_hash == head_hash)
    commit['has_upstream'] = unpushed_set is not None
    commit['is_unpushed'] = (full_hash in unpushed_set) if unpushed_set is not None else True
    commit['diff'] = diff_text
    commit['diff_truncated'] = diff_truncated

    return jsonify({'status': 'success', 'commit': commit})


@git_bp.route('/api/commit/edit-message', methods=['POST'])
def api_edit_commit_message():
    """
    编辑指定提交的提交信息：
    - 若为 HEAD：使用 git commit --amend --only -F <msg_file>（不影响暂存区）
    - 若为历史提交：检查工作区干净且区间无 merge，使用非交互式 git rebase -i reword 重写
    """
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    payload = request.get_json(silent=True) or {}
    target_ref = (payload.get('hash') or '').strip()
    subject = (payload.get('subject') or '').strip()
    body = (payload.get('body') or '').rstrip()

    if not target_ref:
        return jsonify({'status': 'error', 'message': '缺少目标提交 hash'}), 400
    if not subject:
        return jsonify({'status': 'error', 'message': '提交标题（subject）不能为空'}), 400

    rc_t, resolved_target, _ = _run_git(['rev-parse', '--verify', f'{target_ref}^{{commit}}'], repo_dir=repo_dir, timeout=10)
    if rc_t != 0 or not resolved_target.strip():
        return jsonify({'status': 'error', 'message': f'无效的提交 hash: {target_ref}'}), 404
    target_hash = resolved_target.strip()

    rc_h, head_out, _ = _run_git(['rev-parse', 'HEAD'], repo_dir=repo_dir, timeout=10)
    if rc_h != 0 or not head_out.strip():
        return jsonify({'status': 'error', 'message': '无法获取当前 HEAD'}), 400
    head_hash = head_out.strip()

    full_message = f'{subject}\n\n{body}\n' if body else f'{subject}\n'

    temp_files = []
    try:
        # 写入 UTF-8 临时消息文件
        msg_fd, msg_path = tempfile.mkstemp(prefix='perseus_git_msg_', suffix='.txt')
        temp_files.append(msg_path)
        with os.fdopen(msg_fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(full_message)

        if target_hash == head_hash:
            # 情况 1：修改最新提交 (HEAD)，--only 确保不误提交当前已暂存文件
            rc, out, err = _run_git(['commit', '--amend', '--only', '-F', msg_path], repo_dir=repo_dir, timeout=30)
            if rc != 0:
                return jsonify({'status': 'error', 'message': err.strip() or out.strip() or '修改 HEAD 提交信息失败'}), 500
        else:
            # 情况 2：修改历史提交
            # 2.1 确认 target 是 HEAD 的祖先
            rc_anc, _, _ = _run_git(['merge-base', '--is-ancestor', target_hash, head_hash], repo_dir=repo_dir, timeout=15)
            if rc_anc != 0:
                return jsonify({'status': 'error', 'message': '目标提交不在当前分支历史中，无法编辑'}), 400

            # 2.2 要求工作区干净（允许未跟踪文件，但不能有已修改/已暂存的跟踪文件）
            ws = _parse_working_status(repo_dir)
            if ws['staged'] or ws['unstaged'] or ws['conflicts']:
                return jsonify({
                    'status': 'error',
                    'message': '工作区存在未提交的修改或暂存内容。请先提交或使用 Stash 暂存后，再编辑历史提交信息。'
                }), 400

            # 2.3 检查 target..HEAD 是否存在 merge 提交
            rc_m, m_out, _ = _run_git(['rev-list', '--merges', f'{target_hash}..HEAD'], repo_dir=repo_dir, timeout=15)
            if rc_m == 0 and m_out.strip():
                return jsonify({
                    'status': 'error',
                    'message': '目标提交之后存在 Merge 合并提交，为避免破坏分支拓扑结构，暂不支持自动重写该历史提交信息。'
                }), 400

            # 2.4 获取目标提交及其后代提交元数据，通过 git commit-tree + update-ref 原子重写提交信息
            # （由于仅修改提交信息，所有提交的 Tree 与文件内容完全不变，无需调用外部编辑器或 sh.exe，安全且不会产生冲突）
            meta_fmt = '%H%x1f%T%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cn%x1f%ce%x1f%cI%x1f%B'

            def _read_commit_meta(rev):
                rc_i, out_i, err_i = _run_git(['show', '-s', f'--format={meta_fmt}', rev], repo_dir=repo_dir, timeout=15)
                if rc_i != 0:
                    raise RuntimeError(err_i.strip() or f'读取提交 {rev} 元数据失败')
                parts = out_i.split(FIELD_SEP, 9)
                if len(parts) < 10:
                    raise RuntimeError(f'解析提交 {rev} 元数据失败')
                return {
                    'hash': parts[0].strip(),
                    'tree': parts[1].strip(),
                    'parents': parts[2].strip().split() if parts[2].strip() else [],
                    'an': parts[3],
                    'ae': parts[4],
                    'ad': parts[5].strip(),
                    'cn': parts[6],
                    'ce': parts[7],
                    'cd': parts[8].strip(),
                    'message': parts[9],
                }

            target_meta = _read_commit_meta(target_hash)
            if len(target_meta['parents']) > 1:
                return jsonify({
                    'status': 'error',
                    'message': '目标提交本身为 Merge 合并提交，暂不支持直接重写。'
                }), 400

            # 获取 target..HEAD 的所有线性后代提交（按从旧到新顺序）
            rc_desc, desc_out, err_desc = _run_git(['rev-list', '--reverse', f'{target_hash}..HEAD'], repo_dir=repo_dir, timeout=30)
            if rc_desc != 0:
                return jsonify({'status': 'error', 'message': err_desc.strip() or '获取后续提交列表失败'}), 500
            descendant_hashes = [h.strip() for h in desc_out.splitlines() if h.strip()]

            # 2.5 先使用新消息创建新的 target 提交对象
            ct_args = ['commit-tree', target_meta['tree']]
            for p_hash in target_meta['parents']:
                ct_args += ['-p', p_hash]
            ct_args += ['-F', msg_path]
            env_target = {
                'GIT_AUTHOR_NAME': target_meta['an'],
                'GIT_AUTHOR_EMAIL': target_meta['ae'],
                'GIT_AUTHOR_DATE': target_meta['ad'],
            }
            rc_ct, new_hash_out, err_ct = _run_git(ct_args, repo_dir=repo_dir, timeout=30, env_extra=env_target)
            if rc_ct != 0 or not new_hash_out.strip():
                return jsonify({'status': 'error', 'message': err_ct.strip() or '重写目标提交对象失败'}), 500
            prev_new_hash = new_hash_out.strip()

            # 2.6 依次重放每个后代提交（保持原 Tree、原提交信息、原 Author 与 Committer 元数据）
            for d_hash in descendant_hashes:
                dm = _read_commit_meta(d_hash)
                d_fd, d_msg_path = tempfile.mkstemp(prefix='perseus_git_replay_', suffix='.txt')
                temp_files.append(d_msg_path)
                with os.fdopen(d_fd, 'w', encoding='utf-8', newline='\n') as f:
                    f.write(dm['message'])
                env_d = {
                    'GIT_AUTHOR_NAME': dm['an'],
                    'GIT_AUTHOR_EMAIL': dm['ae'],
                    'GIT_AUTHOR_DATE': dm['ad'],
                    'GIT_COMMITTER_NAME': dm['cn'],
                    'GIT_COMMITTER_EMAIL': dm['ce'],
                    'GIT_COMMITTER_DATE': dm['cd'],
                }
                rc_d, d_new_out, err_d = _run_git(
                    ['commit-tree', dm['tree'], '-p', prev_new_hash, '-F', d_msg_path],
                    repo_dir=repo_dir,
                    timeout=30,
                    env_extra=env_d
                )
                if rc_d != 0 or not d_new_out.strip():
                    return jsonify({'status': 'error', 'message': err_d.strip() or f'重放提交 {d_hash[:7]} 失败'}), 500
                prev_new_hash = d_new_out.strip()

            # 2.7 原子更新 HEAD（compare-and-swap 校验旧 HEAD，防止并发冲突）
            rc_upd, _, err_upd = _run_git(
                ['update-ref', '-m', f'reword {target_hash[:7]}', 'HEAD', prev_new_hash, head_hash],
                repo_dir=repo_dir,
                timeout=15
            )
            if rc_upd != 0:
                return jsonify({'status': 'error', 'message': err_upd.strip() or '更新分支引用失败'}), 500

        # 刷新缓存
        _, cache_info = get_cached_commits(repo_dir, force_refresh=False)
        return jsonify({
            'status': 'success',
            'message': '提交信息已更新',
            'new_head': cache_info.get('head_hash', ''),
            'cache_info': cache_info,
        })
    finally:
        for p in temp_files:
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass


@git_bp.route('/api/status', methods=['GET'])
def api_status():
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    try:
        rc_br, br_out, _ = _run_git(['rev-parse', '--abbrev-ref', 'HEAD'], repo_dir=repo_dir, timeout=10)
        branch = br_out.strip() if rc_br == 0 else 'HEAD'
        remote_branch, ahead, behind = _get_ahead_behind(repo_dir)
        ws = _parse_working_status(repo_dir)

        rc_head, head_out, _ = _run_git(
            ['log', '-1', '--format=%H%x1f%h%x1f%s%x1f%b'],
            repo_dir=repo_dir,
            timeout=10
        )
        head_hash = head_short = head_subject = head_body = ''
        if rc_head == 0 and head_out:
            parts = head_out.split(FIELD_SEP, 3)
            if len(parts) >= 4:
                head_hash = parts[0].strip()
                head_short = parts[1].strip()
                head_subject = parts[2].strip()
                head_body = parts[3].strip()

        return jsonify({
            'status': 'success',
            'repo_path': repo_dir,
            'branch': branch,
            'remote_branch': remote_branch,
            'ahead': ahead,
            'behind': behind,
            'head_hash': head_hash,
            'head_short': head_short,
            'head_subject': head_subject,
            'head_body': head_body,
            **ws,
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@git_bp.route('/api/diff', methods=['GET'])
def api_diff():
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    path = (request.args.get('path') or '').strip()
    staged = request.args.get('staged', '0').lower() in ('1', 'true', 'yes')
    untracked = request.args.get('untracked', '0').lower() in ('1', 'true', 'yes')

    safe = _safe_repo_paths(repo_dir, [path])
    if not safe:
        return jsonify({'status': 'error', 'message': '无效的文件路径'}), 400
    rel_path = safe[0]

    if untracked:
        abs_p = os.path.join(repo_dir, rel_path)
        if not os.path.isfile(abs_p):
            return jsonify({'status': 'error', 'message': '文件不存在'}), 404
        try:
            size = os.path.getsize(abs_p)
            if size > MAX_DIFF_BYTES:
                with open(abs_p, 'r', encoding='utf-8', errors='replace') as f:
                    content = f.read(MAX_DIFF_BYTES)
                lines = [f'+{ln}' for ln in content.splitlines()]
                diff_text = f'--- /dev/null\n+++ b/{rel_path}\n@@ -0,0 +1,{len(lines)} @@\n' + '\n'.join(lines) + '\n... [文件过大，已截断] ...'
                truncated = True
            else:
                with open(abs_p, 'r', encoding='utf-8', errors='replace') as f:
                    content = f.read()
                lines = [f'+{ln}' for ln in content.splitlines()]
                diff_text = f'--- /dev/null\n+++ b/{rel_path}\n@@ -0,0 +1,{len(lines)} @@\n' + '\n'.join(lines)
                truncated = False
            return jsonify({'status': 'success', 'path': rel_path, 'diff': diff_text, 'truncated': truncated})
        except Exception as e:
            return jsonify({'status': 'error', 'message': str(e)}), 500

    args = ['diff', '--cached', '--', rel_path] if staged else ['diff', '--', rel_path]
    rc, out, err = _run_git(args, repo_dir=repo_dir, timeout=20)
    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or '获取 Diff 失败'}), 500

    truncated = False
    if len(out.encode('utf-8', errors='ignore')) > MAX_DIFF_BYTES:
        out = out[:MAX_DIFF_BYTES] + '\n\n... [Diff 内容过大，已截断显示] ...'
        truncated = True

    return jsonify({'status': 'success', 'path': rel_path, 'diff': out, 'truncated': truncated})


@git_bp.route('/api/stage', methods=['POST'])
def api_stage():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    stage_all = bool(payload.get('all'))
    paths = payload.get('paths') or []

    if stage_all:
        rc, out, err = _run_git(['add', '-A'], repo_dir=repo_dir, timeout=30)
    else:
        safe = _safe_repo_paths(repo_dir, paths)
        if not safe:
            return jsonify({'status': 'error', 'message': '请提供有效的文件路径'}), 400
        rc, out, err = _run_git(['add', '--'] + safe, repo_dir=repo_dir, timeout=30)

    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or out.strip() or '暂存失败'}), 500
    return jsonify({'status': 'success', 'message': '已暂存更改'})


@git_bp.route('/api/unstage', methods=['POST'])
def api_unstage():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    unstage_all = bool(payload.get('all'))
    paths = payload.get('paths') or []

    if unstage_all:
        rc, out, err = _run_git(['reset', 'HEAD'], repo_dir=repo_dir, timeout=30)
    else:
        safe = _safe_repo_paths(repo_dir, paths)
        if not safe:
            return jsonify({'status': 'error', 'message': '请提供有效的文件路径'}), 400
        rc, out, err = _run_git(['reset', 'HEAD', '--'] + safe, repo_dir=repo_dir, timeout=30)

    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or out.strip() or '取消暂存失败'}), 500
    return jsonify({'status': 'success', 'message': '已取消暂存'})


@git_bp.route('/api/discard', methods=['POST'])
def api_discard():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    paths = payload.get('paths') or []
    untracked = bool(payload.get('untracked'))

    safe = _safe_repo_paths(repo_dir, paths)
    if not safe:
        return jsonify({'status': 'error', 'message': '请提供有效的文件路径'}), 400

    if untracked:
        rc, out, err = _run_git(['clean', '-fd', '--'] + safe, repo_dir=repo_dir, timeout=30)
    else:
        rc, out, err = _run_git(['checkout', '--'] + safe, repo_dir=repo_dir, timeout=30)

    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or out.strip() or '放弃更改失败'}), 500
    return jsonify({'status': 'success', 'message': '已还原更改'})


@git_bp.route('/api/commit', methods=['POST'])
def api_create_commit():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    subject = (payload.get('subject') or '').strip()
    body = (payload.get('body') or '').rstrip()
    amend = bool(payload.get('amend'))

    if not subject:
        return jsonify({'status': 'error', 'message': '提交标题不能为空'}), 400

    full_message = f'{subject}\n\n{body}\n' if body else f'{subject}\n'
    msg_fd, msg_path = tempfile.mkstemp(prefix='perseus_git_commit_', suffix='.txt')
    try:
        with os.fdopen(msg_fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(full_message)

        args = ['commit', '--amend', '-F', msg_path] if amend else ['commit', '-F', msg_path]
        rc, out, err = _run_git(args, repo_dir=repo_dir, timeout=30)
        if rc != 0:
            return jsonify({'status': 'error', 'message': (err or out).strip() or '提交失败'}), 500

        _, cache_info = get_cached_commits(repo_dir, force_refresh=False)
        return jsonify({
            'status': 'success',
            'message': 'Amend 提交成功' if amend else '提交成功',
            'output': out.strip(),
            'cache_info': cache_info,
        })
    finally:
        try:
            if os.path.exists(msg_path):
                os.remove(msg_path)
        except Exception:
            pass


@git_bp.route('/api/branches', methods=['GET'])
def api_branches():
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    rc, out, err = _run_git(
        ['for-each-ref', '--sort=-committerdate', '--format=%(refname:short)%1f%(HEAD)%1f%(objectname:short)%1f%(upstream:short)%1f%(committerdate:iso8601)%1f%(subject)', 'refs/heads', 'refs/remotes'],
        repo_dir=repo_dir,
        timeout=15
    )
    if rc != 0:
        return jsonify({'status': 'error', 'message': err.strip() or '获取分支列表失败'}), 500

    local_branches = []
    remote_branches = []
    current_branch = ''
    for line in out.splitlines():
        parts = line.split(FIELD_SEP)
        if len(parts) < 6:
            continue
        name, head_mark, short_hash, upstream, date_str, subject = parts[:6]
        if name.endswith('/HEAD'):
            continue
        is_current = (head_mark.strip() == '*')
        if is_current:
            current_branch = name
        item = {
            'name': name,
            'current': is_current,
            'short_hash': short_hash,
            'upstream': upstream,
            'date': date_str,
            'subject': subject,
        }
        if '/' in name and not is_current and name.startswith('origin/'):
            remote_branches.append(item)
        else:
            local_branches.append(item)

    return jsonify({
        'status': 'success',
        'current': current_branch,
        'local': local_branches,
        'remote': remote_branches,
    })


@git_bp.route('/api/branch/checkout', methods=['POST'])
def api_branch_checkout():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    branch = (payload.get('branch') or '').strip()
    if not branch:
        return jsonify({'status': 'error', 'message': '分支名不能为空'}), 400

    rc, out, err = _run_git(['checkout', branch], repo_dir=repo_dir, timeout=30)
    if rc != 0:
        return jsonify({'status': 'error', 'message': (err or out).strip() or '切换分支失败'}), 500

    _, cache_info = get_cached_commits(repo_dir, force_refresh=False)
    return jsonify({'status': 'success', 'message': f'已切换到分支 {branch}', 'cache_info': cache_info})


@git_bp.route('/api/branch/create', methods=['POST'])
def api_branch_create():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    name = (payload.get('name') or '').strip()
    checkout = bool(payload.get('checkout', True))
    if not name:
        return jsonify({'status': 'error', 'message': '新分支名不能为空'}), 400

    args = ['checkout', '-b', name] if checkout else ['branch', name]
    rc, out, err = _run_git(args, repo_dir=repo_dir, timeout=30)
    if rc != 0:
        return jsonify({'status': 'error', 'message': (err or out).strip() or '创建分支失败'}), 500
    return jsonify({'status': 'success', 'message': f'已创建分支 {name}'})


@git_bp.route('/api/sync', methods=['POST'])
def api_sync():
    repo_dir = get_repo_directory()
    payload = request.get_json(silent=True) or {}
    action = (payload.get('action') or '').strip().lower()
    force_with_lease = bool(payload.get('force_with_lease'))

    if action == 'fetch':
        args = ['fetch', '--all', '--prune']
    elif action == 'pull':
        args = ['pull']
    elif action == 'push':
        args = ['push', '--force-with-lease'] if force_with_lease else ['push']
    else:
        return jsonify({'status': 'error', 'message': f'不支持的同步操作: {action}'}), 400

    rc, out, err = _run_git(args, repo_dir=repo_dir, timeout=90)
    if rc != 0:
        return jsonify({'status': 'error', 'message': (err or out).strip() or f'git {action} 失败'}), 500

    cache_info = None
    if action in ('pull', 'fetch'):
        _, cache_info = get_cached_commits(repo_dir, force_refresh=False)

    return jsonify({
        'status': 'success',
        'message': f'git {action} 执行成功',
        'output': (out + '\n' + err).strip(),
        'cache_info': cache_info,
    })


@git_bp.route('/api/stash', methods=['GET', 'POST'])
def api_stash():
    repo_dir = get_repo_directory()
    if not _is_git_repo(repo_dir):
        return jsonify({'status': 'error', 'message': '目标目录不是 Git 仓库'}), 400

    if request.method == 'GET':
        rc, out, err = _run_git(['stash', 'list', '--format=%gd%x1f%aI%x1f%gs'], repo_dir=repo_dir, timeout=15)
        if rc != 0:
            return jsonify({'status': 'error', 'message': err.strip() or '读取 Stash 失败'}), 500
        items = []
        for line in out.splitlines():
            parts = line.split(FIELD_SEP, 2)
            if len(parts) == 3:
                items.append({'ref': parts[0], 'date': parts[1], 'message': parts[2]})
        return jsonify({'status': 'success', 'stashes': items})

    payload = request.get_json(silent=True) or {}
    action = (payload.get('action') or '').strip().lower()
    ref = (payload.get('ref') or '').strip()
    message = (payload.get('message') or '').strip()

    if action == 'push':
        args = ['stash', 'push', '-u']
        if message:
            args += ['-m', message]
    elif action == 'pop':
        args = ['stash', 'pop'] + ([ref] if ref else [])
    elif action == 'apply':
        args = ['stash', 'apply'] + ([ref] if ref else [])
    elif action == 'drop':
        if not ref:
            return jsonify({'status': 'error', 'message': '删除 Stash 必须指定 ref'}), 400
        args = ['stash', 'drop', ref]
    else:
        return jsonify({'status': 'error', 'message': f'不支持的 Stash 操作: {action}'}), 400

    rc, out, err = _run_git(args, repo_dir=repo_dir, timeout=30)
    if rc != 0:
        return jsonify({'status': 'error', 'message': (err or out).strip() or f'stash {action} 失败'}), 500
    return jsonify({'status': 'success', 'message': f'stash {action} 执行成功', 'output': (out or err).strip()})


@git_bp.route('/', defaults={'filename': 'gitstats.html'}, methods=['GET'])
@git_bp.route('/<path:filename>', methods=['GET'])
def serve_git_ui(filename):
    webassets_dir = os.path.abspath(os.path.join(str(PROJECT_ROOT), 'webassets'))
    if not filename:
        filename = 'gitstats.html'
    target = os.path.join(webassets_dir, filename)
    if os.path.exists(target) and os.path.isfile(target):
        return send_from_directory(webassets_dir, filename)
    return send_from_directory(webassets_dir, 'gitstats.html')
