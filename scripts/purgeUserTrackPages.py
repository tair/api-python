#!/usr/bin/python
"""
Daily cron to purge expired rows from UserTrackPages.

UserTrackPages is the 24-hour "already paid" cache for individual-bucket metering:
the proxy calls GET /subscriptions/track_page and only a "Cached" answer (an entry
for that party and URI less than 24 hours old) skips the charge. "Expired" and
"New" behave the same, and cacheNewTrackingPage reuses an expired row by updating
its timestamp, so a row older than 24 hours has no further use. Nothing else reads
the table (usage statistics come from the proxy page-view logs). Until this job
existed nothing deleted rows, so the table only grew.

This deletes rows whose timestamp is older than the retention window (default
48 hours: 24 hours of cache plus a margin for clock or timezone skew, since
timestamps are written with naive datetime.now()). The window may not be set
below 25 hours, so a live cache entry is never removed.

Rows are deleted in primary-key ranges (default 10,000 ids per DELETE), each
committed on its own, so no statement holds locks for long and an interrupted
run simply resumes on the next one. Rows written while the job runs are newer
than the cutoff and are left alone.

Usage:
  python scripts/purgeUserTrackPages.py                      # delete rows older than 48 hours
  python scripts/purgeUserTrackPages.py --dry-run            # only count what would be deleted
  python scripts/purgeUserTrackPages.py --hours 72
  python scripts/purgeUserTrackPages.py --batch-size 5000 --pause 0.5

Run once per day via cron, e.g.:
  30 3 * * * cd /var/www/api-python && python scripts/purgeUserTrackPages.py >> /var/log/api/purge_user_track_pages.log 2>&1
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta

# -----------------------------------------------------------------------------
# Logging: every line prefixed with timestamp
# -----------------------------------------------------------------------------
def log(msg):
    print(datetime.now().strftime('%Y-%m-%d %H:%M:%S') + ' ' + msg)
    sys.stdout.flush()

# -----------------------------------------------------------------------------
# Config
# -----------------------------------------------------------------------------
DEFAULT_RETENTION_HOURS = 48
# The proxy treats an entry as "Cached" for 24 hours; never delete inside that.
MIN_RETENTION_HOURS = 25
DEFAULT_BATCH_SIZE = 10000
TABLE = 'UserTrackPages'
PK = 'userTrackPagesId'


def bootstrap_django():
    """Load Django so we use the database settings of the current instance."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(script_dir)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'paywall2.settings')
    import django
    django.setup()


def parse_args(argv):
    parser = argparse.ArgumentParser(description='Purge expired UserTrackPages rows.')
    parser.add_argument('--hours', type=int, default=DEFAULT_RETENTION_HOURS,
                        help='delete rows older than this many hours (default %d, minimum %d)'
                             % (DEFAULT_RETENTION_HOURS, MIN_RETENTION_HOURS))
    parser.add_argument('--batch-size', type=int, default=DEFAULT_BATCH_SIZE,
                        help='primary-key range covered by each DELETE (default %d)' % DEFAULT_BATCH_SIZE)
    parser.add_argument('--pause', type=float, default=0.0,
                        help='seconds to sleep between batches (default 0)')
    parser.add_argument('--dry-run', action='store_true',
                        help='only count the rows that would be deleted')
    args = parser.parse_args(argv)
    if args.hours < MIN_RETENTION_HOURS:
        parser.error('--hours must be at least %d: newer rows are live 24-hour cache entries'
                     % MIN_RETENTION_HOURS)
    if args.batch_size < 1:
        parser.error('--batch-size must be positive')
    if args.pause < 0:
        parser.error('--pause cannot be negative')
    return args


def purge(cursor, cutoff, batch_size, dry_run=False, pause=0.0):
    """Delete (or with dry_run, count) rows with timestamp < cutoff, one PK range
    at a time. Returns the number of rows deleted (or that would be)."""
    cursor.execute('SELECT MIN(%s), MAX(%s) FROM %s' % (PK, PK, TABLE))
    lo, hi = cursor.fetchone()
    if lo is None:
        log('Table %s is empty' % TABLE)
        return 0
    log('Scanning %s ids %d..%d in ranges of %d' % (TABLE, lo, hi, batch_size))

    where = '%s >= %%s AND %s < %%s AND timestamp < %%s' % (PK, PK)
    if dry_run:
        sql = 'SELECT COUNT(*) FROM %s WHERE %s' % (TABLE, where)
    else:
        sql = 'DELETE FROM %s WHERE %s' % (TABLE, where)

    total = 0
    batches = 0
    start = lo
    while start <= hi:
        end = start + batch_size
        cursor.execute(sql, [start, end, cutoff])
        n = cursor.fetchone()[0] if dry_run else cursor.rowcount
        total += n
        batches += 1
        if batches % 100 == 0:
            log('  ... %d ranges done, up to id %d, %d rows so far' % (batches, end - 1, total))
        start = end
        if pause and n and start <= hi:
            time.sleep(pause)
    return total


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    bootstrap_django()
    from django.db import connection

    # Timestamps are written with naive datetime.now() and stored as-is, so the
    # cutoff is computed the same way and passed as a plain string, not through
    # Django's time zone conversion.
    cutoff = (datetime.now() - timedelta(hours=args.hours)).strftime('%Y-%m-%d %H:%M:%S')
    suffix = ' (dry run)' if args.dry_run else ''
    log('Purging %s rows with timestamp < %s (older than %d hours)%s'
        % (TABLE, cutoff, args.hours, suffix))

    started = time.time()
    try:
        cursor = connection.cursor()
        try:
            total = purge(cursor, cutoff, args.batch_size, dry_run=args.dry_run, pause=args.pause)
        finally:
            cursor.close()
    except Exception:
        import traceback
        log('[fatal] purge aborted:\n%s' % traceback.format_exc())
        sys.exit(1)

    log('Purge %s: %d rows %s in %.1fs%s'
        % (TABLE, total, 'would be deleted' if args.dry_run else 'deleted',
           time.time() - started, suffix))


if __name__ == '__main__':
    main()
