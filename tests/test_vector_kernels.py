"""Check the published vector bundle and read-only recipe integration."""
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench
import configuration
import recipes
import vector_kernels
from vector import matrix


class VectorBundleTests(unittest.TestCase):
    def test_recipe_previews_need_no_qemu_or_processes(self):
        expected = [('rvv-integer', 'standard', 444, 5328),
                    ('rvv-integer-smoke', 'smoke', 420, 840)]
        for recipe, profile, cases, samples in expected:
            with self.subTest(recipe=recipe), \
                 patch('subprocess.Popen', side_effect=AssertionError('process launched')), \
                 patch('os.sched_setaffinity', side_effect=AssertionError('affinity changed')), \
                 patch.object(Path, 'mkdir', side_effect=AssertionError('directory created')):
                stages = recipes.resolve(recipe)
                self.assertEqual(len(stages), 1)
                config = configuration.HERE / 'experiments' / stages[0][0]
                resolved = bench.resolve(['--config', str(config), '--dry-run'])
                plan = resolved['plan']['runner_plan']
                self.assertEqual(plan['profile'], profile)
                self.assertEqual(plan['case_count'], cases)
                self.assertEqual(plan['formal_sample_count'], samples)
                self.assertEqual(plan['performance_measurement'], profile == 'standard')
                self.assertEqual(plan['cases'], matrix.make_cases(
                    plan['profile_settings'], plan['variants']))

    def test_complete_workload_is_in_this_repository(self):
        workflow = vector_kernels.WORKFLOW.resolve()
        self.assertTrue(workflow.is_relative_to(configuration.HERE.resolve()))
        protocol = vector_kernels.protocol_record()['definition']
        for name, expected in protocol['workload_sources_sha256'].items():
            self.assertEqual(hashlib.sha256((workflow / name).read_bytes()).hexdigest(), expected)
        for name in ['run.py', 'run-bench.py', 'summarize.py', 'matrix.py', 'variants.def', 'README.txt']:
            self.assertTrue((workflow / name).is_file(), name)

    def test_multi_cpu_request_is_not_silently_narrowed(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            bench.resolve(['--config', str(configuration.HERE / 'experiments/rvv-integer.yml'),
                           '--affinity', '0,1', '--dry-run'])


class VectorMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((vector_kernels.WORKFLOW / 'protocol.json').read_text())
        cls.cases = matrix.make_cases(cls.protocol['profiles']['smoke'], cls.protocol['variants'])

    def test_all_widths_and_legal_lmul_policies_are_covered(self):
        actual = {(case['sew'], case['lmul'], case['tail_policy']) for case in self.cases}
        expected = {(sew, lmul, 'ta') for sew in (8, 16, 32, 64)
                    for lmul in ('m1', 'm2', 'm4', 'm8')}
        expected.update((sew, lmul, policy) for sew in (8, 16)
                        for lmul in ('mf4', 'mf2') for policy in ('ta', 'tu'))
        expected.update((32, 'mf2', policy) for policy in ('ta', 'tu'))
        self.assertEqual(actual, expected)
        self.assertEqual(len({case['id'] for case in self.cases}), len(self.cases))

    def test_shortrow_controls_are_symmetric_and_strictly_partial(self):
        groups = {}
        for case in self.cases:
            if case['group'] != 'shortrows':
                continue
            self.assertGreaterEqual(case['row_length'], 1)
            self.assertLess(case['row_length'], case['vlmax'])
            self.assertFalse(case['gvec_eligible_full'])
            key = (case['sew'], case['lmul'], case['tail_policy'], case['vlen'])
            groups.setdefault(key, set()).add(case['kernel'])
        self.assertEqual(len(groups), 26 * 2)
        for kernels in groups.values():
            self.assertEqual(kernels, set(matrix.BASIC_KERNELS))

    def test_smoke_configuration_cases_reach_full_vectors_and_a_tail(self):
        for case in self.cases:
            if case['group'] != 'configuration':
                continue
            self.assertGreaterEqual(case['n'], 2 * case['vlmax'])
            self.assertNotEqual(case['n'] % case['vlmax'], 0)
            self.assertEqual(case['row_length'], case['n'])
            expected = case['vector_bytes'] >= 8 and not (
                case['lmul'].startswith('mf') and case['tail_policy'] == 'ta')
            self.assertEqual(case['gvec_eligible_full'], expected)

    def test_elen_illegal_variant_is_rejected(self):
        for sew, lmul in ((32, 'mf4'), (64, 'mf2')):
            with self.subTest(sew=sew, lmul=lmul), self.assertRaisesRegex(ValueError, 'ELEN=64'):
                matrix.make_cases(self.protocol['profiles']['smoke'],
                                  [matrix.BASE_VARIANT, dict(sew=sew, lmul=lmul, tail_policy='ta')])

    def test_wrong_guest_variant_cannot_pass_as_a_matching_sample(self):
        case = next(case for case in self.cases if case['sew'] == 8 and case['lmul'] == 'mf2')
        payload = {key: case[key] for key in ('kernel', 'n', 'stages', 'row_length',
                                             'sew', 'lmul', 'tail_policy')}
        payload.update(repetitions=1, warmups=2, vlenb=case['vlen'] // 8,
                       verified=True, total_ns=100, checksum='0123456789abcdef')
        matrix.validate_guest_result(payload, case, 1, 2)
        for key, value in [('sew', 32), ('lmul', 'm1'), ('tail_policy', 'tu'), ('sew', '8')]:
            with self.subTest(field=key), self.assertRaisesRegex(RuntimeError, 'echo mismatch'):
                matrix.validate_guest_result(dict(payload, **{key: value}), case, 1, 2)


if __name__ == '__main__':
    unittest.main()
