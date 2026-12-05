import json
import tempfile
import unittest
from pathlib import Path
from server import State,load_deck,is_lan
import ipaddress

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
    def test_lan(self):
        self.assertTrue(is_lan(ipaddress.ip_address("192.168.1.5")))
        self.assertFalse(is_lan(ipaddress.ip_address("8.8.8.8")))

if __name__=="__main__":unittest.main()
