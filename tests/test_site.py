"""Static checks for the built site. Run: python3 -m unittest discover tests"""
import pathlib, re, subprocess, unittest
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = {'/': 'index.html', '/future/': 'future/index.html'}
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
HOME_HEADINGS = [
    ('h1', 'The Next Generation of Your Business'),
    ('h2', 'All while seamlessly integrating with your existing systems'),
    ('h2', 'The Next Impossible Thing'),
    ('h2', 'An Order Through the Limitara System'),
    ('h2', 'Imagine What Your Company Could Become'),
    ('h2', 'Unprecedented Results, Limitless Growth'),
    ('h2', 'Your Embedded Enterprise Transformation Partner.'),
    ('h2', 'Raised in a factory. Engineered at scale.'),
    ('h2', 'You built something extraordinary Imagine what more it could become'),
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
            self.assertEqual(len(load(url)[1].all('h1')), 1, url)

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
        # the design's nav: How it works, About Us, Join the Waitlist (and Explore a Partnership in the footer)
        _, page = load('/')
        hrefs = {a.get('href') for a in page.all('a') if a.get('href', '').startswith('/#')}
        self.assertEqual(hrefs, {'/#how', '/#about', '/#contact'})

    def test_home_sections_in_order(self):
        _, page = load('/')
        self.assertEqual([a.get('id') for a in page.all('section')],
                         ['top', 'impossible', 'how', 'imagine', 'results', 'partner', 'about', 'contact'])

    def test_home_headings(self):
        # the copy of Figma frame 264:10073, in page order
        _, page = load('/')
        self.assertEqual(page.headings, HOME_HEADINGS)

    def test_home_images_sized(self):
        # width/height on every image so the page does not jump while the illustrations load
        _, page = load('/')
        for img in page.all('img'):
            self.assertRegex(img.get('width', ''), r'^\d+$', img.get('src'))
            self.assertRegex(img.get('height', ''), r'^\d+$', img.get('src'))

    def test_home_order_walkthrough(self):
        # four screens, steps 01-08 in order, stepped with previous/next buttons
        text, page = load('/')
        section = text[text.index('<section id="how"'):text.index('<section id="imagine"')]
        self.assertEqual(re.findall(r'>\s*(0[1-8])\s*<', section), ['01', '02', '03', '04', '05', '06', '07', '08'])
        self.assertEqual(sorted(set(re.findall(r'/assets/home/(order-\d\.\w+)', section))),
                         ['order-1.webp', 'order-2.svg', 'order-3.svg', 'order-4.svg'])
        labels = {m for m in re.findall(r'<button[^>]*aria-label="([^"]+)"', section)}
        self.assertEqual(labels, {'Previous step', 'Next step'})
        # two steps per screen; on phones only one of the two shows at a time
        screens = section.split('<div class="order-screen')[1:]
        self.assertEqual([len(re.findall(r'<div class="order-step">', x)) for x in screens], [2, 2, 2, 2])
        style = text[text.index('.s-order{'):text.index('<section id="how"')]
        phone = style[style.index('@media (max-width:820px){'):]
        self.assertEqual(re.findall(r'(?m)^ \.js \.s-order\[data-half="0"\] \.order-step:nth-of-type\(2\),'
                                    r'\.js \.s-order\[data-half="1"\] \.order-step:nth-of-type\(1\)\{(.*)\}$', phone), ['display:none'])
        self.assertEqual(re.findall(r"s\.setAttribute\('data-half',(.*?)\);", section), ['p&1'])

    def test_home_results_card_rounded_on_phones(self):
        # the card image carries a light margin; on phones it must sit outside the rounded box
        text, _ = load('/')
        section = text[text.index('.s-results{'):text.index('<section id="results"')]
        phone = section[section.index('@media (max-width:820px){'):]
        card = re.findall(r'(?m)^ \.s-results__card\{(.*)\}$', phone)
        self.assertEqual(len(card), 1)
        self.assertEqual(sorted(d for d in card[0].split(';') if d.startswith(('border-radius', 'overflow'))),
                         ['border-radius:24px', 'overflow:hidden'])
        self.assertEqual(re.findall(r'(?m)^ \.s-results__card::before\{.*;top:(-\d+%);bottom:(-\d+%);background:url\(([^)]+)\) center/cover no-repeat\}$', phone),
                         [('-16%', '-16%', '/assets/home/results-card.webp')])

    def test_home_no_black_under_footer(self):
        # the colour behind the page equals the footer's last colour, so overscroll shows no black strip
        text, _ = load('/')
        footer_end = re.findall(r'\.s-footer\{[^}]*background:linear-gradient\([^)]*,(#[0-9a-f]{6}) 100%\)', text)
        self.assertEqual(len(footer_end), 1)
        self.assertEqual(re.findall(r'(?m)^html:has\(body\.home\)\{background:(#[0-9a-f]{3,6})\}$', text), footer_end)
        self.assertEqual(re.findall(r'(?m)^body\.home\{max-width:1920px;margin:0 auto;background:(#[0-9a-f]{3,6});', text), footer_end)

    def test_home_scroll_stories(self):
        # two sections pin to the screen and play as you scroll; their extra layers stay hidden otherwise
        text, page = load('/')
        self.assertEqual(len(re.findall(r"(?m)^ ok:function\(\)\{return !!window\.IntersectionObserver&&matchMedia\('\(prefers-reduced-motion:no-preference\)'\)\.matches\},$", text)), 1)
        for part, length, scene, hide in (('impossible', '640vh', 'scene', '.s-impossible .s-impossible__fx'),
                                          ('imagine', '520vh', 'p', '.s-imagine__fx')):
            with self.subTest(part=part):
                css = text[text.index('.s-%s{' % part):text.index('<section id="%s"' % part)]
                rule = lambda sel: re.findall(r'(?m)^%s\{(.*)\}$' % re.escape(sel), css)
                on = '.s-%s.is-story .s-%s__' % (part, part)
                self.assertEqual(rule(on + 'story'), ['height:' + length])
                pin = rule(on + 'pin')
                self.assertEqual(len(pin), 1)
                self.assertLessEqual({'position:sticky', 'top:0', 'height:100svh', 'overflow:hidden'}, set(pin[0].split(';')))
                self.assertEqual(rule(hide), ['display:none'])
                self.assertEqual(rule(on + 'fx'), ['display:block'])
                classes = [a.get('class', '').split() for _, a in page.tags]
                self.assertEqual(sum('s-%s__%s' % (part, scene) in c for c in classes), 3)
                script = [x for x in page.scripts if "querySelector('.s-%s')" % part in x]
                self.assertEqual(len(script), 1)
                # the story switches on only after the reduced-motion check
                self.assertEqual(len(re.findall(r"(?m)^if\(!s\|\|!Story\.ok\(\)\)return;.*\ns\.classList\.add\('is-story'\);$", script[0])), 1)
                self.assertEqual(len(re.findall(r"\.classList\.add\('is-story'\)", script[0])), 1)
                self.assertEqual(len(re.findall(r'(?m)^Story\.run\(', script[0])), 1)
        # in the Imagine story only the pictures are ever hidden (and never with display:none, which would stop them loading)
        self.assertEqual(re.findall(r'(\w+)\.style\.(display|visibility)=', script[0]), [('e', 'visibility')])
        impossible = text[text.index('<section id="impossible"'):text.index('<section id="how"')]
        self.assertEqual(re.findall(r'<h3 data-reveal>(.*?)</h3>', impossible),
                         ['We’ve built cars that <em>drive themselves.</em>', 'Rockets that <em>launch themselves.</em>',
                          'Factories that are <em>increasingly autonomous.</em>'])
        # the rocket scene keeps the finished picture for the still layout and swaps to sky + rocket for the story
        self.assertEqual(re.findall(r'<img(?: class="s-impossible__(\w+)")? src="/assets/home/([\w-]+)\.webp"', impossible),
                         [('', 'scene-cars'), ('still', 'scene-rocket'), ('fx', 'story-rocket-sky'), ('', 'story-rocket-body'), ('', 'scene-factory')])
        self.assertEqual(re.findall(r'(?m)^\.s-impossible\.is-story \.s-impossible__still\{(.*)\}$', text), ['display:none'])

    def test_home_imagine_promise_order(self):
        # runs itself, grows itself, brings out the extraordinary: words and pictures in the same order
        text, _ = load('/')
        imagine = text[text.index('<section id="imagine"'):text.index('<section id="results"')]
        self.assertEqual(re.findall(r'<h3>(.*?)</h3>', imagine),
                         ['A Business that Runs Itself', 'A Business that Grows Itself',
                          'A Business that Brings out the Extraordinary in Everyone.'])
        self.assertEqual(re.findall(r'src="/assets/home/(imagine-\d)\.webp"', imagine), ['imagine-1', 'imagine-3', 'imagine-2'])
        # each picture is followed by its own signals: growth sparks second, the knowledge arc third
        self.assertEqual(re.findall(r'imagine-(\d)\.webp|<g class="s-imagine__(sparks|run1)">', imagine),
                         [('1', ''), ('3', ''), ('', 'sparks'), ('2', ''), ('', 'run1')])

    def test_home_walkthrough_asks_for_approval_only(self):
        # step 07: the system places the stock order itself; the person only approves
        text, _ = load('/')
        how = text[text.index('<section id="how"'):text.index('<section id="imagine"')]
        self.assertEqual(re.findall(r'your next order from this client would be of 200 units\. ([^<]*?)\s*<', how), ['Approve now to avoid delays.'])
        self.assertEqual(re.findall(r'(?i)\bplace\s+(?:stock\s+)?order\b', how), [])

    def test_home_no_double_gap_above_founders_on_phones(self):
        # the partner section ends flush, so only the founders section's own top padding separates them
        text, _ = load('/')
        css = text[text.index('.s-partner{'):text.index('<section id="partner"')]
        phone = css[css.index('@media (max-width:820px){'):]
        self.assertEqual(re.findall(r'(?m)^\.s-partner\{--u:1px;height:auto;padding:(.*)\}$', phone), ['56px 20px 0'])
        self.assertEqual(re.findall(r'(?m)^\.s-partner__step:last-child\{(.*)\}$', phone), ['padding-bottom:0'])

    @unittest.skipUnless(pathlib.Path(CHROME).exists(), 'needs Google Chrome')
    def test_home_phone_headlines_sit_above_the_artwork(self):
        # real browser at phone width: the first story's pictures start below the headline band; on desktop there is no band
        def story(width):
            dom = subprocess.run([CHROME, '--headless=new', '--virtual-time-budget=3000', '--window-size=%d,900' % width,
                                  '--dump-dom', (ROOT / 'index.html').as_uri()], capture_output=True, text=True, timeout=60).stdout
            tags = Page(dom).tags
            band = [float(re.fullmatch(r'--band:\s*([\d.]+)px;?', a['style'].strip()).group(1))
                    for _, a in tags if a.get('class') == 's-impossible__pin']
            tops = [float(re.fullmatch(r'transform: translate\(-?[\d.]+px, (-?[\d.]+)px\) scale\([\d.]+\);', a['style'].strip()).group(1))
                    for _, a in tags if a.get('class') == 's-impossible__art']
            return band, tops
        band, tops = story(500)
        self.assertEqual(len(band), 1)
        self.assertGreaterEqual(band[0], 84 + 16)          # below the sticky header and at least one line of headline
        self.assertEqual(tops, [band[0]] * 3)              # every picture starts exactly at the band
        band, tops = story(1512)
        self.assertEqual(band, [0.0])
        self.assertEqual(len(tops), 3)
        self.assertTrue(all(t <= 0 for t in tops), tops)   # desktop pictures still cover the whole screen

    @unittest.skipUnless(pathlib.Path(CHROME).exists(), 'needs Google Chrome')
    def test_home_scroll_stories_respect_reduced_motion(self):
        # real browser: the stories switch on normally and stay off when the visitor asks for less motion
        def classes(*flags):
            dom = subprocess.run([CHROME, '--headless=new', '--virtual-time-budget=3000', '--window-size=1512,900', *flags,
                                  '--dump-dom', (ROOT / 'index.html').as_uri()], capture_output=True, text=True, timeout=60).stdout
            return [a['class'] for t, a in Page(dom).tags if t == 'section' and a.get('id') in {'impossible', 'imagine'}]
        self.assertEqual(classes(), ['s-impossible is-story', 's-imagine is-story'])
        self.assertEqual(classes('--force-prefers-reduced-motion'), ['s-impossible', 's-imagine'])

    def test_home_assets_exist_and_are_used(self):
        # every /assets path the page names (markup, inline CSS, scripts) is a file; nothing in assets/home is dead
        text, _ = load('/')
        named = set(re.findall(r'/assets/[\w./-]+\.\w+', text))
        for ref in sorted(named):
            self.assertTrue(resolve(ref).is_file(), ref)
        files = {'/' + str(f.relative_to(ROOT)) for f in (ROOT / 'assets/home').rglob('*') if f.is_file()}
        self.assertEqual(sorted(files - named), [])

    def test_home_fonts(self):
        _, page = load('/')
        fonts = [a['href'] for a in page.all('link') if 'fonts.googleapis.com/css2' in a.get('href', '')]
        self.assertEqual(fonts, ['https://fonts.googleapis.com/css2?family=Fira+Sans:ital,wght@0,400;0,500;0,700;1,400;1,500'
                                 '&family=IBM+Plex+Mono:ital,wght@0,400;1,400&display=swap'])

    def test_home_film_plays_inline(self):
        # "Watch the Vision" plays the short film inside the hero; it must not load until asked
        _, page = load('/')
        videos = page.all('video')
        self.assertEqual(len(videos), 1)
        v = videos[0]
        self.assertEqual(v.get('src'), '/assets/home/vision-short.mp4')
        self.assertEqual(v.get('preload'), 'none')
        self.assertIn('controls', v)
        self.assertIn('playsinline', v)
        self.assertNotIn('autoplay', v)
        openers = [a for a in page.all('a') if 'data-film-open' in a]
        self.assertEqual([a.get('href') for a in openers], ['/assets/home/vision-short.mp4'])

    def test_vision_film(self):
        videos = load('/future/')[1].all('video')
        self.assertEqual(len(videos), 1)
        v = videos[0]
        self.assertEqual(v.get('src'), '/future/media/vision-film.mp4')
        self.assertEqual(v.get('poster'), '/future/media/vision-film-poster.jpg')
        self.assertEqual(v.get('preload'), 'none')
        self.assertIn('controls', v)
        self.assertIn('playsinline', v)

    def test_contact_form_posts_to_formsubmit(self):
        _, page = load('/')
        js = '\n'.join(page.scripts)
        self.assertRegex(js, r"""['"]https://formsubmit\.co/ajax/['"]""")
        self.assertRegex(js, r"""['"]foundingteam@limitara\.ai['"]""")
        forms = page.all('form')
        self.assertEqual(len(forms), 1)
        names = {a.get('name') for a in page.all('input')}
        self.assertIn('_honey', names)

    def test_no_old_domain(self):
        for f in [*ROOT.glob('*.html'), *ROOT.glob('*/index.html'), ROOT / 'CNAME']:
            self.assertNotIn('limitless-enterprise', f.read_text(), f)

    def test_canonical_domain(self):
        self.assertEqual((ROOT / 'CNAME').read_text().strip(), 'limitara.ai')
        for url in PAGES:
            links = [a for a in load(url)[1].all('link') if a.get('rel') == 'canonical']
            self.assertEqual([l.get('href') for l in links], ['https://limitara.ai' + url])


if __name__ == '__main__':
    unittest.main()
