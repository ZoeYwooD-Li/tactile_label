"""Focused checks for time origin, split bags, CDR, stale frames, and durable labels."""
import copy,hashlib,json,sqlite3,struct,tempfile,unittest
from pathlib import Path
import reader,server

def header(stamp):
    b=struct.pack('<HH',256,0)+struct.pack('<iII',stamp//10**9,stamp%10**9,6)+b'thumb\0'
    return b+b'\0'*((-len(b))%4)
def image(stamp):
    b=header(stamp)+struct.pack('<III',2,3,6)+b'mono8\0'+b'\0'
    b+=b'\0'*((-len(b))%4)
    return b+struct.pack('<II',3,6)+bytes([0,51,102,153,204,255])
def wrench(stamp,xyz=(3,4,0)):
    b=header(stamp);b+=b'\0'*((-(len(b)-4))%8)
    return b+struct.pack('<6d',*xyz,0,0,0)

class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);files=[]
        for i in range(2):
            p=self.root/f'part{i}.db3';db=sqlite3.connect(p)
            db.executescript('create table topics(id integer primary key,name text,type text);create table messages(id integer primary key,topic_id integer,timestamp integer,data blob);')
            db.executemany('insert into topics values(?,?,?)',[(1,reader.CAMERAS[0],'sensor_msgs/msg/Image'),(2,reader.FORCES[0],'geometry_msgs/msg/WrenchStamped'),(3,reader.FORCES[5],'geometry_msgs/msg/WrenchStamped'),(4,reader.IMAGES[8],'sensor_msgs/msg/Image')])
            stamp=(100+i)*10**9
            db.executemany('insert into messages values(?,?,?,?)',[(1,1,stamp+7000000,image(stamp)),(2,2,stamp+8000000,wrench(stamp)),(3,3,stamp+9000000,wrench(stamp,(0,12,5))),(4,4,stamp+10000000,image(stamp))]);db.commit();db.close();files.append(str(p))
        self.record=dict(id='test',path=str(self.root),files=files,remote=False)
        self.before=[hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files]
        self.bag=reader.Bag(self.record,self.root/'cache')
    def tearDown(self):self.tmp.cleanup()
    def test_split_and_force(self):
        self.assertEqual(self.bag.start,100007000000)
        self.assertEqual(len(self.bag.metadata()['frame_times']),1) # first header precedes the first recorded message
        curve=self.bag.curves()['thumb'];self.assertAlmostEqual(curve[0][0],-.007)
        self.assertEqual(curve[0][1:],[3.,4.,0.,5.])
        self.assertEqual(self.bag.curves()['right_pinky'][0][1:],[0.,12.,5.,13.])
        self.assertEqual(self.bag.metadata()['finger_topics']['right']['thumb']['deformation'],'/sharpa/right/tactile/pinky/deformation')
        self.assertEqual(self.before,[hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in self.record['files']])
    def test_image_decode_and_gap(self):
        data=self.bag.images(0)['images'];self.assertTrue(data[reader.CAMERAS[0]]['jpeg'])
        self.assertTrue(data[reader.IMAGES[8]]['jpeg'])
        self.assertIn('error',data[reader.CAMERAS[1]])
        self.assertFalse(self.bag.images(.5)['images'][reader.CAMERAS[0]].get('jpeg'))
    def test_annotation_roundtrip_and_validation(self):
        row=dict(bag_id='test',camera=reader.CAMERAS[0],target='',schema_version=2,attempt_start=0,attempt_end=1,contact='?',pull='无',detach='0.4–0.6',slip='0.7;0.8–0.9',result='待确认',notes='测试')
        validated=server.validate(copy.deepcopy(row),{'test':self.record},self.bag)
        old=server.ROOT
        try:
            server.ROOT=self.root;(self.root/'data').mkdir();server.save_row(validated)
            revised=dict(validated,notes='更新');server.save_row(revised)
            self.assertEqual(len(server.load_rows()),1);self.assertEqual(server.load_rows()[0]['notes'],'更新')
            self.assertEqual(len(list((self.root/'data/history').glob('*.json'))),1)
            self.assertEqual(server.load_rows()[0]['force_unit'],'N')
            self.assertEqual(server.load_rows()[0]['schema_version'],3)
            self.assertEqual(server.load_rows()[0]['target'],'')
        finally:server.ROOT=old
        for change in [dict(contact='1.5'),dict(detach='0.8–0.2'),dict(attempt_end=float('nan')),dict(attempt_start=True),dict(contact='0.123')]:
            with self.assertRaises(ValueError):server.validate(dict(row,**change),{'test':self.record},self.bag)

    def test_right_cluster_without_left_attempt_fields(self):
        row=dict(bag_id='test',camera=reader.CAMERAS[0],annotation_kind='right_cluster',right_lift='0.0–0.4',right_hold='0.4–1.0')
        parsed=server.validate(row,{'test':self.record},self.bag)
        self.assertEqual(parsed['hand'],'right');self.assertEqual(parsed['result'],'右手果串粗标')
        self.assertEqual(parsed['contact'],'?');self.assertEqual(parsed['attempt_start'],0);self.assertEqual(parsed['attempt_end'],1)
        self.assertEqual([p['name'] for p in parsed['analysis']['phases']],['右手拎起番茄串','右手持续稳定拎持番茄串'])
        self.assertTrue(all(p['hand']=='right' for p in parsed['analysis']['phases']))
        for value in ['0.2','0.4–0.4','?']:
            with self.assertRaises(ValueError):server.validate(dict(bag_id='test',camera=reader.CAMERAS[0],annotation_kind='right_cluster',right_lift=value),{'test':self.record},self.bag)

    def test_default_endpoints_and_explicit_unknown(self):
        row=dict(bag_id='test',camera=reader.CAMERAS[0],annotation_kind='left_attempt',attempt_start=0,result='待确认')
        parsed=server.validate(row,{'test':self.record},self.bag)
        self.assertEqual(parsed['attempt_end'],self.bag.duration)
        self.assertIn('attempt_end',parsed['defaulted_fields'])
        parsed=server.validate(dict(row,attempt_end=.7),{'test':self.record},self.bag)
        self.assertEqual(parsed['attempt_end'],.7)
        right=dict(bag_id='test',camera=reader.CAMERAS[0],annotation_kind='right_cluster',right_hold='0.2')
        parsed=server.validate(right,{'test':self.record},self.bag)
        self.assertEqual(parsed['right_hold'],'0.2–1.0')
        self.assertIn('right_hold_end',parsed['defaulted_fields'])
        explicit=server.validate(dict(right,right_hold='0.2–0.6'),{'test':self.record},self.bag)
        self.assertEqual(explicit['right_hold'],'0.2–0.6')
        from analysis import apply_defaults
        self.assertEqual(apply_defaults(dict(right_hold='?'),1)['right_hold'],'?')
        self.assertEqual(apply_defaults(dict(right_hold='无'),1)['right_hold'],'无')

if __name__=='__main__':unittest.main()
