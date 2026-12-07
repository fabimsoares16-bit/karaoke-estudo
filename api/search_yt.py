# Função serverless da Vercel: /api/search_yt?q=...
# Descobre o vídeo do YouTube para a busca. Com &dur=segundos, prefere o vídeo
# com a mesma duração da letra sincronizada (evita versões com intro cortada).
from http.server import BaseHTTPRequestHandler
import urllib.request
import urllib.parse
import re
import json


def _secs(txt):
    parts = [int(p) for p in txt.split(':')]
    total = 0
    for p in parts:
        total = total * 60 + p
    return total


def pick_video(html, want_dur=None):
    """Lê os resultados da busca do YouTube (id + duração) e escolhe o vídeo
    cuja duração bate com a da letra sincronizada. Vídeos com intro cortada,
    clipes com cenas extras etc. deixam a letra fora de tempo."""
    found = []
    starts = [m.start() for m in re.finditer(r'"videoRenderer":\{"videoId":"', html)]
    for i, pos in enumerate(starts):
        seg = html[pos:starts[i + 1] if i + 1 < len(starts) else pos + 6000]
        vid = re.search(r'"videoId":"([^"]{11})"', seg)
        length = re.search(r'"lengthText":\{.*?"simpleText":"(\d+(?::\d+){1,2})"', seg)
        if vid:
            found.append({'videoId': vid.group(1),
                          'duration': _secs(length.group(1)) if length else None})
        if len(found) >= 10:
            break
    if not found:
        m = re.search(r'"videoId":"([^"]{11})"', html)
        return (m.group(1) if m else None), []
    if want_dur:
        close = [v for v in found if v['duration'] is not None
                 and abs(v['duration'] - want_dur) <= 3]
        if close:
            return close[0]['videoId'], found
    return found[0]['videoId'], found


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        qs = urllib.parse.urlparse(self.path).query
        params = urllib.parse.parse_qs(qs)
        query = params.get('q', [''])[0]
        try:
            want = float(params.get('dur', ['0'])[0]) or None
        except ValueError:
            want = None
        try:
            url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
            req = urllib.request.Request(
                url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
            html = urllib.request.urlopen(req, timeout=9).read().decode('utf-8')
            video_id, found = pick_video(html, want)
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
