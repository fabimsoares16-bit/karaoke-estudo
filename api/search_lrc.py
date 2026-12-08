# Função serverless da Vercel: /api/search_lrc?q=...
# Proxy para o lrclib (contorna o CORS).
#  - ?q=...                          -> busca livre (/api/search)
#  - ?track_name=&artist_name=&album_name=&duration=
#                                    -> consulta exata (/api/get): devolve a letra
#    cadastrada para ESSA gravação (álbum + duração), com os tempos certos.
from http.server import BaseHTTPRequestHandler
import urllib.request
import urllib.parse
import urllib.error
import json

UA = {'User-Agent': 'KaraokeEstudo/1.0 (https://github.com/fabio/karaoke)'}
EXACT_KEYS = ('track_name', 'artist_name', 'album_name', 'duration')


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if 'track_name' in params:
            q = {k: params[k][0] for k in EXACT_KEYS if params.get(k, [''])[0]}
            url = "https://lrclib.net/api/get?" + urllib.parse.urlencode(q)
        else:
            query = params.get('q', [''])[0]
            url = "https://lrclib.net/api/search?q=" + urllib.parse.quote(query)
        try:
            data = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=9).read()
            self._send(200, data)
        except urllib.error.HTTPError as e:
            # 404 = o lrclib não tem essa gravação exata; o app cai na busca livre
            self._send(e.code, json.dumps({'error': 'HTTP %d' % e.code}).encode('utf-8'))
        except Exception as e:
            self._send(502, json.dumps({'error': str(e)}).encode('utf-8'))

    def _send(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)
