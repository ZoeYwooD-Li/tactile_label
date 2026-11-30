import copy,unittest
from analysis import analyze,force_summary,upgrade
class AnalysisChecks(unittest.TestCase):
    def test_time_weighted_mean_and_gaps(self):
        # 0N at 0s, 2N at .1s => exactly 1N time-weighted mean.
        rows=[[0,0,0,0,0],[.1,0,0,0,2],[1,0,0,0,20]]
        self.assertAlmostEqual(force_summary(rows,0,.1)['mean_n'],1)
        self.assertAlmostEqual(force_summary(rows,0,1)['coverage'],.1)
        self.assertAlmostEqual(force_summary(rows,.02,.08)['mean_n'],1)
    def test_placement_and_holding_exclude_uncertain_brackets(self):
        row=dict(contact='1.0–1.2',pull='2.0–2.3',detach='4.0–4.4',slip='无',place_start='7.0–7.2',place='8.0–8.4',drop='无',attempt_start=0,attempt_end=10,result='成功摘下并放入盘子')
        out=analyze(row,{'thumb':[[i/10,0,0,0,3] for i in range(101)]})
        self.assertEqual([(p['start'],p['end']) for p in out['phases']],[(1.2,2),(2.3,4),(4.4,7),(7.2,8)])
        self.assertIn('待核看',out['phases'][2]['name'])
        self.assertAlmostEqual(out['phases'][3]['force']['thumb']['mean_n'],3)
        row['holding_confirmed']=True
        self.assertIn('已核看',analyze(row,{})['phases'][2]['name'])
        row.update(place_start='无',place='无',drop='6.0',result='摘下后夹持滑落')
        out=analyze(row,{})
        self.assertEqual(out['phases'][-1]['end'],6)
        self.assertFalse(any(p['name']=='放盘/松手' for p in out['phases']))
    def test_physical_finger_mapping_for_both_modalities(self):
        from finger_mapping import topic
        from reader import Bag
        expected={'thumb':'pinky','index':'ring','middle':'middle','ring':'index','pinky':'thumb'}
        b=object.__new__(Bag);b.start=0;b.force={}
        for i,suffix in enumerate(['thumb','index','middle','ring','pinky'],1):
            b.force[f'/sharpa/right/tactile/{suffix}/wrench']=[[0,0,i,0,0]]
        curves=b.curves()
        for physical,suffix in expected.items():
            for kind in ['deformation','wrench']:
                self.assertEqual(topic('right',physical,kind),f'/sharpa/right/tactile/{suffix}/{kind}')
                self.assertEqual(topic('left',physical,kind),f'/sharpa/left/tactile/{physical}/{kind}')
        self.assertEqual([curves['right_'+f][0][4] for f in ['thumb','index','middle','ring','pinky']],[5,4,3,2,1])
    def test_old_success_does_not_become_tray_success(self):
        old=dict(category='成功持稳',result='摘下并持稳',schema_version=1)
        before=copy.deepcopy(old);adapted=upgrade(old)
        self.assertEqual(old,before);self.assertEqual(adapted['result'],'待确认')
        self.assertEqual(adapted['place'],'?');self.assertEqual(adapted['drop'],'?')
        self.assertEqual(upgrade(dict(result='未摘下'))['result'],'没有成功摘下')
if __name__=='__main__':unittest.main()
