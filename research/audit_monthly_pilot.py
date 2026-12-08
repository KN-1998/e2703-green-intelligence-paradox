"""Audit the existing NYC311 grouped-response pilot. No network calls or imputation."""
import calendar
import collections
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent / 'pilot'
KEYS = (('HPD', 'HEAT/HOT WATER'), ('DOT', 'Street Condition'), ('DEP', 'Noise'))

def audit():
    statuses = collections.Counter()
    complete = {}
    for f in sorted(ROOT.glob('*month*.json')):
        d = json.loads(f.read_text(encoding='utf-8-sig'))
        statuses[d.get('status')] += 1
        if d.get('status') != 'ok':
            continue
        month = d['month']
        y, m = map(int, month.split('-'))
        following = f'{y + (m == 12):04d}-{m % 12 + 1:02d}'
        q = ' '.join(d['query'].lower().split())
        assert f"created_date >= '{month}-01t00:00:00'" in q, f
        assert f"created_date < '{following}-01t00:00:00'" in q, f
        assert 'group by agency,complaint_type' in q and 'count(*) as n' in q, f
        rows = d['rows']
        groups = {(a['agency'], a['complaint_type']): int(a['n']) for a in rows}
        assert len(groups) == len(rows) and all(n >= 0 for n in groups.values()), f
        if not all(k in groups for k in KEYS):
            print('INCOMPLETE GROUPS', month, f.name)
            continue
        v = tuple(groups[k] for k in KEYS)
        if month in complete:
            assert complete[month][0] == v, ('conflicting successful queries', month, f)
            complete[month][1].append(f.name)
        else:
            complete[month] = (v, [f.name])
    print('status counts:', dict(statuses))
    print('| Month | HPD | DOT | DEP | Source |\n|---|---:|---:|---:|---|')
    for month, (v, files) in sorted(complete.items()):
        print(f'| {month} | {v[0]} | {v[1]} | {v[2]} | {", ".join(files)} |')
    for y in range(2023, 2027):
        months = [f'{y}-{m:02d}' for m in range(1, 13 if y != 2026 else 12)]
        obs = [complete[m][0] for m in months if m in complete]
        print(y, 'coverage', len(obs), '/', len(months), 'observed sums', tuple(sum(v[i] for v in obs) for i in range(3)) if obs else 'NA', 'missing', ','.join(m for m in months if m not in complete))
    print('2024 same-month forecast evaluated on available 2025 months (not full-year):')
    pairs = [(complete[m][0], complete['2024'+m[4:]][0]) for m in sorted(complete) if m.startswith('2025-') and '2024'+m[4:] in complete]
    for i, key in enumerate(KEYS):
        errors = [abs(a[i]-b[i]) for a,b in pairs]
        print(key, 'n', len(pairs), 'MAE', sum(errors)/len(errors), 'WAPE', sum(errors)/sum(a[i] for a,b in pairs), 'peak abs error', max(errors))
    return complete

if __name__ == '__main__':
    audit()
