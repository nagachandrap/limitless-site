"""Static checks for the built site. Run: python3 -m unittest discover tests"""
import pathlib, re, unittest
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = {'/': 'index.html', '/future/': 'future/index.html'}


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.scripts, self._in_script = [], [], False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self._in_script = tag == 'script'

    def handle_endtag(self, tag):
        if tag == 'script':
            self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)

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
        _, page = load('/')
        hrefs = [a.get('href') for a in page.all('a')]
        for h in ('/future/', '/#how', '/#reasons', '/#contact'):
            self.assertIn(h, hrefs)

    def test_home_sections_in_order(self):
        _, page = load('/')
        self.assertEqual([a.get('id') for a in page.all('section')],
                         ['top', 'scattered', 'how', 'what', 'reasons', 'ambition', 'partner', 'contact'])

    def test_home_images_sized(self):
        # width/height on every image so the page does not jump while the illustrations load
        _, page = load('/')
        for img in page.all('img'):
            self.assertRegex(img.get('width', ''), r'^\d+$', img.get('src'))
            self.assertRegex(img.get('height', ''), r'^\d+$', img.get('src'))

    def test_home_scattered_story(self):
        # Nivedita's pinned parallax story sits between the hero and "How it works"
        text, page = load('/')
        section = text[text.index('<section id="scattered"'):text.index('<section id="how"')]
        self.assertEqual(re.findall(r'<h2 class="line l[13]"[^>]*><span>(.*?)</span></h2>', section),
                         ['From scattered information', 'To <b>Coordinated Action</b>'])
        self.assertEqual([i.get('src') for i in page.all('img') if '/scatter/' in i.get('src', '')],
                         ['/assets/home/scatter/rush.jpg'])
        # the five sheets are CSS masks built by the script, so check the files it names
        self.assertEqual(re.findall(r'url\((/assets/home/scatter/[^)]+)\)', section),
                         ['/assets/home/scatter/p${i}.png'])
        self.assertEqual(len(re.findall(r'(?m)^const SHEETS=\[(?:\[[^\]]+\],?){5}\];$', section)), 1)
        for i in range(5):
            self.assertTrue((ROOT / f'assets/home/scatter/p{i}.png').is_file(), i)
        # the weight the story's headline is set in must be loaded
        fonts = [a['href'] for a in page.all('link') if 'fonts.googleapis.com/css2' in a.get('href', '')]
        self.assertEqual(len(fonts), 1)
        self.assertRegex(fonts[0], r'family=Fira\+Sans:ital,wght@0,300;')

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
