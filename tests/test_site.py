"""Static checks for the built site. Run: python3 -m unittest discover tests"""
import functools, http.server, json, os, pathlib, re, shutil, subprocess, tempfile, threading, time, unittest
from html import unescape
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = {'/': 'index.html', '/future/': 'future/index.html'}
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
FORM_KEY = 'a40e26af-29dd-4ddb-b009-f5dcba7163b6'  # Web3Forms access key: public by design, it sits in the page
HOME_HEADINGS = [
    ('h1', 'The Next Generation of Your Business.'),
    ('h2', 'We’ve built cars that drive themselves.'),
    ('h2', 'Rockets that land themselves.'),
    ('h2', 'Factories that increasingly run themselves.'),
    ('h2', 'So why haven’t we taught businesses to run themselves?'),
    ('h2', 'Your Embedded Enterprise Transformation Partner.'),
    ('h2', 'Raised in a factory. Engineered at scale.'),
    ('h2', 'You built something extraordinary.'),
]


def serve_root(test):
    """Serve the site folder over http, as GitHub Pages does, for the length of one test; returns its base URL."""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return 'http://127.0.0.1:%d' % server.server_port


def run_in_chrome(url, expr, width, height, timeout=120, settle=0, before='', flags=()):
    """Open url in headless Chrome at width x height (a phone below 700) and return what the async JS expression
    `expr` resolves to. Unlike --dump-dom with virtual time, this runs in real time, so animation frames (which drive
    the scroll scenes and the partner steps) actually run. `before` is JS run
    ahead of the page's own scripts, in frames too. Talks to Chrome over --remote-debugging-pipe (fds 3, 4)."""
    to_chrome_r, to_chrome_w = os.pipe()
    from_chrome_r, from_chrome_w = os.pipe()
    profile = tempfile.mkdtemp()

    def fds():
        os.dup2(to_chrome_r, 3)
        os.dup2(from_chrome_w, 4)
    proc = subprocess.Popen([CHROME, '--headless=new', '--remote-debugging-pipe', '--no-first-run', *flags, '--user-data-dir=' + profile, 'about:blank'],
                            pass_fds=(3, 4), preexec_fn=fds, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(to_chrome_r)
    os.close(from_chrome_w)
    out, inp, buf, n = os.fdopen(to_chrome_w, 'wb'), os.fdopen(from_chrome_r, 'rb'), b'', 0

    def call(method, params=None, session=None):
        nonlocal buf, n
        n += 1
        out.write(json.dumps({'id': n, 'method': method, 'params': params or {}, **({'sessionId': session} if session else {})}).encode() + b'\0')
        out.flush()
        while True:
            while b'\0' not in buf:
                chunk = inp.read1(65536)
                if not chunk:
                    raise RuntimeError('Chrome closed the pipe')
                buf += chunk
            raw, buf = buf.split(b'\0', 1)
            reply = json.loads(raw)
            if reply.get('id') == n:
                if 'error' in reply:
                    raise RuntimeError(reply['error'])
                return reply['result']
    try:
        target = call('Target.createTarget', {'url': 'about:blank'})['targetId']
        s = call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
        call('Emulation.setDeviceMetricsOverride', {'width': width, 'height': height, 'deviceScaleFactor': 1, 'mobile': width < 700}, s)
        if before:
            call('Page.enable', session=s)
            call('Page.addScriptToEvaluateOnNewDocument', {'source': before}, s)
        call('Page.navigate', {'url': url}, s)
        time.sleep(settle)  # a page that redirects at once: let it land before running expr
        res = call('Runtime.evaluate', {'expression': "(async()=>{await new Promise(r=>document.readyState==='complete'?r():addEventListener('load',r));"
                                                      "return await (" + expr + ")()})()",
                                        'awaitPromise': True, 'returnByValue': True, 'timeout': timeout * 1000}, s)
        if 'exceptionDetails' in res:
            raise RuntimeError(res['exceptionDetails'])
        return res['result'].get('value')
    finally:
        proc.kill()
        proc.wait()
        out.close()
        inp.close()
        shutil.rmtree(profile, ignore_errors=True)


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.scripts, self._in_script = [], [], False
        self.headings, self._h = [], None   # (tag, text) of every h1/h2, tags inside flattened
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self._in_script = tag == 'script'
        if tag in {'h1', 'h2'}:
            self._h = [tag, '']
        elif tag == 'br' and self._h:
            self._h[1] += ' '

    def handle_endtag(self, tag):
        if tag == 'script':
            self._in_script = False
        if self._h and tag == self._h[0]:
            self.headings.append((tag, ' '.join(self._h[1].split())))
            self._h = None

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)
        if self._h:
            self._h[1] += data

    def all(self, tag):
        return [a for t, a in self.tags if t == tag]

    def ids(self):
        return [a['id'] for _, a in self.tags if 'id' in a]


def load(url):
    text = (ROOT / PAGES[url]).read_text()
    return text, Page(text)


def without_privacy(text):
    """The privacy policy is a full-screen panel with its own h1 and sections; drop it to look at the page itself."""
    return re.sub(r'(?s)<section class="pp" id="privacy".*?</section>', '', text)


def resolve(path):
    """Map a site-absolute path to a file in the repo."""
    path = path.split('#')[0].split('?')[0]
    f = ROOT / path.lstrip('/')
    return f / 'index.html' if path.endswith('/') or f.is_dir() else f


class SiteTest(unittest.TestCase):
    def test_parts_fully_inlined(self):
        for url in PAGES:
            text, _ = load(url)
            self.assertIsNone(re.search(r'<!-- PART:[\w-]+ -->', text), url)

    def test_no_figma_urls(self):
        for f in [*ROOT.glob('*.html'), *ROOT.glob('future/*.html'), *ROOT.glob('assets/**/*')]:
            if f.is_file() and f.suffix in {'.html', '.css', '.svg'}:
                self.assertNotIn('figma.com', f.read_text(errors='ignore'), f)

    def test_one_h1_per_page(self):
        for url in PAGES:
            self.assertEqual(len(Page(without_privacy(load(url)[0])).all('h1')), 1, url)

    def test_ids_unique(self):
        for url in PAGES:
            ids = load(url)[1].ids()
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            self.assertEqual(dupes, [], url)

    def test_local_references_exist(self):
        for url in PAGES:
            _, page = load(url)
            refs = [a.get('src') for t, a in page.tags if t in {'img', 'script', 'video', 'source'}]
            refs += [a.get('poster') for a in page.all('video')]
            refs += [a.get('href') for t, a in page.tags if t in {'a', 'link'}]
            for ref in filter(None, refs):
                if ref.startswith('/') and not ref.startswith('//') and not ref.startswith('/#'):
                    self.assertTrue(resolve(ref).is_file(), f'{url}: {ref}')

    def test_anchor_links_land(self):
        ids = {url: set(load(url)[1].ids()) for url in PAGES}
        for url in PAGES:
            for a in load(url)[1].all('a'):
                href = a.get('href', '')
                m = re.fullmatch(r'(/[\w/-]*)?#([\w-]+)', href)
                if m:
                    target = m[1] or url
                    self.assertIn(target, PAGES, f'{url}: {href}')
                    self.assertIn(m[2], ids[target], f'{url}: {href}')

    def test_images_have_alt(self):
        for url in PAGES:
            for img in load(url)[1].all('img'):
                self.assertIn('alt', img, f'{url}: {img.get("src")}')

    def test_nav_targets(self):
        # header: The Future, How it works, About Us, then Join the Waitlist; the footer adds a partnership link and the policy
        text, _ = load('/')
        hrefs = lambda html: re.findall(r'<a[^>]* href="([^"]+)"', html)
        header = re.findall(r'(?s)<header class="nav" id="nav">(.*?)</header>', text)
        self.assertEqual(len(header), 1)
        self.assertEqual(hrefs(header[0]), ['#top', '#future', '#order', '#team', '#join'])
        footer = re.findall(r'(?s)<nav class="f-nav" aria-label="Footer">(.*?)</nav>', text)
        self.assertEqual([hrefs(f) for f in footer], [['#future', '#order', '#team', '#join', '#privacy']])
        # LinkedIn: only the founders' own profiles; no company page link in the footer
        self.assertEqual(re.findall(r'href="(https://(?:www\.)?linkedin\.com/[^"]*)"', text),
                         ['https://www.linkedin.com/in/nagachandrap/', 'https://www.linkedin.com/in/pratikgadia/'])
        # The Future page links into the home page's new sections
        future = {a.get('href') for a in load('/future/')[1].all('a') if a.get('href', '').startswith('/#')}
        self.assertEqual(future, {'/#order', '/#imagine', '/#about', '/#join'})

    def test_home_sections_in_order(self):
        _, page = load('/')
        self.assertEqual([a.get('id') for a in page.all('section')],
                         ['top', 'future', 'order', 'imagine', 'about', 'team', 'join', 'privacy'])

    def test_home_headings(self):
        # the designer's homepage copy, in page order (the privacy panel has its own)
        self.assertEqual(Page(without_privacy(load('/')[0])).headings, HOME_HEADINGS)

    def test_home_media_served_as_files(self):
        # the designer's file inlined every picture and film (10.7 MB); the page names files instead
        text, _ = load('/')
        self.assertEqual(re.findall(r'data:[\w/+.-]+;base64,', text), [])
        self.assertLess(len(text.encode()), 200_000)

    def test_home_background_films_load_lazily(self):
        # each scene's film has no src until the section approaches; phones get the portrait cut
        _, page = load('/')
        scenes = [v for v in page.all('video') if 'data-src' in v]
        self.assertEqual([(v['data-src'], v['data-src-m']) for v in scenes],
                         [('/assets/home/%s.mp4' % n, '/assets/home/%s-portrait.mp4' % n) for n in ('cars', 'rockets', 'factory')])
        for v in scenes:
            self.assertNotIn('src', v)
            self.assertEqual(v.get('preload'), 'none')
            self.assertIn('muted', v)

    def test_home_background_films_respect_reduced_motion(self):
        # real browser over http (a film that fails to load removes itself): the films start loading near the
        # section, and never when the visitor asks for less motion
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
        handler.log_message = lambda *a: None
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:%d/' % server.server_port

        def sources(*flags):
            dom = subprocess.run([CHROME, '--headless=new', '--virtual-time-budget=3000', '--window-size=1512,900', *flags,
                                  '--dump-dom', url], capture_output=True, text=True, timeout=60).stdout
            return [a.get('src') for a in Page(dom).all('video') if 'data-src' in a]
        self.assertEqual(sources(), ['/assets/home/%s.mp4' % n for n in ('cars', 'rockets', 'factory')])
        self.assertEqual(sources('--force-prefers-reduced-motion'), [None, None, None])

    def test_home_film_plays_in_the_modal(self):
        # "Watch the Vision" opens the film and plays it; closing pauses it; nothing loads until asked
        text, page = load('/')
        films = [v for v in page.all('video') if 'data-src' not in v]
        self.assertEqual(len(films), 1)
        v = films[0]
        self.assertEqual((v.get('id'), v.get('src'), v.get('preload')), ('filmV', '/assets/home/vision-cta.mp4', 'none'))
        self.assertIn('controls', v)
        self.assertIn('playsinline', v)
        self.assertNotIn('autoplay', v)
        js = '\n'.join(page.scripts)
        self.assertEqual(re.findall(r"play\.addEventListener\('click',\(\)=>\{film\.hidden=false;fx\.focus\(\);(fv\.play\(\))", js), ['fv.play()'])
        self.assertEqual(re.findall(r"const closeFilm=\(\)=>\{(fv\.pause\(\));film\.hidden=true", js), ['fv.pause()'])
        self.assertEqual(re.findall(r'(?i)placeholder in this prototype|nothing was sent', text), [])

    def test_home_fonts(self):
        _, page = load('/')
        fonts = [a['href'] for a in page.all('link') if 'fonts.googleapis.com/css2' in a.get('href', '')]
        self.assertEqual(fonts, ['https://fonts.googleapis.com/css2?family=Fira+Sans:wght@300;400;500'
                                 '&family=IBM+Plex+Mono:wght@400;500&display=swap'])

    def test_home_imagine_promise_order(self):
        # runs itself, grows itself, brings out the extraordinary, in that order
        text, _ = load('/')
        imagine = text[text.index('<section class="story imagine" id="imagine"'):text.index('id="about"')]
        self.assertEqual(re.findall(r'<h3>A business that (?:brings out )?<em>(.*?)</em></h3>', imagine),
                         ['runs itself.', 'grows itself.', 'the extraordinary in everyone.'])

    def test_home_walkthrough_asks_for_approval_only(self):
        # the system does the work; the sales head only approves
        text, _ = load('/')
        order = text[text.index('id="order"'):text.index('id="imagine"')]
        self.assertEqual(re.findall(r'<span class="pre btnp">(\w+)</span>', order), ['Approve'])
        self.assertEqual(re.findall(r'(?i)\bplace\s+(?:stock\s+)?order\b', order), [])

    def test_home_assets_exist_and_are_used(self):
        # every /assets path the page names (markup, inline CSS, scripts) is a file; nothing in assets/home is dead
        text, _ = load('/')
        named = set(re.findall(r'/assets/[\w./-]+\.\w+', text))
        for ref in sorted(named):
            self.assertTrue(resolve(ref).is_file(), ref)
        files = {'/' + str(f.relative_to(ROOT)) for f in (ROOT / 'assets/home').rglob('*') if f.is_file()}
        self.assertEqual(sorted(files - named), [])

    def test_vision_film(self):
        videos = load('/future/')[1].all('video')
        self.assertEqual(len(videos), 1)
        v = videos[0]
        self.assertEqual(v.get('src'), '/future/media/vision-film.mp4')
        self.assertEqual(v.get('poster'), '/future/media/vision-film-poster.jpg')
        self.assertEqual(v.get('preload'), 'none')
        self.assertIn('controls', v)
        self.assertIn('playsinline', v)

    def test_contact_form_posts_to_web3forms(self):
        text, page = load('/')
        js = '\n'.join(page.scripts)
        self.assertEqual(re.findall(r"const form=\$\('#wl'\),TO='([^']*)',KEY='([^']*)',FORM_ENDPOINT='([^']*)';", js),
                         [('foundingteam@limitara.ai', FORM_KEY, 'https://api.web3forms.com/submit')])
        self.assertEqual(re.findall(r'(?i)formsubmit', text), [])
        forms = page.all('form')
        self.assertEqual(len(forms), 1)
        names = [a.get('name') for t, a in page.tags if t in {'input', 'textarea'}]
        self.assertEqual(names, ['name', 'company', 'role', 'email', 'note', '_honey'])

    def test_contact_form_outcomes(self):
        # the real page in a real browser, with Web3Forms' documented replies stubbed: "Thank you" only on an explicit
        # success, the email fallback on anything else, and never stuck on "Sending…" when the service doesn't answer
        replies = {
            'no answer': "new Promise((_,no)=>o.signal&&o.signal.addEventListener('abort',()=>no(new DOMException('aborted','AbortError'))))",
            'rejected': """Promise.resolve(new Response('{"success":false,"body":{"message":"Invalid access key"}}',{status:400}))""",
            'rate limited': """Promise.resolve(new Response('{"success":false,"message":"Too may requests. Please try later!"}',{status:429}))""",
            'server error': """Promise.resolve(new Response('{"statusCode":500,"error":"Something went wrong on server."}',{status:500}))""",
            'unreadable': "Promise.resolve(new Response('<html>busy</html>'))",
            'success': """Promise.resolve(new Response('{"success":true,"body":{"data":{},"message":"Email sent successfully!"}}'))""",
        }
        page = (ROOT / 'index.html').read_text()
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)

        def outcome(reply):
            # the 20 s limit is recorded and shortened so the run stays quick
            stub = ('<script>const _st=setTimeout;window.setTimeout=(f,d,...a)=>{if(d===20000){document.documentElement.dataset.limit=d;d=30}'
                    'return _st(f,d,...a)};window.fetch=(u,o)=>{document.documentElement.dataset.posted=u;document.documentElement.dataset.body=o.body;return %s}</script>' % reply)
            fill = ("<script>for(const[id,v]of[['f-name','Test Person'],['f-co','Acme'],['f-role','COO'],['f-mail','test@example.com']])"
                    "document.getElementById(id).value=v;document.getElementById('wl').requestSubmit()</script>")
            self.assertEqual((page.count('<head>'), page.count('</body>')), (1, 1))
            f = tmp / 'index.html'
            f.write_text(page.replace('<head>', '<head>' + stub).replace('</body>', fill + '</body>'))
            dom = subprocess.run([CHROME, '--headless=new', '--virtual-time-budget=4000', '--dump-dom', f.as_uri()],
                                 capture_output=True, text=True, timeout=60).stdout
            root = re.search(r'<html[^>]*>', dom).group(0)
            status = re.search(r'(?s)id="wlStatus"[^>]*>(.*?)</p>', dom)
            button = re.search(r'<button class="btn" type="submit"[^>]*>([^<]*)</button>', dom)
            return {'posted': re.search(r'data-posted="([^"]*)"', root).group(1),
                    'body': json.loads(unescape(re.search(r'data-body="([^"]*)"', root).group(1))),
                    'limit': re.search(r'data-limit="([^"]*)"', root).group(1),
                    'button': button and button.group(1),
                    'status': status and re.sub(r'<a href="mailto:([^?"]*)[^"]*">', r'<a mailto:\1>', status.group(1)),
                    'thanks': re.findall(r'<div class="ok" role="status"><div class="r"></div><h3>(Thank you for reaching out\.)</h3>', dom)}

        fallback = ('That didn’t send. <a mailto:foundingteam@limitara.ai>Email us directly</a>; '
                    'your details are already filled in.')
        for name, reply in replies.items():
            with self.subTest(reply=name):
                got = outcome(reply)
                self.assertEqual((got['posted'], got['limit']), ('https://api.web3forms.com/submit', '20000'))
                self.assertEqual(got['body'], {'name': 'Test Person', 'company': 'Acme', 'role': 'COO', 'email': 'test@example.com',
                                               'note': '', 'access_key': FORM_KEY, 'subject': 'Partnership enquiry — Acme',
                                               'from_name': 'Limitara website'})
                if name == 'success':
                    self.assertEqual((got['thanks'], got['button'], got['status']), (['Thank you for reaching out.'], None, None))
                else:
                    self.assertEqual((got['thanks'], got['button'], got['status']), ([], 'Join the Waitlist', fallback))

    def test_phone_scenes_finish_at_their_stop(self):
        # on a phone each of the eight scenes rests at its snap stop 80% of the way through, alone on screen, with its
        # drawing complete (at the old halfway stop the four ₹ boxes and the ₹8–16 Cr card never appeared). It must hold
        # when iPhone Safari hides its toolbar: the screen grows ~90px while the page layout (sized in svh) stays put,
        # which is simulated by raising innerHeight after the stops are laid out. It waits 3 s first: on load the page
        # removes and re-adds its stops, and anyone resting on a stop at that moment is moved off it (an existing issue)
        stops = [[story, i, 0.8, ','.join('1' if k == i else '0' for k in range(4))] for story in ('future', 'imagine') for i in range(4)]
        for toolbar in (0, 90):
            got = run_in_chrome(serve_root(self) + '/', """async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));await w(3000);
              if(%d){const h=innerHeight+%d;Object.defineProperty(window,'innerHeight',{get:()=>h,configurable:true})}
              const R={w:innerWidth,stops:[]};
              for(const id of ['future','imagine']){const sec=document.getElementById(id),sc=[...sec.querySelectorAll('.scene')],m=[...sec.querySelectorAll('.snapm')];
                for(let i=0;i<m.length;i++){scrollTo(0,m[i].getBoundingClientRect().top+scrollY);await w(1300);
                  R.stops.push([id,i,Math.round(+sc[i].style.getPropertyValue('--t')*100)/100,sc.map(e=>+e.style.opacity).join(',')]);
                  if(id==='imagine'&&i===1)R.growLeft=[...document.querySelectorAll('#im2 .br,#im2 .nd,#im2 .ndc')]
                    .filter(e=>e.classList.contains('br')?+e.style.strokeDashoffset>.001:+e.style.opacity<.999).length;
                  if(id==='imagine'&&i===3){const s4=document.getElementById('im4');R.red=s4.querySelectorAll('.cg.on').length;
                    R.card=s4.querySelector('.m4c').classList.contains('on');R.label=s4.querySelector('.m4n').textContent}}}
              return R}""" % (toolbar, toolbar), 375, 812)
            self.assertEqual(got, {'w': 375, 'stops': stops, 'growLeft': 0, 'red': 4, 'card': True, 'label': '₹8–16 Cr'}, toolbar)

    def test_partner_steps_go_to_four_and_back(self):
        # four cards and no hidden copies; the arrow keys stop at Step 1 and at Step 4 with it fully in view (on a phone,
        # Steps 2 and 3 line up with the left edge as Step 1 does); when the pause after the last key press ends (12 s)
        # it rests at Step 4 (4 s), then slides back towards Step 1 instead of on to a copy of it
        for width, height in [(375, 812), (1440, 900)]:
            got = run_in_chrome(serve_root(self) + '/', """async()=>{const rail=document.querySelector('.p-rail'),tr=document.getElementById('pTrack'),
              w=ms=>new Promise(r=>setTimeout(r,ms)),X=()=>-parseFloat(tr.style.transform.slice(12)),
              dot=()=>[...document.querySelectorAll('.p-dots button')].findIndex(d=>d.getAttribute('aria-current')==='true'),
              key=k=>rail.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true}));
              rail.scrollIntoView({block:'center'});await w(500);const R={cards:tr.children.length,start:X()};
              key('ArrowLeft');await w(900);R.leftAtStart=X();const c0=tr.children[0].getBoundingClientRect().left;
              for(let i=0;i<5;i++){key('ArrowRight');await w(900);if(innerWidth<700&&i<2)R['step'+(i+2)+'Left']=Math.round(tr.children[i+1].getBoundingClientRect().left-c0)}
              const c4=tr.children[tr.children.length-1].getBoundingClientRect(),rr=rail.getBoundingClientRect();
              R.dot=dot();R.fourInView=c4.left>=rr.left&&c4.right<=rr.right+.5;const end=X();R.endMoved=end>0;
              await w(13500);R.stillAtEnd=X()===end;await w(5000);const back=X();R.movedBack=back<end&&back>0;return R}""", width, height)
            self.assertEqual(got, {'cards': 4, 'start': 0, 'leftAtStart': 0, 'dot': 3, 'fourInView': True, 'endMoved': True,
                                   'stillAtEnd': True, 'movedBack': True, **({'step2Left': 0, 'step3Left': 0} if width < 700 else {})}, width)

    def test_privacy_policy_address_opens_the_policy(self):
        text = (ROOT / 'privacy-policy/index.html').read_text()
        self.assertEqual(re.findall(r'<meta http-equiv="refresh" content="0; url=([^"]*)">', text), ['/#privacy'])
        self.assertEqual(re.findall(r"<script>location\.replace\('([^']*)'\)</script>", text), ['/#privacy'])
        # over http, as GitHub Pages serves it: /privacy-policy ends on the home page with the policy panel open
        got = run_in_chrome(serve_root(self) + '/privacy-policy', """async()=>{await new Promise(r=>setTimeout(r,300));const p=document.getElementById('privacy');
          return {path:location.pathname,hash:location.hash,open:!!p&&!p.hidden&&getComputedStyle(p).display!=='none'}}""", 1440, 900, settle=2)
        self.assertEqual(got, {'path': '/', 'hash': '#privacy', 'open': True})

    def test_personal_addresses_open_the_home_page(self):
        base = serve_root(self)
        for name in ('pratik', 'naga', 'shivansh'):
            text = (ROOT / 'c' / name / 'index.html').read_text()
            self.assertEqual(re.findall(r'<meta http-equiv="refresh" content="0; url=([^"]*)">', text), [f'/?utm_campaign={name}'], name)
            self.assertEqual(re.findall(r"<script>location\.replace\('([^']*)'\)</script>", text), [f'/?utm_campaign={name}'], name)
            got = run_in_chrome(f'{base}/c/{name}', """async()=>{await new Promise(r=>setTimeout(r,300));
              return {path:location.pathname,query:location.search,h1:document.querySelector('h1')?.textContent.replace(/\\s+/g,' ').trim()}}""", 1440, 900, settle=2)
            self.assertEqual(got, {'path': '/', 'query': '', 'h1': HOME_HEADINGS[0][1]}, name)

    def test_vision_link_opens_the_film(self):
        film = '/assets/home/vision-cta.mp4'
        text = (ROOT / 'vision' / 'index.html').read_text()
        self.assertEqual(re.findall(r'url=([^"]*)">', text), [film])
        self.assertTrue((ROOT / film.lstrip('/')).is_file())
        base = serve_root(self)
        # GoatCounter's real script, sending recorded instead: the visit is counted once as /vision, then the film opens
        before = """if(top!==self){window.goatcounter={allow_local:true,allow_frame:true};
          Navigator.prototype.sendBeacon=u=>{top.sent.push(Object.fromEntries(new URL(u).searchParams).p);return true}}"""
        got = run_in_chrome(base + '/future/', """async()=>{window.sent=[];const f=document.createElement('iframe');f.src='/vision';document.body.append(f);
          for(let i=0;i<80&&f.contentWindow.location.pathname!=='%s';i++)await new Promise(r=>setTimeout(r,100));
          await new Promise(r=>setTimeout(r,500));return {at:f.contentWindow.location.pathname,sent}}""" % film, 1440, 900, before=before)
        self.assertEqual(got, {'at': film, 'sent': ['/vision']})
        # if GoatCounter can't be reached (blocked or offline) the film still opens, and the browser can play it
        for host in ('gc.zgo.at ~NOTFOUND', 'gc.zgo.at 10.255.255.1'):
            got = run_in_chrome(base + '/vision', """async()=>{for(let i=0;i<50&&location.pathname!=='%s';i++)await new Promise(r=>setTimeout(r,100));
              const v=document.querySelector('video');if(v){v.muted=true;await v.play();await new Promise(r=>setTimeout(r,800))}
              return {at:location.pathname,playing:!!v&&v.currentTime>0,length:v&&Math.round(v.duration)}}""" % film, 1440, 900,
              settle=2.5, flags=['--host-resolver-rules=MAP ' + host])
            self.assertEqual(got, {'at': film, 'playing': True, 'length': 102}, host)

    def test_visits_are_counted(self):
        founder = {'onload': "if(FOUNDER)goatcounter.count({path:'/c/'+FOUNDER,title:'Founder link: '+FOUNDER})"}
        for url in PAGES:
            self.assertEqual([a for a in load(url)[1].all('script') if 'src' in a and a['src'] != '/assets/consent.js'], [{**(founder if url == '/' else {}),
                'data-goatcounter': 'https://limitara.goatcounter.com/count', 'async': None, 'src': 'https://gc.zgo.at/count.v5.js',
                'crossorigin': 'anonymous', 'integrity': 'sha384-atnOLvQb9t+jTSipvd75X2yginT4PjVbqDdlJAmxMm+wYElFmeR6EmLP5bYeoRVQ'}], url)
        self.assertEqual([(a['id'], a['data-goatcounter-click']) for _, a in load('/')[1].tags if 'data-goatcounter-click' in a], [('play', 'film-play')])

    def test_each_founder_link_is_counted_on_its_own(self):
        # GoatCounter counts a person once per page per 8 hours, so each link needs its own page (/c/<name>) beside the home
        # visit. Its real script runs here, with sending replaced by a recorder; the links open one after another.
        before = """if(top!==self){window.goatcounter={allow_local:true,allow_frame:true};
          Navigator.prototype.sendBeacon=u=>{top.sent.push(Object.fromEntries(new URL(u).searchParams));return true}}"""
        got = run_in_chrome(serve_root(self) + '/future/', """async()=>{const out={};
          for(const n of ['pratik','naga','shivansh','pune-expo']){window.sent=[];const f=document.createElement('iframe');
            f.src=n==='pune-expo'?'/?utm_campaign='+n:'/c/'+n;document.body.append(f);
            for(let i=0;i<50&&!sent.length;i++)await new Promise(r=>setTimeout(r,200));
            await new Promise(r=>setTimeout(r,1000));
            out[n]={url:f.contentWindow.location.pathname+f.contentWindow.location.search,
              sent:sent.map(h=>[h.p.split('?')[0],h.q||null,(h.r||'').includes('/c/')])};f.remove()}
          return out}""", 1440, 900, before=before)
        self.assertEqual(got, {
            **{n: {'url': '/', 'sent': [['/', None, False], ['/c/' + n, None, False]]} for n in ('pratik', 'naga', 'shivansh')},
            'pune-expo': {'url': '/?utm_campaign=pune-expo', 'sent': [['/', '?utm_campaign=pune-expo', False]]}})

    def test_only_a_confirmed_signup_is_counted(self):
        base = serve_root(self)
        for ok, want in [('true', [{'path': 'waitlist-signup', 'title': 'Waitlist sign-up', 'event': True}]), ('false', [])]:
            got = run_in_chrome(base + '/', """async()=>{const calls=[],ga=[];window.goatcounter={count:v=>calls.push(v)};window.gtag=(...a)=>ga.push(a);
              window.fetch=()=>Promise.resolve(new Response('{"success":%s}'));
              for(const[id,v]of[['f-name','Test Person'],['f-co','Acme'],['f-role','COO'],['f-mail','test@example.com']])document.getElementById(id).value=v;
              document.getElementById('wl').requestSubmit();await new Promise(r=>setTimeout(r,500));
              return {calls,ga,thanks:!!document.querySelector('#wl .ok')}}""" % ok, 1440, 900)
            self.assertEqual(got, {'calls': want, 'ga': [['event', 'generate_lead']] if ok == 'true' else [], 'thanks': ok == 'true'})

    def test_google_analytics_waits_for_accept(self):
        # the real page under its real name (GA is off elsewhere), with every outside server unreachable so nothing is counted
        self.assertEqual([a for a in load('/')[1].all('script') if a.get('src') == '/assets/consent.js'],
                         [{'src': '/assets/consent.js', 'defer': None}])
        base = serve_root(self)
        live = base.replace('127.0.0.1', 'limitara.ai')
        flags = ['--host-resolver-rules=MAP limitara.ai 127.0.0.1,MAP *.goatcounter.com ~NOTFOUND,MAP gc.zgo.at ~NOTFOUND,'
                 'MAP *.googletagmanager.com ~NOTFOUND,MAP *.google-analytics.com ~NOTFOUND', '--disable-features=HttpsUpgrades']
        js = """async()=>{const $=q=>document.querySelector(q),bar=$('.cookiebar'),r=bar.getBoundingClientRect(),out={};
          const ga=(w=window)=>[...w.document.scripts].filter(s=>s.src.includes('googletagmanager')).map(s=>s.src);
          const sent=(w=window)=>(w.dataLayer||[]).map(a=>[...a]).filter(a=>a[0]!=='js'&&a[0]!=='consent');
          const press=t=>[...bar.querySelectorAll('button')].find(b=>b.textContent===t).click();
          const visit=async u=>{const f=document.createElement('iframe');f.src=u;document.body.append(f);
            for(let i=0;i<100&&!(f.contentWindow.location.pathname==='/'&&f.contentWindow.document.querySelector('.cookiebar'));i++)await new Promise(r=>setTimeout(r,100));
            const w=f.contentWindow,v={bar:!w.document.querySelector('.cookiebar').hidden,ga:ga(w),sent:sent(w)};f.remove();return v};
          out.first={shown:!bar.hidden,bottom:r.bottom===innerHeight,wide:r.width===document.documentElement.clientWidth,slim:r.height>=50&&r.height<=90,
            colours:[bar,...bar.querySelectorAll('a,button')].map(e=>[getComputedStyle(e).backgroundColor,getComputedStyle(e).color].join(' / ')),
            focusLeft:document.activeElement===document.body,pageFree:!bar.contains(document.elementFromPoint(innerWidth/2,innerHeight/2)),ga:ga(),sent:sent()};
          press('Decline');out.declined={shown:!bar.hidden,ga:ga()};out.nextVisit=await visit('/');
          $('.cookieset').click();out.reopened=!bar.hidden;
          press('Accept');$('#play').click();out.accepted={shown:!bar.hidden,ga:ga(),sent:sent()};
          out.founder=await visit('/c/naga');
          document.cookie='_ga=1;path=/;domain=.limitara.ai';document.cookie='_ga_C5LMSQ8246=1;path=/;domain=.limitara.ai';out.cookiesSet=document.cookie.split('; ').length;
          $('.cookieset').click();press('Decline');out.withdrawn={off:window['ga-disable-G-C5LMSQ8246'],cookies:document.cookie};
          return out}"""
        src = ['https://www.googletagmanager.com/gtag/js?id=G-C5LMSQ8246']
        quiet = {'allow_google_signals': False, 'allow_ad_personalization_signals': False}
        for width, height in ((1440, 900), (375, 812)):
            got = run_in_chrome(live + '/', js, width, height, flags=flags)
            self.assertEqual(got, {
                'first': {'shown': True, 'bottom': True, 'wide': True, 'slim': True,
                          'colours': ['rgb(92, 51, 159) / rgb(255, 255, 255)'] + ['rgba(0, 0, 0, 0) / rgb(255, 255, 255)'] * 3, 'focusLeft': True, 'pageFree': True, 'ga': [], 'sent': []},
                'declined': {'shown': False, 'ga': []}, 'nextVisit': {'bar': False, 'ga': [], 'sent': []}, 'reopened': True,
                'accepted': {'shown': False, 'ga': src, 'sent': [['config', 'G-C5LMSQ8246', quiet], ['event', 'film_play']]},
                'founder': {'bar': False, 'ga': src, 'sent': [['config', 'G-C5LMSQ8246', quiet], ['event', 'founder_naga']]},
                'cookiesSet': 2, 'withdrawn': {'off': True, 'cookies': ''}}, width)
        # previews on localhost show the bar but never reach Google
        self.assertEqual(run_in_chrome(base + '/', """async()=>{document.querySelectorAll('.cookiebar button')[1].click();
          return [...document.scripts].filter(s=>s.src.includes('googletagmanager')).length}""", 1440, 900, flags=flags), 0)

    def test_founder_titles(self):
        page = (ROOT / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(re.findall(r'<p class="role">([^<]*)</p><h3>([^<]*)</h3>', page),
                         [('Co-founder &amp; CEO', 'Nagachandra Rao'), ('Co-founder', 'Pratik Gadia')])

    def test_no_old_domain(self):
        for f in [*ROOT.glob('*.html'), *ROOT.glob('*/index.html'), ROOT / 'CNAME']:
            self.assertNotIn('limitless-enterprise', f.read_text(), f)

    def test_email_addresses(self):
        # the site names exactly two addresses: the form's recipient and the privacy contact
        found = {}
        for f in [*ROOT.glob('*.html'), *ROOT.glob('*/index.html')]:
            for addr in re.findall(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', f.read_text()):
                found.setdefault(addr, set()).add(str(f.relative_to(ROOT)))
        self.assertEqual(found, {'foundingteam@limitara.ai': {'index.html'},
                                 'privacy@limitara.ai': {'index.html'}})

    def test_canonical_domain(self):
        self.assertEqual((ROOT / 'CNAME').read_text().strip(), 'limitara.ai')
        for url in PAGES:
            links = [a for a in load(url)[1].all('link') if a.get('rel') == 'canonical']
            self.assertEqual([l.get('href') for l in links], ['https://limitara.ai' + url])


if __name__ == '__main__':
    unittest.main()
