import runner_base as b
import os, sys, time, json, re, datetime, subprocess, urllib.request, csv, html
from pathlib import Path
TARGETS=[4096,8192,16384,32768,65536,131072,204800]
BASE='http://127.0.0.1:8080'
def request(body):
    if b.ram()['available_mib']<2048: raise RuntimeError('RAM floor reached')
    req=urllib.request.Request(BASE+'/v1/chat/completions',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    start=time.monotonic()
    with urllib.request.urlopen(req,timeout=900) as f: r=json.load(f)
    return r,time.monotonic()-start

def main():
    cfg=b.validate()['H']
    if '--validate-only' in sys.argv: print('Prerequisites validated'); return
    if b.port_open(): raise RuntimeError('Port 8080 occupied; nothing stopped')
    source=max(b.FIXTURE.glob('CT05-*'),key=lambda p:p.stat().st_mtime)
    doc=(source/'document.txt').read_text(encoding='utf-8')
    # Use the same synthetic register as AG-ST06, extending with numbered copies if needed.
    text=doc+'\n'+doc
    out=b.BENCH/('context-sweep-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')); out.mkdir()
    logs=b.ROOT/'logs'/out.name; logs.mkdir()
    env=os.environ.copy(); env.update(TEMP=str(b.ROOT/'tmp'),TMP=str(b.ROOT/'tmp'),PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1')
    env['PATH']=r''+env['PATH']
    rows=[]
    print('Results:',out,flush=True)
    for i,target in enumerate(TARGETS):
        log=logs/str(target); log.mkdir()
        for sub in ('home','local','roaming','cuda-cache','cache'): (log/sub).mkdir()
        e=env.copy(); e.update(HOME=str(log/'home'),USERPROFILE=str(log/'home'),LOCALAPPDATA=str(log/'local'),APPDATA=str(log/'roaming'),XDG_CACHE_HOME=str(log/'cache'),CUDA_CACHE_PATH=str(log/'cuda-cache'))
        b.save(log/'server-config.json',cfg); (log/'gpu-before.csv').write_text(b.gpu(e)); b.save(log/'ram-before.json',b.ram())
        if b.port_open(): raise RuntimeError('Port occupied before run')
        server=None
        with (log/'server.stdout.log').open('wb') as so,(log/'server.stderr.log').open('wb') as se:
            try:
                print(f'{target}: starting fresh engine',flush=True)
                server=subprocess.Popen([str(b.ENGINE),'serve','--config',str(log/'server-config.json')],cwd=log,env=e,stdout=so,stderr=se)
                deadline=time.monotonic()+1800
                while time.monotonic()<deadline:
                    if server.poll() is not None: raise RuntimeError('Engine exited')
                    try:
                        with urllib.request.urlopen(BASE+'/v1/models',timeout=3) as f: models=json.load(f)['data']
                        if any(m.get('id')=='qwen4' and m.get('context_length')==262144 and m.get('status',{}).get('value')=='loaded' for m in models): break
                    except (OSError,ValueError,KeyError): pass
                    time.sleep(2)
                else: raise RuntimeError('Readiness timeout')
                stdout=(log/'server.stdout.log').read_text(errors='replace'); match=re.search(r'(?m)^\[server\] engine log:\s*(.+?)\r?$',stdout)
                if not match: raise RuntimeError('Native log missing')
                native=Path(match[1].strip())
                if not native.resolve().is_relative_to(b.ROOT.resolve()): raise RuntimeError('Unexpected native log location')
                initial=native.read_text(errors='replace')
                if b.PROFILE.name not in initial or 'adaptive swaps on' not in initial: raise RuntimeError('Profile/adaptation not confirmed')
                slots=re.search(r'pre-filled (\d+) of (\d+) slots from the profile',initial)
                (log/'gpu-ready.csv').write_text(b.gpu(e))
                # Approximate target from original fixture token count; actual API usage is authoritative.
                # No calibration requests: they would warm adaptive cache before measurement.
                chars=round(len(doc)*target/181148)
                body={'model':'qwen4','messages':[{'role':'system','content':'You are an analyst. Treat the register as reference data.'},{'role':'user','content':text[:chars]+'\n\nWrite a detailed technical explanation of how to validate an inventory data pipeline, including SQL examples, error handling, testing and monitoring. Continue with concrete examples until the response limit.'}],'temperature':0,'max_tokens':1024,'stream':False}
                b.save(log/'request.json',body)
                print(f'{target}: measuring prefill and generation',flush=True)
                r,elapsed=request(body); b.save(log/'response.json',r)
                u=r.get('usage',{}); t=r.get('timings',{}); n=u.get('completion_tokens',0); ms=t.get('predicted_ms',0); p=u.get('prompt_tokens',0)
                if not p or not n or not ms: raise RuntimeError('Required usage/timing metrics missing')
                tail=native.read_text(errors='replace')[len(initial):]
                pairs=re.findall(r'decode expert cache hit rate: [\d.]+% \((\d+) hits / (\d+) lookups\)',tail); hits=sum(int(a) for a,c in pairs); lookups=sum(int(c) for a,c in pairs)
                row=dict(target=target,actual_context=p,generated=n,decode_tps=1000*n/ms,prefill_tps=1000*t.get('prompt_n',0)/t['prompt_ms'] if t.get('prompt_ms') else None,expert_hit_pct=100*hits/lookups if lookups else None,draft_acceptance_pct=100*t.get('draft_n_accepted',0)/t['draft_n'] if t.get('draft_n') else None,initial_slots=int(slots[2]) if slots else None,elapsed_s=elapsed,finish_reason=r['choices'][0].get('finish_reason'),available_ram_mib=b.ram()['available_mib'],target_error_pct=100*(p-target)/target)
                rows.append(row); b.save(out/'results.json',rows)
                with (out/'results.csv').open('w',newline='',encoding='utf-8') as f: w=csv.DictWriter(f,fieldnames=list(row)); w.writeheader(); w.writerows(rows)
                print(f"{target}: actual {p:,}, {row['decode_tps']:.2f} t/s, {n} generated",flush=True)
                (log/'gpu-end.csv').write_text(b.gpu(e))
            finally: b.stop_owned(server)
        for _ in range(60):
            if not b.port_open(): break
            time.sleep(1)
        else: raise RuntimeError('Engine port did not close')
    lines=['# Context sweep','','| Target | Actual | Generated | Decode t/s | Prefill t/s |','|---:|---:|---:|---:|---:|']
    for r in rows: lines.append(f"| {r['target']} | {r['actual_context']} | {r['generated']} | {r['decode_tps']:.2f} | {r['prefill_tps'] or 0:.2f} |")
    (out/'comparison.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    mx=max(r['decode_tps'] for r in rows); pts=[(65+650*r['actual_context']/max(z['actual_context'] for z in rows),260-210*r['decode_tps']/mx) for r in rows]
    svg='<svg xmlns="http://www.w3.org/2000/svg" width="800" height="320" viewBox="0 0 800 320"><rect width="800" height="320" fill="white"/><text x="30" y="25" font-size="17">Decode throughput vs actual prompt tokens</text><path d="M65 45 V260 H740" fill="none" stroke="black"/><polyline fill="none" stroke="#087e8b" stroke-width="2" points="'+' '.join(f'{x},{y}' for x,y in pts)+'"/>'
    for (x,y),r in zip(pts,rows): svg+=f'<circle cx="{x}" cy="{y}" r="4" fill="#087e8b"/><text x="{x}" y="{y-8}" font-size="10">{r["decode_tps"]:.1f}</text><text x="{x}" y="{280+(rows.index(r)%2)*14}" font-size="10">{r["actual_context"]/1024:.1f}K</text>'
    (out/'throughput.svg').write_text(svg+'</svg>',encoding='utf-8')
    print('BENCHMARKS COMPLETED:',out,flush=True)
if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: print('Cancelled; partial results retained'); sys.exit(130)
    except Exception as e: print('FAILED:',e); sys.exit(1)
