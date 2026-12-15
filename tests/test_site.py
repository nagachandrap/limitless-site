"""Static checks for the built site. Run: python3 -m unittest discover tests"""
import functools, http.server, json, pathlib, re, shutil, subprocess, tempfile, threading, unittest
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
