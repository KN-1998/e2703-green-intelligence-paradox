"""Q4/Q5 paired replay. Normalized stress windows, not a roll-forward forecast."""
import argparse
import csv
from dataclasses import dataclass, replace
from decimal import Decimal as D, ROUND_CEILING
from pathlib import Path
import unittest
from unittest.mock import patch

import e2705_joint_checks as joint
from e2705_dispatch_checks import GATES, gate_readiness

PHASES = ('2027-2029', '2030-2033', '2034-2037')
CASES = ('current_gap', 'conditional_valid', 'conditional_water_lapse', 'conditional_permission_lapse')
TRANSITION = 'conditional_hot_permission_lapse'
FLOOR = D('.70')  # Synthetic diagnostic, not an agency service standard.
UNKNOWN = 'UNKNOWN'


@dataclass(frozen=True)
class Attestation:
    state: str
    available: int
    expires: int  # Inclusive decision-window index.
    ref: str


def evidence_at(records, stage):
    """Missing, future, expired or blank records never grant a pass."""
    if set(records) - GATES:
        raise ValueError('unrecognized prerequisite')
    states = dict.fromkeys(GATES, UNKNOWN)
    for gate, rec in records.items():
        if rec.available <= stage <= rec.expires and rec.ref.strip():
            states[gate] = rec.state
    overall, names_failed, missing = gate_readiness(states)
    return states, overall, names_failed, missing


def manual_replay(future, h):
    """Invert the H service equation, round added slots up, rerun the same events.

    H's verified *fixture* quality multiplier is one (not a claim about NYC).
    All loads/capacities in these fixtures are positive. No inter-layer transfer.
    Incremental recovery cost is unknown; evaluate() doesn't price added slots.
    """
    assert D(joint.POLICIES['H'][5]) == 1
    floor_add, full_add = {}, {}
    for key, (n, captured, _, _, load, cap) in h['rows'].items():
        # If captured < target even at full processing, staffing alone cannot fix H.
        floor_add[key] = (None if captured < FLOOR*n else max(D(0), load*FLOOR*n/captured-cap)
                          .quantize(D('.001'), rounding=ROUND_CEILING))
        full_add[key] = max(D(0), load-cap)
    floor_plan = (joint.evaluate(future, 'H', added_staff=floor_add)
                  if all(v is not None for v in floor_add.values()) else None)
    full_plan = joint.evaluate(future, 'H', added_staff=full_add)
    return floor_add, full_add, floor_plan, full_plan


def extrema(plan):
    return ((min(r[3]/r[0] for r in plan['rows'].values()),
             min(r[5]-r[4] for r in plan['rows'].values())) if plan else (UNKNOWN, UNKNOWN))


def decision(stage, active, approved, evidence, s_fail, h_capacity, h_budget, *, h_capture_feasible=True):
    # Even an S-eligible window cannot be opened without a feasible unaugmented fallback
    # in this replay. A measured, financed augmentation can be tested as a separate H plan.
    fallback_ok = h_capture_feasible and h_capacity and h_budget
    all_ok = approved and evidence == 'PASS' and not s_fail and fallback_ok
    if active and not all_ok:
        return 'PAUSE_AND_REVERT', False
    if not h_capture_feasible:
        return 'H_INTAKE_ACCESS_ESCALATION', False
    if not h_capacity:
        return 'H_MANUAL_CAPACITY_ESCALATION', False
    if not h_budget:
        return 'H_BUDGET_ESCALATION', False
    if not all_ok or stage == 0:
        return 'H_SHADOW_ONLY', False
    if stage == 1:
        return 'START_BOUNDED_S_TRIAL', True
    if active:
        return 'RENEW_BOUNDED_S_NO_EXPANSION', True
    return 'H_SHADOW_ONLY', False  # No prior trial to renew.


def replay(future, track):
    if track not in CASES and (track != TRANSITION or future != 'rapid_decarbon'):
        raise ValueError('unrecognized future/track combination')
    records = {} if track == 'current_gap' else {
        gate: Attestation('PASS', 1, 2, 'synthetic_witness_' + gate) for gate in GATES}
    if track in ('conditional_permission_lapse', TRANSITION):
        records['peak_water'] = replace(records['peak_water'], expires=1)
    active = False
    for stage, phase in enumerate(PHASES):
        tested_future = 'hot_water' if track == TRANSITION and stage == 2 else future
        states, evidence, failed, unknown = evidence_at(records, stage)
        # The mixed transition includes new-window invalidation of previously assumed evidence.
        if tested_future != future:
            states, evidence, failed, unknown = evidence_at({}, stage)
        approved = track != 'current_gap' and stage >= 1 and tested_future == future
        credit = approved and not (track == 'conditional_water_lapse' and stage == 2)
        candidates = {p: joint.compare(tested_future, p, city_water_credit=credit) for p in ('H', 'S', 'A')}
        h, _, h_reserve, h_fail = candidates['H']
        h_capacity = h_reserve >= 0
        floor_add, full_add, floor_plan, full_plan = manual_replay(tested_future, h)
        h_capture_feasible = floor_plan is not None
        h_budget = h['budget_cost'] <= h['budget']
        s_fail = candidates['S'][3]
        action, active = decision(stage, active, approved, evidence, s_fail, h_capacity, h_budget,
                                  h_capture_feasible=h_capture_feasible)
        reasons = [*(f'evidence_fail:{x}' for x in failed),
                   *(f'evidence_unknown:{x}' for x in unknown),
                   *(f'S:{x}' for x in s_fail), *(f'H:{x}' for x in h_fail),
                   *([] if approved else ['no_approval'])]
        if not h_capture_feasible:
            reasons.append('H:eligible_event_capture_below_floor')
        if stage == 2 and action == 'H_SHADOW_ONLY' and approved and evidence == 'PASS' and not s_fail:
            reasons.append('no_prior_trial')
        floor_cov, floor_reserve = extrema(floor_plan)
        full_cov, full_reserve = extrema(full_plan)
        prefix = dict(future=future, tested_future=tested_future, track=track, phase=phase)
        row = dict(**prefix, action=action, tested_active_envelope='S' if active else 'H',
                   evidence=evidence, synthetic_approval=str(approved), city_water_credit=str(credit),
                   manual_capacity_recovery_needed=str(not h_capacity), h_budget_gate=str(h_budget),
                   h_added_slots_for_floor=sum(floor_add.values()) if floor_plan else UNKNOWN,
                   h_floor_plan_min_coverage=floor_cov, h_floor_plan_min_staff_balance=floor_reserve,
                   h_added_slots_to_clear_deficits=sum(full_add.values()),
                   h_full_plan_min_coverage=full_cov, h_full_plan_min_staff_balance=full_reserve,
                   h_budget_headroom_before_staff=h['budget']-h['budget_cost'],
                   h_incremental_staff_cost=UNKNOWN if sum(full_add.values()) else D(0),
                   h_real_recovery_capacity=UNKNOWN,
                   triggers=';'.join(reasons), **{x: states[x] for x in sorted(GATES)})
        for p, (a, cover, reserve, gates_failed) in candidates.items():
            e, c, w = a['delta']
            row.update({f'{p}_{name}': value for name, value in dict(
                sr=a['sr'], min_coverage=min(cover.values()), min_staff_balance=reserve,
                site_consumption_L=a['local'], site_cap_L=a['water_cap'], cost_credits=a['budget_cost'],
                delta_energy_kWh=e, delta_carbon_kg=c, delta_water_L=w,
                failed=';'.join(gates_failed)).items()})
        detail = []
        for key, (n, captured, _, served, load, cap) in h['rows'].items():
            rf = floor_plan['rows'][key] if floor_plan else None
            rr = full_plan['rows'][key]
            detail.append(dict(**prefix, agency=key[0], group=key[1], eligible_fixture=n,
                               captured_fixture=captured, staff_load=load, staff_capacity=cap,
                               baseline_coverage=served/n, baseline_staff_balance=cap-load,
                               floor_added_slots=floor_add[key] if floor_add[key] is not None else UNKNOWN,
                               floor_plan_coverage=rf[3]/n if rf else UNKNOWN,
                               floor_plan_staff_balance=rf[5]-rf[4] if rf else UNKNOWN,
                               full_added_slots=full_add[key], full_plan_coverage=rr[3]/n,
                               full_plan_staff_balance=rr[5]-rr[4]))
        yield row, detail


def audit_rows(future, track):
    return (row for row, _ in replay(future, track))


def write(path, rows):
    with path.open('w', encoding='utf-8', newline='') as fp:
        w = csv.DictWriter(fp, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def build(path, detail_path):
    keys = [(f, t) for f in joint.FUTURES for t in CASES] + [('rapid_decarbon', TRANSITION)]
    traces = [pair for f, t in keys for pair in replay(f, t)]
    write(path, [r for r, _ in traces])
    write(detail_path, [r for _, detail in traces for r in detail])


class PathChecks(unittest.TestCase):
    def test_no_live_release_on_missing_evidence(self):
        for f in joint.FUTURES:
            for r in audit_rows(f, 'current_gap'):
                self.assertEqual(r['tested_active_envelope'], 'H')
                self.assertEqual(r['evidence'], UNKNOWN)
                self.assertEqual(r['city_water_credit'], 'False')

    def test_blank_future_and_expired_witnesses(self):
        r = {k: Attestation('PASS', 1, 1, 'test') for k in GATES}
        self.assertEqual([evidence_at(r, t)[1] for t in range(3)], [UNKNOWN, 'PASS', UNKNOWN])
        r['peak_water'] = replace(r['peak_water'], ref=' ')
        self.assertIn('peak_water', evidence_at(r, 1)[3])

    def test_failed_witness_is_not_missing_or_passed(self):
        records = {k: Attestation('PASS', 1, 2, 'test') for k in GATES}
        records['event_service'] = replace(records['event_service'], state='FAIL')
        states, overall, failed, unknown = evidence_at(records, 1)
        self.assertEqual((states['event_service'], overall), ('FAIL', 'FAIL'))
        self.assertEqual(list(failed), ['event_service'])
        self.assertFalse(unknown)
        self.assertEqual(decision(2, True, True, overall, [], True, True), ('PAUSE_AND_REVERT', False))

    def test_staffing_cannot_raise_coverage_above_capture(self):
        future = 'rapid_decarbon'
        h = joint.evaluate(future, 'H')
        key = next(iter(h['rows']))
        n, _, sr, served, load, cap = h['rows'][key]
        h['rows'][key] = (n, D('.69') * n, sr, served, load, cap)
        additions, _, floor_plan, _ = manual_replay(future, h)
        self.assertIsNone(additions[key])
        self.assertIsNone(floor_plan)

    def test_insufficient_capture_with_available_staff_escalates_intake(self):
        human = joint.POLICIES['H']
        with patch.dict(joint.POLICIES, {'H': ('.69', *human[1:])}):
            row = list(audit_rows('rapid_decarbon', 'conditional_valid'))[1]
        self.assertEqual(row['action'], 'H_INTAKE_ACCESS_ESCALATION')
        self.assertIn('H:eligible_event_capture_below_floor', row['triggers'])
        self.assertEqual(row['h_added_slots_for_floor'], UNKNOWN)
        self.assertEqual(row['h_added_slots_to_clear_deficits'], 0)

    def test_missing_approval_and_budget(self):
        self.assertEqual(decision(1, False, False, 'PASS', [], True, True), ('H_SHADOW_ONLY', False))
        self.assertEqual(decision(1, False, True, 'PASS', [], True, False), ('H_BUDGET_ESCALATION', False))
        self.assertEqual(decision(2, True, True, 'FAIL', [], False, True), ('PAUSE_AND_REVERT', False))
        self.assertEqual(decision(2, False, True, 'PASS', [], True, True), ('H_SHADOW_ONLY', False))

    def test_rapid_decarbon_trial_and_water_lapse(self):
        r = list(audit_rows('rapid_decarbon', 'conditional_water_lapse'))
        self.assertEqual([x['action'] for x in r], ['H_SHADOW_ONLY', 'START_BOUNDED_S_TRIAL', 'PAUSE_AND_REVERT'])
        self.assertEqual(r[2]['S_delta_water_L'], D('.0954467687424'))
        self.assertEqual(r[2]['A_delta_water_L'], D('2.847521801088'))
        self.assertEqual(r[2]['manual_capacity_recovery_needed'], 'False')
        self.assertEqual(r[1]['S_site_consumption_L'], r[2]['S_site_consumption_L'])
        self.assertEqual(list(audit_rows('rapid_decarbon', 'conditional_valid'))[-1]['action'], 'RENEW_BOUNDED_S_NO_EXPANSION')

    def test_site_evidence_expiry_and_concurrent_hot_rollback(self):
        expired = list(audit_rows('rapid_decarbon', 'conditional_permission_lapse'))[-1]
        self.assertEqual(expired['action'], 'PAUSE_AND_REVERT')
        self.assertIn('evidence_unknown:peak_water', expired['triggers'])
        self.assertEqual(expired['S_failed'], '')  # Passing simulated constraints isn't a permit.
        rows = list(audit_rows('rapid_decarbon', TRANSITION))
        self.assertEqual(rows[1]['action'], 'START_BOUNDED_S_TRIAL')
        self.assertEqual(rows[2]['action'], 'PAUSE_AND_REVERT')
        self.assertEqual(rows[2]['manual_capacity_recovery_needed'], 'True')
        self.assertEqual(rows[2]['h_real_recovery_capacity'], UNKNOWN)

    def test_manual_recovery_reruns_six_layers(self):
        for future in ('hot_water', 'efficient_high_demand'):
            row, detail = list(replay(future, 'conditional_valid'))[-1]
            self.assertEqual((row['action'], row['evidence']), ('H_MANUAL_CAPACITY_ESCALATION', 'PASS'))
            self.assertEqual(len(detail), 6)
            self.assertLess(row['H_min_coverage'], FLOOR)
            self.assertGreaterEqual(row['h_floor_plan_min_coverage'], FLOOR)
            self.assertLess(row['h_floor_plan_min_staff_balance'], 0)
            self.assertEqual(row['h_full_plan_min_staff_balance'], 0)
            self.assertEqual(row['h_incremental_staff_cost'], UNKNOWN)
            self.assertGreater(row['h_added_slots_to_clear_deficits'], row['h_added_slots_for_floor'])
            self.assertIn('site_consumption', row['A_failed'])
        self.assertEqual(row['h_budget_gate'], 'False')

    def test_policy_order_does_not_change_load_or_ledger(self):
        before = {(f,p): joint.evaluate(f,p) for f in joint.FUTURES for p in joint.POLICIES}
        with patch.object(joint, 'POLICIES', dict(reversed(tuple(joint.POLICIES.items())))):
            self.assertEqual(before, {k: joint.evaluate(*k) for k in before})

    def test_same_event_loads_and_retained_fixed_pairing(self):
        for future in joint.FUTURES:
            base = joint.evaluate(future, 'H')['rows']
            for policy in joint.POLICIES:
                old = joint.evaluate(future, policy)
                new = joint.evaluate(future, policy, city_water_credit=False)
                self.assertEqual(old['rows'], new['rows'])
                self.assertEqual(old['delta'][:2], new['delta'][:2])
                self.assertEqual([r[0] for r in base.values()], [r[0] for r in new['rows'].values()])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', nargs=2, type=Path, metavar=('PATHWAY_CSV', 'MANUAL_CSV'))
    args = parser.parse_args()
    if args.write:
        build(*args.write)
    else:
        unittest.main(argv=[__file__], verbosity=2)
