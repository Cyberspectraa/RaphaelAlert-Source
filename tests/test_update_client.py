import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'raphael'))
from update_client import parse_release,compare_versions,UpdateRejected

class UpdateSecurityTests(unittest.TestCase):
 def valid(self):
  return {'tag_name':'v4.48.1','draft':False,'prerelease':False,
    'assets':[{'name':'Raphael-Setup-4.48.1.exe','size':12345,
     'browser_download_url':'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.1/Raphael-Setup-4.48.1.exe'}],
    'body':'Installer SHA-256: '+('a'*64)}
 def test_new_version(self):
  self.assertTrue(compare_versions('4.48.1','4.48.0'))
  self.assertFalse(compare_versions('4.48.0','4.48.0'))
  self.assertFalse(compare_versions('4.47.9','4.48.0'))
 def test_rejects_malicious_and_malformed_metadata(self):
  valid=self.valid(); self.assertEqual(parse_release(valid,'4.48.0').name,'Raphael-Setup-4.48.1.exe')
  bad=[]
  for key,value in [('tag_name','v4.48.1-rc1'),('draft',True),('prerelease',True)]:
   c={**valid,key:value};bad.append(c)
  for key,value in [('name','other.exe'),('size',0),('browser_download_url','https://evil.example/installer.exe'),('browser_download_url','http://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.1/Raphael-Setup-4.48.1.exe'),('browser_download_url','https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.1/evil.exe')]:
   c={**valid,'assets':[{**valid['assets'][0],key:value}]};bad.append(c)
  bad.append({**valid,'body':'no hash'})
  bad.append({**valid,'assets':[]})
  for c in bad:
   with self.subTest(c=c):
    with self.assertRaises(UpdateRejected):parse_release(c,'4.48.0')
 def test_stale_version(self):
  with self.assertRaises(UpdateRejected): parse_release(self.valid(),'4.49.0')

if __name__=='__main__':unittest.main()
