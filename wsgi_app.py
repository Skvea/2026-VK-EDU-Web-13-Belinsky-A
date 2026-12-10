from html import escape
from pathlib import Path
from urllib.parse import parse_qs

STATIC_SAMPLE = Path(__file__).resolve().parent / 'core' / 'static' / 'sample.html'
PAD_TEXT = (
    'Lorem ipsum dolor sit amet, consectetur adipiscing elit. '
    'Sed do eiusmod tempor incididunt ut labore et dolore magna aliqua. '
) * 35


def application(environ, start_response):
    if environ.get('PATH_INFO') == '/sample.html' and STATIC_SAMPLE.exists():
        data = STATIC_SAMPLE.read_bytes()
        start_response('200 OK', [
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Content-Length', str(len(data))),
        ])
        return [data]

    get_params = parse_qs(environ.get('QUERY_STRING', ''), keep_blank_values=True)

    try:
        content_length = int(environ.get('CONTENT_LENGTH') or 0)
    except ValueError:
        content_length = 0

    body = environ['wsgi.input'].read(content_length) if content_length > 0 else b''
    post_params = parse_qs(body.decode('utf-8', errors='replace'), keep_blank_values=True)

    lines = [
        '<!DOCTYPE html>',
        '<html lang="en"><head><meta charset="utf-8"><title>WSGI Params</title></head><body>',
        f'<h1>Method: {escape(environ.get("REQUEST_METHOD", "GET"))}</h1>',
        '<h2>GET parameters</h2><ul>',
    ]
    if get_params:
        for key, values in get_params.items():
            lines.append(f'<li><b>{escape(key)}</b>: {escape(", ".join(values))}</li>')
    else:
        lines.append('<li>None</li>')

    lines.append('</ul><h2>POST parameters</h2><ul>')
    if post_params:
        for key, values in post_params.items():
            lines.append(f'<li><b>{escape(key)}</b>: {escape(", ".join(values))}</li>')
    else:
        lines.append('<li>None</li>')

    lines.append(f'</ul><!-- {PAD_TEXT} --></body></html>')
    response_body = '\n'.join(lines).encode('utf-8')

    start_response('200 OK', [
        ('Content-Type', 'text/html; charset=utf-8'),
        ('Content-Length', str(len(response_body))),
    ])
    return [response_body]
