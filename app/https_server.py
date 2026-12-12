"""
Optional HTTPS listener (default port 5443) next to the plain HTTP one (5000).

Browsers only allow microphone access on secure pages, so a phone or PC can
record with its own microphone in Voice Studio only when TRUMPA is opened over
https://. The device stays offline, so the certificate is self-signed and made
on the device itself with openssl; phones show a one-time "not private"
warning that is accepted with Advanced -> Proceed.

The certificate and key live in database/tls/ (never committed). Delete that
folder to make a new certificate on the next start.
"""
import ipaddress
import logging
import os
import subprocess
import threading

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TLS_DIR = os.path.join(BASE_DIR, 'database', 'tls')
CERT_FILE = os.path.join(TLS_DIR, 'trumpa-cert.pem')
KEY_FILE = os.path.join(TLS_DIR, 'trumpa-key.pem')
DEFAULT_HTTPS_PORT = 5443


def https_port_from_env():
    """HTTPS_PORT from the environment; 0 turns HTTPS off."""
    raw = os.environ.get('HTTPS_PORT', str(DEFAULT_HTTPS_PORT)).strip()
    return int(raw) if raw.isdigit() else DEFAULT_HTTPS_PORT


def _subject_alt_names(ips):
    names = ['DNS:localhost', 'DNS:trumpa.local', 'IP:127.0.0.1']
    for ip in ips:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            continue
        entry = f'IP:{ip}'
        if entry not in names:
            names.append(entry)
    return ','.join(names)


def ensure_certificate(ips=(), cert_file=CERT_FILE, key_file=KEY_FILE):
    """Create a self-signed certificate (valid 10 years) unless one exists. Returns True when usable."""
    if os.path.exists(cert_file) and os.path.exists(key_file):
        return True
    os.makedirs(os.path.dirname(cert_file), exist_ok=True)
    cmd = [
        'openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-sha256',
        '-days', '3650', '-subj', '/CN=TRUMPA PA System',
        '-addext', f'subjectAltName={_subject_alt_names(ips)}',
        '-keyout', key_file, '-out', cert_file,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        logger.warning(f'HTTPS disabled: could not run openssl ({e}).')
        return False
    if res.returncode != 0 or not os.path.exists(cert_file):
        logger.warning(f'HTTPS disabled: openssl failed: {res.stderr.strip()[:300]}')
        return False
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    logger.info(f'Created self-signed HTTPS certificate in {os.path.dirname(cert_file)}')
    return True


def start_https_server(app, host='0.0.0.0', port=DEFAULT_HTTPS_PORT, threads=6):
    """Serve the app over HTTPS in a background thread. Returns the server, or None if HTTPS is unavailable."""
    if not port:
        return None
    try:
        from cheroot import wsgi
        from cheroot.ssl.builtin import BuiltinSSLAdapter
    except ImportError:
        logger.warning('HTTPS disabled: the cheroot package is not installed (pip install -r requirements.txt).')
        return None

    from app.network_info import get_access_urls
    ips = [a['ip'] for a in get_access_urls(port)]
    cert_file, key_file = CERT_FILE, KEY_FILE
    if not ensure_certificate(ips, cert_file, key_file):
        return None

    try:
        server = wsgi.Server((host, port), app, numthreads=threads, server_name='TRUMPA')
        server.ssl_adapter = BuiltinSSLAdapter(cert_file, key_file)
        server.prepare()          # binds the port now, so errors surface here
    except Exception as e:
        logger.warning(f'HTTPS disabled: could not listen on port {port} ({e}).')
        return None

    threading.Thread(target=server.serve, name='trumpa-https', daemon=True).start()
    logger.info(f'HTTPS listener started on https://{host}:{port} (for phone/PC microphones)')
    return server
