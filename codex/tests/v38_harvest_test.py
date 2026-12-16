"""Exercise the real register, reconcile, settle and replay paths in a temporary project."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

T = Path(__file__).resolve().parents[1] / 'skills/research-orchestrator/templates'
sys.path.insert(0, str(T))
import lemvo_common as lc

def mod(name):
    return lc.load_sibling(str(T / 'lemvo_common.py'), name + '.py')

ew, je, work, idle, brief = map(mod, ('event-wait', 'job-events', 'work-unit', 'runtime-idle', 'research-brief'))

def write(path, obj):
    Path(path).write_text(json.dumps(obj), encoding='utf-8')

class Harvest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.root = Path.cwd()
        self.td = Path('turns/t1')
        self.td.mkdir(parents=True)
        self.runtime = ew.Runtime(self.root)
        self.directory = Path('.lemvo-receipts')
        self.registry = Path('.lemvo-jobs.json')
        self.report = self.td/'work-result.json'
        for patcher in (patch.dict(os.environ, LEMVO_MANAGED_ROOT=str(self.root),
                                   LEMVO_TURN_ID='t1', LEMVO_TURN_DIR=str(self.td),
                                   LEMVO_DISABLE_PREFETCH_INSIGHTPRO='1', LEMVO_GPU_POOL_AUTOSYNC='0'),
                        patch.object(self.runtime, 'identity', side_effect=lambda pid: dict(
                            pid=pid, uid=42, start='345', state='S')),
                        patch.object(os, 'getuid', create=True, return_value=42),
                        patch.object(self.runtime, 'ancestors', return_value=set())):
            patcher.start()
            self.addCleanup(patcher.stop)
        for k in ('LEMVO_BATCH_JOIN_SEC','LEMVO_BATCH_MAX_SEC','LEMVO_LATE_JOIN_SEC'):
            os.environ.pop(k, None)

    def register(self, name='A', size=None, **kw):
        return self.runtime.register(990001+ord(name), job_id=name, done=[str(self.root/(name+'.json'))],
                                     batch_id='cohort' if size else None, batch_size=size, **kw)

    def done(self, name='A', value=.54, status='succeeded'):
        write(name+'.json', dict(status=status, job_id=name, metrics={'acc':value}))

    def poll(self):
        return je.reconcile(self.registry, '.lemvo-jobstates.json', self.directory)

    def pending(self):
        return [r for r in (je.load(p) for p in self.directory.glob('*.json')) if not r['consumed']]

    def test_chain_single_dispatch(self):
        for i, name in enumerate('ABCDE'):
            self.register(name, 5)
            self.done(name)
            status = self.poll()
            self.assertEqual(status.split()[0], 'PENDING' if i < 4 else 'DONE')
            self.assertEqual(len(self.pending()), i+1)
        self.assertEqual(len({x['event_key'] for x in self.pending()}),5)
        self.assertEqual(self.poll(), 'DONE')
        self.assertEqual(len(self.pending()),5)

    def test_other_decision_takes_batch(self):
        self.register('A', 2)
        self.done()
        self.assertTrue(self.poll().startswith('PENDING'))
        self.register('C')
        self.done('C')
        self.assertEqual(self.poll(), 'DONE')
        for p in self.directory.glob('*.json'):
            write(p, dict(je.load(p), consumed=True))
        self.register('B',2)
        self.done('B')
        self.assertEqual(self.poll(), 'DONE')
        self.assertEqual(len(self.pending()),1)

    def test_gap_expiry_restart_and_cap(self):
        self.register('A',2)
        self.done()
        self.assertTrue(self.poll().startswith('PENDING'))
        live = [dict(status='running', job_id='B', delivery_batch_id='cohort', delivery_batch_size=2)]
        now = time.time()
        self.assertEqual(je.coalesce_reason(self.directory, live, now+91), 'batch')
        self.assertIsNone(je.coalesce_reason(self.directory, [], now+91))
        self.assertIsNone(je.coalesce_reason(self.directory, live, now+7201))
        self.assertIsNone(je.coalesce_reason(self.directory, [dict(live[0],depends_on=['A'])], now))

    def test_failure_or_revision_bypasses_delay(self):
        self.register('A',3)
        self.done()
        self.poll()
        self.done(value=.33)
        self.assertEqual(self.poll(), 'DONE')
        self.assertEqual(len(self.pending()),1)
        self.assertEqual(self.pending()[0]['terminal_revision'],2)
        self.register('B',3)
        self.done('B',status='failed')
        self.assertIn(self.poll(), ('ENDED','EVENTS'))
        self.assertTrue(any(r['status']=='failed' for r in self.pending()))

    def test_removed_in_worker_only_defers_exact_completed_version(self):
        self.register()
        job = je.load(self.registry)[0]
        write(self.td/'context-plan.json', {'dispatch_bindings':[je.binding(job)]})
        self.done()
        write(self.registry, [])
        write(self.report, {'status':'waiting'})
        idle.settle(self.root,self.td)
        self.poll()
        self.assertEqual(len(self.pending()),1)
        live = [dict(status='running', job_id='other')]
        self.assertEqual(je.coalesce_reason(self.directory,live,time.time()), 'late-success')
        self.assertIsNone(je.coalesce_reason(self.directory,[],time.time()))
        self.assertIsNone(je.coalesce_reason(self.directory,live,time.time()+3601))
        self.done(value=.32)
        self.poll()
        self.assertIsNone(je.coalesce_reason(self.directory,live,time.time()))

    def test_removing_a_live_binding_does_not_hold_its_future_result(self):
        self.register()
        key = je.binding(je.load(self.registry)[0])
        write(self.registry, [])
        self.assertEqual(je.returned_jobs({'dispatch_bindings':[key]},self.root),[])

    def test_harvest_exact_and_recover(self):
        job = self.register()
        self.done()
        key = self.runtime.harvest([job])[0]['event_key']
        self.assertEqual(len(self.pending()),1)
        write(self.report,dict(status='waiting'))
        self.assertIn(key,work.settle(self.td)['handled_events'])
        self.done(value=.42)
        self.poll()
        je.confirm_observed(self.td)
        je.confirm_observed(self.td)
        self.assertEqual(len(self.pending()),1)
        self.assertNotEqual(key,self.pending()[0]['event_key'])

    def test_ack_wait_after_commit(self):
        job = self.register()
        self.done()
        self.runtime.harvest([job])
        self.runtime.harvest([job])
        write(self.report,dict(status='completed'))
        work.settle(self.td)
        self.assertEqual(len(self.pending()),1)
        je.confirm_observed(self.td)
        self.poll()
        self.assertFalse(self.pending())

    def test_failed_harvest_survives_marker_and_registry_rotation(self):
        job = self.register()
        self.done(status='failed')
        row = self.runtime.harvest([job])[0]
        self.assertTrue(row['ack_on_success'])
        Path('A.json').rename('old.json')
        write(self.registry, [])
        write(self.report, dict(status='waiting', handled_events=[row['event_key']]))
        work.settle(self.td)
        self.assertEqual(len(self.pending()), 1)
        self.assertEqual(je.confirm_observed(self.td), 1)
        self.assertEqual(je.confirm_observed(self.td), 0)
        self.poll()
        self.assertFalse(self.pending())

    def test_failed_harvest_never_acks_a_correction_or_failed_turn(self):
        job = self.register()
        self.done(status='failed')
        key = self.runtime.harvest([job])[0]['event_key']
        write(self.report, dict(status='completed'))
        work.settle(self.td)
        self.done(value=.88)
        self.poll()
        je.confirm_observed(self.td)
        self.assertEqual([r['status'] for r in self.pending()], ['succeeded'])
        self.assertNotEqual(key, self.pending()[0]['event_key'])
        other = self.register('B')
        self.done('B', status='failed')
        failed = self.runtime.harvest([other])[0]['event_key']
        write(self.report, dict(status='failed', handled_events=[failed]))
        self.assertEqual(je.confirm_observed(self.td), 0)
        self.assertIn(failed, [r['event_key'] for r in self.pending()])

    def retry(self, name):
        return self.runtime.register(990010 + ord(name), job_id=name, done=['done.json'], failed=['FAILED'])

    def test_anonymous_retry_owns_result_once_across_both_registries(self):
        first = self.retry('A')
        Path('FAILED').write_text('oom')
        self.poll()
        Path('FAILED').rename('prior_failure')
        self.retry('B')
        self.retry('C')
        write('done.json', dict(shard=0, n=500, wall_sec=14.1, out='records.jsonl'))
        self.assertEqual(self.runtime.harvest([first])[0]['status'], 'failed')
        write(self.report, dict(status='waiting'))
        work.settle(self.td)
        je.confirm_observed(self.td)
        for rows in (list(reversed(je.load(self.registry))), je.load(self.registry)[:2]):
            write(self.registry, rows)
            self.poll()
            self.assertEqual([(r['job_id'], r['status']) for r in self.pending()], [('C', 'succeeded')])
        self.assertEqual(len(list(self.directory.glob('job-event-*.json'))), 2)

    def test_retry_explicit_identity_and_live_producers(self):
        self.retry('A')
        self.retry('B')
        write('done.json', dict(job_id='A', status='completed', metrics={'acc':.7}))
        with patch.object(je, '_alive_identity', return_value=True):
            self.poll()
            self.assertEqual([(r['job_id'], r['status']) for r in self.pending()], [('A','succeeded')])
            write('done.json', dict(status='completed', metrics={'acc':.8}))
            self.poll()
            self.assertEqual(len(self.pending()), 1)
            self.assertTrue(all(r['producer_alive'] for r in je.load('.lemvo-jobstates.json')))
        self.poll()
        self.assertEqual({r['job_id']:r['metrics']['acc'] for r in self.pending()}, {'A':.7, 'B':.8})

    def test_retry_shared_failure_and_independent_shard(self):
        self.retry('A')
        self.retry('B')
        self.register('C')
        self.done('C')
        Path('FAILED').write_text('oom')
        self.poll()
        self.assertEqual(sorted((r['job_id'], r['status']) for r in self.pending()),
                         [('B', 'failed'), ('C', 'succeeded')])

    def test_no_ack_on_error_or_fallback(self):
        job = self.register()
        self.done()
        self.runtime.harvest([job])
        work.settle(self.td,rc=1)
        je.confirm_observed(self.td)
        self.assertEqual(len(self.pending()),1)

    def test_stale_not_consumed(self):
        job = self.register()
        self.done()
        key = self.runtime.harvest([job])[0]['event_key']
        write(self.report,dict(status='completed',handled_events=[key]))
        write(self.td/'work-settlement.json',dict(promoted=False))
        self.assertEqual(je.confirm_observed(self.td),0)
        self.assertEqual(len(self.pending()),1)

    def test_separate_result_file(self):
        self.register(result_file=str(self.root/'score.json'))
        write('score.json', dict(metrics=dict(acc=.82)))
        write('A.json',dict(status='succeeded'))
        self.poll()
        rec = self.pending()[0]
        self.assertEqual(Path(rec['result_file']), self.root/'score.json')
        self.assertEqual(rec['metrics']['acc'],.82)

    def test_incomplete_measurements_are_never_acknowledged(self):
        job = self.register(result_file=str(self.root/'score.json'))
        write('A.json',dict(status='succeeded'))
        Path('score.json').write_text('{"acc":0.')
        self.poll()
        self.assertFalse(any(r['status']=='succeeded' for r in self.pending()))
        self.assertFalse(self.runtime.harvest([job])[0].get('ack_on_success'))

    def test_batch_receipt_index_and_failed_settlement(self):
        self.register('A',2)
        self.register('B',2)
        self.done('A')
        self.done('B')
        self.poll()
        batch = self.td/'job-batch.list'
        batch.write_text(''.join(str(p)+'\n' for p in self.directory.glob('*.json')))
        Path('request').write_text('Compare results')
        work.prepare(self.td,Path('request'),Path('prompt'))
        index = je.load(self.td/'receipt-index.json')
        self.assertEqual(len(index['receipts']),2)
        self.assertEqual({r['delivery_batch_id'] for r in index['receipts']},{'cohort'})
        self.assertEqual({r['event_key'] for r in index['receipts']},{r['event_key'] for r in self.pending()})
        write(self.report,dict(status='failed'))
        mod('runtime-support').receipts_consume(batch)
        self.assertEqual(len(self.pending()),2)

    def test_running_member_visible_with_long_history(self):
        rows=[dict(job_id=str(i),status='succeeded') for i in range(69)]
        rows.append(dict(job_id='live',status='running',delivery_batch_id='wave',delivery_batch_size=2))
        snap,_=brief.dispatch_snapshot(rows,rows,{},[],None)
        self.assertEqual(snap['shown'][0]['job_id'],'live')

    def test_missing_explicit_result_is_not_an_ack(self):
        job = self.register()
        self.done()
        self.runtime.harvest([job])
        work.settle(self.td)
        je.confirm_observed(self.td)
        self.assertEqual(len(self.pending()),1)

    def test_only_managed_pure_loop(self):
        loop = "for i in $(seq 1 55); do\n if [ -f a/b ] && ! pgrep -f 'collector' >/dev/null; then echo OK; break; fi\n sleep 10\ndone\ntail -n 2 log"
        def hook(cmd):
            return self.runtime.hook(dict(hook_event_name='PreToolUse',tool_name='Bash',tool_input=dict(command=cmd)))
        self.assertEqual(hook(loop)['hookSpecificOutput']['permissionDecision'],'deny')
        for cmd in (loop+'\npython train.py',loop.replace('echo OK','touch flag'),loop+' > out','cat log'):
            self.assertEqual(hook(cmd),{})
        os.environ.pop('LEMVO_MANAGED_ROOT')
        self.assertEqual(hook(loop),{})

    def test_capture_and_refresh(self):
        name = 'counts.json'
        data = dict(arms=dict(a=dict(dev=dict(acc=.57)), b=dict(dev=dict(acc=.51))),pairs={'a-b':dict(delta_pts=6)})
        write(name,data)
        write(self.report,dict(status='completed',summary='approx .56',artifact_refs=[name,name,'../outside.json']))
        result=work.settle(self.td)
        self.assertEqual(len(result['measurement_sources']),1)
        table=je.load(self.td/'measurement-table.json')['tables'][0]
        self.assertEqual(table['rows'][0]['values']['acc'],.57)
        Path('prompt').write_text('Review results')
        work.prepare(Path('turns/t2'),Path('prompt'),Path('out'))
        self.assertIn('0.57',Path('out').read_text(encoding='utf-8'))
        write(name,dict(data,retracted=True))
        work.prepare(Path('turns/t3'),Path('prompt'),Path('out'))
        self.assertIn('changed or is unavailable',Path('out').read_text(encoding='utf-8'))
        self.assertNotIn('0.57',Path('out').read_text(encoding='utf-8'))
        for obj in (dict(data,status='running'),dict(data,retracted=True),dict(data,status='failed')):
            write(name,obj)
            self.assertEqual(brief.measurement_tables([name]),[])

@unittest.skipUnless(os.name=='posix', 'Linux controller')
class Controller(unittest.TestCase):
    def test_real_controller_delivers_once_for_sequential_jobs(self):
        import runtime_idle_settlement_test as integration
        harness = integration.IdleSettlementAndArchTests()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        root = harness.p
        harness.write_state()
        harness.env['LEMVO_BATCH_JOIN_SEC']='60'
        def arm(name):
            write(root/(name+'.json'),dict(status='succeeded',metrics={'acc':.72},job_id=name))
            path = root/'.lemvo-jobs.json'
            rows = je.load(path, [])
            rows.append(dict(job_id=name,run_id=name,name=name,delivery_batch_id='seq',
                             delivery_batch_size=3,done_file=str(root/(name+'.json')),accept_cached_markers=True))
            je.atomic(path,rows)
        def count(n):
            return len(list((root/'.lemvo-receipts').glob('job-event-*.json')))==n
        arm('A')
        harness.start_controller(root)
        self.assertTrue(harness.until(lambda: count(1),timeout=25))
        time.sleep(.6)
        self.assertEqual(harness.calls(),[])
        arm('B')
        self.assertTrue(harness.until(lambda: count(2),timeout=25))
        time.sleep(.6)
        self.assertEqual(harness.calls(),[])
        arm('C')
        self.assertTrue(harness.until(lambda: count(3) and len(harness.calls())==1 and
                                      not je.pending(root/'.lemvo-receipts'),timeout=35))
        time.sleep(.8)
        self.assertEqual(len(harness.calls()),1)
        indexes=list((root/'turns').glob('*/receipt-index.json'))
        self.assertEqual(len(indexes),1)
        self.assertEqual(len(je.load(indexes[0])['receipts']),3)

if __name__ == '__main__':
    unittest.main()
