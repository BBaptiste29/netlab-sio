"""Tests du serveur NetLab SIO (aucun scan réseau réel).

Lancer depuis le dossier NetLab-SIO :  python -m unittest discover -s tests -v
"""
import http.client
import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402


class ValidationTests(unittest.TestCase):
    def test_accepts_private_24_to_30(self):
        for net in ('192.168.10.0/24', '10.1.2.0/25', '172.16.5.4/30', '100.114.37.0/24'):
            self.assertEqual(str(server.validate_network(net)), net)

    def test_rejects_public_large_or_malformed(self):
        for bad in ('8.8.8.0/24', '100.128.0.0/24', '100.63.255.0/24', '192.168.0.0/16', '192.168.1.5/24', '10.0.0.0/31', 'abc', '', None,
                    '192.168.1.0/24; calc', '::1/128', '192.168.1.0/24 & calc'):
            with self.assertRaises(ValueError, msg=bad):
                server.validate_network(bad)


class MultiNetworkTests(unittest.TestCase):
    def test_validate_networks(self):
        nets = server.validate_networks('192.168.20.0/24, 192.168.10.0/24;192.168.10.0/24')
        self.assertEqual([str(n) for n in nets], ['192.168.10.0/24', '192.168.20.0/24'])  # trié, dédoublonné
        for bad in ('192.168.10.0/24,192.168.10.0/25', ','.join(f'10.0.{i}.0/24' for i in range(9)),
                    '192.168.10.0/24, 8.8.8.0/24', [], [1]):
            with self.assertRaises(ValueError, msg=bad):
                server.validate_networks(bad)

    def test_validate_discovery(self):
        self.assertEqual(str(server.validate_discovery('192.168.0.0/16')), '192.168.0.0/16')
        for bad in ('10.0.0.0/8', '192.168.1.0/24', '8.8.0.0/16', '192.168.1.0/16', None):
            with self.assertRaises(ValueError, msg=bad):
                server.validate_discovery(bad)

    def wait(self, sc):
        for _ in range(300):
            if sc.snapshot()['status'] not in ('running', 'cancelling'):
                break
            threading.Event().wait(0.02)
        return sc.snapshot()

    def test_discover_mocked(self):
        alive = {'10.20.10.1', '10.20.20.254', '10.20.20.1'}
        with mock.patch.object(server, 'icmp', side_effect=lambda ip: (ip in alive, [])):
            sc = server.Scanner()
            sc.discover('10.20.0.0/19', True)
            state = self.wait(sc)
        self.assertEqual(state['status'], 'completed')
        self.assertEqual(state['total'], 64)
        self.assertEqual(state['subnets'], [{'network': '10.20.10.0/24', 'gateways': ['10.20.10.1']},
                                            {'network': '10.20.20.0/24', 'gateways': ['10.20.20.1', '10.20.20.254']}])

    def test_multi_scan_tags_network(self):
        def fake_probe(ip, cancel):
            return server.host_record(ip, True, [], []) if ip.endswith('.1') else None
        os.environ['NETLAB_NO_DNS'] = '1'
        try:
            with mock.patch.object(server, 'probe', fake_probe), mock.patch.object(server, 'read_arp', return_value={}):
                sc = server.Scanner()
                sc.start(['192.168.10.0/29', '192.168.20.0/29'], True)
                state = self.wait(sc)
        finally:
            os.environ.pop('NETLAB_NO_DNS', None)
        self.assertEqual(state['networks'], ['192.168.10.0/29', '192.168.20.0/29'])
        self.assertEqual(state['total'], 12)
        self.assertEqual([(h['ip'], h['network']) for h in state['hosts']],
                         [('192.168.10.1', '192.168.10.0/29'), ('192.168.20.1', '192.168.20.0/29')])


class NetworkInfoTests(unittest.TestCase):
    CARDS = [{'ip': '192.168.56.1', 'prefix': 24, 'name': 'Ethernet (VirtualBox Host-Only Ethernet Adapter)', 'virtual': True},
             {'ip': '100.114.37.20', 'prefix': 24, 'name': 'Ethernet 2 (Intel(R) Ethernet I219-LM)', 'virtual': False}]

    def test_physical_card_preferred_over_virtualbox(self):
        with mock.patch.object(server, 'interface_ips', return_value=list(self.CARDS)), \
             mock.patch.object(server, 'local_ipv4', return_value=''):
            primary, cards = server.network_info()
        self.assertEqual(primary['ip'], '100.114.37.20')
        self.assertEqual(server.suggest_network(primary), '100.114.37.0/24')

    def test_virtual_name_detection(self):
        self.assertTrue(server.VIRTUAL_RX.search('vEthernet (Default Switch)'))
        self.assertTrue(server.VIRTUAL_RX.search('Ethernet (VirtualBox Host-Only Ethernet Adapter)'))
        self.assertFalse(server.VIRTUAL_RX.search('Ethernet 2 (Intel(R) Ethernet Connection (11) I219-LM)'))

    def test_wide_mask_suggests_slash24(self):
        self.assertEqual(server.suggest_network({'ip': '10.5.6.7', 'prefix': 16}), '10.5.6.0/24')
        self.assertEqual(server.suggest_network({'ip': '10.5.6.7', 'prefix': 26}), '10.5.6.0/26')


class ParsingTests(unittest.TestCase):
    def test_ping_ok_requires_ttl_on_windows(self):
        with mock.patch.object(server.os, 'name', 'nt'):
            self.assertTrue(server.ping_ok(0, b'Reponse de 192.168.1.1 : octets=32 temps<1ms TTL=64'))
            # « Impossible de joindre l'hôte » relayé par la passerelle : code 0 mais pas de TTL
            self.assertFalse(server.ping_ok(0, b"Reponse de 192.168.1.254 : Impossible de joindre l'hote."))
            self.assertFalse(server.ping_ok(1, b'TTL=64'))
        with mock.patch.object(server.os, 'name', 'posix'):
            self.assertTrue(server.ping_ok(0, b''))
            self.assertFalse(server.ping_ok(1, b''))

    def test_parse_arp_windows_and_linux(self):
        windows = """
Interface : 192.168.1.20 --- 0x7
  Adresse Internet      Adresse physique      Type
  192.168.1.1           00-1e-13-4a-10-01     dynamique
  192.168.1.255         ff-ff-ff-ff-ff-ff     statique
  224.0.0.22            01-00-5e-00-00-16     statique
"""
        linux = '192.168.1.30 dev eth0 lladdr 08:00:27:3c:11:0a REACHABLE\n192.168.1.31 dev eth0 FAILED\n'
        table = server.parse_arp(windows + linux)
        self.assertEqual(table, {'192.168.1.1': '00:1E:13:4A:10:01', '192.168.1.30': '08:00:27:3C:11:0A'})
        self.assertEqual(server.OUI[table['192.168.1.1'][:8]], 'Cisco')


class ScannerTests(unittest.TestCase):
    def test_scan_is_mocked_and_merges_arp(self):
        def fake_probe(ip, cancel):
            if ip == '192.168.50.1':
                return server.host_record(ip, True, [80], [])
            return None
        os.environ['NETLAB_NO_DNS'] = '1'
        try:
            with mock.patch.object(server, 'probe', fake_probe), \
                 mock.patch.object(server, 'read_arp', return_value={'192.168.50.1': '00:50:56:00:00:01',
                                                                      '192.168.50.5': '08:00:27:00:00:05',
                                                                      '192.168.50.9': '08:00:27:00:00:09',  # hors /29
                                                                      '10.9.9.9': '08:00:27:00:00:10'}):
                sc = server.Scanner()
                sc.start('192.168.50.0/29', True)
                for _ in range(200):
                    if sc.snapshot()['status'] not in ('running', 'cancelling'):
                        break
                    threading.Event().wait(0.02)
                state = sc.snapshot()
        finally:
            os.environ.pop('NETLAB_NO_DNS', None)
        self.assertEqual(state['status'], 'completed')
        self.assertEqual([h['ip'] for h in state['hosts']], ['192.168.50.1', '192.168.50.5'])
        self.assertEqual(state['hosts'][0]['vendor'], 'VMware')
        self.assertEqual(state['hosts'][1]['source'], 'arp')
        self.assertFalse(state['hosts'][1]['icmp'])

    def test_consent_required_and_single_job(self):
        sc = server.Scanner()
        with self.assertRaises(ValueError):
            sc.start('192.168.1.0/24', False)


class HttpSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = server.LocalServer(('127.0.0.1', 0), server.Handler)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        h = {'Host': f'127.0.0.1:{self.port}'}
        h.update(headers or {})
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def test_static_allowlist_and_token_injection(self):
        status, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(self.srv.token.encode(), body)
        self.assertEqual(self.request('GET', '/templates.js')[0], 200)
        for path in ('/server.py', '/../server.py', '/static/app.js', '/%2e%2e/server.py'):
            self.assertEqual(self.request('GET', path)[0], 404, path)

    def test_host_header_is_strict(self):
        self.assertEqual(self.request('GET', '/', headers={'Host': 'evil.example'})[0], 403)

    def test_api_requires_token(self):
        self.assertEqual(self.request('GET', '/api/status')[0], 403)
        self.assertEqual(self.request('GET', '/api/local')[0], 403)
        status, body = self.request('GET', '/api/local', headers={'X-NetLab-Token': self.srv.token})
        self.assertEqual(status, 200)
        self.assertIn('suggestion', json.loads(body))

    def test_post_requires_origin_token_and_json(self):
        origin = f'http://127.0.0.1:{self.port}'
        body = json.dumps({'network': '8.8.8.0/24', 'consent': True})
        base = {'Content-Type': 'application/json', 'X-NetLab-Token': self.srv.token, 'Origin': origin}
        self.assertEqual(self.request('POST', '/api/scan', body, {**base, 'Origin': 'http://evil.example'})[0], 403)
        self.assertEqual(self.request('POST', '/api/scan', body, {**base, 'X-NetLab-Token': 'x'})[0], 403)
        self.assertEqual(self.request('POST', '/api/scan', body, {**base, 'Content-Type': 'text/plain'})[0], 400)
        # Réseau public refusé avant tout envoi de paquet
        self.assertEqual(self.request('POST', '/api/scan', body, base)[0], 400)
        self.assertEqual(self.request('POST', '/api/scan', 'x' * 5000, base)[0], 400)


class LanModeTests(unittest.TestCase):
    """Mode réseau : on reste lié à 127.0.0.1 pour le test, seuls les contrôles changent."""
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(server, 'lan_names', return_value={'192.168.77.5', 'PC-PROF'}):
            cls.srv = server.LocalServer(('127.0.0.1', 0), server.Handler, lan=True, allow_scan=False)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def request(self, method, path, host, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        conn.request(method, path, body=body, headers={'Host': host, **(headers or {})})
        r = conn.getresponse()
        r.read()
        conn.close()
        return r.status

    def test_lan_hosts_allowed_others_refused(self):
        self.assertEqual(self.request('GET', '/', f'192.168.77.5:{self.port}'), 200)
        self.assertEqual(self.request('GET', '/', f'pc-prof:{self.port}'), 200)
        self.assertEqual(self.request('GET', '/', f'evil.example:{self.port}'), 403)

    def test_scan_disabled_by_default_in_lan(self):
        host = f'192.168.77.5:{self.port}'
        hdr = {'Origin': 'http://' + host, 'X-NetLab-Token': self.srv.token, 'Content-Type': 'application/json'}
        body = json.dumps({'network': '192.168.77.0/24', 'consent': True})
        self.assertEqual(self.request('POST', '/api/scan', host, body, hdr), 403)
        # Origine d'un autre site refusée même avec le bon jeton
        self.assertEqual(self.request('POST', '/api/cancel', host, '{}', {**hdr, 'Origin': 'http://evil.example'}), 403)
        self.assertEqual(self.srv.scanner.snapshot()['status'], 'idle')


if __name__ == '__main__':
    unittest.main()
