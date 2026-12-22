"""Regression for delivery of each seat's own final inbox."""
from dataclasses import asdict
import unittest

from arena.bots import HttpSeat, PRESETS, RuleBot
from arena.game import Referee, SEATS


class MemoryHttpSeat(HttpSeat):
    def __init__(self, seed, seat, fail_result=False):
        super().__init__('http://127.0.0.1:1', 1)
        self.bot = RuleBot(PRESETS['baseline'], seed, seat)
        self.calls = []
        self.fail_result = fail_result

    def _post(self, action, payload):
        self.calls.append((action, payload))
        if self.fail_result and action == 'perceive' and payload['status'] == 'result':
            raise RuntimeError('injected failure')
        return {'success': True, 'result': self.response if action == 'interact' else None}

    def act(self, view):
        self.response = self.bot.act(view)
        return super().act(view)


def make_game(seed, remotes, fail_result=None):
    players = {seat: (MemoryHttpSeat(seed, seat, fail_result == seat) if seat in remotes
                      else RuleBot(PRESETS['baseline'], seed, seat)) for seat in SEATS}
    return Referee(seed, players, record=True)


class TestTerminalDelivery(unittest.TestCase):
    def assert_inbox(self, game, seat):
        player = game.players[seat]
        delivered = [payload for action, payload in player.calls if action == 'perceive']
        expected = [{'role': game.roles[seat], **asdict(n)} for n in game.inboxes[seat]]
        self.assertEqual(delivered, expected)
        self.assertEqual(delivered[-1]['status'], 'result')
        self.assertEqual(sum(action == 'init' for action, _ in player.calls), 1)
        self.assertEqual(sum(action == 'interact' for action, _ in player.calls), game.actions[seat])
        self.assertEqual(player.cursor, len(expected))

    def test_all_seats_receive_exactly_their_own_notices_no_extra_actions(self):
        for seed in (371090, 371092, 371093, 371100):
            with self.subTest(seed=seed):
                game = make_game(seed, SEATS)
                result = game.run()
                reference = make_game(seed, ()).run()
                self.assertEqual(result, reference)
                for seat in SEATS:
                    self.assert_inbox(game, seat)

    def test_final_delivery_failure_is_not_scored_and_other_seats_are_flushed(self):
        game = make_game(371092, ('2号', '3号'), fail_result='2号')
        with self.assertRaisesRegex(RuntimeError, '2号'):
            game.run()
        self.assert_inbox(game, '3号')
        player = game.players['2号']
        self.assertEqual(player.cursor, len(game.inboxes['2号']) - 1)
        self.assertEqual(sum(a == 'perceive' and p['status'] == 'result' for a, p in player.calls), 1)

    def test_flush_is_idempotent_after_success(self):
        game = make_game(371092, ('2号',))
        game.run()
        player = game.players['2号']
        before = list(player.calls)
        player.flush_notices(game.roles['2号'], tuple(game.inboxes['2号']))
        self.assertEqual(player.calls, before)

    def test_never_acted_seat_initializes_before_terminal_delivery(self):
        # Direct adapter boundary: even a seat without any action has its start/result inbox.
        from arena.game import Notice
        player = MemoryHttpSeat(1, '2号')
        notices = (Notice('start', 1, '2号'), Notice('result', 1, message='狼人阵营获胜'))
        player.flush_notices('villager', notices)
        self.assertEqual([a for a, _ in player.calls], ['init', 'perceive', 'perceive'])
        self.assertEqual(player.cursor, 2)


if __name__ == '__main__':
    unittest.main()
