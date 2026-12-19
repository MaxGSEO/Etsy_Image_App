"""Exercise Keyword Manager in a disposable loopback Studio only."""
from pathlib import Path
import tempfile
import os
from uuid import uuid4
from playwright.sync_api import sync_playwright, expect

URL = 'http://127.0.0.1:8920'
out = Path(tempfile.mkdtemp(prefix='kw-browser-'))
print(out, flush=True)
with sync_playwright() as pw:
    browser = pw.firefox.launch(executable_path=os.getenv('QA_FIREFOX'))
    for width in (390,1440):
        page = browser.new_page(viewport=dict(width=width,height=920))
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e:errors.append(str(e)))
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(URL+'/') else r.abort())
        key = str(uuid4())
        path = URL+'/api/listings/'+key
        api = page.request
        draft = api.get(URL+'/api/listings/00000000-0000-0000-0000-000000000002').json()
        draft.update(revision=0,simulation=True)
        draft['fields']['tags'][1] = 'history only'
        draft['accepted_review'] = None
        assert api.put(path,data=draft).ok
        draft['fields']['tags'][1] = 'replacement'
        draft['revision'] = 1
        assert api.put(path,data=draft).ok
        page.goto(URL+'/#listing/copy/'+key)
        loc = page.locator
        expect(loc('#lsProductTitle')).to_have_text(draft['name'])
        loc('#lsKmOpen').press('Enter')
        expect(loc('#lsKmDelta')).to_contain_text('history only')
        loc('[data-lock="0"]').click()
        assert loc('#lsKmSelected [data-slot="0"]').is_disabled()
        loc('#lsKmSelected [data-slot="1"]').click()
        loc('#lsKmScope').select_option('removed')
        loc('#lsKmRows [data-add="history only"]').click()
        loc('#lsKmCancel').click()
        assert loc('#lsChips button').all_text_contents()==draft['fields']['tags']
        loc('#lsKmOpen').click()
        loc('[data-lock="0"]').click()
        loc('#lsKmSelected [data-slot="1"]').click()
        page.screenshot(path=out/f'keywords-{width}.png')
        assert loc('#lsManager').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        loc('#lsKmSearch').fill('history only')
        loc('#lsKmRows [data-add="history only"]').click()
        loc('#lsKmApply').click()
        expect(loc('#lsKmOpen')).to_contain_text('1 locked')
        loc('#lsSave').click()
        expect(loc('#lsStatus')).to_have_text('Saved · v3')
        current = api.get(path).json()
        assert current['fields']['tags'][1]=='history only'
        assert current['locked_tags']==draft['fields']['tags'][:1]
        assert not current['offer']['reviewed']
        page.reload()
        expect(loc('#lsKmOpen')).to_contain_text('1 locked')
        loc('#lsKmOpen').click()
        loc('#lsKmFrom').select_option('1')
        loc('#lsKmTo').select_option('3')
        expect(loc('#lsKmDelta')).to_contain_text('Locked')
        loc('#lsKmCancel').click()
        loc('#lsEditTags').click()
        loc('#lsTags').fill('manual')
        expect(loc('#lsTagError')).to_contain_text('locked')
        assert not errors,errors
        page.close()
        print(width, 'passed',flush=True)
    browser.close()
