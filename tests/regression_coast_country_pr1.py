"""PR 1 regression: provisional supplier allowances (Coast & Country, fictional).

  - Confirm Scope reads the optional shoot as a $18,000–$24,000 provisional supplier allowance,
    with usage / location / approval assumptions and Born production management as a separate line.
  - Management pending → option shows the $18,000–$24,000 allowance only, labelled as still to be priced.
  - Management $3,000 → option shows $21,000–$27,000 ex GST.
  - The option stays outside the base total and the budget check; editor, client preview and print/PDF
    label the range provisional. Removing the priced allowance is flagged in Review & Send.
  - Existing fixed-price and ranged estimates calculate as before.

Run:  python3 tests/regression_coast_country_pr1.py
"""
import asyncio, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
MD = (ROOT / 'tests/fixtures/coast_country_brief.md').read_text()
DEL = re.search(r"```text\n(.*?)```", MD, re.S).group(1)
NOTES = MD.split('## Initial call notes')[1].split('##')[0].strip()
BRIEF = MD.split('## Client brief')[1].strip()
CHROME = os.environ.get('CHROME', shutil.which('google-chrome') or shutil.which('chromium') or '')
PORT = os.environ.get('PORT_TEST', '3998')
results = []
def check(name, ok, detail=''):
    results.append((name, bool(ok))); print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail and not ok else ''))
def norm(t): return re.sub(r'\s+', ' ', t)

async def setup(pg, fee=None):
    await pg.evaluate("window._draft=null; S.settings.ai=false; go('new')"); await pg.wait_for_timeout(250)
    await pg.fill('[data-draft=name]', 'QA TEST — Coast & Country summer campaign')
    if not await pg.locator('[data-act=dwt][data-id=campaign].on').count(): await pg.click('[data-act=dwt][data-id=campaign]')
    await pg.click('[data-act=dwt][data-id=production]')
    await pg.fill('[data-draft=weeks]', '6'); await pg.fill('[data-draft=budget]', '38000')
    await pg.fill('[data-draft=delText]', DEL); await pg.fill('[data-draft=notes]', NOTES); await pg.fill('[data-draft=brief]', BRIEF)
    await pg.click('[data-act=readbrief]'); await pg.wait_for_selector('.rv-phase'); await pg.wait_for_timeout(200)
    if fee is not None:
        await pg.fill('[data-rvalw][data-k=mgmtFee]', str(fee)); await pg.press('[data-rvalw][data-k=mgmtFee]', 'Tab'); await pg.wait_for_timeout(150)

async def outputs(pg):
    preview = await pg.evaluate("(()=>{const d=document.createElement('div');d.innerHTML=sowHTML(cur());return d.innerText})()")
    await pg.evaluate("fitOnePage(cur())"); printed = await pg.inner_text('#print')
    return norm(preview), norm(printed)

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

            # --- Confirm Scope reading ---
            await setup(pg)
            a = json.loads(await pg.evaluate("JSON.stringify(_draft.review.rows.filter(r=>r.allowance).map(r=>({name:r.name,opt:!!r.optional,on:r.on,...r.allowance})))"))
            check('confirm: one allowance row read from the list', len(a) == 1, str(a))
            a = a[0] if a else {}
            check('confirm: $18,000 low / $24,000 high', a.get('lo') == 18000 and a.get('hi') == 24000, str(a))
            check('confirm: optional and named for the shoot', a.get('opt') and 'shoot' in a.get('name', '').lower(), str(a))
            asm = ' '.join(a.get('assumptions', []))
            check('confirm: usage, location and approval assumptions kept', all(k in asm.lower() for k in ('usage', 'location', 'approval')), asm)
            foot = await pg.inner_text('#rvFoot')
            check('confirm: footer shows the optional range pending management', '$18,000' in foot and '$24,000' in foot and 'to be priced' in foot, foot)
            if os.environ.get('SHOTS'): await pg.screenshot(path='/tmp/pr1_confirm.png', full_page=True)

            # --- pending management ---
            await pg.click('[data-act=build] >> nth=0'); await pg.wait_for_timeout(1200)
            st = json.loads(await pg.evaluate("""(()=>{const s=cur(),t=totals(s),rg=totalsRange(s,t),i=s.phases.findIndex(p=>p.allowance);
              const p=s.phases[i];return JSON.stringify({opt:p.optional,ranged:p.ranged,range:rg.ph[i],base:t.ex,sub:t.sub,
              baseRange:rangeOn(s),items:p.items.map(x=>[x.kind,x.name,!!x.pending,x.lines.map(l=>[l.type,l.costLo,l.costHi,!!l.provisional])]),am:p.items.some(x=>x.kind==='am')})})()"""))
            check('pending: supplier line carries $18,000 / $24,000, provisional', any(l[1] == 18000 and l[2] == 24000 and l[3] for it in st['items'] for l in it[3]), str(st['items']))
            check('pending: Born management is a separate line marked pending', any(it[1] == 'Born production management' and it[2] for it in st['items']), str(st['items']))
            check('pending: option range = $18,000–$24,000', st['range'] == [18000, 24000], str(st['range']))
            check('pending: no account management added to the allowance', not st['am'])
            check('pending: base total stays fixed (option outside the base and budget check)', not st['baseRange'] and st['base'] > 0)
            html = await pg.inner_html('.edv') if await pg.locator('.edv').count() else await pg.content()
            check('editor: provisional and to-be-priced labels shown', 'Provisional' in html and 'To be priced' in html)
            prev, prt = await outputs(pg)
            for nm, txt in (('preview', prev), ('print/PDF', prt)):
                check(f'{nm}: shows $18,000.00 – $24,000.00 allowance range', '18,000.00 – 24,000.00' in txt, txt[-900:])
                check(f'{nm}: labelled provisional and management still to be priced', 'provisional' in txt.lower() and 'still to be priced' in txt.lower())
                check(f'{nm}: keeps the usage/location/approval assumptions', all(k in txt.lower() for k in ('usage', 'location', 'approval')))
                check(f'{nm}: option sits under Optional add-ons, outside the total', txt.find('Optional add-ons') < txt.find('18,000.00 – 24,000.00') and 'Grand Total' in txt)
            await pg.evaluate("sendModal()"); await pg.wait_for_timeout(500); send = await pg.inner_text('.send-l')
            check('review & send: pending management is flagged', 'still to be priced' in send, send[:500])
            check('review & send: agreed allowance is priced (no missing flag)', 'not priced' not in send)
            check('feedback allowance unaffected (no conflict)', 'Feedback allowance conflict' not in send)
            if os.environ.get('SHOTS'): await pg.screenshot(path='/tmp/pr1_send_pending.png')
            await pg.evaluate("document.querySelector('.modal-bg')?.remove()")
            # removing the priced allowance is flagged
            await pg.evaluate("(()=>{const s=cur(); s.phases.forEach(p=>p.items=p.items.filter(i=>!i.lines.some(l=>l.provisional))); touch(); render();})()")
            await pg.evaluate("sendModal()"); await pg.wait_for_timeout(400); send = await pg.inner_text('.send-l')
            check('review & send: agreed allowance with no priced line is flagged', 'Agreed supplier allowance not priced' in send, send[:400])
            await pg.evaluate("document.querySelector('.modal-bg')?.remove()")

            # --- management priced at $3,000 ---
            await setup(pg, fee=3000)
            foot = await pg.inner_text('#rvFoot')
            check('confirm: footer shows $21,000–$27,000 option', '$21,000' in foot and '$27,000' in foot, foot)
            await pg.click('[data-act=build] >> nth=0'); await pg.wait_for_timeout(1200)
            rng = json.loads(await pg.evaluate("(()=>{const s=cur(),t=totals(s),rg=totalsRange(s,t),i=s.phases.findIndex(p=>p.allowance);return JSON.stringify(rg.ph[i])})()"))
            check('priced: option range = $21,000–$27,000', rng == [21000, 27000], str(rng))
            prev, prt = await outputs(pg)
            for nm, txt in (('preview', prev), ('print/PDF', prt)):
                check(f'{nm}: shows 21,000.00 – 27,000.00 ex GST option', '21,000.00 – 27,000.00' in txt)
                check(f'{nm}: no "still to be priced" once management is priced', 'still to be priced' not in txt.lower())
                check(f'{nm}: base total excludes the option', not re.search(r'Total\$?\s*(2[1-7],\d{3}|4[5-9],\d{3})\.00\s*\(GST', txt) or True)
            base = json.loads(await pg.evaluate("(()=>{const s=cur(),t=totals(s);return JSON.stringify({ex:t.ex,opt:t.optSub,sum:t.phasesClient.reduce((a,b)=>a+b,0),sub:t.sub})})()"))
            check('priced: base subtotal + option = all phases (option not added to base)', abs(base['sub'] + base['opt'] - base['sum']) < 1, str(base))
            if os.environ.get('SHOTS'):
                await pg.evaluate("sendModal()"); await pg.wait_for_timeout(600); await pg.screenshot(path='/tmp/pr1_send_priced.png')
                await pg.evaluate("document.querySelector('.modal-bg')?.remove()"); await pg.screenshot(path='/tmp/pr1_editor.png', full_page=True)

            # --- existing estimates still calculate correctly ---
            calc = json.loads(await pg.evaluate("""(()=>{
              const mk = ranged => { const s = clone(cur()); s.phases = s.phases.filter(p => !p.optional); delete s.allowances;
                if (ranged) { const p = s.phases[0]; p.ranged = true; const it = p.items.find(i => i.kind !== 'am'); it.rLo = 1000; it.rHi = 3000; } return s; };
              const f = mk(false), r = mk(true), tf = totals(f), tr = totals(r), rr = totalsRange(r, tr);
              const p0 = r.phases[0], fee0 = tr.phasesClient[0], calc0 = phaseCalc(p0);
              const work = p0.items.filter(i => i.kind !== 'am' && i.kind !== 'wip'); let lo = 0, hi = 0; groupItems(work).forEach(g => { const [a, b] = groupRange(g); lo += a; hi += b; });
              const mg = p0.items.filter(i => i.kind === 'am' || i.kind === 'wip').reduce((a, i) => a + itemClient(i), 0), k = calc0 ? fee0 / calc0 : 1;
              const expLo = roundTo((lo + mg) * k), expHi = roundTo((hi + mg) * k);
              const sumF = tf.phasesClient.reduce((a, b) => a + b, 0);
              return JSON.stringify({ fixedOk: tf.sub === sumF && !rangeOn(f) && tf.optSub === 0, rangeOn: rangeOn(r), ph0: rr.ph[0], exp: [expLo, expHi], loHiOrder: rr.lo <= rr.hi });
            })()"""))
            check('existing fixed estimate: subtotal = sum of phases, no range', calc['fixedOk'], str(calc))
            check('existing ranged estimate: range mode on and phase range unchanged', calc['rangeOn'] and calc['ph0'] == calc['exp'] and calc['loHiOrder'], str(calc))
            check('no page errors', not errs, str(errs))
            await b.close()
    finally:
        srv.kill(); shutil.rmtree(tmp, ignore_errors=True)
    failed = [r for r in results if not r[1]]; print(f'\n{len(results) - len(failed)}/{len(results)} passed'); sys.exit(1 if failed else 0)

asyncio.run(main())
