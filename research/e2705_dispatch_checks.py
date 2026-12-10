"""E2705 modeling fixtures; no NYC records, dispatch authority, or causal estimates."""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction as Q
import unittest

WINDOW = 4 * 60  # Synthetic clock in minutes; exact boundary included for review.
GATES = frozenset(('event_service', 'net_activity', 'peak_water', 'all_in_quote', 'manual_recovery'))


@dataclass(frozen=True)
class Report:
    key: str
    visible: int
    received: int | None
    site: str | None
    in_scope: bool | None = True  # Synthetic applicability; not derived from NYC rules.
    working: bool | None = True   # Not inferred from after-hours status or clock alone.


def street_signals(rows, now):
    """At fixed now: preserve a known count signal and separately surface uncertainty.

    The three-in-four-hours rule is synthetic here; an alert is not a dispatch.
    Historical replay must retain alerts once raised;
    this point-in-time fixture neither clears existing alerts nor replays them.
    """
    seen, countable, review = {}, defaultdict(list), set()
    for r in rows:
        if r.visible > now:
            continue
        if (previous := seen.get(r.key)) is not None:
            if previous != r:
                raise ValueError('conflicting records for the same complaint key')
            continue  # Replayed transmission of one key is not a new complaint.
        seen[r.key] = r
        if r.in_scope is False:
            continue
        if r.received is not None and r.received > r.visible:
            raise ValueError('record visible before receipt')
        if r.received is not None and r.received < now - WINDOW:
            continue
        if r.in_scope is None or r.received is None or not r.site:
            review.add(r.key)
            continue
        countable[r.site].append(r)
        if r.working is None:
            review.add(r.key)
    return {site for site, group in countable.items() if len(group) >= 3}, review


def merge_work_view(groups, source):
    """Work-item groups may compress handling, but must retain all report links."""
    keys = [key for group in groups for key in group]
    if len(keys) != len(set(keys)) or set(keys) != set(source):
        raise ValueError('work view must preserve every original key exactly once in this fixture')
    return [source[key] for key in keys]


def observed_repair_share(repaired, eligible):
    if not 0 <= repaired <= eligible or eligible == 0:
        raise ValueError('invalid independently known eligible population')
    return Q(repaired, eligible)


def energy_difference(net_fuel_saved):
    # Synthetic scenario: +1 kWh facility electricity; 10 kWh per fuel unit.
    # Count the shift's net fuel saved, not the decrease in ticket count.
    return Q(1) - 10 * Q(net_fuel_saved)


def household_service(eligible, outcomes, trip_ids):
    """Count adjudicated obligations separately from the physical travel ledger.

    This is an illustrative closed-cohort fixture. It does not infer any
    obligation from an address, or completion from a trip or a work item.
    """
    if not eligible or not outcomes.keys() <= eligible:
        raise ValueError('require a nonempty independently defined cohort')
    if not set(outcomes.values()) <= {'PASS', 'FAIL', 'UNKNOWN'}:
        raise ValueError('invalid household outcome')
    trip_ids = tuple(trip_ids)  # Inspect and count the same materialized stream.
    if any(not trip for trip in trip_ids):
        raise ValueError('unknown trip identity cannot enter a known trip count')
    counts = {state: sum(outcomes.get(h, 'UNKNOWN') == state for h in eligible)
              for state in ('PASS', 'FAIL', 'UNKNOWN')}
    return counts, len(set(trip_ids))


def gate_readiness(statuses):
    """Every necessary gate is required. All pass means eligible for separate review."""
    if set(statuses) != GATES or not set(statuses.values()) <= {'PASS', 'FAIL', 'UNKNOWN'}:
        raise ValueError('supply all five gates explicitly with valid states')
    failed = sorted(k for k, v in statuses.items() if v == 'FAIL')
    unknown = sorted(k for k, v in statuses.items() if v == 'UNKNOWN')
    overall = 'FAIL' if failed else 'UNKNOWN' if unknown else 'PASS'
    return overall, failed, unknown


class DecisionChecks(unittest.TestCase):
    def setUp(self):
        self.rows = [Report(str(t), t, t, 'X') for t in (0, 50, 110)]
        self.source = {r.key: r for r in self.rows}

    def test_merge_preserves_alert_for_same_reports(self):
        raw = street_signals(self.rows, 110)
        self.assertEqual(raw, ({'X'}, set()))
        merged = merge_work_view([['110', '50', '0']], self.source)
        self.assertEqual(street_signals(merged, 110), raw)
        self.assertEqual(street_signals(self.rows[:1], 110), (set(), set()))
        with self.assertRaises(ValueError):
            merge_work_view([['0']], self.source)

    def test_no_lookahead_and_delayed_visibility(self):
        self.assertEqual(street_signals(self.rows, 109)[0], set())
        delayed = self.rows[:2] + [Report('110', 120, 110, 'X')]
        self.assertEqual(street_signals(delayed, 110)[0], set())
        self.assertEqual(street_signals(delayed, 120)[0], {'X'})

    def test_distinct_sites_not_pooled(self):
        split = self.rows[:2] + [Report('110', 110, 110, 'Y')]
        self.assertEqual(street_signals(split, 110)[0], set())

    def test_scope_and_missing_metadata(self):
        missing = [Report('scope', 110, 110, 'X', None), Report('time', 110, None, 'X'),
                   Report('site', 110, 110, None), Report('work', 110, 110, 'X', True, None)]
        out = Report('outside', 110, 110, 'X', False)
        self.assertEqual(street_signals(self.rows[:2] + [out], 110), (set(), set()))
        self.assertEqual(street_signals(self.rows[:2] + missing[:3], 110),
                         (set(), {'scope', 'time', 'site'}))
        self.assertEqual(street_signals(self.rows[:2] + missing + [out], 110),
                         ({'X'}, {'scope', 'time', 'site', 'work'}))

    def test_window_boundary(self):
        exact = self.rows[:2] + [Report('240', 240, 240, 'X')]
        outside = self.rows[:2] + [Report('241', 241, 241, 'X')]
        self.assertEqual(street_signals(exact, 240)[0], {'X'})
        self.assertEqual(street_signals(outside, 241)[0], set())

    def test_transport_replay_is_not_another_complaint(self):
        self.assertEqual(street_signals(self.rows[:2] + self.rows[:1], 50)[0], set())
        with self.assertRaises(ValueError):
            street_signals(self.rows + [Report('0', 0, 0, 'Y')], 110)
        with self.assertRaises(ValueError):
            street_signals([Report('future', 0, 1, 'X')], 0)

    def test_closed_table_does_not_identify_the_repair_rate(self):
        self.assertEqual(observed_repair_share(2, 4), Q(1, 2))
        self.assertEqual(observed_repair_share(2, 8), Q(1, 4))

    def test_fewer_work_items_do_not_determine_net_energy(self):
        self.assertEqual(energy_difference(0), 1)
        self.assertEqual(energy_difference('0.10'), 0)
        self.assertEqual(energy_difference('0.25'), Q(-3, 2))
        self.assertGreater(energy_difference('-0.25'), 1)  # Added travel or rework.

    def test_shared_trip_does_not_share_the_outcome(self):
        eligible = {'unit-A', 'unit-B'}  # Same site; two eligible obligations by construction.
        self.assertEqual(household_service(eligible, {'unit-A': 'PASS'}, ['trip-1', 'trip-1']),
                         ({'PASS': 1, 'FAIL': 0, 'UNKNOWN': 1}, 1))
        self.assertEqual(household_service(eligible, {'unit-A': 'PASS', 'unit-B': 'FAIL'}, ['trip-1']),
                         ({'PASS': 1, 'FAIL': 1, 'UNKNOWN': 0}, 1))
        self.assertEqual(household_service(eligible, dict.fromkeys(eligible, 'PASS'),
                                           ['trip-1', 'trip-2']),
                         ({'PASS': 2, 'FAIL': 0, 'UNKNOWN': 0}, 2))

    def test_trip_iterator_retains_unique_visits(self):
        self.assertEqual(household_service({"unit-A"}, {}, iter(("a", "a", "b")))[1], 2)

    def test_household_ledger_rejects_unsupported_accounting(self):
        for outcomes, trip_ids in (({'wrong-unit': 'PASS'}, ['trip-1']),
                                    ({'unit-A': 'CLOSED'}, ['trip-1']),
                                    ({'unit-A': 'PASS'}, [None])):
            with self.assertRaises(ValueError):
                household_service({'unit-A'}, outcomes, trip_ids)

    def test_prerequisites_do_not_turn_missing_into_approval(self):
        passed = dict.fromkeys(GATES, 'PASS')
        self.assertEqual(gate_readiness(passed), ('PASS', [], []))
        self.assertEqual(gate_readiness(passed | {'peak_water': 'UNKNOWN'}),
                         ('UNKNOWN', [], ['peak_water']))
        self.assertEqual(gate_readiness(passed | {'event_service': 'FAIL', 'peak_water': 'UNKNOWN'}),
                         ('FAIL', ['event_service'], ['peak_water']))
        with self.assertRaises(ValueError):
            gate_readiness({'peak_water': 'PASS'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
