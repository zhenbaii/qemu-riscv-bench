"""Check the published vector bundle and read-only recipe integration."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench
import configuration
import recipes
import vector_kernels


class VectorBundleTests(unittest.TestCase):
    def test_recipe_previews_need_no_qemu_or_processes(self):
        expected = [('rvv-integer', 'standard', 40, 480),
                    ('rvv-integer-smoke', 'smoke', 16, 32)]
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

    def test_complete_workload_is_in_this_repository(self):
        workflow = vector_kernels.WORKFLOW.resolve()
        self.assertTrue(workflow.is_relative_to(configuration.HERE.resolve()))
        protocol = vector_kernels.protocol_record()['definition']
        for name, expected in protocol['workload_sources_sha256'].items():
            self.assertEqual(hashlib.sha256((workflow / name).read_bytes()).hexdigest(), expected)
        for name in ['run.py', 'run-bench.py', 'summarize.py', 'README.txt']:
            self.assertTrue((workflow / name).is_file(), name)

    def test_multi_cpu_request_is_not_silently_narrowed(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            bench.resolve(['--config', str(configuration.HERE / 'experiments/rvv-integer.yml'),
                           '--affinity', '0,1', '--dry-run'])


if __name__ == '__main__':
    unittest.main()
