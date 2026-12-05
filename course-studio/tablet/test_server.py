import json
import tempfile
import unittest
from pathlib import Path
from server import State,load_deck,is_lan,rank_adapters,auto_adapter
from unittest.mock import patch
from types import SimpleNamespace
import ipaddress
import threading
import http.client
from server import make_server

class TestDeck(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.studio=Path(self.tmp.name)
        self.folder=self.studio/"private-decks"/"demo"
        self.folder.mkdir(parents=True)
        (self.folder/"01.png").write_bytes(b"test")
        self.path=self.folder/"deck.json"
    def tearDown(self): self.tmp.cleanup()
    def write(self,src="private-decks/demo/01.png",kind="image"):
        self.path.write_text(json.dumps({"lessons":[{"cues":[{"title":"t","speech":["private"],"action":"private action","visual":{"kind":kind,"src":src}}]}]}),encoding="utf-8")
    def test_deck(self):
        self.write()
        self.assertEqual(load_deck(self.path,self.studio)[0]["speech"],["private"])
    def test_traversal(self):
        self.write("../outside.png")
        with self.assertRaises(ValueError): load_deck(self.path,self.studio)
    def test_non_image(self):
        self.write(kind="live")
        with self.assertRaises(ValueError): load_deck(self.path,self.studio)
    def test_state(self):
        self.write();frames=load_deck(self.path,self.studio)*2
        s=State(frames,"http://192.168.0.1:8765")
        self.assertNotIn("speech",s.snapshot())
        self.assertNotIn("action",s.snapshot())
        self.assertEqual(s.snapshot(True)["speech"],["private"])
        self.assertTrue(s.command({"op":"jump","index":1,"rev":0}))
        self.assertFalse(s.command({"op":"jump","index":0,"rev":0}))
        self.assertFalse(s.command({"op":"jump","index":2,"rev":1}))
        self.assertEqual(s.index,1)
    def test_http(self):
        self.write()
        state=State(load_deck(self.path,self.studio)*2,"http://192.168.1.1:8765")
        server=make_server("127.0.0.1",0,state,False)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        def request(method,path,body=None,cookie=None,origin=None):
            c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
            headers={}
            if cookie: headers["Cookie"]=cookie
            if body is not None:
                headers.update({"Content-Type":"application/json","Origin":origin or "http://"+server.authority})
                body=json.dumps(body)
            try:
                c.request(method,path,body,headers)
                r=c.getresponse()
                return r.status,r.getheader("Set-Cookie"),r.read()
            finally: c.close()
        try:
            self.assertEqual(request("GET","/api/state")[0],403)
            self.assertEqual(request("GET","/media/0")[0],404)
            self.assertEqual(request("GET","/screen")[0],404)
            self.assertEqual(request("POST","/api/pair",{"token":state.pair},origin="http://evil")[0],403)
            status,cookie,_=request("POST","/api/pair",{"token":state.pair})
            self.assertEqual(status,200);cookie=cookie.split(";")[0]
            self.assertEqual(request("GET","/api/state",cookie=cookie)[0],200)
            self.assertEqual(request("GET","/api/pair-url",cookie=cookie)[0],404)
            self.assertEqual(request("GET","/private-decks/demo/deck.json",cookie=cookie)[0],404)
            self.assertEqual(request("POST","/api/command",{"op":"jump","index":1,"rev":0},cookie)[0],200)
            self.assertEqual(request("POST","/api/command",{"op":"jump","index":0,"rev":0},cookie)[0],409)
        finally: server.shutdown();server.server_close();worker.join()
    def test_rank_adapters(self):
        records=[
            {"address":"10.6.7.1","name":"VPN","gateway":True},
            {"address":"172.22.80.1","name":"vEthernet (WSL)","gateway":True},
            {"address":"192.168.1.75","name":"Wi-Fi","medium":"9","gateway":True},
            {"address":"192.168.2.4","name":"Ethernet","medium":"802.3","gateway":True},
        ]
        self.assertEqual(rank_adapters(records),("192.168.1.75","Wi-Fi"))
        records[2]["address"]="172.20.10.3"  # phone hotspot subnet
        self.assertEqual(rank_adapters(records),("172.20.10.3","Wi-Fi"))
        self.assertIsNone(rank_adapters(records[:2]))
        self.assertEqual(rank_adapters(records[-1:]),("192.168.2.4","Ethernet"))
        self.assertIsNone(rank_adapters(records+[{"address":"192.168.5.2","name":"Wi-Fi 2","medium":"9","gateway":True}]))
        self.assertIsNone(rank_adapters([{"address":"169.254.2.4","name":"Wi-Fi"}]))
        self.assertEqual(rank_adapters([{"address":"192.168.4.2","name":"Беспроводная сеть","gateway":False}]),("192.168.4.2","Беспроводная сеть"))
    def test_auto_adapter(self):
        payload=[{"address":"192.168.43.11","name":"Wi-Fi","medium":"9","gateway":True}]
        with patch("server.sys.platform","win32"),patch("server.subprocess.run",return_value=SimpleNamespace(stdout=json.dumps(payload))):
            self.assertEqual(auto_adapter(),("192.168.43.11","Wi-Fi"))
        with patch("server.sys.platform","win32"),patch("server.subprocess.run",side_effect=OSError):
            self.assertIsNone(auto_adapter())
    def test_lan(self):
        self.assertTrue(is_lan(ipaddress.ip_address("192.168.1.5")))
        self.assertFalse(is_lan(ipaddress.ip_address("8.8.8.8")))

if __name__=="__main__":unittest.main()
