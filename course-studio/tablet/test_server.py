import json
import tempfile
import unittest
from pathlib import Path
from server import State,load_deck,is_lan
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
    def test_lan(self):
        self.assertTrue(is_lan(ipaddress.ip_address("192.168.1.5")))
        self.assertFalse(is_lan(ipaddress.ip_address("8.8.8.8")))

if __name__=="__main__":unittest.main()
