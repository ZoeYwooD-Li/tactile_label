import threading,unittest
from prefetch import Prefetch,following,order_key
class PrefetchChecks(unittest.TestCase):
    def test_order_and_group_boundary(self):
        rows=[{'id':k} for k in ['B__episode10','A__episode100','A__episode9','A__episode54','B__episode2','C__episode1']]
        self.assertEqual([r['id'] for r in sorted(rows,key=order_key)],['A__episode9','A__episode54','A__episode100','B__episode2','B__episode10','C__episode1'])
        self.assertEqual(following(rows,'A__episode100','AB',2),['B__episode2','B__episode10'])
        self.assertEqual(following(rows,'A__episode100','A',2),[])
    def test_replace_queue_and_keep_ready_status(self):
        started=threading.Event();release=threading.Event();seen=[]
        def prepare(rid):
            seen.append(rid)
            if rid=='A__episode2':started.set();release.wait(2)
        p=Prefetch(prepare);rows=[{'id':f'A__episode{i}'} for i in range(1,6)]
        p.configure(rows,'A__episode1','A',2,True);self.assertTrue(started.wait(2))
        p.configure(rows,'A__episode3','A',1,True);release.set()
        with p.condition:self.assertTrue(p.condition.wait_for(lambda:p.states.get('A__episode4',{}).get('state')=='ready',2))
        self.assertEqual(seen,['A__episode2','A__episode4'])
        self.assertEqual(p.status()['items'][-1]['state'],'ready')
    def test_pause_and_failure_do_not_touch_annotations(self):
        started=threading.Event();release=threading.Event();seen=[]
        def prepare(rid):started.set();release.wait(2);seen.append(rid);raise ValueError('missing source')
        p=Prefetch(prepare);rows=[{'id':f'B__episode{i}'} for i in range(1,5)]
        p.configure(rows,'B__episode1','B',2,True);self.assertTrue(started.wait(2))
        p.configure(rows,'B__episode1','B',2,False);release.set()
        with p.condition:self.assertTrue(p.condition.wait_for(lambda:p.running is None,2))
        self.assertEqual(len(seen),1);self.assertFalse(p.status()['enabled']);self.assertEqual(p.queue,[])
if __name__=='__main__':unittest.main()
