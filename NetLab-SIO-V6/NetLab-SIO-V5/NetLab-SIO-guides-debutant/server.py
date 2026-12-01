"""NetLab SIO: local-only teaching server, Python standard library."""
import argparse
import concurrent.futures
import ipaddress
import json
import os
import re
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import assistant

BASE = Path(os.path.abspath(__file__)).parent
# RFC 1918 + espace partagé RFC 6598 (100.64.0.0/10 : CGNAT, Tailscale, labos) : jamais routé sur Internet.
PRIVATE = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '100.64.0.0/10'))
PRIVATE_TXT = '10.x, 172.16-31.x, 192.168.x ou 100.64-127.x'
PORTS = {22: 'SSH', 53: 'DNS/TCP', 80: 'HTTP', 443: 'HTTPS', 445: 'SMB', 3389: 'RDP'}
STATIC = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/assistant.js': ('assistant.js', 'text/javascript; charset=utf-8'), '/assistant.css': ('assistant.css', 'text/css; charset=utf-8'), '/assistant-request.css': ('assistant-request.css', 'text/css; charset=utf-8'), '/core.js': ('core.js', 'text/javascript; charset=utf-8'), '/templates.js': ('templates.js', 'text/javascript; charset=utf-8'),'/style.css': ('style.css', 'text/css; charset=utf-8')}


def validate_network(value):
    if not isinstance(value, str):
        raise ValueError('Saisir un réseau IPv4 au format CIDR, par exemple 192.168.10.0/24.')
    try:
        net = ipaddress.ip_network(value.strip(), strict=True)
    except ValueError:
        raise ValueError('Réseau invalide : utiliser son adresse réseau et son préfixe, ex. 192.168.10.0/24.')
    if net.version != 4 or net.prefixlen < 24 or net.prefixlen > 30 or not any(net.subnet_of(n) for n in PRIVATE):
        raise ValueError(f'Choisir un réseau privé ({PRIVATE_TXT}), de /24 à /30 (254 hôtes maximum).')
    return net


MAX_NETWORKS = 8


def validate_networks(value):
    """Un ou plusieurs réseaux (liste, ou texte séparé par virgules/espaces) : 8 maximum, sans chevauchement."""
    if isinstance(value, str):
        value = [v for v in re.split(r'[\s,;]+', value) if v]
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise ValueError('Saisir au moins un réseau, par exemple 192.168.10.0/24.')
    nets = []
    for v in value:
        net = validate_network(v)
        if net not in nets:
            nets.append(net)
    if len(nets) > MAX_NETWORKS:
        raise ValueError(f'{MAX_NETWORKS} réseaux maximum par inventaire.')
    for i, a in enumerate(nets):
        for b in nets[i + 1:]:
            if a.overlaps(b):
                raise ValueError(f'Réseaux qui se chevauchent : {a} et {b}.')
    return sorted(nets, key=lambda n: int(n.network_address))


def validate_discovery(value):
    """Plage à explorer pour trouver les sous-réseaux /24 actifs : privée, de /16 à /23."""
    if not isinstance(value, str):
        raise ValueError('Saisir une plage, par exemple 192.168.0.0/16.')
    try:
        net = ipaddress.ip_network(value.strip(), strict=True)
    except ValueError:
        raise ValueError('Plage invalide : utiliser son adresse réseau, ex. 192.168.0.0/16 ou 10.10.0.0/20.')
    if net.version != 4 or not 16 <= net.prefixlen <= 23 or not any(net.subnet_of(n) for n in PRIVATE):
        raise ValueError(f'Découverte : plage privée ({PRIVATE_TXT}) de /16 à /23 (256 sous-réseaux /24 maximum).')
    return net


# Extrait de préfixes MAC (OUI IEEE) -> constructeur. Indicatif : une carte réseau peut être remplacée ou virtualisée.
OUI = {
    '00:00:0C': 'Cisco', '00:1B:54': 'Cisco', '00:1E:13': 'Cisco', '00:26:0B': 'Cisco', '58:AC:78': 'Cisco',
    '70:10:5C': 'Cisco', 'F8:72:EA': 'Cisco', '00:0F:23': 'Cisco', '00:50:56': 'VMware', '00:0C:29': 'VMware',
    '00:05:69': 'VMware', '08:00:27': 'VirtualBox', '00:15:5D': 'Hyper-V', '52:54:00': 'QEMU/KVM (Proxmox)',
    'BC:24:11': 'Proxmox', 'B8:27:EB': 'Raspberry Pi', 'DC:A6:32': 'Raspberry Pi', 'E4:5F:01': 'Raspberry Pi',
    '00:14:22': 'Dell', 'F8:BC:12': 'Dell', '18:66:DA': 'Dell', '00:1A:A0': 'Dell', '00:1F:29': 'HP',
    '3C:D9:2B': 'HP', '9C:8E:99': 'HP', '00:17:A4': 'HP', '3C:52:82': 'HP', '50:C7:BF': 'TP-Link',
    'F4:F2:6D': 'TP-Link', '00:14:6C': 'Netgear', '24:A4:3C': 'Ubiquiti', 'FC:EC:DA': 'Ubiquiti',
    '00:E0:4C': 'Realtek', '00:1C:42': 'Parallels', '00:11:32': 'Synology', '00:08:9B': 'QNAP',
}
ARP_LINE = re.compile(r'(\d{1,3}(?:\.\d{1,3}){3})[^\n]*?\b([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})\b')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def ping_ok(returncode, output):
    """Sous Windows, « Impossible de joindre l'hôte » (réponse de la passerelle) renvoie aussi 0 :
    seule une ligne contenant TTL= prouve une réponse de la cible."""
    if os.name == 'nt':
        return returncode == 0 and b'TTL=' in output.upper()
    return returncode == 0


def parse_arp(text):
    """Table ARP (Windows « arp -a » ou Linux « ip neigh ») -> {ip: MAC normalisée}."""
    table = {}
    for line in text.splitlines():
        # Linux : ignorer les entrées périmées ou en échec (pas une preuve de présence actuelle)
        if re.search(r'\b(STALE|FAILED|INCOMPLETE)\b', line):
            continue
        m = ARP_LINE.search(line)
        if not m:
            continue
        mac = m.group(2).upper().replace('-', ':')
        if mac in ('FF:FF:FF:FF:FF:FF', '00:00:00:00:00:00') or mac.startswith('01:00:5E') or int(mac[:2], 16) & 1:
            continue
        table[m.group(1)] = mac
    return table


def read_arp():
    cmd = ['arp', '-a'] if os.name == 'nt' else ['ip', 'neigh', 'show']
    try:
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, creationflags=NO_WINDOW).stdout
        return parse_arp(out.decode('utf-8', 'ignore'))
    except (OSError, subprocess.TimeoutExpired):
        return {}


def reverse_name(ip):
    try:
        name = socket.gethostbyaddr(ip)[0]
        return name if name != ip else ''
    except (OSError, UnicodeError):
        return ''


def local_ipv4():
    """IP locale de la route par défaut (aucun paquet émis : UDP connect ne fait que choisir la route)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('10.255.255.255', 1))
        return s.getsockname()[0]
    except OSError:
        return ''
    finally:
        s.close()


def icmp(ip):
    """Un ping (liste d'arguments, jamais de shell). Renvoie (a_répondu, erreurs)."""
    flags = ['-n', '1', '-w', '650'] if os.name == 'nt' else ['-c', '1', '-W', '1']
    try:
        result = subprocess.run(['ping', *flags, ip], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=2, creationflags=NO_WINDOW)
        return ping_ok(result.returncode, result.stdout or b''), []
    except (OSError, subprocess.TimeoutExpired):
        return False, ['ICMP indisponible ou délai dépassé']


def probe(ip, cancel):
    """ICMP and bounded TCP only. Never interpolate input into a shell."""
    if cancel.is_set():
        return None
    responded, errors = icmp(ip)
    opened = []
    for port in PORTS:
        if cancel.is_set():
            break
        try:
            with socket.create_connection((ip, port), timeout=0.25):
                opened.append(port)
        except OSError:
            pass
    if not responded and not opened:
        return None
    return host_record(ip, responded, opened, errors)


def host_record(ip, icmp, opened, notes):
    return {'ip': ip, 'name': '' if os.environ.get('NETLAB_NO_DNS') else reverse_name(ip), 'icmp': icmp,
            'ports': opened, 'services': [PORTS[p] for p in opened], 'mac': '', 'vendor': '',
            'kind': 'unknown', 'source': 'scan', 'notes': notes}


class Scanner:
    def __init__(self):
        self.lock = threading.Lock()
        self.cancel_event = threading.Event()
        self.state = {'status': 'idle', 'mode': 'scan', 'hosts': [], 'subnets': [], 'networks': [],
                      'done': 0, 'total': 0, 'network': '', 'error': ''}

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.state))

    def _begin(self, consent, state):
        if consent is not True:
            raise ValueError('Confirmer que vous êtes autorisé à inventorier ce réseau.')
        with self.lock:
            if self.state['status'] in ('running', 'cancelling'):
                raise ValueError('Un inventaire est déjà en cours.')
            self.cancel_event = threading.Event()
            self.state = {'status': 'running', 'hosts': [], 'subnets': [], 'done': 0, 'error': '',
                          'started': time.time(), **state}
            return self.cancel_event

    def start(self, networks, consent):
        nets = validate_networks(networks)
        cancel = self._begin(consent, {'mode': 'scan', 'networks': [str(n) for n in nets],
                                       'network': ', '.join(str(n) for n in nets),
                                       'total': sum(n.num_addresses - 2 for n in nets)})
        threading.Thread(target=self._run, args=(nets, cancel), daemon=True).start()
        return self.snapshot()

    def discover(self, cidr, consent):
        """Cherche les sous-réseaux /24 actifs (un VLAN = en général un sous-réseau) en pingant
        leurs passerelles probables (.1 et .254). Ne prouve pas l'absence d'un réseau qui ne répond pas."""
        base = validate_discovery(cidr)
        subs = list(base.subnets(new_prefix=24))
        cancel = self._begin(consent, {'mode': 'discover', 'networks': [], 'network': str(base),
                                       'total': len(subs) * 2})
        threading.Thread(target=self._discover, args=(subs, cancel), daemon=True).start()
        return self.snapshot()

    def _discover(self, subs, cancel):
        def check(sub, ip):
            if cancel.is_set():
                return sub, ip, False
            return sub, ip, icmp(ip)[0]
        try:
            found = {}
            with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
                futures = [pool.submit(check, s, str(s.network_address + k)) for s in subs for k in (1, 254)]
                for future in concurrent.futures.as_completed(futures):
                    sub, ip, ok = future.result()
                    with self.lock:
                        self.state['done'] += 1
                        if ok:
                            found.setdefault(sub, []).append(ip)
                            self.state['subnets'] = [{'network': str(s), 'gateways': sorted(g, key=lambda x: int(ipaddress.ip_address(x)))}
                                                     for s, g in sorted(found.items(), key=lambda kv: int(kv[0].network_address))]
            with self.lock:
                self.state['status'] = 'cancelled' if cancel.is_set() else 'completed'
                self.state['finished'] = time.time()
        except Exception:
            with self.lock:
                self.state['status'] = 'error'
                self.state['error'] = 'Découverte interrompue par une erreur locale.'

    def cancel(self):
        with self.lock:
            if self.state['status'] == 'running':
                self.state['status'] = 'cancelling'
                self.cancel_event.set()
        return self.snapshot()

    def _run(self, nets, cancel):
        def job(ip, net):
            h = probe(str(ip), cancel)
            if h:
                h['network'] = str(net)
            return h
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=16 if len(nets) == 1 else 32) as pool:
                futures = [pool.submit(job, ip, n) for n in nets for ip in n.hosts()]
                for future in concurrent.futures.as_completed(futures):
                    host = future.result()
                    with self.lock:
                        self.state['done'] += 1
                        if host:
                            self.state['hosts'].append(host)
                        self.state['hosts'].sort(key=lambda h: int(ipaddress.ip_address(h['ip'])))
            # Les pings ont rempli le cache ARP : on y lit les MAC, et les machines dont le pare-feu
            # bloque ICMP mais qui ont répondu à la requête ARP (même réseau local uniquement).
            if not cancel.is_set():
                arp = read_arp()
                with self.lock:
                    known = {h['ip'] for h in self.state['hosts']}
                # La table ARP ne contient que les réseaux directement connectés : rien pour les VLAN distants.
                extra = []
                for ip in arp:
                    a = ipaddress.ip_address(ip)
                    for n in nets:
                        if ip not in known and a in n and a not in (n.network_address, n.broadcast_address):
                            extra.append((ip, n))
                extra_hosts = []
                for ip, n in extra[:254]:
                    if cancel.is_set():
                        break
                    h = host_record(ip, False, [], ['Vu dans le cache ARP sans répondre au ping (pare-feu possible)'])
                    h['network'] = str(n)
                    extra_hosts.append(h)
                with self.lock:
                    for h in extra_hosts:
                        h['source'] = 'arp'
                    self.state['hosts'].extend(extra_hosts)
                    for h in self.state['hosts']:
                        h['mac'] = arp.get(h['ip'], '')
                        h['vendor'] = OUI.get(h['mac'][:8], '') if h['mac'] else ''
                    self.state['hosts'].sort(key=lambda h: int(ipaddress.ip_address(h['ip'])))
            with self.lock:
                self.state['status'] = 'cancelled' if cancel.is_set() else 'completed'
                self.state['finished'] = time.time()
        except Exception:
            with self.lock:
                self.state['status'] = 'error'
                self.state['error'] = 'Inventaire interrompu par une erreur locale.'


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # Sous Windows, SO_REUSEADDR laisse une 2e instance prendre le même port : on exige un usage exclusif.
    allow_reuse_address = os.name != 'nt'

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, handler, lan=False, allow_scan=True):
        super().__init__(address, handler)
        self.token = secrets.token_urlsafe(32)
        self.scanner = Scanner()
        self.origin = f'http://127.0.0.1:{self.server_port}'
        self.lan = lan
        # En mode réseau, le scanner partirait du PC hôte à la demande de n'importe quel élève : désactivé par défaut.
        self.allow_scan = allow_scan
        self.primary, self.cards = network_info()
        names = {'127.0.0.1', 'localhost'}
        if lan:
            names |= lan_names(self.cards)
        self.allowed_hosts = {f'{n.lower()}:{self.server_port}' for n in names}
        self.share_url = f"http://{self.primary['ip']}:{self.server_port}/" if lan and self.primary else ''


VIRTUAL_RX = re.compile(r'virtualbox|vmware|hyper-v|vethernet|virtual|tap|wsl|docker|vbox|virbr|veth|bluetooth|loopback', re.I)


def is_private(ip):
    try:
        return any(ipaddress.ip_address(ip) in n for n in PRIVATE)
    except ValueError:
        return False


def interface_ips():
    """Cartes réseau de ce PC : [{'ip', 'prefix', 'name', 'virtual'}] (adresses privées uniquement)."""
    try:
        if os.name == 'nt':
            ps = ("Get-NetIPAddress -AddressFamily IPv4 | ForEach-Object { "
                  "$a = Get-NetAdapter -InterfaceIndex $_.InterfaceIndex -ErrorAction SilentlyContinue; "
                  "'{0}|{1}|{2} ({3})' -f $_.IPAddress, $_.PrefixLength, $_.InterfaceAlias, $a.InterfaceDescription }")
            cmd = ['powershell', '-NoProfile', '-NonInteractive', '-Command', ps]
        else:
            cmd = ['ip', '-o', '-4', 'addr', 'show']
        out = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15,
                             creationflags=NO_WINDOW).stdout.decode('utf-8', 'ignore')
    except (OSError, subprocess.TimeoutExpired):
        return []
    result = []
    for line in out.splitlines():
        if os.name == 'nt':
            parts = line.strip().split('|', 2)
            if len(parts) != 3 or not parts[1].isdigit():
                continue
            ip, prefix, name = parts[0], int(parts[1]), parts[2]
        else:
            m = re.search(r'^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)', line)
            if not m:
                continue
            name, ip, prefix = m.group(1), m.group(2), int(m.group(3))
        if is_private(ip):
            result.append({'ip': ip, 'prefix': prefix, 'name': name, 'virtual': bool(VIRTUAL_RX.search(name))})
    return result


def network_info():
    """Choisit l'adresse à donner aux élèves : carte physique, de préférence celle de la route par défaut."""
    cards = interface_ips()
    default = local_ipv4()
    if default and is_private(default) and default not in {c['ip'] for c in cards}:
        cards.append({'ip': default, 'prefix': 24, 'name': 'route par défaut', 'virtual': False})
    real = [c for c in cards if not c['virtual']]
    primary = next((c for c in real if c['ip'] == default), None) or (real[0] if real else None) \
        or next((c for c in cards if c['ip'] == default), None) or (cards[0] if cards else None)
    return primary, cards


def suggest_network(card):
    """Réseau à proposer au scanner : le vrai masque s'il est entre /24 et /30, sinon le /24 de la carte."""
    if not card:
        return ''
    prefix = card['prefix'] if 24 <= card['prefix'] <= 30 else 24
    return str(ipaddress.ip_network(f"{card['ip']}/{prefix}", strict=False))


def lan_names(cards=None):
    """Adresses IPv4 privées et nom de ce PC, sous lesquels les élèves peuvent joindre l'appli."""
    names = set()
    host = socket.gethostname()
    if host:
        names.add(host)
        fqdn = socket.getfqdn()
        if fqdn and '.' in fqdn and not fqdn.endswith('.arpa'):
            names.add(fqdn)
    candidates = {local_ipv4()} | {c['ip'] for c in (cards or [])}
    try:
        candidates |= {i[4][0] for i in socket.getaddrinfo(host, None, socket.AF_INET)}
    except OSError:
        pass
    names |= {ip for ip in candidates if ip and is_private(ip)}
    return names


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, status, body, content_type='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return (self.headers.get('Host') or '').lower() in self.server.allowed_hosts

    def same_origin(self):
        return self.headers.get('Origin', '').lower() == 'http://' + (self.headers.get('Host') or '').lower()

    def do_GET(self):
        if not self.valid_host():
            return self.send_body(403, {'error': 'Hôte refusé.'})
        if self.path == '/api/status':
            if not secrets.compare_digest(self.headers.get('X-NetLab-Token', ''), self.server.token):
                return self.send_body(403, {'error': 'Session invalide. Recharger la page.'})
            return self.send_body(200, self.server.scanner.snapshot())
        if self.path == '/api/local':
            if not secrets.compare_digest(self.headers.get('X-NetLab-Token', ''), self.server.token):
                return self.send_body(403, {'error': 'Session invalide. Recharger la page.'})
            p = self.server.primary
            return self.send_body(200, {'ip': p['ip'] if p else '', 'prefix': p['prefix'] if p else None,
                                        'card': p['name'] if p else '', 'suggestion': suggest_network(p),
                                        'share_url': self.server.share_url,
                                        'cards': [{k: c[k] for k in ('ip', 'prefix', 'name', 'virtual')} for c in self.server.cards]})
        if self.path not in STATIC:
            return self.send_body(404, {'error': 'Introuvable.'})
        name, mime = STATIC[self.path]
        body = (BASE / 'static' / name).read_bytes()
        if name == 'index.html':
            body = body.replace(b'__TOKEN__', self.server.token.encode('ascii'))
        self.send_body(200, body, mime)

    def do_POST(self):
        if not self.valid_host() or not self.same_origin():
            return self.send_body(403, {'error': 'Origine refusée.'})
        if not secrets.compare_digest(self.headers.get('X-NetLab-Token', ''), self.server.token):
            return self.send_body(403, {'error': 'Session invalide. Recharger la page.'})
        if self.path in ('/api/scan', '/api/discover') and not self.server.allow_scan:
            return self.send_body(403, {'error': 'Scanner désactivé en mode réseau. L’enseignant peut l’activer avec --allow-scan, ou utiliser la démonstration.'})
        if self.path in ('/api/analyze', '/api/package'):
            content_type = self.headers.get('Content-Type', '')
            if not content_type.lower().startswith('multipart/form-data;'):
                return self.send_body(400, {'error': 'Utiliser le formulaire de dépôt de fichiers.'})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 < size <= assistant.MAX_UPLOAD_BYTES + 65536:
                    raise ValueError('Dépôt limité à 24 Mo.')
                self.connection.settimeout(15)
                body = self.rfile.read(size)
                if len(body) != size:
                    raise ValueError('Dépôt incomplet.')
                files, instruction = assistant.parse_multipart(content_type, body)
                if self.path == '/api/analyze':
                    return self.send_body(200, assistant.analyze_upload(files, instruction))
                _, bundle = assistant.make_package(files, instruction)
                return self.send_body(200, bundle, 'application/zip')
            except ValueError as e:
                return self.send_body(400, {'error': str(e)})
            except TimeoutError:
                return self.send_body(408, {'error': 'Dépôt trop lent.'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096 or self.headers.get('Content-Type') != 'application/json':
                raise ValueError('Requête invalide.')
            self.connection.settimeout(5)
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError('Objet JSON attendu.')
        except (ValueError, UnicodeError):
            return self.send_body(400, {'error': 'Requête invalide.'})
        except TimeoutError:
            return self.send_body(408, {'error': 'Requête trop lente.'})
        try:
            # Les ValueError ci-dessous viennent de nos validations : leur message est sûr et utile.
            if self.path == '/api/scan':
                nets = payload.get('networks', payload.get('network'))
                return self.send_body(202, self.server.scanner.start(nets, payload.get('consent')))
            if self.path == '/api/discover':
                return self.send_body(202, self.server.scanner.discover(payload.get('range'), payload.get('consent')))
            if self.path == '/api/cancel':
                return self.send_body(200, self.server.scanner.cancel())
            return self.send_body(404, {'error': 'Introuvable.'})
        except ValueError as e:
            return self.send_body(400, {'error': str(e)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--lan', action='store_true',
                        help='Rendre l’appli accessible aux autres PC du réseau privé (scanner désactivé)')
    parser.add_argument('--allow-scan', action='store_true',
                        help='Avec --lan : autoriser le scanner (il s’exécute depuis CE PC, pour tous les utilisateurs)')
    args = parser.parse_args()
    try:
        server = LocalServer(('0.0.0.0' if args.lan else '127.0.0.1', args.port), Handler,
                             lan=args.lan, allow_scan=(not args.lan) or args.allow_scan)
    except OSError as e:
        if getattr(e, 'winerror', None) in (10013, 10048) or e.errno in (98, 48):
            print(f'Impossible de démarrer : le port {args.port} est déjà utilisé, sans doute par une autre fenêtre NetLab encore ouverte.')
            print('Fermez cette fenêtre (Ctrl+C ou croix) puis relancez, ou choisissez un autre port : --port 8766')
        else:
            print(f'Impossible de démarrer : {e}')
        raise SystemExit(1)
    print(f'NetLab SIO prêt : {server.origin}', flush=True)
    if args.lan:
        print('', flush=True)
        if server.share_url:
            print(f'>>> ADRESSE À DONNER AUX ÉLÈVES : {server.share_url}', flush=True)
            print(f"    (carte : {server.primary['name']})", flush=True)
        else:
            print('>>> Aucune carte réseau privée trouvée : vérifier le câble / le Wi-Fi (ipconfig).', flush=True)
        others = [c for c in server.cards if not server.primary or c['ip'] != server.primary['ip']]
        if others:
            print('    Autres adresses de ce PC (cartes virtuelles, etc. : à ne pas donner) :', flush=True)
            for c in others:
                print(f"      {c['ip']:<16} {c['name']}{'  [virtuelle]' if c['virtual'] else ''}", flush=True)
        print('', flush=True)
        print('Scanner : ' + ('ACTIVÉ pour tous (--allow-scan)' if server.allow_scan else 'désactivé (démonstration seulement)'), flush=True)
        print('Si Windows demande l’accès au réseau pour Python : cocher « Réseaux privés » uniquement.', flush=True)
    print('Gardez cette fenêtre ouverte. Ctrl+C pour arrêter. Aucun scan au démarrage.', flush=True)
    if not args.no_browser:
        webbrowser.open(server.origin)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.scanner.cancel()
        server.server_close()


if __name__ == '__main__':
    main()
