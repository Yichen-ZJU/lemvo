"""3.7 regressions for evidence and stage handoff."""
from pathlib import Path
import tempfile, unittest, importlib.util, json, os
tpl=Path(__file__).resolve().parents[1]/'skills/research-orchestrator/templates'
def mod(name):
    spec=importlib.util.spec_from_file_location(name,str(tpl/(name+'.py')))
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
w=mod('work-unit')
s=w._load_strategy_module()
ev=w._ev
job=mod('job-events')

class Research(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(d.name)
        self.root=Path.cwd()

    def test_attempts(self):
        s.upsert_direction(self.root,'one',title='one',status='probing',set_active=True)
        s.upsert_direction(self.root,'two',title='two',status='queued')
        Path('logs').mkdir()
        rows=[dict(exp_id='e%d'%i,run_id='j',status='completed',metric_name='m%d'%i,
                   arm_id='treatment',metric=.5,direction_id='one') for i in range(6)]
        for count in (1,2):
            Path('logs/experiments.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
            f=s.analyze(self.root)['direction_frontier']
            self.assertEqual(f['active_direction']['completed_runs'],count)
            self.assertFalse(f['pivot_suggested'])
            rows.append(dict(rows[0],arm_id='other',exp_id='extra'))

    def test_reference(self):
        a=dict(exp_id='base',job_id='J',metric=.4,arm_id='a')
        b=dict(a,exp_id='treatment',arm_id='b',baseline_exp_id='base')
        self.assertTrue(ev.reference_matches(b,a))
        self.assertFalse(ev.reference_matches(dict(b,arm_id='a'),a))
        self.assertFalse(ev.baseline(dict(exp_id='full',effective_config={'adapter':None})))
        self.assertFalse(ev.compatible(dict(a,effective_config={'dataset':'D'}),dict(b,dataset='E')))

    def test_reporting(self):
        def age(goal):
            return ev.project_progress({'project_progress':{'work_since_target':6}},goal,
                'accuracy',[],[dict(name='accuracy',value=.4,split='train',dataset='synthetic')],
                True,False,True,False,'t')['work_since_target']
        self.assertEqual(age('real held-out accuracy'),7)
        self.assertEqual(age('synthetic training accuracy'),0)

    def test_stage(self):
        p=self.root/'done.json'
        def stage(n):
            p.write_text(json.dumps(dict(status='completed',metrics={'acc':.7},effective_config={'n_examples':n})))
            return job.extract_milestones({'stage_done_files':{'measure':str(p)}},{},self.root)[0][0]
        a,b=stage(100),stage(1000)
        self.assertEqual(a['milestone_id'],'measure')
        self.assertNotEqual(a['fingerprint'],b['fingerprint'])

    def test_batch(self):
        d=Path('.lemvo-receipts')
        d.mkdir()
        for i in range(11):
            (d/('%02d.json'%i)).write_text(json.dumps(dict(consumed=False,job_id=i,attempt_id='a')))
        self.assertEqual(len(w.pending_receipts_context()),11)
        Path('batch').write_text('.lemvo-receipts/10.json\n')
        self.assertEqual(w.pending_receipts_context(batch=Path('batch'))[0]['job_id'],10)

if __name__=='__main__':
    unittest.main()
