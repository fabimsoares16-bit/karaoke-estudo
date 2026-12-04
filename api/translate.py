# Função serverless da Vercel: /api/translate?q=...
# Proxy para o Google Translate (gtx). No celular a chamada direta do navegador
# para translate.googleapis.com costuma falhar (CORS, bloqueadores de rastreio,
# limite por IP da operadora), e a letra ficava "(clique para traduzir)".
from http.server import BaseHTTPRequestHandler
import urllib.request
import urllib.parse
import json


def _translate(text):
    url = ('https://translate.googleapis.com/translate_a/single'
           '?client=gtx&sl=en&tl=pt-br&dt=t&q=' + urllib.parse.quote(text))
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    data = json.loads(urllib.request.urlopen(req, timeout=8).read())
    return ''.join(s[0] for s in (data[0] or []) if s and s[0])


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        qs = urllib.parse.urlparse(self.path).query
        text = urllib.parse.parse_qs(qs).get('q', [''])[0]
        try:
            body = json.dumps({'text': _translate(text) if text else ''})
            status = 200
        except Exception as e:
            body = json.dumps({'error': str(e)})
            status = 502
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.end_headers()
        self.wfile.write(body.encode('utf-8'))
