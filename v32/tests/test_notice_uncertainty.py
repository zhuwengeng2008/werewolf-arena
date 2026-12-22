import unittest
from arena.bots import HttpSeat
from arena.game import Notice

class LostAck(HttpSeat):
    def __init__(self):
        super().__init__('http://127.0.0.1:1',1); self.calls=[]
    def _post(self,action,payload):
        self.calls.append(action)
        if action=='perceive': raise OSError('simulated lost acknowledgement')
        return {'success':True}

class TestLostAck(unittest.TestCase):
    def test_unknown_delivery_is_not_retried(self):
        player=LostAck(); notices=(Notice('start',1,'1号'),)
        with self.assertRaises((OSError,RuntimeError)):
            player.flush_notices('villager',notices)
        self.assertEqual(player.cursor,0)
        with self.assertRaises((OSError,RuntimeError)):
            player.flush_notices('villager',notices)
        self.assertEqual(player.calls,['init','perceive'])
