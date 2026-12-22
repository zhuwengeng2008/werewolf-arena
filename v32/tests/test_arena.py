import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import unittest

from arena.bots import HttpSeat, PRESETS, RuleBot
from arena.experiment import comparison, scenarios, score, train
from arena.game import Notice, Observation, Referee, SEATS, dealt_roles, plurality, terminal

ROLES = dict(zip(SEATS, ("witch", "wolf", "villager", "wolf", "seer", "villager")))


class Scripted:
    def __init__(self, votes=None, knife=None, potion=None, check=None):
        self.votes = votes or {}
        self.knife = knife or {}
        self.potion = potion or {}
        self.check = check or {}
        self.views = []

    def act(self, view):
        self.views.append(view)
        if view.action in ("discuss", "wolf_speech"):
            return "逐项核对证据。"
        if view.action == "vote":
            return self.votes.get(view.round)
        if view.role == "wolf":
            return self.knife.get(view.round)
        if view.role == "witch":
            return self.potion.get(view.round, "不使用")
        return self.check.get(view.round)


class TestReferee(unittest.TestCase):
    def game(self, players=None):
        referee = Referee(5, players or {seat: Scripted() for seat in SEATS}, record=True)
        referee.roles = ROLES.copy()
        return referee

    def test_known_board_370160_tie_then_night_parity(self):
        players = {
            "1号": Scripted(),
            "2号": Scripted(votes={1: "3号"}, knife={1: "1号", 2: "3号"}),
            "3号": Scripted(votes={1: "2号"}),
            "4号": Scripted(votes={1: "3号"}, knife={1: "1号", 2: "3号"}),
            "5号": Scripted(votes={1: "4号"}),
            "6号": Scripted(votes={1: "2号"}),
        }
        result = self.game(players).run()
        self.assertEqual((result["winner"], result["reason"], result["rounds"]), ("wolf", "night", 2))
        votes = [event["message"] for event in result["events"] if event.get("status") == "vote_result"]
        self.assertEqual(votes, ["平票，无人出局"])
        self.assertFalse(any(event.get("phase") == "discuss" and event["round"] == 2
                             for event in result["events"]))
        self.assertEqual([view.message for view in players["1号"].views if view.action == "discuss"],
                         ["你已经出局，请发表最后的遗言"])

    def test_four_round_cap_and_terminal_count(self):
        result = self.game().run()
        self.assertEqual((result["winner"], result["reason"], result["rounds"]), ("wolf", "round_limit", 4))
        self.assertEqual(terminal(ROLES, {"1号", "3号", "5号"}), "good")
        self.assertIsNone(terminal(ROLES, {"1号", "2号", "3号"}))
        self.assertEqual(plurality(["2号", "4号", "2号", "4号", "6号"]), None)
        self.assertEqual(plurality([None, "4号", "4号", "6号"]), "4号")

    def test_wolf_target_follows_discussion_initiator(self):
        players = {seat: Scripted() for seat in SEATS}
        players["2号"].knife[1] = "1号"
        players["4号"].knife[1] = "6号"
        referee = self.game(players)
        lead = referee._choice(("2号", "4号"), "wolf_lead")
        deaths = referee._night()
        self.assertEqual(deaths, {players[lead].knife[1]})

    def test_witch_inventory_and_private_receipts(self):
        players = {seat: Scripted() for seat in SEATS}
        for wolf in ("2号", "4号"):
            players[wolf].knife.update({1: "1号", 2: "3号"})
        players["1号"].potion.update({1: "救1号", 2: "救3号"})
        players["5号"].check[1] = "2号"
        game = self.game(players)
        self.assertEqual(game._night(), set())
        game.round = 2
        self.assertEqual(game._night(), {"3号"})
        self.assertFalse(game.antidote)
        self.assertNotIn("救3号", players["1号"].views[-1].choices)
        self.assertNotIn("3号被杀", players["1号"].views[-1].message)
        self.assertEqual([e.message for e in game.inboxes["5号"] if e.status == "skill_result"], ["2号是狼人"])
        self.assertEqual([e.message for e in game.inboxes["1号"] if e.status == "skill_result"], ["女巫救了1号"])
        self.assertFalse(any(e.status in ("skill_result", "wolf_speech") for e in game.inboxes["6号"]))

    def test_observation_uses_only_its_seat_and_pre_vote_history(self):
        players = {seat: Scripted(votes={1: "2号"}) for seat in SEATS}
        game = self.game(players)
        game.run()
        villagers = players["3号"].views
        first = next(view for view in villagers if view.action == "vote")
        self.assertEqual(first.role, "villager")
        self.assertNotIn("3号", first.choices)
        self.assertEqual([e.name for e in first.notices if e.status == "start"], ["3号"])
        self.assertFalse(any(e.status == "vote" and e.round == first.round for e in first.notices))
        self.assertFalse(any(e.status in ("wolf_speech", "skill_result") for e in first.notices))

    def test_seed_reproduces_entire_rule_bot_replay(self):
        def replay():
            bots = {seat: RuleBot(PRESETS["baseline"], 371090, seat) for seat in SEATS}
            return Referee(371090, bots, record=True).run()

        self.assertEqual(replay(), replay())
        self.assertEqual(sorted(dealt_roles(371090).values()), sorted(ROLES.values()))


class TestExperiment(unittest.TestCase):
    def test_comparing_identical_policy_has_zero_effect(self):
        trials = list(scenarios(100, 3, [PRESETS["skeptical"]]))
        a = score(PRESETS["baseline"], trials)
        b = score(PRESETS["baseline"], trials)
        self.assertEqual(a, b)
        result = comparison(a, b)
        self.assertEqual(result["macro_delta"], 0)
        self.assertEqual(result["paired_seed_bootstrap_95"], [0, 0])
        roles = result["candidate"]["by_role"]
        self.assertEqual([roles[role]["games"] for role in ("wolf", "villager", "seer", "witch")], [6, 6, 3, 3])

    def test_training_exports_heldout_and_preserves_baseline_if_not_promoted(self):
        report = train(100, 1, 2, 2)
        self.assertEqual(report["test_first_seed"], 102)
        self.assertEqual(report["holdout"]["candidate"]["games"], 12)
        self.assertEqual(len(report["train"]), 2)
        self.assertEqual(report["holdout"]["candidate"]["invalid_actions"], 0)
        if not report["promoted"]:
            self.assertEqual(report["profile"], vars(PRESETS["baseline"]))


class TestHttpAdapter(unittest.TestCase):
    def test_real_http_calls_and_incremental_visible_notices(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, data))
                payload = json.dumps({"success": True, "result": "4号"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                bot = HttpSeat(f"http://127.0.0.1:{server.server_port}", 2)
                start = Notice("start", 1, "3号")
                self.assertEqual(bot.act(Observation("3号", "villager", "vote", 1,
                                                    "1号,4号", ("1号", "4号"), (start,))), "4号")
                result = Notice("vote_result", 1, "4号", "4号被投票出局")
                bot.act(Observation("3号", "villager", "discuss", 2, None, ("1号",), (start, result)))
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual([path for path, _ in received],
                         ["/agent/init", "/agent/perceive", "/agent/interact", "/agent/perceive", "/agent/interact"])
        self.assertEqual(received[2][1],
                         {"role": "villager", "status": "vote", "round": 1, "name": "3号", "message": "1号,4号"})
        self.assertEqual(received[3][1]["status"], "vote_result")


if __name__ == "__main__":
    unittest.main()
