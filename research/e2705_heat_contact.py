"""NYCHVS 2023 D.3 audit: weighted contact bounds, not physical service outcomes."""
import argparse
import csv
import hashlib
import json
import unittest
from collections import Counter
from fractions import Fraction as Q
from pathlib import Path

from e2705_evidence_checks import difference, gate, loss_counts

COLUMNS = {'TENURE', 'NOHEAT', 'NOHEAT_NUM', 'FIX_311', 'I_NOHEAT_NUM', 'FW'}


def summarize(rows, *, reported_only=False):
    """Aggregate one vote per eligible occupied rental unit, weighted with FW."""
    counts, weights = Counter(), Counter()
    for row in rows:
        if row['TENURE'] not in ('1', '2'):
            raise ValueError('Unexpected TENURE')
        if row['TENURE'] != '1':
            continue
        if row['NOHEAT_NUM'] not in ('-3', '-2', '0', '1', '2', '3', '4'):
            raise ValueError('Unexpected renter NOHEAT_NUM')
        if row['NOHEAT_NUM'] not in ('1', '2', '3', '4'):
            continue
        if row['NOHEAT'] != '1' or row['I_NOHEAT_NUM'] not in ('0', '1'):
            raise ValueError('Inconsistent eligible unit')
        if reported_only and row['I_NOHEAT_NUM'] == '1':
            continue
        status = {'1': 'yes', '2': 'no', '-1': 'unknown'}.get(row['FIX_311'])
        if status is None:
            raise ValueError('Unexpected FIX_311 for eligible renter')
        weight = Q(row['FW'])
        if weight <= 0:
            raise ValueError('Eligible unit has nonpositive FW')
        counts[status] += 1
        weights[status] += weight
    total = sum(weights.values())
    if not total:
        raise ValueError('Eligible denominator is empty')
    lo, hi = loss_counts(total, weights['yes'], weights['unknown'])
    return dict(sample_units=sum(counts.values()),
                counts={k: counts[k] for k in ('yes', 'no', 'unknown')},
                weighted_units={k: f'{float(weights[k]):.8f}' for k in ('yes', 'no', 'unknown')},
                total_weight=f'{float(total):.8f}',
                contact_lower_pct=f'{float(lo * 100):.8f}',
                contact_upper_pct=f'{float(hi * 100):.8f}')


def recompute(path):
    digest = hashlib.file_digest if hasattr(hashlib, 'file_digest') else None
    with path.open('rb') as f:
        sha = digest(f, 'sha256').hexdigest() if digest else hashlib.sha256(f.read()).hexdigest()
    if sha != SOURCE_SHA256:
        raise ValueError('Not the fully verified 2023 occupied PUF snapshot')
    with path.open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not COLUMNS <= set(reader.fieldnames or ()):
            raise ValueError('Missing expected NYCHVS fields')
        rows = list(reader)
    if any(None in r or None in r.values() for r in rows):
        raise ValueError('Malformed or truncated CSV record')
    return dict(source_sha256=sha, occupied_records=len(rows),
                all_eligible=summarize(rows),
                exclude_allocated_noheat_num=summarize(rows, reported_only=True))


def community_example():
    """Constructed common eligible population, same strata, synthetic unit weights."""
    h1, h2 = (90, 10, 0), (10, 1, 0)
    s1, s2 = (90, 2, 0), (10, 1, 2)
    def pool(a, b):
        return tuple(x + y for x, y in zip(a, b))
    return {name: difference(loss_counts(*s), loss_counts(*h))
            for name, h, s in [('pooled', pool(h1, h2), pool(s1, s2)),
                               ('stratum_1', h1, s1), ('stratum_2', h2, s2)]}


class Checks(unittest.TestCase):
    @staticmethod
    def row(fix, fw='1', tenure='1', count='1', alloc='0'):
        return dict(TENURE=tenure, NOHEAT='1', NOHEAT_NUM=count,
                    FIX_311=fix, I_NOHEAT_NUM=alloc, FW=fw)

    def test_weighted_missing_bounds(self):
        rows = [self.row('1', '2'), self.row('2', '5'), self.row('-1', '3', alloc='1'),
                self.row('-2', tenure='2'), self.row('-2', count='0')]
        actual = summarize(rows)
        self.assertEqual(actual['counts'], {'yes': 1, 'no': 1, 'unknown': 1})
        self.assertEqual((actual['contact_lower_pct'], actual['contact_upper_pct']),
                         ('20.00000000', '50.00000000'))
        self.assertEqual(summarize(rows, reported_only=True)['sample_units'], 2)

    def test_invalid_or_absent_denominator(self):
        for rows in ([], [self.row('1', '0')], [self.row('-2')]):
            with self.assertRaises(ValueError):
                summarize(rows)

    def test_partial_file_is_rejected_before_parsing(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            path = Path(d) / 'incomplete.csv'
            path.write_text('TENURE,NOHEAT\n1,1\n', encoding='utf8')
            with self.assertRaisesRegex(ValueError, 'snapshot'):
                recompute(path)

    def test_pooled_nonloss_cannot_clear_subgroup(self):
        bounds = community_example()
        self.assertEqual(bounds['pooled'], (Q(-8, 100), Q(-6, 100)))
        self.assertEqual(bounds['stratum_2'], (Q(0), Q(1, 5)))
        self.assertEqual([gate(x) for x in bounds.values()], ['PASS', 'PASS', 'UNKNOWN'])


SOURCE_SHA256 = 'a3ea29294d9198f3a267b5e7e9db5106290d0a0687fdb8c1fd1bd1f65dd90776'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('occupied_puf', type=Path, nargs='?')
    args = parser.parse_args()
    if args.occupied_puf is None:
        unittest.main(argv=[__file__], verbosity=2)
    else:
        print(json.dumps(recompute(args.occupied_puf), indent=2))


if __name__ == '__main__':
    main()
