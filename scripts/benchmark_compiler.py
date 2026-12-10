import asyncio
import json
import time
from pathlib import Path
from nightwatch.compiler import Compiler,CompilationFailed

async def main():
    fixture=json.loads(Path('tests/night0.json').read_text(encoding='utf-8'))
    sources=[fixture['deliveries'][0]['event']['config']['rules'],fixture['deliveries'][4]['event']['rules']]
    reports=[]
    for model in ['gemini-3.5-flash-lite','gemini-3.5-flash','gemini-3.8-flash']:
        compiler=Compiler();compiler.model=model;compiler.anthropic_key='';compiler.openai_key=''
        for source in sources:
            start=time.perf_counter()
            try: result=await compiler.compile(source);error=None
            except CompilationFailed as exc: result=None;error=str(exc)
            reports.append({'model':model,'version':source['version'],'seconds':round(time.perf_counter()-start,4),'error':error,'compiled':result})
            print(json.dumps(reports[-1],ensure_ascii=False),flush=True)
    Path('evidence/compiler.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':asyncio.run(main())
