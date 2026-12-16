import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'core'))
from presentation import connection_status,history_rows,filtered_history
class PresentationTests(unittest.TestCase):
    def test_status(self):
        self.assertEqual(connection_status({}),'Service unavailable')
        self.assertEqual(connection_status({'build':'x'}),'Waiting for browser')
        self.assertEqual(connection_status({'last_capability_ms':100000},now=150),'Synology recently connected')
        self.assertEqual(connection_status({'last_capability_ms':100000},now=180),'Waiting for browser')
        self.assertEqual(connection_status({'active_requests':1}),'Processing requests')
    def test_history(self):
        rows=history_rows({'jobs':[{'unit':1,'status':'confirmed','updated':1}],'previews':[{'at':2,'filename':'photo.jpg','format':'JPEG','seconds':1}]})
        self.assertEqual(rows[0][1],'photo.jpg')
        self.assertIn('NAS unit 1',rows[1][1])

    def test_filter(self):
        data={'jobs':[{'unit':1,'status':'confirmed','updated':1}],'previews':[{'at':2,'filename':'Photo.JPG','format':'JPEG','seconds':1},{'at':3,'filename':'Other.heic','format':'HEIF','seconds':2}]}
        self.assertEqual(len(filtered_history(data,'All')),3)
        self.assertEqual(filtered_history(data,'JPEG','photo')[0][1],'Photo.JPG')
        self.assertEqual(filtered_history(data,'HEIF','photo'),[])
        self.assertEqual(len(filtered_history(data,'Videos')),1)
