"""Audit monthly 2024 NYC311 reported Community Board, not event-level fairness.
No row-level downloads. The optional archive contains monthly SoQL grouped responses only.
"""
import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import urlopen
import unittest

KEYS = (('HPD', 'HEAT/HOT WATER'), ('DOT', 'Street Condition'), ('DEP', 'Noise'))
MONTHS = tuple(f'2024-{m:02d}' for m in range(1, 13))
# Source: audit_monthly_pilot.py, frozen Dec 8 2026 archive; see research/历史数据试采.md.
BASE = dict(zip(MONTHS, (
    (51325, 4980, 4209), (30316, 5839, 4402), (24805, 8102, 4744),
    (16199, 8428, 5323), (6821, 7147, 5704), (3514, 6747, 4027),
    (3379, 6091, 3468), (3105, 5608, 4030), (3350, 5101, 5549),
    (19650, 4260, 5580), (39368, 3630, 4573), (62918, 5225, 3930),
)))
LIMIT = 5000
API = 'https://data.cityofnewyork.us/resource/erm2-nwe9.json'
MISSING = 'UNKNOWN'


def query(month):
    idx = MONTHS.index(month)
    nxt = MONTHS[idx + 1] if idx < 11 else '2025-01'
    clauses = ' OR '.join(f"(agency='{a}' AND complaint_type='{c}')" for a, c in KEYS)
    return (f"SELECT agency, complaint_type, community_board, count(*) AS n "
            f"WHERE created_date >= '{month}-01T00:00:00' AND created_date < '{nxt}-01T00:00:00' "
            f"AND ({clauses}) GROUP BY agency, complaint_type, community_board "
            f"ORDER BY agency, complaint_type, community_board LIMIT {LIMIT}")


def fetch_month(month, directory):
    """Preserve the official aggregate query, retrieval time and response status locally."""
    from datetime import timezone
    url = API + '?' + urlencode({'$query': query(month)})
    # Do not overwrite past attempts. The collection may change after freezing.
    target = directory / f'community-{month}.json'
    with target.open('x', encoding='utf-8') as f:
        rec = dict(month=month, query=query(month), url=url,
                   retrieved=datetime.now(timezone.utc).isoformat())
        try:
            with urlopen(url, timeout=20) as response:
                rec.update(status='ok', rows=json.load(response))
        except (OSError, ValueError) as exc:
            rec.update(status='unavailable', error=str(exc))
        json.dump(rec, f, indent=2, ensure_ascii=False)
    return rec['status']


def geographic_flag(label):
    if label is None or not label.strip():
        return 'null_or_blank'
    if re.search(r'\bunspecified\b', label, flags=re.I):
        return 'explicit_unspecified'
    return 'reported_not_boundary_validated'


def groups(rec, month):
    if rec.get('query') != query(month) or rec.get('month') != month:
        raise ValueError(f'{month}: query or month mismatch')
    if rec.get('url') != API + '?' + urlencode({'$query': query(month)}):
        raise ValueError(f'{month}: unrecognized source URL')
    if not datetime.fromisoformat(rec['retrieved']).tzinfo:
        raise ValueError(f'{month}: timestamp must include timezone')
    rows = rec['rows']
    if not isinstance(rows, list) or not rows or len(rows) >= LIMIT:
        raise ValueError(f'{month}: empty, invalid, or possibly truncated response')
    out = {k: {} for k in KEYS}
    for row in rows:
        if set(row) - {'agency', 'complaint_type', 'community_board', 'n'}:
            raise ValueError(f'{month}: unexpected fields')
        key = row['agency'], row['complaint_type']
        board, val = row.get('community_board'), row['n']
        if (key not in out or (board is not None and not isinstance(board, str))
                or not re.fullmatch(r'[1-9][0-9]*', str(val)) or board in out[key]):
            raise ValueError(f'{month}: bad or duplicate aggregate')
        out[key][board] = int(val)
    if not all(out.values()):
        raise ValueError(f'{month}: incomplete categories')
    return out


def audit(directory=None):
    coverage, details = [], []
    for month in MONTHS:
        path = directory / f'community-{month}.json' if directory else None
        rec = json.loads(path.read_text(encoding='utf-8-sig')) if path and path.exists() else {}
        state = rec.get('status', 'unavailable')
        if state not in {'ok', 'unavailable'}:
            raise ValueError(f'{month}: invalid archive status')
        g = groups(rec, month) if state == 'ok' else None
        for key, frozen in zip(KEYS, BASE[month]):
            entries = g[key] if g else None
            total = sum(entries.values()) if entries else MISSING
            drift = total - frozen if entries else MISSING
            status = ('UNAVAILABLE' if entries is None else
                      'UNRECONCILED_TOTAL' if drift else 'FROZEN_COUNT_MATCH_ONLY')
            prefix = dict(month=month, agency=key[0], service=key[1])
            flag_counts = {k: MISSING for k in ('null_or_blank', 'explicit_unspecified',
                                               'reported_not_boundary_validated')}
            if entries is not None:
                flag_counts = dict.fromkeys(flag_counts, 0)
                for board, n in sorted(entries.items(), key=lambda x: (x[0] is not None, x[0] or '')):
                    flag = geographic_flag(board)
                    flag_counts[flag] += n
                    details.append(dict(**prefix, status=status, field_is_null=str(board is None),
                                        raw_community_board=board, geography_flag=flag, registrations=n))
            coverage.append(dict(**prefix, frozen_registrations=frozen, status=status,
                                 source_retrieved=rec.get('retrieved') if entries else MISSING,
                                 observed_registrations=total, difference=drift, **flag_counts,
                                 independent_eligible_events=MISSING,
                                 timely_effectively_served=MISSING, timely_effective_rate=MISSING))
    return coverage, details


def write(path, rows):
    with path.open('w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


class Checks(unittest.TestCase):
    def archive(self):
        m = MONTHS[0]
        return dict(month=m, status='ok', retrieved='2026-12-10T00:00:00+00:00', query=query(m),
                    url=API + '?' + urlencode({'$query': query(m)}), rows=[
            dict(agency=a, complaint_type=c, community_board='01 Test', n=str(n))
            for (a, c), n in zip(KEYS, BASE[m])])

    def test_missing_not_zero(self):
        rows, detail = audit()
        self.assertEqual(len(rows), 36)
        self.assertEqual(sum(x['frozen_registrations'] for x in rows), 391447)
        self.assertFalse(detail)
        self.assertTrue(all(x['observed_registrations'] == MISSING for x in rows))

    def test_distinct_geography_and_count_drift(self):
        from tempfile import TemporaryDirectory
        rec = self.archive()
        a = rec['rows'][0]
        rec['rows'] += [dict(a, community_board=k, n=1) for k in (None, ' ', 'Unspecified Test')]
        with TemporaryDirectory() as d:
            p = Path(d)
            (p / f"community-{rec['month']}.json").write_text(json.dumps(rec), encoding='utf-8')
            coverage, detail = audit(p)
            self.assertEqual(len(detail), 6)
            first = coverage[0]
            self.assertEqual(first['status'], 'UNRECONCILED_TOTAL')
            self.assertEqual((first['null_or_blank'], first['explicit_unspecified'], first['difference']), (2, 1, 3))
            self.assertEqual(coverage[1]['status'], 'FROZEN_COUNT_MATCH_ONLY')
            self.assertEqual(first['timely_effective_rate'], MISSING)

    def test_duplicate_truncation_and_bad_query(self):
        r = self.archive()
        original = r['rows'].copy()
        for v in (original + original[:1], original * LIMIT, [], original[1:]):
            r['rows'] = v
            with self.assertRaises(ValueError):
                groups(r, r['month'])
        r['rows'] = original
        r['query'] = 'wrong'
        with self.assertRaises(ValueError):
            groups(r, r['month'])


    def test_strict_check_and_detail_work_without_coverage_output(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            archive = Path(d)
            with self.assertRaisesRegex(SystemExit, 'monthly geography data unavailable'):
                main(['--archive', d, '--require-complete'])
            rec = self.archive()
            (archive / f"community-{rec['month']}.json").write_text(json.dumps(rec), encoding='utf-8')
            detail = archive / 'detail.csv'
            main(['--archive', d, '--detail', str(detail)])
            with detail.open(encoding='utf-8', newline='') as f:
                self.assertEqual(len(list(csv.DictReader(f))), 3)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='local folder of monthly community-YYYY-MM.json')
    parser.add_argument('--fetch-month', choices=MONTHS)
    parser.add_argument('--coverage', type=Path)
    parser.add_argument('--detail', type=Path, help='write local grouped detail only if present')
    parser.add_argument('--require-complete', action='store_true', help='fail unless all 36 frozen totals match')
    args = parser.parse_args(argv)
    if args.fetch_month:
        if args.archive is None:
            parser.error('--fetch-month requires --archive')
        if args.coverage or args.detail or args.require_complete:
            parser.error('--fetch-month cannot be combined with audit options')
        print(fetch_month(args.fetch_month, args.archive))
    elif args.coverage or args.detail or args.require_complete:
        coverage, detail = audit(args.archive)
        if args.require_complete and any(x['status'] != 'FROZEN_COUNT_MATCH_ONLY' for x in coverage):
            raise SystemExit('Not accepted: monthly geography data unavailable or totals drifted')
        if args.detail and not detail:
            raise SystemExit('No detail to write')
        if args.coverage:
            write(args.coverage, coverage)
        if args.detail:
            write(args.detail, detail)
    elif args.archive is not None:
        parser.error('--archive requires --fetch-month, --coverage, --detail or --require-complete')
    else:
        unittest.main(argv=[__file__], verbosity=2)


if __name__ == '__main__':
    main()
