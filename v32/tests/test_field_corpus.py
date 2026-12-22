"""Previously viewed development corpus; no postgame labels enter a policy."""
import json
from pathlib import Path
import unittest
from arena.game import Observation, Notice
from arena.strong_bots import Ledger, analyze

ROOT=Path(__file__).parent/'fixtures'

def observation(sample):
    notices=[]
    for event in sample['public_prefix']:
        status={'nightResult':'night_info','agentSpeech':'discuss','vote':'vote','voteResult':'vote_result'}.get(event['eventType'])
        if not status or (status=='vote' and not event.get('voteIsValid')): continue
        msg=event.get('voteToMockName') if status=='vote' else event.get('text')
        notices.append(Notice(status,event['round'],event.get('mockName'),msg))
    return Observation(sample['own_seat'],sample['own_role'],'vote',sample['day'],None,
                       tuple(s for s in sample['alive'] if s!=sample['own_seat']),tuple(notices))

class TestFieldCorpus(unittest.TestCase):
    def test_public_observations_only(self):
        samples=json.loads((ROOT/'field_observations.json').read_text(encoding='utf-8'))
        self.assertEqual(len(samples),10)
        ledgers={}
        for sample in samples:
            self.assertNotIn('game_result',sample)
            self.assertTrue(all('role' not in e and 'playerList' not in e and 'agentId' not in e and e['round']<=sample['day'] for e in sample['public_prefix']))
            ledgers[sample['sample_id']]=Ledger(observation(sample))
        conflict=ledgers['synthetic-conflict-D1-vote']
        self.assertIn(('1号','wolf'),conflict.reports['3号'])
        self.assertIn(('1号','good'),conflict.reports['4号'])
        self.assertEqual(conflict.current['1号'],'3号')
        self.assertEqual(ledgers['synthetic-leak-D1-vote'].leaks,{'2号'})
        self.assertNotIn('2号',ledgers['synthetic-leak-D1-speech'].leaks)
    def test_actual_leak_label_is_only_test_output(self):
        labels=json.loads((ROOT/'field_labels.json').read_text(encoding='utf-8'))
        speech=next(x['actual_speech'] for x in labels if 'actual_speech' in x)
        self.assertTrue(analyze(speech).leak)
