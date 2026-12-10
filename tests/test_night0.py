"""Replay the official night without an external model to isolate engine correctness."""
import asyncio
import copy
import json
import unittest
from pathlib import Path

import httpx

from nightwatch.app import create_app
from scripts.practice import differences


class NightZeroCompiler:
    async def compile(self, source):
        # The official Rule Language §1.7 publishes these two translations.
        sim = {'fact': 'f.mins_since_sim_swap', 'op': 'lte', 'value': 60}
        ato02 = {
            'when': {'all': [sim,
                {'fact': 'counterparty.is_new', 'op': 'eq', 'value': True},
                {'any': [
                    {'fact': 'event.amount', 'op': 'gte', 'value': 50000},
                    {'fact': 'f.out_count_10m', 'op': 'gte', 'value': 1},
                ]},
            ]},
            'then': {'decision': 'DECLINE', 'reason': 'ACCOUNT_TAKEOVER', 'freeze': True},
            'stop': True,
        }
        ato03 = {
            'when': {'all': [
                {'fact': 'f.failed_logins_45m', 'op': 'gte', 'value': 2}, sim,
            ]},
            'then': {'decision': 'HOLD', 'reason': 'ACCOUNT_TAKEOVER', 'freeze': False},
            'stop': False,
        }
        compiled = []
        for rule in source['rules']:
            parsed = ato02 if rule['id'] == 'R-ATO-02' else ato03
            compiled.append({**copy.deepcopy(rule), **copy.deepcopy(parsed)})
        return {**copy.deepcopy(source), 'rules': compiled}


class NightZeroTests(unittest.IsolatedAsyncioTestCase):
    async def test_official_wave_and_responses(self):
        fixture = json.loads((Path(__file__).parent / 'night0.json').read_text())
        app = create_app(NightZeroCompiler())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            async def check(delivery):
                response = await client.post('/decide', json=delivery['event'])
                self.assertEqual(response.status_code, delivery['status'])
                self.assertEqual(differences(delivery['body'], response.json()), [])

            deliveries = {d['event']['seq']: d for d in fixture['deliveries']}
            for seq in (1, 2):
                await check(deliveries[seq])
            # The grader sends 4 before 3; both requests must remain in flight.
            fourth = asyncio.create_task(check(deliveries[4]))
            await asyncio.sleep(.01)
            third = asyncio.create_task(check(deliveries[3]))
            await asyncio.gather(fourth, third)
            for seq in (5, 6, 7):
                await check(deliveries[seq])
