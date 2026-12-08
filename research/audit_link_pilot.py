"""Audit local v0.7 captures without printing or publishing any row identifiers."""
from collections import Counter
from itertools import chain
import json
from pathlib import Path

ROOT = Path(__file__).with_name('pilot')
DAYS = {'2024-01-08': 1659, '2024-04-01': 1217, '2024-07-01': 500, '2024-10-07': 593}
GROUP_FIELDS = ('agency', 'complaint_type', 'borough')
LINK_DAYS = {'2024-01-08': 10, '2024-10-07': 5}


def load(name):
    return json.loads((ROOT / ('v07-' + name)).read_text(encoding='utf-8-sig'))


def main():
    all_keys, n_groups = set(), 0
    for day, expected in DAYS.items():
        g = load('311-daily-audit' if day == '2024-01-08' else f'day-{day}.json')
        rows = g if isinstance(g, list) else g['rows']
        groups = {tuple(r[k] for k in GROUP_FIELDS): int(r['n']) for r in rows}
        assert len(groups) == len(rows)
        assert sum(groups.values()) == expected
        assert all(r['n'] == r['keyed'] == r['ids'] for r in rows)
        n_groups += len(groups)
        d = load(f'keys-{day}.json')
        if d['status'] != 'ok':
            t = load(f'identity-total-{day}.json')
            assert t['status'] == 'ok' and len(t['rows']) == 1
            assert all(int(t['rows'][0][k]) == expected for k in ('n', 'keyed', 'ids'))
            print(day, expected, 'aggregate within-day key audit; no cross-day key check')
            continue
        assert len(d['rows']) == expected < int(d['query']['$limit'])
        assert Counter(tuple(r[k] for k in GROUP_FIELDS) for r in d['rows']) == groups
        keys = {r['unique_key'] for r in d['rows']}
        assert all(keys) and len(keys) == expected and not all_keys.intersection(keys)
        all_keys.update(keys)
        print(day, expected, 'within-day and with other projected days')
    assert n_groups == 61 and len(all_keys) == 3469
    plan = load('link-query-plan.json')['plan']
    for day, expected_flagged in LINK_DAYS.items():
        planned = set(chain.from_iterable(o['keys'] for o in plan if o['label'].startswith(f'hpd-exact-{day}-')))
        assert len(planned) == 20
        source = load(f'keys-{day}.json')['rows']
        assert planned <= {r['unique_key'] for r in source if r['agency'] == 'HPD' and r['complaint_type'] == 'HEAT/HOT WATER'}
        checked, observed = set(), {}
        for path in sorted(ROOT.glob(f'v07-hpd-exact-{day}-*.json')):
            d = load(path.name.removeprefix('v07-'))
            if d['status'] != 'ok':
                continue
            keys = set(d.get('keys', d.get('ids', [])))
            assert keys and keys <= planned and len(d['rows']) < int(d['query']['$limit'])
            assert all(r['unique_key'] in keys for r in d['rows'])
            checked |= keys
            for row in d['rows']:
                if row['problem_id'] in observed:
                    assert observed[row['problem_id']] == row
                observed[row['problem_id']] = row
        selection = list(observed.values())
        assert all(r['major_category'] == 'HEAT/HOT WATER' and r['received_date'][:10] == day for r in selection)
        linked = {r['unique_key'] for r in selection}
        complaints = {r['complaint_id'] for r in selection}
        flags = Counter(r['problem_duplicate_flag'] for r in selection)
        assert checked == planned == linked and len(complaints) == len(selection) == 20
        assert flags == {'Y': expected_flagged, 'N': 20 - expected_flagged}
        print(day, 'planned', len(planned), 'covered requests', len(checked), 'matched requests',
              len(linked), 'HPD problems', len(selection),
              'complaints', len(complaints), 'duplicate flags', dict(sorted(flags.items())))
        f = ROOT / f'v07-hpd-reverse-{day}.json'
        if not f.is_file():
            raise FileNotFoundError(f)
        rev = load(f.name.removeprefix('v07-'))
        if rev['status'] == 'ok':
            assert len(rev['rows']) < int(rev['query']['$limit'])
            for r in rev['rows']:
                assert r['complaint_id'] in rev['ids']
            counts = Counter(r['complaint_id'] for r in rev['rows'])
            assert day == '2024-10-07' and len(counts) == 5 and set(counts.values()) == {1}
            print(day, 'reverse-query complaint multiplicities', dict(sorted(Counter(counts.values()).items())))
        else:
            assert day == '2024-01-08' and rev.get('http') == 503
            print(day, 'reverse query unavailable', rev.get('http'))
    print('PASS: local capture checks; not an audit of true events or annual unique keys.')


if __name__ == '__main__':
    main()
