import importlib.util, json, sys, unittest
from pathlib import Path
from itertools import product
from copy import deepcopy
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
sys.path.insert(0,str(BASE.parent))
from effilearner_feedback import line_feedback,profile_callable
from worker import namespace,outcome
from run_effilearner import select_final

def solution(task,version='optimized'):
    code=(BASE/version/f'{task}.py').read_text(encoding='utf-8-sig')
    return namespace(code,f'<test {task}>')['Solution']()

class FeedbackTests(unittest.TestCase):
    def test_nested_helper_and_source_attribution(self):
        code='def run(xs):\n    def helper(x):\n        return x*x\n    return sum(helper(x) for x in xs)\n'
        result=line_feedback(code,'run',([1,2,3],),top_n=12,return_profile=True)
        self.assertTrue(any(r['line']==3 for r in result['time_top']))
        self.assertTrue(all(r['source'] for r in result['time_top']))
        self.assertIn('function calls',result['cprofile_function_report'])
    def test_arguments_not_mutated(self):
        data=[3,2,1]
        line_feedback('def f(xs):\n    xs.sort()\n    return xs\n','f',(data,))
        self.assertEqual(data,[3,2,1])
    def test_previous_trace_restored_on_error(self):
        before=sys.gettrace()
        def fail():raise ValueError('expected')
        with self.assertRaises(ValueError):profile_callable(fail)
        self.assertIs(sys.gettrace(),before)
    def test_invalid_top_n(self):
        with self.assertRaises(ValueError):line_feedback('def f(): return 1','f',top_n=0)

class FallbackTests(unittest.TestCase):
    def record(self):
        return {'versions':{'baseline':{'passed':True,'seconds':2},'optimized':{'passed':True,'seconds':1}},
                'selection':{'versions':{'baseline':{'passed':True,'seconds':2},'optimized':{'passed':True,'seconds':1}}}}
    def test_incorrect_fast_candidate_falls_back(self):
        record=self.record()
        record['versions']['optimized']['passed']=False
        self.assertEqual(select_final(record)[0],'baseline')
    def test_slower_selection_candidate_falls_back(self):
        record=self.record()
        record['selection']['versions']['optimized']['seconds']=3
        self.assertEqual(select_final(record)[0],'baseline')
    def test_missing_selection_is_not_reported_as_success(self):
        self.assertEqual(select_final({'versions':{}}),('none',{}))

class CorrectnessTests(unittest.TestCase):
    def test_longest_substring_exhaustive(self):
        f=solution(3).lengthOfLongestSubstring
        for n in range(7):
            for letters in product('abc',repeat=n):
                s=''.join(letters)
                expected=max([0]+[j-i for i in range(n) for j in range(i+1,n+1) if len(set(s[i:j]))==j-i])
                self.assertEqual(f(s),expected)
    def test_jump_exhaustive(self):
        f=solution(55).canJump
        for n in range(1,6):
            for a in product(range(3),repeat=n):
                reachable={0}
                for i in range(n):
                    if i in reachable:reachable.update(range(i+1,min(n,i+a[i]+1)))
                self.assertEqual(f(list(a)),n-1 in reachable)
    def test_inplace_prefix_contract(self):
        for task,limit in [(26,1),(80,2)]:
            f=solution(task).removeDuplicates
            for n in range(6):
                for raw in product(range(3),repeat=n):
                    a=sorted(raw)
                    expected=[x for x in sorted(set(a)) for _ in range(min(limit,a.count(x)))]
                    k=f(a)
                    self.assertEqual((k,a[:k]),(len(expected),expected))
    def test_audited_vowels_independent(self):
        f=solution(345).reverseVowels
        for s in ['Example','No vowels','aA','hello','AEIOUaeiou','']:
            values=[c for c in s if c in 'aeiouAEIOU'][::-1]
            it=iter(values)
            expected=''.join(next(it) if c in 'aeiouAEIOU' else c for c in s)
            self.assertEqual(f(s),expected)
    def test_gas_validity_with_multiple_answers(self):
        f=solution(134).canCompleteCircuit
        for n in range(1,5):
            for values in product([-1,0,1],repeat=n):
                gas=[max(0,x) for x in values]
                cost=[max(0,-x) for x in values]
                result=f(gas,cost)
                if result==-1:self.assertLess(sum(values),0)
                else:
                    total=0
                    for k in range(n):
                        total+=values[(result+k)%n]
                        self.assertGreaterEqual(total,0)
    def test_source_data_kept_unmodified(self):
        tasks=json.loads((BASE/'dataset_20.json').read_text(encoding='utf-8'))
        task=next(t for t in tasks if t['problem_idx']==345)
        self.assertIn('Exmlpae',task['small_test_cases'])
        patches=json.loads((BASE/'test_corrections.json').read_text(encoding='utf-8-sig'))
        self.assertEqual(len(patches),2)

if __name__=='__main__':unittest.main(verbosity=2)
