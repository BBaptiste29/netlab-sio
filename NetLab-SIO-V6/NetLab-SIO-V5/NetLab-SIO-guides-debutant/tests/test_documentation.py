"""Tests de la documentation technique illustrée générée par l'assistant de TP.

Lancer depuis le dossier NetLab-SIO :  python -m unittest discover -s tests -v
"""
import base64
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import assistant  # noqa: E402
import pdf_export  # noqa: E402

SUJET = """TP Réseau : segmentation VLAN et routage inter-VLAN
VLAN 10 - ADMINISTRATION : réseau 192.168.10.0/24
VLAN 20 - COMPTABILITE : réseau 192.168.20.0/24
VLAN 30 - SERVEURS : réseau 172.16.30.0/24
Vous devez configurer le switch avec les VLAN et les ports d'accès.
Le lien entre le switch et le routeur doit être configuré en trunk 802.1Q.
Vérifier la connectivité avec des ping entre les VLAN.
Le serveur DNS du VLAN 30 doit résoudre les noms.
"""


def _encoded(value):
    """Texte tel qu'il est écrit dans le flux PDF (hexadécimal cp1252)."""
    return pdf_export._pdf_text(value).encode('ascii')


def _package(text, name='sujet.txt'):
    analysis = assistant.analyze_upload([{'name': name, 'data': text.encode('utf-8')}])
    return analysis, {a['name']: a for a in analysis['artifacts']}


def _doc_bytes(artifacts):
    return base64.b64decode(artifacts['documentation-technique-tp.pdf']['contents'])


class DocumentationPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.analysis, cls.artifacts = _package(SUJET)
        cls.pdf = _doc_bytes(cls.artifacts)

    def test_replaces_old_analysis_pdf(self):
        self.assertIn('documentation-technique-tp.pdf', self.artifacts)
        self.assertNotIn('analyse-du-tp.pdf', self.artifacts)
        self.assertEqual(self.artifacts['documentation-technique-tp.pdf']['mime'], 'application/pdf')
        guide = base64.b64decode(self.artifacts['guide-debutant-demarrer-ici.pdf']['contents'])
        self.assertIn(_encoded('documentation-technique-tp.pdf')[1:-1], guide)

    def test_pdf_is_well_formed(self):
        self.assertTrue(self.pdf.startswith(b'%PDF-1.4'))
        self.assertTrue(self.pdf.rstrip().endswith(b'%%EOF'))
        pages = int(re.search(rb'/Type /Pages /Kids \[[^\]]*\] /Count (\d+)', self.pdf).group(1))
        self.assertGreaterEqual(pages, 6)
        xref = int(re.search(rb'startxref\n(\d+)', self.pdf).group(1))
        self.assertEqual(self.pdf[xref:xref + 4], b'xref')

    def test_uses_real_values_from_subject(self):
        for value in ('192.168.10.1', '172.16.30.0/24', 'GigabitEthernet0/0.30', 'SW-TP#show vlan brief',
                      'R-INTERVLAN#show ip route', 'C:\\>ping 192.168.20.2', 'ADMINISTRATION'):
            self.assertIn(_encoded(value)[1:-1], self.pdf, value)

    def test_every_visual_is_marked_as_reconstruction(self):
        badges = self.pdf.count(_encoded(pdf_export.RECON_LABEL))
        blocks, _facts = assistant._technical_documentation(self.analysis, assistant._topology(
            self.analysis['detected']['vlans'], self.analysis['detected']['networks'])[1])
        visuals = [b for b in blocks if b[0] != 'md']
        self.assertGreaterEqual(len(visuals), 10)
        self.assertGreaterEqual(badges, len(visuals))
        for _kind, data in visuals:
            self.assertIn('Visuel reconstitué', data['caption'])

    def test_vlan_names_are_cleaned(self):
        names = [v['name'] for v in self.analysis['detected']['vlans']]
        self.assertEqual(names, ['ADMINISTRATION', 'COMPTABILITE', 'SERVEURS'])

    def test_router_config_sets_hostname(self):
        self.assertIn('hostname R-INTERVLAN', self.artifacts['routeur-intervlan-ios.txt']['contents'])


class ConsoleOutputTests(unittest.TestCase):
    def setUp(self):
        _graph, self.plans = assistant._topology([{'id': 10, 'name': 'ADMIN'}, {'id': 20, 'name': 'COMPTA'}], ['192.168.10.0/24', '192.168.20.0/24'])
        self.ports = assistant._access_ports(self.plans)

    def test_show_vlan_brief_lists_access_ports(self):
        text = '\n'.join(t for _k, t in assistant._show_vlan_brief('SW-TP#', self.plans, self.ports, True))
        self.assertRegex(text, r'\n10\s+ADMIN\s+active\s+Fa0/1, Fa0/2')
        self.assertRegex(text, r'\n20\s+COMPTA\s+active\s+Fa0/3, Fa0/4')
        self.assertNotIn('Gig0/1', text)  # le trunk n'appartient à aucun VLAN d'accès
        self.assertIn('1005 trnet-default', text)

    def test_ios_session_follows_modes(self):
        lines, host = assistant._ios_session(assistant._switch_config(self.plans), 'Switch')
        commands = [t for k, t in lines if k == 'cmd']
        self.assertEqual(host, 'SW-TP')
        self.assertEqual(commands[0], 'Switch>enable')
        self.assertIn('SW-TP(config)#vlan 10', commands)
        self.assertIn('SW-TP(config-vlan)#name ADMIN', commands)
        self.assertIn('SW-TP(config-if)#switchport access vlan 20', commands)
        self.assertEqual(commands[-1], 'SW-TP(config)#end')
        router, _host = assistant._ios_session(assistant._router_config(self.plans), 'Router')
        self.assertIn(('cmd', 'R-INTERVLAN(config-subif)#encapsulation dot1Q 10'), router)

    def test_inter_vlan_ping_loses_first_packet_only(self):
        text = '\n'.join(t for _k, t in assistant._pc_ping('192.168.20.2', 127, first_lost=True))
        self.assertEqual(text.count('Request timed out.'), 1)
        self.assertIn('Received = 3, Lost = 1 (25% loss)', text)


class SingleVlanTests(unittest.TestCase):
    def test_single_vlan_has_no_router_proof(self):
        analysis, artifacts = _package('Configurer le switch. VLAN 50 - LABO réseau 10.5.0.0/24')
        pdf = _doc_bytes(artifacts)
        self.assertNotIn('routeur-intervlan-ios.txt', artifacts)
        self.assertNotIn(_encoded('R-INTERVLAN#show ip route')[1:-1], pdf)
        self.assertIn(_encoded('10.5.0.2')[1:-1], pdf)

    def test_subject_without_values_still_builds(self):
        analysis, artifacts = _package('Bonjour, voici le TP.')
        self.assertTrue(_doc_bytes(artifacts).startswith(b'%PDF'))


class RendererTests(unittest.TestCase):
    def test_long_console_spans_several_pages(self):
        lines = [('out', f'ligne {i}') for i in range(200)]
        pdf = pdf_export.make_document('Test', [('console', {'title': 'SW', 'lines': lines, 'caption': 'c'})])
        pages = int(re.search(rb'/Count (\d+)', pdf).group(1))
        self.assertGreaterEqual(pages, 4)  # couverture + au moins 3 pages de console
        self.assertGreaterEqual(pdf.count(_encoded('SW  (suite)')), 2)

    def test_unknown_block_is_rejected(self):
        with self.assertRaises(ValueError):
            pdf_export.make_document('Test', [('script', {})])


if __name__ == '__main__':
    unittest.main()
