# Função serverless da Vercel: /api/search_yt?q=...&dur=segundos
# Escolhe o vídeo do YouTube cuja gravação tem os mesmos tempos da letra
# sincronizada: prioriza o canal oficial "Artista - Topic" (áudio do álbum)
# com a mesma duração, e evita lyric videos, ao vivo, remix, sped up etc.
from http.server import BaseHTTPRequestHandler
import urllib.request
import urllib.parse
import re
import json

YT_UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
         'Accept-Language': 'en-US,en;q=0.8'}
BAD_WORDS = ('lyric', 'letra', 'legendado', 'traducao', 'tradução', 'live', 'ao vivo',
             'cover', 'remix', 'sped up', 'slowed', 'nightcore', '8d', 'karaoke',
             'instrumental', 'acoustic', 'acústico', 'reverb')


def _secs(txt):
    total = 0
    for p in txt.split(':'):
        total = total * 60 + int(p)
    return total


def parse_results(html):
    """Lista os vídeos da página de busca: id, título, canal e duração."""
    found = []
    starts = [m.start() for m in re.finditer(r'"videoRenderer":\{"videoId":"', html)]
    for i, pos in enumerate(starts):
        seg = html[pos:starts[i + 1] if i + 1 < len(starts) else pos + 8000]
        vid = re.search(r'"videoId":"([^"]{11})"', seg)
        if not vid:
            continue
        length = re.search(r'"lengthText":\{.*?"simpleText":"(\d+(?::\d+){1,2})"', seg)
        title = re.search(r'"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', seg)
        owner = re.search(r'"(?:ownerText|longBylineText)":\{"runs":\[\{"text":"((?:[^"\\]|\\.)*)"', seg)
        channel = owner.group(1) if owner else ''
        found.append({
            'videoId': vid.group(1),
            'duration': _secs(length.group(1)) if length else None,
            'title': title.group(1) if title else '',
            'channel': channel,
            # Canais "Artista - Topic" publicam a gravação oficial do álbum
            # ("Provided to YouTube by ..."), com os MESMOS tempos da letra do lrclib.
            'topic': channel.endswith(' - Topic') or 'Provided to YouTube' in seg,
        })
        if len(found) >= 12:
            break
    return found


def score(v, want_dur):
    s = 0.0
    if v['topic']:
        s += 4
    t = v['title'].lower()
    if any(w in t for w in BAD_WORDS):
        s -= 3
    if 'official audio' in t or 'áudio oficial' in t:
        s += 1
    if want_dur and v['duration'] is not None:
        diff = abs(v['duration'] - want_dur)
        s += 3 if diff <= 2 else 1.5 if diff <= 4 else 0 if diff <= 10 else -2
    return s


def search_youtube(fetch_html, query, want_dur=None):
    """Procura a gravação oficial (canal Topic) com a mesma duração da letra.
    Faz uma segunda busca direcionada ao canal Topic se a primeira não achar."""
    results = parse_results(fetch_html(query))
    def best_topic(rs):
        return [v for v in rs if v['topic'] and (not want_dur or v['duration'] is None
                or abs(v['duration'] - want_dur) <= 4)]
    if not best_topic(results):
        base = re.sub(r'\s+audio$', '', query.strip(), flags=re.I)
        try:
            extra = parse_results(fetch_html(base + ' topic'))
            seen = {v['videoId'] for v in results}
            results += [v for v in extra if v['videoId'] not in seen]
        except Exception:
            pass
    if not results:
        return None, []
    ranked = sorted(results, key=lambda v: -score(v, want_dur))
    return ranked[0]['videoId'], results


def _fetch_html(query):
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    req = urllib.request.Request(url, headers=YT_UA)
    return urllib.request.urlopen(req, timeout=4.5).read().decode('utf-8')


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        query = params.get('q', [''])[0]
        try:
            want = float(params.get('dur', ['0'])[0]) or None
        except ValueError:
            want = None
        try:
            video_id, found = search_youtube(_fetch_html, query, want)
            self._json({'videoId': video_id, 'results': found})
        except Exception as e:
            self._json({'videoId': None, 'error': str(e)}, status=502)

    def _json(self, obj, status=200):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)
