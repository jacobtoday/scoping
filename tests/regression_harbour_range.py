"""Regression: Harbour & Range stress-test brief (fictional).

Covers
  1. Feedback allowance — one estimate-level source; client preview and print/PDF say
     "Includes one consolidated feedback round across the three templates." with no automatic
     two-round promise; a conflicting manual note is flagged in Review & Send and blocks the
     first "Mark as sent".
  2. Intake quick preview — uses the entered $22,000 / 4 weeks, recognises call notes that
     supersede the brief, and offers no Add suggestion for the dropped landing page.
  Plus: optional store locator outside the base total, overlapping template defaults unpriced,
  and the over-cap variance shown for the reviewer to decide.

Run:  python3 tests/regression_harbour_range.py   (needs: pip install playwright; a Chrome/Chromium)
Uses a local server with file storage and a mocked /api/ai, so it never touches production.
"""
import asyncio, json, os, re, subprocess, sys, tempfile, time, shutil
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
MD = (ROOT / 'tests/fixtures/harbour_range_brief.md').read_text()
DEL = re.search(r"```text\n(.*?)```", MD, re.S).group(1)
NOTES = MD.split('## Initial call notes')[1].split('##')[0].strip()
BRIEF = MD.split('## Client brief')[1].split('## Expected')[0].strip()
CHROME = os.environ.get('CHROME', shutil.which('google-chrome') or shutil.which('chromium') or '')
PORT = os.environ.get('PORT_TEST', '3999')
# the live workspace's Settings notes carry this line; it must not reach the client when an allowance is agreed
LEGACY_NOTE = 'Includes two rounds of amends per deliverable.'

results = []
def check(name, ok, detail=''):
    results.append((name, bool(ok), detail)); print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail and not ok else ''))

async def mock_ai(route):
    b = json.loads(route.request.post_data)
    if not b.get('tools'): return await route.fulfill(json={'content': [{'type': 'text', 'text': '{}'}]})
    tool = b['tools'][0]['name']; u = b['messages'][0]['content']
    if tool == 'record_brief':
        inp = {"summary": "Mobile-first UX refresh of three templates.", "timing": {"weeks": 4}, "budget": {"amount": 22000},
               "deliverables": [{"entered_index": 6, "name": "Store locator", "optional": True, "quantity": 1, "quote": "store-locator template", "lines": [1]}],
               "out_of_scope": [{"item": "Campaign landing page"}, {"item": "Development"}, {"item": "Copywriting"}, {"item": "Post-handover QA"}],
               "supplied_by_client": [{"item": "Copy and photography"}]}
    elif tool == 'estimate_scope':
        idx = [int(l.split(' | ')[0]) for l in u.split('DELIVERABLES')[1].split('\n\n')[0].split('\n')[1:] if re.match(r'^\d+ \|', l)]
        inp = {"items": [{"index": i, "phase": "Website UX/UI", "roles": [{"title": "Designer", "hours": 16}, {"title": "Design Director", "hours": 3}]} for i in idx]}
    else:
        inp = {"missing": [], "corrections": []}
    await route.fulfill(json={"content": [{"type": "tool_use", "id": "x", "name": tool, "input": inp}], "stop_reason": "tool_use"})

async def run(pg, ai):
    tag = 'AI' if ai else 'no-AI'
    await pg.evaluate(f"""window._draft=null; S.settings.ai={'true' if ai else 'false'};
      S.settings.notes = DEFAULT_NOTES + '\\n{LEGACY_NOTE}'; S.settings.sowNote = '*The scope includes 2 rounds of changes on all deliverables'; go('new')""")
    await pg.wait_for_timeout(250)
    await pg.fill('[data-draft=name]', 'QA TEST — Harbour & Range UX refresh')
    if await pg.locator('[data-act=dwt][data-id=campaign].on').count(): await pg.click('[data-act=dwt][data-id=campaign]')
    await pg.click('[data-act=dwt][data-id=uxui]')
    await pg.fill('[data-draft=brief]', BRIEF); await pg.fill('[data-draft=notes]', NOTES); await pg.fill('[data-draft=delText]', DEL)
    await pg.wait_for_timeout(400)
    # intake before the estimate fields are filled: notes explicitly supersede the brief
    panel = await pg.inner_text('#livechips')
    check(f'[{tag}] intake: call notes supersede brief budget ($22,000 active)', '$22,000' in panel.split('·')[0] and 'call notes' in panel, panel)
    check(f'[{tag}] intake: four weeks from call notes', re.search(r'\b4 weeks', panel), panel)
    await pg.fill('[data-draft=weeks]', '4'); await pg.fill('[data-draft=budget]', '22000'); await pg.wait_for_timeout(300)
    panel = await pg.inner_text('#livechips')
    check(f'[{tag}] intake: entered $22,000 shown, $30,000 not shown', '$22,000' in panel and '$30,000' not in panel, panel)
    check(f'[{tag}] intake: entered 4 weeks shown, 8 weeks not shown', '4 weeks' in panel and '8 weeks' not in panel, panel)
    if os.environ.get('SHOTS'): await pg.locator('.nb-side').screenshot(path=f'/tmp/shot_intake_{tag}.png')
    adds = await pg.eval_on_selector_all('#livechips [data-act=dquick]', 'els => els.map(e => e.innerText)')
    check(f'[{tag}] intake: no Add suggestion for the dropped landing page', not any('Landing' in a for a in adds), str(adds))

    await pg.click('[data-act=readbrief]'); await pg.wait_for_selector('.rv-phase'); await pg.wait_for_timeout(250)
    rows = json.loads(await pg.evaluate("JSON.stringify(_draft.review.rows.map(r=>({on:r.on,tpl:!!r.tpl,opt:!!r.optional,name:r.name,flag:r.flag||''})))"))
    tpl_on = [r['name'] for r in rows if r['tpl'] and r['on']]
    check(f'[{tag}] confirm: overlapping / excluded template defaults are not priced', not tpl_on, str(tpl_on))
    check(f'[{tag}] confirm: store locator is an optional add-on', any(r['opt'] and 'locator' in r['name'].lower() for r in rows))
    var = await pg.inner_text('#rvVar')
    check(f'[{tag}] confirm: over-cap variance shown for the reviewer to decide', ('over the $22,000 cap' in var) or (var.strip() == ''), var[:200])
    await pg.click('[data-act=build] >> nth=0'); await pg.wait_for_timeout(1200)

    s = json.loads(await pg.evaluate("""(()=>{const s=cur(),t=totals(s);return JSON.stringify({fb:s.feedback, text:feedbackText(s.feedback),
      opt:s.phases.filter(p=>p.optional).map(p=>p.name), sub:t.sub, optSub:t.optSub, sumAll:t.phasesClient.reduce((a,b)=>a+b,0)})})()"""))
    want = 'Includes one consolidated feedback round across the three templates.'
    check(f'[{tag}] estimate: allowance stored once (1 round, across scope)', s['fb'] and s['fb']['rounds'] == 1 and s['fb']['per'] == 'scope', str(s['fb']))
    check(f'[{tag}] estimate: allowance wording', s['text'] == want, s['text'])
    check(f'[{tag}] estimate: optional store locator outside base total', s['opt'] and abs(s['sub'] + s['optSub'] - s['sumAll']) < 1 and s['optSub'] > 0, str(s))

    preview = await pg.evaluate("(()=>{const d=document.createElement('div');d.innerHTML=sowHTML(cur());return d.innerText})()")
    await pg.evaluate("fitOnePage(cur())"); printed = await pg.inner_text('#print')
    for name, txt in (('client preview', preview), ('print/PDF', printed)):
        check(f'[{tag}] {name}: states one consolidated feedback round', want in txt)
        bad = re.findall(r'[^.\n]*\b(two|2)\s+rounds?\b[^.\n]*', txt, re.I)
        check(f'[{tag}] {name}: no automatic two-round promise', not bad, str(bad))
    # Review & Send: clean first
    await pg.evaluate("sendModal()"); await pg.wait_for_timeout(500)
    if os.environ.get('SHOTS'): await pg.screenshot(path=f'/tmp/shot_clean_{tag}.png')
    send = await pg.inner_text('.send-l')
    check(f'[{tag}] review & send: no conflict when notes are untouched', 'conflict' not in send.lower(), send[:300])
    await pg.evaluate("document.querySelector('.modal-bg')?.remove(); cur().notes = cur().notes + '\\nIncludes two rounds of amends per deliverable.'; touch(); render()")
    await pg.evaluate("sendModal()"); await pg.wait_for_timeout(500)
    send = await pg.inner_text('.send-l')
    if os.environ.get('SHOTS'): await pg.screenshot(path=f'/tmp/shot_send_{tag}.png')
    check(f'[{tag}] review & send: manual conflicting note is flagged', 'Feedback allowance conflict' in send, send[:400])
    await pg.click('[data-x=sent]'); await pg.wait_for_timeout(300)
    check(f'[{tag}] review & send: first Mark as sent is held while conflicted', await pg.evaluate("cur().status") == 'draft')
    await pg.evaluate("document.querySelector('.modal-bg')?.remove()")

async def main():
    tmp = tempfile.mkdtemp()
    env = dict(os.environ, PORT=PORT, DATA_DIR=tmp); env.pop('DATABASE_URL', None)
    for f in ('server.js', 'index.html', 'package.json'): shutil.copy(ROOT / f, tmp)
    srv = subprocess.Popen(['node', 'server.js'], cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(1.2)
    try:
        async with async_playwright() as p:
            b = await p.chromium.launch(**({'executable_path': CHROME} if CHROME else {}), args=['--no-sandbox'])
            pg = await b.new_page(viewport={'width': 1440, 'height': 1000}); errs = []
            pg.on('pageerror', lambda e: errs.append(str(e))); pg.set_default_timeout(8000)
            await pg.route('https://**/*', lambda r: r.abort()); await pg.route('**/api/ai', mock_ai)
            await pg.goto(f'http://localhost:{PORT}/'); await pg.wait_for_timeout(1200)
            await run(pg, ai=False); await run(pg, ai=True)
            # unit checks on the intake helper and the default allowance
            u = json.loads(await pg.evaluate("""(()=>{
              const amb = quickSignals({ brief: 'We might also want a poster for the store.', notes: '', delText: '', types: ['design'] });
              const cf = quickSignals({ brief: 'Budget is $30,000 ex GST over 8 weeks.', notes: 'Client mentioned a $25,000 budget.', delText: '', types: ['design'] });
              const sup = quickSignals({ brief: 'Budget is $30,000 ex GST.', notes: 'Latest: hard cap $22,000 ex GST.', delText: '', types: ['design'] });
              return JSON.stringify({ amb: amb.dels.map(x => x.state), cf: cf.budget, sup: sup.budget,
                one: parseRevision('One consolidated feedback round across the three templates'), per: parseRevision('Includes two rounds of amends per deliverable') });
            })()"""))
            check('intake: ambiguous mention needs confirmation (not a plain Add)', u['amb'] == ['confirm'], str(u['amb']))
            check('intake: unresolved notes/brief budget conflict is labelled to confirm', u['cf'] and u['cf'].get('confirm') and u['cf']['value'] == 25000, str(u['cf']))
            check('intake: explicit supersede in notes wins without a confirm label', u['sup']['value'] == 22000 and not u['sup'].get('confirm'), str(u['sup']))
            check('parser: one consolidated round across the scope', u['one']['rounds'] == 1 and u['one']['per'] == 'scope' and u['one']['across'] == 'the three templates', str(u['one']))
            check('parser: two rounds per deliverable', u['per']['rounds'] == 2 and u['per']['per'] == 'deliverable', str(u['per']))
            # an estimate with no explicit allowance keeps the Settings default, as older estimates do
            await pg.evaluate("""window._draft=null; S.settings.ai=false; S.settings.sowNote='*The scope includes 2 rounds of changes on all deliverables'; go('new')""")
            await pg.wait_for_timeout(250); await pg.fill('[data-draft=name]', 'Default allowance'); await pg.fill('[data-draft=delText]', 'Brand guidelines')
            await pg.click('[data-act=readbrief]'); await pg.wait_for_selector('.rv-phase'); await pg.click('[data-act=build] >> nth=0'); await pg.wait_for_timeout(1000)
            dflt = await pg.evaluate("(()=>{const d=document.createElement('div');d.innerHTML=sowHTML(cur());return JSON.stringify({fb:cur().feedback||null, txt:d.innerText})})()")
            dflt = json.loads(dflt)
            check('default: no explicit allowance keeps the Settings wording', dflt['fb'] is None and '2 rounds of changes on all deliverables' in dflt['txt'], str(dflt['fb']))
            old = await pg.evaluate("(()=>{const s=JSON.parse(JSON.stringify(cur())); delete s.feedback; const d=document.createElement('div'); d.innerHTML=sowHTML(s); return d.innerText.includes('2 rounds of changes on all deliverables')})()")
            check('default: older estimate (no feedback field) unchanged', old)
            check('no page errors', not errs, str(errs))
            await b.close()
    finally:
        srv.kill(); shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in results if not r[1]]
    print(f'\n{len(results) - len(failed)}/{len(results)} passed'); sys.exit(1 if failed else 0)

asyncio.run(main())
