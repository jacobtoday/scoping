"""Regression: phase titles are always one of the usual phases.

A pasted deliverable line — e.g. an optional add-on like
"One local shoot day, one 15-second master, two 6-second cutdowns and 10 retouched stills" —
must sit under a usual phase title (Campaign, Branding, Design, Production, Website UX/UI or a
custom phase the producer added), never become a phase title itself. Checked in the editor data,
client preview and print/PDF. Also checks the draft migration retitles phases built before the fix.

Run:  python3 tests/regression_phase_titles.py
"""
import asyncio, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
CHROME = os.environ.get('CHROME', shutil.which('google-chrome') or shutil.which('chromium') or '')
PORT = os.environ.get('PORT_TEST', '3997')
LINE = 'One local shoot day, one 15-second master, two 6-second cutdowns and 10 retouched stills'
DEL = f"""Campaign
Campaign idea — 2 routes
Social assets x 12

Production
Finished art & resizes, 10 sizes
Optional add-on — {LINE}
Optional add-on — Location shoot: provisional supplier allowance $18,000–$24,000 ex GST plus Born production management
"""
results = []
def check(name, ok, detail=''):
    results.append((name, bool(ok))); print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail and not ok else ''))

async def main():
    tmp = tempfile.mkdtemp(); env = dict(os.environ, PORT=PORT); env.pop('DATABASE_URL', None)
    for f in ('server.js', 'index.html', 'package.json'): shutil.copy(ROOT / f, tmp)
    srv = subprocess.Popen(['node', 'server.js'], cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.2)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(**({'executable_path': CHROME} if CHROME else {}), args=['--no-sandbox'])
            pg = await b.new_page(viewport={'width': 1440, 'height': 1000}); errs = []
            pg.on('pageerror', lambda e: errs.append(str(e))); pg.set_default_timeout(8000)
            await pg.route('https://**/*', lambda r: r.abort())
            await pg.goto(f'http://localhost:{PORT}/'); await pg.wait_for_timeout(1200)
            await pg.evaluate("window._draft=null; S.settings.ai=false; go('new')"); await pg.wait_for_timeout(250)
            await pg.fill('[data-draft=name]', 'QA TEST — phase titles')
            await pg.fill('[data-draft=delText]', DEL); await pg.wait_for_timeout(300)
            await pg.click('[data-act=readbrief]'); await pg.wait_for_selector('.rv-phase')
            rv = json.loads(await pg.evaluate("JSON.stringify({phases:_draft.review.phases, rows:_draft.review.rows.filter(r=>r.entered).map(r=>[r.name,r.phase,!!r.optional])})"))
            check('confirm: phases are only the usual titles', set(rv['phases']) <= {'Campaign', 'Branding', 'Design', 'Production', 'Website UX/UI'}, str(rv['phases']))
            row = next((r for r in rv['rows'] if r[0].startswith('One local shoot day')), None)
            check('confirm: the long line is a deliverable under Production, optional', row and row[1] == 'Production' and row[2], str(rv['rows']))
            await pg.click('[data-act=build] >> nth=0'); await pg.wait_for_timeout(1200)
            names = json.loads(await pg.evaluate("JSON.stringify(cur().phases.map(p=>[p.name,!!p.optional]))"))
            usual = r'^(Campaign|Branding|Design|Production|Website UX/UI)( \(optional\))?( — supplier allowance)?$'
            check('editor: every phase title is a usual phase', all(re.match(usual, n) for n, _ in names), str(names))
            check('editor: no phase is titled with the deliverable line', not any(LINE[:20] in n for n, _ in names), str(names))
            opt = [n for n, o in names if o]
            check('editor: optional add-ons sit under "Production (optional)"', opt and all(n == 'Production (optional)' for n in opt), str(opt))
            preview = await pg.evaluate("(()=>{const d=document.createElement('div');d.innerHTML=sowHTML(cur());return d.innerText})()")
            await pg.evaluate("fitOnePage(cur())"); printed = await pg.inner_text('#print')
            for nm, txt in (('client preview', preview), ('print/PDF', printed)):
                heads = re.findall(r'^(?:Phase \w+: )?([^\n]+)\n', txt, re.M)
                check(f'{nm}: line appears as a deliverable, not a heading', LINE in txt and not any(h.strip() == LINE for h in heads))
                check(f'{nm}: shows "Production (optional)"', 'Production (optional)' in txt)
            # migration: a draft built before the fix gets retitled
            fixed = json.loads(await pg.evaluate(f"""(()=>{{const s=cur(); s.status='draft'; const p=s.phases.find(x=>x.optional); p.name={json.dumps(LINE)}; delete p.optName;
              S.settings.mig1218c=false; migrate1218c(); return JSON.stringify([p.name,p.optName])}})()"""))
            check('migration: old draft optional phase retitled to a usual phase', fixed[0] == 'Production (optional)' and fixed[1] == LINE, str(fixed))
            check('no page errors', not errs, str(errs))
            await b.close()
    finally:
        srv.kill(); shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in results if not r[1]]; print(f'\n{len(results) - len(failed)}/{len(results)} passed'); sys.exit(1 if failed else 0)

asyncio.run(main())
