"""Offline checks for blinded reviews and denominators. No model calls."""
import tempfile
import unittest
from pathlib import Path

import summarize as s


class SummaryTest(unittest.TestCase):
    def test_reject_invalid_keys(self):
        for rows in ([], [{'id': 'B2'}], [{'id': 'B1'}] * 2):
            with self.assertRaises(ValueError):
                s.index(rows, ('id',), {('B1',)}, 'id')

    def test_denominators(self):
        rows = []
        for k in s.ex.CONDITIONS:
            for i, kind in enumerate(('compile', 'runtime', 'logic')):
                row = dict(blind_id=f'{k}{i}', condition=k, category=kind, elapsed_ms=10,
                           error=None, structure='' if k == 'P5' else 1, code_runs=(1, 0, '')[i],
                           reason=('all_pass', 'output_mismatch', 'no_complete_Main')[i])
                for f in s.FIELDS:
                    row['A_' + f] = '1'
                    row['B_' + f] = ('1', '0', '')[i]
                    row[f] = ('1', '1', '')[i]
                rows.append(row)
        with tempfile.TemporaryDirectory() as tmp:
            s.summarize(rows, Path(tmp))
            data = s.readcsv(Path(tmp) / 'metrics.csv')[0]
            self.assertEqual((data['structure_n'], data['code_runs'], data['code_runs_n']), ('12', '5', '10'))
            self.assertEqual((data['fix_correct'], data['fix_correct_n']), ('10', '10'))
            stat = s.readcsv(Path(tmp) / 'agreement.csv')[0]
            self.assertEqual((stat['conflicts'], stat['missing'], stat['equal']), ('5', '5', '5'))


if __name__ == '__main__':
    unittest.main()
