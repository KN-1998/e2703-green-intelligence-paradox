"""Reconcile NYC 311 reported community labels to official CD/JIA codes.

This audits aggregate registrations only; it does not infer event-level service,
need, benefit, or fairness. Run from any directory with the repository's Python.
"""
import argparse
import csv
import json
import re
import unittest
from collections import Counter, defaultdict
from pathlib import Path

from e2705_community_audit import BASE, KEYS, MONTHS, MISSING

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'results' / 'nyc311_community_2024_20261210'
GROUPED_DEFAULT = DATA_DIR / 'community_grouped.csv'
METADATA_DEFAULT = DATA_DIR / 'boundary_metadata_5crt-au7u.json'
CODES_DEFAULT = DATA_DIR / 'boundary_codes_5crt-au7u.json'
OUT_DIR_DEFAULT = DATA_DIR

BOROUGHS = {
    'MANHATTAN': '1',
    'BRONX': '2',
    'BROOKLYN': '3',
    'QUEENS': '4',
    'STATEN ISLAND': '5',
}
# NYC DCP Geosupport Appendix 3, Community District (CD), Code Value table.
# Match exactly against the independently sourced Open Data snapshot.
CD_COUNTS = {'MANHATTAN': 12, 'BRONX': 12, 'BROOKLYN': 18,
             'QUEENS': 14, 'STATEN ISLAND': 3}
CD_CODES = {f"{BOROUGHS[b]}{n:02d}"
            for b, count in CD_COUNTS.items() for n in range(1, count + 1)}
JIA_CODES = {'164', '226', '227', '228', '355', '356', '480', '481', '482',
             '483', '484', '595'}
LABEL_RE = re.compile(r'^\s*([0-9]{1,2})\s+(MANHATTAN|BRONX|BROOKLYN|QUEENS|STATEN ISLAND)\s*$', re.I | re.ASCII)
UNSPECIFIED_RE = re.compile(
    r'(?:0 unspecified|unspecified (?:manhattan|bronx|brooklyn|queens|staten island))',
    re.I,
)
CATEGORIES = ('community_district', 'joint_interest_area',
              'explicit_unspecified', 'null_or_blank', 'unknown_label')


def read_boundary_codes(metadata_path=METADATA_DEFAULT, codes_path=CODES_DEFAULT):
    metadata = json.loads(Path(metadata_path).read_text(encoding='utf-8-sig'))
    if metadata.get('id') != '5crt-au7u' or metadata.get('provenance') != 'official':
        raise ValueError('Boundary metadata is not the expected official NYC dataset 5crt-au7u')
    description = metadata.get('description', '')
    if '59 community districts' not in description or '12 Joint Interest Areas' not in description:
        raise ValueError('Official metadata no longer confirms 59 CDs and 12 JIAs')
    rows = json.loads(Path(codes_path).read_text(encoding='utf-8-sig'))
    if not isinstance(rows, list) or not rows:
        raise ValueError('Boundary code snapshot is empty or malformed')
    codes = []
    for row in rows:
        raw = row.get('boro_cd')
        if raw is None or not re.fullmatch(r'[0-9]{3}', str(raw)):
            raise ValueError(f'Invalid BoroCD value: {raw!r}')
        codes.append(str(raw))
    if len(codes) != len(set(codes)):
        raise ValueError('Duplicate BoroCD in official boundary snapshot')
    code_set = set(codes)
    if len(code_set) != 71:
        raise ValueError(f'Expected 71 official CD/JIA codes; got {len(code_set)}')
    if len(CD_CODES) != 59 or not CD_CODES.issubset(code_set):
        raise ValueError('Official snapshot does not contain the expected 59 borough CD codes')
    jia_codes = code_set - CD_CODES
    if jia_codes != JIA_CODES:
        raise ValueError('Official snapshot differs from Geosupport JIA code list')
    return code_set, jia_codes


def classify_label(label, official_codes, jia_codes):
    if label is None or not str(label).strip():
        return dict(category='null_or_blank', boro_cd='', match_status='not_mappable')
    label = str(label).strip()
    if UNSPECIFIED_RE.fullmatch(label):
        return dict(category='explicit_unspecified', boro_cd='', match_status='not_mappable')
    match = LABEL_RE.fullmatch(label)
    if not match:
        return dict(category='unknown_label', boro_cd='', match_status='unrecognized_label')
    district_no, borough = match.groups()
    code = f"{BOROUGHS[borough.upper()]}{int(district_no):02d}"
    if code not in official_codes:
        return dict(category='unknown_label', boro_cd=code, match_status='code_absent_from_snapshot')
    if code in jia_codes:
        return dict(category='joint_interest_area', boro_cd=code, match_status='official_code_match')
    return dict(category='community_district', boro_cd=code, match_status='official_code_match')


def read_grouped(path=GROUPED_DEFAULT):
    rows = []
    seen = set()
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        expected = {'month', 'agency', 'service', 'raw_community_board', 'registrations'}
        if not expected.issubset(reader.fieldnames or []):
            raise ValueError('Grouped source lacks required columns')
        for row in reader:
            month, agency, service = row['month'], row['agency'], row['service']
            if month not in BASE or (agency, service) not in KEYS:
                raise ValueError(f'Unexpected month or service group: {month}, {agency}, {service}')
            raw_n = row['registrations']
            if not re.fullmatch(r'[1-9][0-9]*', str(raw_n)):
                raise ValueError(f'Invalid positive registration count: {raw_n!r}')
            label = row['raw_community_board']
            null_flag = row.get('field_is_null')
            if label is None or (null_flag is not None and null_flag not in ('True', 'False')):
                raise ValueError('Malformed grouped label or field_is_null value')
            if null_flag == 'True':
                if label.strip():
                    raise ValueError('Null label flag conflicts with nonblank label')
                label = None
            key = (month, agency, service, label)
            if key in seen:
                raise ValueError(f'Duplicate aggregate label row: {key!r}')
            seen.add(key)
            rows.append(dict(month=month, agency=agency, service=service,
                             raw_community_board=label, registrations=int(raw_n)))
    totals = Counter()
    for row in rows:
        totals[(row['month'], row['agency'], row['service'])] += row['registrations']
    for month in MONTHS:
        for key, expected in zip(KEYS, BASE[month]):
            got = totals.get((month, *key), 0)
            if got != expected:
                raise ValueError(f'{month} {key}: grouped total {got} != frozen total {expected}')
    if len(totals) != 36:
        raise ValueError(f'Expected all 36 month/service cells; got {len(totals)}')
    return rows


def build_products(grouped_rows, official_codes, jia_codes):
    monthly_detail = []
    label_totals = Counter()
    boundary_totals = Counter()
    monthly_boundary = Counter()
    unknown_rows = []
    for row in grouped_rows:
        label = row['raw_community_board']
        mapped = classify_label(label, official_codes, jia_codes)
        n = row['registrations']
        label_totals[label] += n
        if mapped['category'] == 'unknown_label':
            unknown_rows.append((row, mapped))
        detail = {**row, **mapped}
        monthly_detail.append(detail)
        boundary_totals[(row['agency'], row['service'], mapped['category'], mapped['boro_cd'])] += n
        monthly_boundary[(row['month'], row['agency'], row['service'],
                          mapped['category'], mapped['boro_cd'])] += n

    # Preserve raw labels in a year-level crosswalk, including unresolved classes.
    crosswalk = []
    for label, n in sorted(label_totals.items(), key=lambda x: (str(x[0]).casefold())):
        mapped = classify_label(label, official_codes, jia_codes)
        crosswalk.append(dict(raw_community_board=label,
                              category=mapped['category'], boro_cd=mapped['boro_cd'],
                              match_status=mapped['match_status'], registrations_2024=n))

    monthly_geo = []
    for month in MONTHS:
        for agency, service in KEYS:
            counts = {category: 0 for category in CATEGORIES}
            for (m, a, s, category, _code), n in monthly_boundary.items():
                if (m, a, s) == (month, agency, service):
                    counts[category] += n
            total = sum(counts.values())
            expected = dict(zip(KEYS, BASE[month]))[(agency, service)]
            if total != expected:
                raise ValueError(f'{month} {agency}/{service}: classified sum {total} != {expected}')
            monthly_geo.append(dict(month=month, agency=agency, service=service,
                                    **counts, total_registrations=total,
                                    difference_from_frozen=total - expected,
                                    independent_eligible_events=MISSING,
                                    timely_effectively_served=MISSING,
                                    timely_effective_rate=MISSING))

    # Fully materialize all official geography-month-service cells; an omitted
    # group means zero registrations only after the source cell reconciles.
    by_boundary = []
    for month in MONTHS:
        for agency, service in KEYS:
            for code in sorted(official_codes):
                category = 'joint_interest_area' if code in jia_codes else 'community_district'
                n = monthly_boundary.get((month, agency, service, category, code), 0)
                by_boundary.append(dict(month=month, agency=agency, service=service,
                                        boro_cd=code, geography_type=category,
                                        registrations=n,
                                        source_status='official_code_cells_materialized_excludes_unresolved_labels'))

    annual_boundary = []
    for agency, service in KEYS:
        for code in sorted(official_codes):
            category = 'joint_interest_area' if code in jia_codes else 'community_district'
            n = sum(monthly_boundary.get((month, agency, service, category, code), 0)
                    for month in MONTHS)
            total = sum(dict(zip(KEYS, BASE[m]))[(agency, service)] for m in MONTHS)
            annual_boundary.append(dict(agency=agency, service=service,
                                        boro_cd=code, geography_type=category,
                                        registrations_2024=n,
                                        share_of_service_registrations=(f'{n / total:.8%}' if total else '0')))

    stats = Counter()
    for item in monthly_detail:
        stats[item['category']] += item['registrations']
    return dict(crosswalk=crosswalk, monthly_detail=monthly_detail,
                monthly_geo=monthly_geo, by_boundary=by_boundary,
                annual_boundary=annual_boundary, stats=stats,
                unknown_rows=unknown_rows)


def reject_unknown_labels(unknown_rows):
    """Strict acceptance gate: no unmapped non-unspecified labels."""
    if unknown_rows:
        raise SystemExit(f'Rejected: {len(unknown_rows)} unmapped label rows')


def write_csv(path, rows):
    if not rows:
        raise ValueError(f'No rows to write: {path}')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def audit(grouped_path=GROUPED_DEFAULT, metadata_path=METADATA_DEFAULT,
          codes_path=CODES_DEFAULT):
    official_codes, jia_codes = read_boundary_codes(metadata_path, codes_path)
    rows = read_grouped(grouped_path)
    return build_products(rows, official_codes, jia_codes)


def run_checks():
    products = audit()
    stats = products['stats']
    if len(products['crosswalk']) != 77:
        raise SystemExit(f'Unexpected distinct source label count: {len(products["crosswalk"])}')
    if len(products['monthly_detail']) != 2314:
        raise SystemExit(f'Unexpected source aggregate row count: {len(products["monthly_detail"])}')
    if sum(stats.values()) != 391447:
        raise SystemExit(f'Classified records do not conserve total: {sum(stats.values())}')
    if stats['community_district'] != 388491 or stats['joint_interest_area'] != 327:
        raise SystemExit(f'Unexpected CD/JIA split: {stats}')
    if stats['community_district'] + stats['joint_interest_area'] != 388818:
        raise SystemExit('CD + JIA total differs from 388,818')
    if stats['explicit_unspecified'] != 2629 or stats['null_or_blank'] or stats['unknown_label']:
        raise SystemExit(f'Unexpected unresolved geography counts: {stats}')
    return products


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--grouped', type=Path, default=GROUPED_DEFAULT)
    parser.add_argument('--metadata', type=Path, default=METADATA_DEFAULT)
    parser.add_argument('--codes', type=Path, default=CODES_DEFAULT)
    parser.add_argument('--out-dir', type=Path, default=OUT_DIR_DEFAULT)
    parser.add_argument('--require-valid', action='store_true',
                        help='fail if any non-unspecified label is unmapped')
    args = parser.parse_args(argv)
    products = run_checks() if (args.grouped == GROUPED_DEFAULT and
                                args.metadata == METADATA_DEFAULT and
                                args.codes == CODES_DEFAULT) else audit(
                                    args.grouped, args.metadata, args.codes)
    if args.require_valid:
        reject_unknown_labels(products['unknown_rows'])
    out = args.out_dir
    outputs = {
        'community_crosswalk_v11.csv': products['crosswalk'],
        'community_monthly_detail_v11.csv': products['monthly_detail'],
        'community_monthly_geography_v11.csv': products['monthly_geo'],
        'community_by_boundary_v11.csv': products['by_boundary'],
        'community_annual_by_boundary_v11.csv': products['annual_boundary'],
    }
    for name, rows in outputs.items():
        write_csv(out / name, rows)
    print(json.dumps({
        'status': ('UNRESOLVED_LABELS' if products['unknown_rows'] else 'PASS'),
        'source_rows': len(products['monthly_detail']),
        'distinct_raw_labels': len(products['crosswalk']),
        'official_codes': 71, 'community_districts': 59, 'joint_interest_areas': 12,
        'category_registrations': dict(products['stats']),
        'monthly_service_cells': len(products['monthly_geo']),
        'materialized_boundary_cells': len(products['by_boundary']),
        'output_files': list(outputs),
    }, ensure_ascii=False, indent=2))


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.codes, cls.jias = read_boundary_codes()

    def test_official_boundary_counts_and_uniqueness(self):
        self.assertEqual(len(self.codes), 71)
        self.assertEqual(len(CD_CODES), 59)
        self.assertEqual(len(self.jias), 12)
        self.assertTrue(CD_CODES.isdisjoint(self.jias))

    def test_count_preserving_substitution_of_jia_code_rejected(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p = Path(d) / 'codes.json'
            codes = sorted((self.codes - {'226'}) | {'299'})
            p.write_text(json.dumps([{'boro_cd': code} for code in codes]), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'differs from Geosupport'):
                read_boundary_codes(codes_path=p)

    def test_unexpected_unspecified_text_stays_unknown(self):
        mapped = classify_label('Unspecified district 99', self.codes, self.jias)
        self.assertEqual(mapped['category'], 'unknown_label')

    def test_community_district_mapping(self):
        self.assertEqual(classify_label('01 QUEENS', self.codes, self.jias),
                         dict(category='community_district', boro_cd='401',
                              match_status='official_code_match'))
        self.assertEqual(classify_label('18 BROOKLYN', self.codes, self.jias)['boro_cd'], '318')

    def test_jia_mapping(self):
        self.assertEqual(classify_label('26 BRONX', self.codes, self.jias)['category'],
                         'joint_interest_area')
        self.assertEqual(classify_label('26 BRONX', self.codes, self.jias)['boro_cd'], '226')
        self.assertEqual(classify_label('64 MANHATTAN', self.codes, self.jias)['boro_cd'], '164')
        self.assertEqual(classify_label('95 STATEN ISLAND', self.codes, self.jias)['boro_cd'], '595')

    def test_unspecified_and_blank_are_not_misclassified(self):
        for label in ('0 Unspecified', 'Unspecified BRONX', 'unspecified queens'):
            self.assertEqual(classify_label(label, self.codes, self.jias)['category'],
                             'explicit_unspecified')
        self.assertEqual(classify_label(None, self.codes, self.jias)['category'], 'null_or_blank')
        self.assertEqual(classify_label('  ', self.codes, self.jias)['category'], 'null_or_blank')

    def test_unknown_and_malformed_labels_stay_unknown(self):
        for label in ('26 UNKNOWN', '19 BROOKLYN', '1 QUEENS EXTRA', 'BRONX 01'):
            self.assertEqual(classify_label(label, self.codes, self.jias)['category'], 'unknown_label')

    def test_all_observed_labels_reconcile_and_conserve(self):
        products = audit()
        self.assertEqual(len(products['monthly_detail']), 2314)
        self.assertEqual(len(products['crosswalk']), 77)
        self.assertEqual(sum(products['stats'].values()), 391447)
        self.assertEqual(products['stats']['community_district'], 388491)
        self.assertEqual(products['stats']['joint_interest_area'], 327)
        self.assertEqual(products['stats']['community_district'] +
                         products['stats']['joint_interest_area'] +
                         products['stats']['explicit_unspecified'] +
                         products['stats']['null_or_blank'] +
                         products['stats']['unknown_label'], 391447)
        self.assertEqual(products['stats']['explicit_unspecified'], 2629)
        self.assertEqual(products['stats']['null_or_blank'], 0)
        self.assertEqual(products['stats']['unknown_label'], 0)
        self.assertEqual(len(products['monthly_geo']), 36)
        self.assertTrue(all(int(r['difference_from_frozen']) == 0 for r in products['monthly_geo']))

    def test_geography_cells_are_complete(self):
        products = audit()
        self.assertEqual(len(products['by_boundary']), 36 * 71)
        totals = Counter()
        for row in products['by_boundary']:
            totals[(row['month'], row['agency'], row['service'])] += row['registrations']
        self.assertEqual(len(totals), 36)
        expected_geocoded = {
            (r['month'], r['agency'], r['service']):
                r['community_district'] + r['joint_interest_area']
            for r in products['monthly_geo']
        }
        self.assertEqual(dict(totals), expected_geocoded)
        self.assertEqual(sum(totals.values()),
                         products['stats']['community_district'] +
                         products['stats']['joint_interest_area'])

    def test_unmapped_label_blocks_strict_acceptance(self):
        mapped = classify_label('99 QUEENS', self.codes, self.jias)
        self.assertEqual(mapped['category'], 'unknown_label')
        with self.assertRaisesRegex(SystemExit, '1 unmapped label rows'):
            reject_unknown_labels([(dict(raw_community_board='99 QUEENS'), mapped)])

    def test_ascii_codes_only(self):
        for label in ('０１ QUEENS', '٠١ QUEENS', '01 QUEENſ', '01 BROOKLYN'):
            self.assertEqual(classify_label(label, self.codes, self.jias)['category'],
                             'unknown_label')

    def changed_source(self, directory, mutate):
        with GROUPED_DEFAULT.open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        mutate(rows)
        p = Path(directory) / 'grouped.csv'
        write_csv(p, rows)
        return p

    def test_null_and_empty_aggregate_keys_are_distinct(self):
        from tempfile import TemporaryDirectory
        def change(rows):
            rows[0]['raw_community_board'] = ''
            rows[0]['field_is_null'] = 'True'
            rows[1]['raw_community_board'] = ''
            rows[1]['field_is_null'] = 'False'
        with TemporaryDirectory() as d:
            p = self.changed_source(d, change)
            products = audit(grouped_path=p)
            self.assertEqual(products['stats']['null_or_blank'], 1556)
            self.assertEqual(sum(products['stats'].values()), 391447)

    def test_inconsistent_null_marker_is_rejected(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p = self.changed_source(d, lambda rows: rows[0].update(field_is_null='True'))
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                audit(grouped_path=p)

    def test_unknown_cli_warns_or_rejects_before_writes(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p = self.changed_source(d, lambda rows: rows[0].update(raw_community_board='01 QUEENſ'))
            out = Path(d) / 'out'
            args = ['--grouped', str(p), '--out-dir', str(out)]
            with self.assertRaisesRegex(SystemExit, '1 unmapped label rows'):
                main([*args, '--require-valid'])
            self.assertFalse(out.exists())
            with redirect_stdout(StringIO()) as result:
                main(args)
            self.assertEqual(json.loads(result.getvalue())['status'], 'UNRESOLVED_LABELS')

    def test_duplicate_or_nonpositive_source_rows_rejected(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p = Path(d) / 'data.csv'
            p.write_text('month,agency,service,raw_community_board,registrations\n'
                         '2024-01,HPD,HEAT/HOT WATER,01 QUEENS,0\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                read_grouped(p)


if __name__ == '__main__':
    # The same executable is both the audit CLI and its unittest entry point.
    import sys
    if len(sys.argv) == 1:
        unittest.main(argv=[sys.argv[0]], verbosity=2)
    else:
        main()
