#!/usr/bin/env python3
"""Bounded lossless image delivery maintenance. No spreadsheet/Google credentials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from encoder import canonical_url, derivatives, atomic_json, fetch_bytes, MAX_DOWNLOAD

MANAGED = re.compile(r'images/[a-f0-9]{64}-(320|640|1280)-lossless\.webp\Z')
PROTECTED_REPO = 'honeyminyard/tbc-images-dump'
DAY = 86400


def read(path, default):
    if not path.exists():
        return default
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError('Invalid state')
    return data


def safe_path(public, rel):
    if not isinstance(rel, str) or not MANAGED.fullmatch(rel):
        raise ValueError('Unmanaged path')
    base = public.resolve()
    target = public / rel
    if target.is_symlink() or not target.resolve().is_relative_to(base):
        raise ValueError('Unsafe image path')
    return target


def paths(entry):
    sizes = entry.get('sizes', {})
    if not isinstance(sizes, dict):
        raise ValueError('Invalid image metadata')
    return list(sizes.values())


def validate_manifest(data, public):
    if data.get('version') != 1 or not isinstance(data.get('images'), dict):
        raise ValueError('Invalid manifest')
    for url, item in data['images'].items():
        if canonical_url(url) != url or not isinstance(item, dict):
            raise ValueError('Unsupported source metadata')
        for rel in paths(item):
            safe_path(public, rel)
    return data


def catalogue_urls(data):
    products = data.get('products')
    if not isinstance(products, list) or not products:
        raise ValueError('Empty or malformed catalogue; cleanup blocked')
    urls = set()
    for p in products:
        if not isinstance(p, dict) or not isinstance(p.get('mainImage'), str) or not isinstance(p.get('additionalImages', []), list):
            raise ValueError('Invalid catalogue image schema')
        for value in [p['mainImage'], *p.get('additionalImages', [])]:
            if not isinstance(value, str):
                raise ValueError('Invalid image URL')
            normalized = canonical_url(value)
            if normalized:
                urls.add(normalized)
    if not urls:
        raise ValueError('No supported images; cleanup blocked')
    return urls


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError('Catalogue redirects are not supported')


def get_catalogue(config):
    u = urllib.parse.urlsplit(config['catalogue_url'])
    if u.scheme != 'https' or u.hostname not in config['catalogue_hosts'] or u.path != '/api/catalog' or u.username or u.password or u.port or u.query or u.fragment:
        raise ValueError('Invalid public catalogue endpoint')
    with urllib.request.build_opener(NoRedirect()).open(urllib.request.Request(u.geturl(), headers={'Cache-Control': 'no-cache', 'User-Agent': 'BearyCute-ImageAutomation/2'}), timeout=40) as r:
        body = r.read(MAX_DOWNLOAD + 1)
    if len(body) > MAX_DOWNLOAD:
        raise ValueError('Catalogue response too large')
    return json.loads(body)


def download(url, headers, config, sleep=time.sleep):
    """Retry transient download failures, never print raw exceptions/response bodies."""
    for attempt in range(config['max_download_attempts']):
        try:
            return fetch_bytes(url, {'Cache-Control': 'no-cache', **headers}, image=True)
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt + 1 == config['max_download_attempts']:
                raise
            delay = exc.headers.get('Retry-After', '') if exc.headers else ''
            sleep(min(30, int(delay)) if delay.isdigit() else 2 ** attempt)
        except (urllib.error.URLError, TimeoutError):
            if attempt + 1 == config['max_download_attempts']:
                raise
            sleep(2 ** attempt)


def size_of(root):
    return sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink()) if root.exists() else 0


def git_bytes(root):
    # Counts compressed Git objects with full history fetched by workflow.
    # A linked worktree/.git file is unsupported here rather than silently unmonitored.
    dot = root / '.git'
    if dot.is_file():
        raise ValueError('Linked worktree is not a supported storage-monitor target')
    return size_of(dot)


def valid_entry(item, public):
    if not item or item.get('encoding') != 'lossless' or set(item.get('sizes', {})) != {'320', '640', '1280'}:
        return False
    if set(item.get('derivativeSha256', {})) != set(paths(item)): return False
    for rel in paths(item):
        path = safe_path(public, rel)
        if not path.is_file() or not path.stat().st_size:
            return False
        expected = item.get('derivativeSha256', {}).get(rel)
        if expected and hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            return False
    return True


def timestamp(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def run_sync(root, data, cfg, fetcher=None, now=None):
    root = Path(root); public = root / 'public'; control = root / 'control'
    now = time.time() if now is None else now
    started = time.monotonic()
    if public.is_symlink() or control.is_symlink(): raise ValueError('Symlinked output directories are unsupported')
    public.mkdir(parents=True, exist_ok=True); control.mkdir(exist_ok=True)
    manifest_path = public / 'manifest.json'
    manifest = validate_manifest(read(manifest_path, {'version': 1, 'images': {}}), public)
    state = read(control / 'state.json', {'version': 2, 'sources': {}, 'retired': {}, 'orphans': {}})
    if state.get('version') != 2 or not all(isinstance(state.get(k), dict) for k in ['sources', 'retired', 'orphans']):
        raise ValueError('Invalid control state')
    urls = catalogue_urls(data)  # Fail before retirement/cleanup if upstream data is unusable.
    for item in state['retired'].values():
        for rel in paths(item['entry']): safe_path(public, rel)
    sources = state['sources']; retired = state['retired']; images = manifest['images']
    previous_count = state.get('lastSafeReferenceCount', len(urls))
    cleanup_allowed = len(urls) >= previous_count * (1 - cfg['max_catalogue_drop_fraction'])
    if cleanup_allowed: state['lastSafeReferenceCount'] = len(urls)
    warning = [] if cleanup_allowed else ['catalogue_drop_cleanup_paused']
    available = size_of(public); history = git_bytes(root)
    if available >= cfg['storage_warning_bytes']: warning.append('image_storage_warning')
    if history >= cfg['git_history_warning_bytes']: warning.append('git_history_warning')
    disk_blocked = available >= cfg['storage_stop_bytes'] or history >= cfg['git_history_stop_bytes']
    if disk_blocked: warning.append('generation_paused_storage_limit')
    report = {'version': 1, 'time': timestamp(now), 'referencedImages': len(urls), 'attempted': 0, 'generated': 0, 'unchanged': 0, 'failed': 0, 'deferred': 0, 'retired': 0, 'restored': 0, 'warnings': warning, 'failureSourceIds': []}
    # Restore retired images as soon as their URL returns; no permanent loss of a reactivated item.
    for url in sorted(urls):
        meta = sources.setdefault(url, {})
        meta.update(lastSeenAt=now, absentScans=0)
        meta.pop('absentSince', None)
        if url in retired:
            images[url] = retired.pop(url)['entry']; report['restored'] += 1
    if cleanup_allowed:
        for url in list(images):
            if url in urls: continue
            meta = sources.setdefault(url, {})
            meta.setdefault('absentSince', now); meta['absentScans'] = meta.get('absentScans', 0) + 1
            if now - meta['absentSince'] >= cfg['retire_after_days'] * DAY and meta['absentScans'] >= cfg['retire_after_successful_scans']:
                retired[url] = {'entry': images.pop(url), 'retiredAt': now}
                report['retired'] += 1
    candidates = sorted(urls, key=lambda u: (u in images, sources[u].get('lastAttemptAt', 0), u))
    changed = bool(report['retired'] or report['restored']); new_bytes = 0
    fetcher = fetcher or (lambda url, headers: download(url, headers, cfg))
    for url in candidates:
        if report['attempted'] >= cfg['max_sources_per_run']: break
        if time.monotonic() - started >= cfg['max_run_seconds']:
            warning.append('generation_paused_run_time_budget'); break
        prior = images.get(url); meta = sources[url]
        complete = valid_entry(prior, public)
        if complete and now - meta.get('checkedAt', 0) < cfg['recheck_hours'] * 3600: continue
        if disk_blocked or new_bytes >= cfg['max_run_generated_bytes']:
            report['deferred'] += 1; continue
        report['attempted'] += 1; meta['lastAttemptAt'] = now
        headers = {}
        if complete:
            if meta.get('etag'): headers['If-None-Match'] = meta['etag']
            if meta.get('lastModified'): headers['If-Modified-Since'] = meta['lastModified']
        try:
            content, response_headers = fetcher(url, headers)
            if content is None:
                if not complete: raise ValueError('Missing derivative cannot accept HTTP 304')
                result = prior
            else:
                digest = hashlib.sha256(content).hexdigest()
                if complete and digest == prior.get('sourceSha256'):
                    result = prior  # Same bytes, changed validators: no resize/re-encode.
                else:
                    # Generate into isolated staging. Failure/budget rejection never damages published files.
                    with tempfile.TemporaryDirectory(prefix='beary-images-') as tmp:
                        temp = Path(tmp); result = derivatives(content, temp / 'images')
                        additions = sum(max(0,(temp / rel).stat().st_size-(safe_path(public, rel).stat().st_size if safe_path(public, rel).exists() else 0)) for rel in paths(result))
                        files_added = sum(not safe_path(public, rel).exists() for rel in paths(result))
                        current_files = sum(1 for p in (public / 'images').glob('*.webp'))
                        if available + additions + 1048576 > cfg['storage_stop_bytes'] or new_bytes + additions > cfg['max_run_generated_bytes'] or current_files + files_added > cfg['max_derivative_files'] or history + new_bytes + additions + 1048576 > cfg['git_history_stop_bytes']:
                            report['deferred'] += 1
                            warning.append('generation_deferred_budget'); continue
                        checksums = {}
                        for rel in paths(result):
                            dest = safe_path(public, rel); blob = (temp / rel).read_bytes()
                            checksums[rel] = hashlib.sha256(blob).hexdigest()
                            dest.parent.mkdir(exist_ok=True)
                            # atomic_json is not used for image bytes; replace a complete temporary file.
                            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as f:
                                f.write(blob); pending = f.name
                            os.replace(pending, dest)
                        result['derivativeSha256'] = checksums
                        available += additions; new_bytes += additions
            if result != prior: images[url] = result; changed = True; report['generated'] += 1
            else: report['unchanged'] += 1
            meta.update(checkedAt=now, lastStatus='ok', failures=0,
                        etag=response_headers.get('ETag', meta.get('etag','') if content is None else ''), lastModified=response_headers.get('Last-Modified', meta.get('lastModified','') if content is None else ''))
        except Exception:
            meta['lastStatus'] = 'failed'; meta['failures'] = meta.get('failures', 0) + 1
            report['failed'] += 1
            report['failureSourceIds'].append(hashlib.sha256(url.encode()).hexdigest()[:12])
    if changed or not manifest_path.exists():
        manifest = {'version': 1, 'generatedAt': timestamp(now), 'images': images}
        atomic_json(manifest_path, manifest)
    # Orphans remain at their original URL during quarantine. No scheduled deletion.
    active_paths = {rel for item in images.values() for rel in paths(item)}
    for path in (public / 'images').glob('*.webp'):
        rel = 'images/' + path.name; safe_path(public, rel)
        if rel in active_paths: state['orphans'].pop(rel, None)
        else: state['orphans'].setdefault(rel, now)
    state['lastSuccessfulScan'] = now
    state['lastCleanupAllowed'] = cleanup_allowed
    atomic_json(control / 'state.json', state)
    report.update(activeEntries=len(images), retiredEntries=len(retired), imageFiles=sum(1 for p in (public / 'images').glob('*.webp')),
                  publicBytes=size_of(public), gitHistoryBytes=history, generatedBytes=new_bytes,
                  quarantinedFiles=len(state['orphans']), cleanupAllowed=cleanup_allowed)
    report['warnings'] = sorted(set(warning))
    atomic_json(public / 'health.json', report)  # Aggregate counters and opaque IDs only.
    return report


def purge(root, cfg, apply=False, now=None):
    """Opt-in cleanup only: never follows symlinks or touches an active derivative."""
    root = Path(root); public = root / 'public'; now = time.time() if now is None else now
    state = read(root / 'control/state.json', {})
    if not state.get('lastCleanupAllowed') or not state.get('lastSuccessfulScan') or now - state['lastSuccessfulScan'] > DAY:
        raise ValueError('Fresh successful scan required before deletion')
    # Explicit deletion additionally requires a currently valid catalogue in CLI, not this helper alone.
    manifest = validate_manifest(read(public / 'manifest.json', {}), public)
    used = {p for item in manifest['images'].values() for p in paths(item)}
    # Retired metadata is protected for another 30 days after retirement, independently of orphan age.
    protected = {p for item in state.get('retired', {}).values() if now - item['retiredAt'] < cfg['delete_grace_days'] * DAY for p in paths(item['entry'])}
    eligible = [p for p, since in state.get('orphans', {}).items() if p not in used and p not in protected and now - since >= cfg['delete_grace_days'] * DAY]
    for rel in eligible: safe_path(public, rel)
    atomic_json(root / 'control/cleanup-plan.json', {'time': timestamp(now), 'files': sorted(eligible), 'applied': apply})
    if apply:
        for rel in eligible:
            safe_path(public, rel).unlink(missing_ok=True); state['orphans'].pop(rel, None)
        # Removing files from the tree does NOT remove them from Git history.
        atomic_json(root / 'control/state.json', state)
    return {'eligibleFiles': len(eligible), 'applied': apply, 'planPath':'control/cleanup-plan.json'}


def export_bundle(root, target):
    root = Path(root); target = Path(target)
    if target.exists(): raise ValueError('Export destination must be a new directory')
    manifest = validate_manifest(read(root / 'public/manifest.json', {}), root / 'public')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='beary-export-') as tmp:
        staging = Path(tmp) / 'bundle'; staging.mkdir()
        for item in manifest['images'].values():
            for rel in paths(item):
                src = safe_path(root / 'public', rel); dest = staging / rel
                if not src.is_file(): raise ValueError('Missing active derivative; export aborted')
                expected = item.get('derivativeSha256', {}).get(rel)
                if expected and hashlib.sha256(src.read_bytes()).hexdigest() != expected: raise ValueError('Export integrity failure')
                dest.parent.mkdir(exist_ok=True); shutil.copy2(src, dest)
        atomic_json(staging / 'manifest.json', manifest)
        os.replace(staging, target)
    return {'exportedSources': len(manifest['images'])}


def config(path):
    cfg = read(Path(path), {})
    for key in ['max_sources_per_run', 'max_download_attempts', 'recheck_hours', 'retire_after_days', 'retire_after_successful_scans', 'delete_grace_days', 'max_run_generated_bytes', 'storage_warning_bytes', 'storage_stop_bytes', 'git_history_warning_bytes', 'git_history_stop_bytes', 'max_derivative_files', 'max_run_seconds']:
        if not isinstance(cfg.get(key), int) or cfg[key] < 1: raise ValueError('Invalid positive policy setting')
    if cfg['max_run_seconds'] > 1200: raise ValueError('Run duration budget exceeds safe workflow timeout margin')
    if cfg['max_sources_per_run'] > 48 or cfg['max_download_attempts'] > 3 or not 0 < cfg.get('max_catalogue_drop_fraction', 0) < 1:
        raise ValueError('Unsafe policy setting')
    if cfg['storage_warning_bytes'] >= cfg['storage_stop_bytes'] or cfg['git_history_warning_bytes'] >= cfg['git_history_stop_bytes']:
        raise ValueError('Invalid storage thresholds')
    return cfg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='config.json'); parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--mode', choices=['sync', 'cleanup-plan', 'cleanup-apply', 'export'], default='sync')
    parser.add_argument('--export-to', type=Path)
    args = parser.parse_args()
    try:
        if os.environ.get('GITHUB_REPOSITORY', '').lower() == PROTECTED_REPO:
            raise ValueError('Original image repository is protected')
        cfg = config(args.config)
        if args.mode == 'export':
            if not args.export_to: raise ValueError('Export directory required')
            result = export_bundle(args.root, args.export_to)
        else:
            data = get_catalogue(cfg)
            result = run_sync(args.root, data, cfg)
            if args.mode.startswith('cleanup'):
                result['maintenance'] = purge(args.root, cfg, apply=args.mode == 'cleanup-apply')
        print(json.dumps(result))
        if os.environ.get('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as f:
                f.write('## Image automation\n\n```json\n'+json.dumps(result, indent=2)+'\n```\n')
        if result.get('failed') or result.get('warnings'):
            print('::warning::Image optimization needs attention; originals remain available. See aggregate health.json and run summary.')
            return 2  # Workflow commits retained successes first, then marks failure visibly.
        return 0
    except Exception:
        # Never echo credentials, private records, upstream response bodies or source URL query strings.
        print('::error::Image automation stopped safely. Previous published images retained. Check endpoint, permissions, storage and configuration; rerun after correction.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
