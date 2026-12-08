import http.server
import socketserver
import urllib.request
import urllib.parse
import urllib.error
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


PORT = 8000
FETCH_TIMEOUT = 10  # segundos por tentativa
RETRIES = 1


def fetch(url, headers, retries=RETRIES):
    """Baixa uma URL com timeout e algumas tentativas (lrclib/youtube podem
    responder 502 ou travar intermitentemente)."""
    last_err = None
    for _ in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            return urllib.request.urlopen(req, timeout=FETCH_TIMEOUT).read()
        except Exception as e:
            last_err = e
    raise last_err


def _ovh_candidates(query):
    """Gera pares (artista, titulo) plausiveis a partir da busca livre.
    Testa os dois sentidos porque nao sabemos qual palavra e o artista."""
    words = query.split()
    pairs = []
    if len(words) < 2:
        return pairs
    for i in range(1, len(words)):
        a = ' '.join(words[:i])
        b = ' '.join(words[i:])
        pairs.append((a, b))  # primeiro = artista
        pairs.append((b, a))  # invertido = titulo
    seen, out = set(), []
    for p in pairs:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out[:8]  # limita tentativas para nao demorar


def lyrics_ovh(query):
    """Fallback quando o lrclib esta fora: busca letra simples no lyrics.ovh
    e devolve um item no mesmo formato do lrclib (sem sincronia)."""
    for artist, title in _ovh_candidates(query):
        url = ('https://api.lyrics.ovh/v1/'
               + urllib.parse.quote(artist) + '/' + urllib.parse.quote(title))
        try:
            data = fetch(url, {'User-Agent': 'Mozilla/5.0'}, retries=0)
            parsed = json.loads(data)
            lyrics = (parsed.get('lyrics') or '').strip()
            if not lyrics:
                continue
            lines = [l for l in lyrics.splitlines() if l.strip()]
            return {
                'id': abs(hash(artist + '|' + title)) % 1000000000,
                'trackName': title.title(),
                'artistName': artist.title(),
                'albumName': '',
                'duration': max(round(len(lines) * 3.2), 60),
                'syncedLyrics': None,
                'plainLyrics': lyrics,
            }
        except Exception:
            continue
    return None


class KaraServer(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        # Evita que o navegador sirva um index.html/JS antigo em cache.
        self.send_header('Cache-Control', 'no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        super().end_headers()

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith('/api/search_yt?q='):
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            query = params.get('q', [''])[0]
            try:
                want = float(params.get('dur', ['0'])[0]) or None
            except ValueError:
                want = None
            try:
                video_id, found = search_youtube(
                    lambda q: fetch("https://www.youtube.com/results?search_query="
                                    + urllib.parse.quote(q), YT_UA).decode('utf-8'),
                    query, want)
                self._send_json({'videoId': video_id, 'results': found})
            except Exception as e:
                self._send_json({'videoId': None, 'error': str(e)}, status=502)
            return

        if self.path.startswith('/api/search_lrc?') and 'track_name=' in self.path:
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            q = {k: params[k][0] for k in ('track_name', 'artist_name', 'album_name', 'duration')
                 if params.get(k, [''])[0]}
            try:
                data = fetch("https://lrclib.net/api/get?" + urllib.parse.urlencode(q),
                             {'User-Agent': 'KaraokeEstudo/1.0 (https://github.com/fabio/karaoke)'},
                             retries=0)
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(data)
            except urllib.error.HTTPError as e:
                self._send_json({'error': 'HTTP %d' % e.code}, status=e.code)
            except Exception as e:
                self._send_json({'error': str(e)}, status=502)
            return

        if self.path.startswith('/api/search_lrc?q='):
            query = urllib.parse.unquote(self.path.split('q=')[1])
            url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(query)
            try:
                data = fetch(url, {'User-Agent': 'KaraokeEstudo/1.0 (https://github.com/fabio/karaoke)'})
                self.send_response(200)
                self.send_header('Content-type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(data)
            except Exception as e:
                self._send_json({'error': str(e)}, status=502)
            return

        if self.path.startswith('/api/lyrics_fallback?q='):
            query = urllib.parse.unquote(self.path.split('q=', 1)[1])
            try:
                item = lyrics_ovh(query)
                self._send_json([item] if item else [])
            except Exception as e:
                self._send_json({'error': str(e)}, status=502)
            return

        if self.path.startswith('/api/translate?q='):
            text = urllib.parse.unquote(self.path.split('q=', 1)[1])
            url = ('https://translate.googleapis.com/translate_a/single'
                   '?client=gtx&sl=en&tl=pt-br&dt=t&q=' + urllib.parse.quote(text))
            try:
                data = json.loads(fetch(url, {'User-Agent': 'Mozilla/5.0'}))
                out = ''.join(s[0] for s in (data[0] or []) if s and s[0])
                self._send_json({'text': out})
            except Exception as e:
                self._send_json({'error': str(e)}, status=502)
            return

        # Serve arquivos normais (index.html, etc)
        return super().do_GET()


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


with ThreadingServer(("", PORT), KaraServer) as httpd:
    print(f"Servidor Karaokê rodando em http://localhost:{PORT}")
    print("O app agora busca o áudio automaticamente no YouTube!")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
