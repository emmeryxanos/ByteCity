import json
import os
import unittest
from unittest.mock import patch

import httpx

from nightwatch.compiler import Compiler, CompilationFailed


SOURCE = {'version':'v','default':{'decision':'APPROVE','reason':'NONE'},'rules':[
    {'id':'r','priority':1,'enabled':True,'text':'Hold it as card testing if the amount is at least 10 and keep checking the rest.'}
]}
TRANSLATION = {'rules':[{'id':'r','when':{'fact':'event.amount','op':'gte','value':10},
    'then':{'decision':'HOLD','reason':'CARD_TESTING','freeze':False},'stop':False}]}


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_anthropic_primary(self):
        calls=[]
        def handler(request):
            calls.append(request)
            return httpx.Response(200,json={'stop_reason':'tool_use','content':[
                {'type':'tool_use','name':'submit_translation','input':TRANSLATION}]})
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'anthropic-test','GEMINI_API_KEY':'gemini-test','GEMINI_API_KEYS':''}):
            compiler=Compiler()
        compiler.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            result=await compiler.compile(SOURCE)
            self.assertEqual(result['rules'][0]['then']['decision'],'HOLD')
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0].url.host,'api.anthropic.com')
            self.assertEqual(calls[0].headers['anthropic-version'],'2023-06-01')
            body=json.loads(calls[0].content)
            self.assertEqual(body['tools'][0]['name'],'submit_translation')
            self.assertEqual(body['tool_choice']['type'],'auto')  # 5.5 models reject forced tool_choice
        finally: await compiler.close()

    async def test_gemini_fallback_and_multiple_keys(self):
        calls=[]
        def handler(request):
            calls.append(request)
            if request.url.host=='api.anthropic.com': return httpx.Response(503,json={})
            if request.headers['x-goog-api-key']=='gemini-one': return httpx.Response(429,json={})
            return httpx.Response(200,json={'candidates':[{'finishReason':'STOP','content':
                {'parts':[{'text':json.dumps(TRANSLATION)}]}}]})
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'anthropic-test','GEMINI_API_KEY':'',
            'GEMINI_API_KEYS':'gemini-one,gemini-two'}):
            compiler=Compiler()
        compiler.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            result=await compiler.compile(SOURCE)
            self.assertEqual(result['rules'][0]['then']['reason'],'CARD_TESTING')
            self.assertEqual([r.url.host for r in calls],
                ['api.anthropic.com','generativelanguage.googleapis.com','generativelanguage.googleapis.com'])
        finally: await compiler.close()

    async def test_no_keys_fails(self):
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'','GEMINI_API_KEY':'','GEMINI_API_KEYS':'','OPENAI_API_KEY':''}):
            compiler=Compiler()
        with self.assertRaises(CompilationFailed): await compiler.compile(SOURCE)

    async def test_openai_runs_after_failed_anthropic_and_gemini(self):
        hosts = []

        def handler(request):
            host = request.url.host
            hosts.append(host)
            if host == 'api.anthropic.com':
                return httpx.Response(503)
            if host == 'generativelanguage.googleapis.com':
                self.assertEqual(request.headers['x-goog-api-key'], 'gemini-test')
                return httpx.Response(429)
            self.assertEqual(request.headers['authorization'], 'Bearer sk-openai-test')
            self.assertEqual(request.url.path, '/v1/responses')
            return httpx.Response(200, json={'status':'completed','output':[
                {'type':'message','content':[{'type':'output_text','text':json.dumps(TRANSLATION)}]},
            ]})

        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'primary','GEMINI_API_KEY':'gemini-test',
                                   'GEMINI_API_KEYS':'sk-mislabeled','OPENAI_API_KEY':'sk-openai-test'}):
            compiler = Compiler()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            compiler.client = client
            result = await compiler.compile(SOURCE)
        self.assertEqual(result['rules'][0]['when']['value'], 10)
        self.assertEqual(hosts, ['api.anthropic.com', 'generativelanguage.googleapis.com', 'api.openai.com'])

    async def test_invalid_anthropic_response_falls_back(self):
        bad_literal = json.loads(json.dumps(TRANSLATION))
        bad_literal['rules'][0]['when']['value'] = '10'
        for invalid in ([], {'stop_reason':'tool_use','content':[
                {'type':'tool_use','name':'submit_translation','input':bad_literal}]}):
            with self.subTest(response=invalid):
                def handler(request):
                    if request.url.host == 'api.anthropic.com':
                        return httpx.Response(200, json=invalid)
                    return httpx.Response(200, json={'candidates':[{'finishReason':'STOP','content':
                        {'parts':[{'text':json.dumps(TRANSLATION)}]}}]})
                with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'primary','GEMINI_API_KEY':'backup','GEMINI_API_KEYS':''}):
                    compiler = Compiler()
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    compiler.client = client
                    result = await compiler.compile(SOURCE)
                self.assertEqual(result['rules'][0]['when']['value'], 10)


class PartialFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_failed_rule_keeps_the_others(self):
        two={**SOURCE,'rules':[SOURCE['rules'][0],{'id':'bad','priority':2,'enabled':True,'text':'BROKEN'}]}
        def handler(request):
            if 'BROKEN' in request.content.decode(): return httpx.Response(503,json={})
            return httpx.Response(200,json={'stop_reason':'tool_use','content':[
                {'type':'tool_use','name':'submit_translation','input':TRANSLATION}]})
        with patch.dict(os.environ,{'ANTHROPIC_API_KEY':'k','GEMINI_API_KEY':'','GEMINI_API_KEYS':'','OPENAI_API_KEY':''}):
            compiler=Compiler()
        compiler.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            result=await compiler.compile(two)
            self.assertEqual([r['id'] for r in result['rules']],['r'])
            self.assertEqual(result['failed'],[{'id':'bad','priority':2}])
        finally: await compiler.close()
