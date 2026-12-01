"""Local, deterministic TP document analysis for NetLab SIO.

Uploads are parsed in memory. No source file is written to disk or executed.
"""
from __future__ import annotations

import base64
import html
import ipaddress
import io
import json
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
import zlib
from email.parser import BytesParser
from email.policy import default as email_default
from pathlib import PurePosixPath
from xml.etree import ElementTree

from pdf_export import make_document, make_pdf

MAX_UPLOAD_BYTES = 24 * 1024 * 1024
MAX_UPLOAD_FILES = 50
MAX_EXTRACTED_CHARS = 300_000
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
MAX_RAR_ENTRY_BYTES = 8 * 1024 * 1024
SUPPORTED_TEXT = {'.txt', '.md', '.csv', '.json', '.xml', '.html', '.htm', '.conf', '.cfg', '.ini', '.yaml', '.yml', '.log', '.ps1', '.sh', '.py', '.ios', '.drawio', '.vbox'}
OFFICE_ZIPS = {'.docx', '.pptx', '.xlsx', '.odt', '.vsdx'}
PACKET_TRACER = {'.pkt', '.pka'}
ARCHIVE_CONTENTS = SUPPORTED_TEXT | OFFICE_ZIPS | PACKET_TRACER | {'.pdf', '.zip', '.rar'}
_RAR_TOOL_CHECKED = False
_RAR_TOOL = None


def _safe_name(value):
    raw = str(value or 'fichier').replace('\\', '/')
    parts = [p for p in PurePosixPath(raw).parts if p not in ('/', '.', '..')]
    clean = []
    for part in parts[-8:]:
        part = re.sub(r'[^\w.() -]', '_', part, flags=re.UNICODE).strip(' .')
        if part:
            clean.append(part[:100])
    return '/'.join(clean) or 'fichier'


def parse_multipart(content_type, body):
    header = ('MIME-Version: 1.0\r\nContent-Type: ' + content_type + '\r\n\r\n').encode('ascii', 'ignore')
    message = BytesParser(policy=email_default).parsebytes(header + body)
    if not message.is_multipart():
        raise ValueError('Formulaire de dépôt invalide.')
    files = []
    total = 0
    instruction = ''
    for part in message.iter_parts():
        field = part.get_param('name', header='content-disposition')
        name = part.get_filename()
        if field == 'instruction' and not name:
            value = _decode(part.get_payload(decode=True) or b'').strip()
            if len(value) > 4000:
                raise ValueError('La demande complémentaire est limitée à 4 000 caractères.')
            instruction = value
            total += len(value.encode('utf-8'))
            continue
        if not name:
            continue
        data = part.get_payload(decode=True) or b''
        total += len(data)
        if total > MAX_UPLOAD_BYTES:
            raise ValueError('Les fichiers dépassent la limite de 24 Mo par dépôt.')
        files.append({'name': _safe_name(name), 'data': data})
        if len(files) > MAX_UPLOAD_FILES:
            raise ValueError(f'{MAX_UPLOAD_FILES} fichiers maximum par dépôt.')
    if not files:
        raise ValueError('Sélectionner au moins un fichier.')
    return files, instruction


def _decode(data):
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode('utf-8', 'replace')


def _xml_values(data):
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError):
        return ''
    values = []
    for node in root.iter():
        tag = node.tag.rsplit('}', 1)[-1].lower()
        if tag in ('t', 'v', 'title', 'description') and node.text and node.text.strip():
            values.append(node.text.strip())
    return '\n'.join(values)


def _odt_text(data):
    try:
        root = ElementTree.fromstring(data)
    except (ElementTree.ParseError, ValueError):
        return ''
    paragraphs = []
    def inline_text(node):
        pieces = [node.text or '']
        for child in node:
            tag = child.tag.rsplit('}', 1)[-1].lower()
            if tag == 's':
                count = next((value for key, value in child.attrib.items() if key.rsplit('}', 1)[-1].lower() == 'c'), '1')
                try:
                    pieces.append(' ' * min(20, max(1, int(count))))
                except ValueError:
                    pieces.append(' ')
            elif tag == 'tab':
                pieces.append('\t')
            elif tag == 'line-break':
                pieces.append('\n')
            else:
                pieces.append(inline_text(child))
            pieces.append(child.tail or '')
        return ''.join(pieces)
    for node in root.iter():
        if node.tag.rsplit('}', 1)[-1] not in ('p', 'h'):
            continue
        value = inline_text(node).strip()
        if value:
            paragraphs.append(value)
    return '\n'.join(paragraphs)


def _office_text(ext, data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 500:
                return '', 'Archive bureautique trop volumineuse à analyser.'
            if sum(x.file_size for x in entries) > MAX_ARCHIVE_BYTES:
                return '', 'Contenu décompressé trop volumineux ; analyse partielle ignorée.'
            names = [x.filename for x in entries]
            selected = []
            if ext == '.docx':
                selected = [n for n in names if re.fullmatch(r'word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml', n)]
            elif ext == '.pptx':
                selected = sorted((n for n in names if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)), key=lambda n: int(re.search(r'slide(\d+)', n).group(1)))
            elif ext == '.xlsx':
                shared = []
                if 'xl/sharedStrings.xml' in names:
                    try:
                        root = ElementTree.fromstring(archive.read('xl/sharedStrings.xml'))
                        shared = [''.join(n.text or '' for n in si.iter() if n.tag.rsplit('}', 1)[-1] == 't') for si in root]
                    except (ElementTree.ParseError, KeyError):
                        pass
                rows = []
                for name in sorted(n for n in names if re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)):
                    try:
                        root = ElementTree.fromstring(archive.read(name))
                    except (ElementTree.ParseError, KeyError):
                        continue
                    for row in root.iter():
                        if row.tag.rsplit('}', 1)[-1] != 'row':
                            continue
                        cells = []
                        for cell in row:
                            if cell.tag.rsplit('}', 1)[-1] != 'c':
                                continue
                            value = next((n.text for n in cell if n.tag.rsplit('}', 1)[-1] == 'v'), '') or ''
                            if cell.attrib.get('t') == 's' and value.isdigit() and int(value) < len(shared):
                                value = shared[int(value)]
                            if value:
                                cells.append(value)
                        if cells:
                            rows.append(' | '.join(cells))
                return '\n'.join(rows), ''
            elif ext == '.odt':
                if 'content.xml' not in names:
                    return '', 'Document ODT sans contenu lisible.'
                return _odt_text(archive.read('content.xml')), ''
            elif ext == '.vsdx':
                selected = sorted(n for n in names if re.fullmatch(r'visio/pages/page\d+\.xml', n))
            pieces = []
            for name in selected:
                info = archive.getinfo(name)
                if info.file_size > 5 * 1024 * 1024:
                    continue
                pieces.append(_xml_values(archive.read(name)))
            return '\n'.join(x for x in pieces if x), ''
    except (zipfile.BadZipFile, OSError, RuntimeError):
        return '', 'Archive illisible ou endommagée.'


def _pdf_text(data):
    source = data.decode('latin-1', 'ignore')
    chunks = [source]
    for match in re.finditer(rb'(?s)(.{0,256}?)stream\r?\n(.*?)\r?\nendstream', data):
        if b'FlateDecode' not in match.group(1):
            continue
        try:
            decoder = zlib.decompressobj()
            decoded = decoder.decompress(match.group(2), 5 * 1024 * 1024 + 1)
        except zlib.error:
            continue
        if len(decoded) <= 5 * 1024 * 1024 and not decoder.unconsumed_tail:
            chunks.append(decoded.decode('latin-1', 'ignore'))
    texts = []
    for chunk in chunks:
        for body in re.findall(r'\((?:\\.|[^\\)])*\)\s*Tj', chunk):
            literal = body.rsplit(')', 1)[0][1:]
            literal = re.sub(r'\\([nrtbf()\\])', lambda m: {'n': '\n', 'r': '\r', 't': '\t', 'b': '\b', 'f': '\f'}.get(m.group(1), m.group(1)), literal)
            literal = re.sub(r'\\([0-7]{1,3})', lambda m: chr(int(m.group(1), 8)), literal)
            texts.append(literal)
        for body in re.findall(r'<([0-9a-fA-F\s]{4,})>\s*Tj', chunk):
            try:
                texts.append(bytes.fromhex(re.sub(r'\s', '', body)).decode('utf-16-be', 'ignore'))
            except ValueError:
                pass
    return '\n'.join(texts)


def _packet_strings(data):
    ascii_runs = re.findall(rb'[\x20-\x7e]{7,}', data)
    wide_runs = re.findall(rb'(?:[\x20-\x7e]\x00){7,}', data)
    values = [_decode(x) for x in ascii_runs]
    values.extend(x.decode('utf-16-le', 'ignore') for x in wide_runs)
    return '\n'.join(dict.fromkeys(values))[:20_000]


def _bsdtar():
    global _RAR_TOOL_CHECKED, _RAR_TOOL
    if _RAR_TOOL_CHECKED:
        return _RAR_TOOL
    _RAR_TOOL_CHECKED = True
    for name in ('tar.exe', 'bsdtar.exe', 'bsdtar', 'tar'):
        candidate = shutil.which(name)
        if not candidate:
            continue
        try:
            flags = {'capture_output': True, 'timeout': 3, 'check': False}
            if os.name == 'nt':
                flags['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            result = subprocess.run([candidate, '--version'], **flags)
            version = (result.stdout + result.stderr).lower()
            if b'bsdtar' in version or b'libarchive' in version:
                _RAR_TOOL = candidate
                break
        except (OSError, subprocess.SubprocessError):
            continue
    return _RAR_TOOL


def _run_bsdtar(arguments, archive_data, output_limit, timeout=8):
    tool = _bsdtar()
    if not tool:
        return b'', 127, False, False
    flags = {'stdin': subprocess.PIPE, 'stdout': subprocess.PIPE, 'stderr': subprocess.DEVNULL, 'shell': False}
    if os.name == 'nt':
        flags['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        process = subprocess.Popen([tool, *arguments], **flags)
    except OSError:
        return b'', 127, False, False
    timed_out = threading.Event()

    def stop_process():
        timed_out.set()
        try:
            process.kill()
        except OSError:
            pass

    timer = threading.Timer(timeout, stop_process)
    timer.daemon = True
    timer.start()

    def supply_archive():
        try:
            process.stdin.write(archive_data)
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    writer = threading.Thread(target=supply_archive, daemon=True)
    writer.start()
    output = bytearray()
    too_large = False
    try:
        while True:
            chunk = process.stdout.read(min(65536, output_limit + 1 - len(output)))
            if not chunk:
                break
            output.extend(chunk)
            if len(output) > output_limit:
                too_large = True
                stop_process()
                break
        try:
            return_code = process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            stop_process()
            return_code = process.wait()
    finally:
        timer.cancel()
        writer.join(timeout=0.2)
        try:
            process.stdout.close()
        except OSError:
            pass
    return bytes(output[:output_limit]), return_code, too_large, timed_out.is_set()


def _rar_entries(data, archive_name):
    if not _bsdtar():
        return [], f'{archive_name} : bsdtar/libarchive est nécessaire pour lire cette archive RAR.'
    listing, code, too_large, timed_out = _run_bsdtar(['-tf', '-'], data, 2 * 1024 * 1024)
    if too_large:
        return [], f'{archive_name} : liste RAR trop longue ; archive ignorée.'
    if timed_out:
        return [], f'{archive_name} : délai de lecture RAR dépassé.'
    if code != 0:
        return [], f'{archive_name} : archive RAR chiffrée, endommagée ou non reconnue par bsdtar.'
    try:
        members = listing.decode('utf-8-sig').splitlines()
    except UnicodeDecodeError:
        members = listing.decode('cp437', 'replace').splitlines()
    extracted = []
    notes = []
    for member in members[:MAX_UPLOAD_FILES]:
        normalized = member.replace('\\', '/')
        path = PurePosixPath(normalized)
        if not member or '\x00' in member or normalized.startswith('/') or '..' in path.parts or member.endswith(('/', '\\')):
            continue
        if path.suffix.lower() not in ARCHIVE_CONTENTS:
            continue
        content, code, too_large, timed_out = _run_bsdtar(['-xOf', '-', '--', member], data, MAX_RAR_ENTRY_BYTES)
        if too_large:
            notes.append(f'{archive_name} : {member} dépasse la limite d’extraction de 8 Mo et a été ignoré.')
            continue
        if timed_out:
            notes.append(f'{archive_name} : extraction de {member} arrêtée après le délai maximal.')
            continue
        if code == 0:
            extracted.append((member, content))
        else:
            notes.append(f'{archive_name} : impossible d’extraire {member}.')
    if len(members) > MAX_UPLOAD_FILES:
        notes.append(f'{archive_name} : seuls les {MAX_UPLOAD_FILES} premiers éléments RAR ont été parcourus.')
    if not extracted and not notes:
        notes.append(f'{archive_name} : aucun fichier pris en charge dans l’archive.')
    return extracted, '; '.join(notes)


def _extract_one(name, data):
    ext = PurePosixPath(name).suffix.lower()
    if ext in OFFICE_ZIPS:
        text, note = _office_text(ext, data)
        return text, 'extrait' if text else 'illisible', note
    if ext == '.pdf':
        text = _pdf_text(data)
        return text, 'extrait' if text.strip() else 'sans texte', '' if text.strip() else 'PDF scanné ou protégé : aucun texte lisible extrait.'
    if ext in PACKET_TRACER:
        text = _packet_strings(data)
        note = 'Fichier Packet Tracer repéré. Les chaînes visibles peuvent aider, mais la topologie binaire n’est pas décodée.'
        return text, 'partiel' if text else 'opaque', note
    if ext == '.zip':
        return '', 'archive', 'Archive reçue ; les fichiers pris en charge qu’elle contient seront analysés.'
    if ext == '.rar':
        return '', 'archive RAR', 'Archive non extraite ; vérifier la présence de bsdtar/libarchive sur cet ordinateur.'
    if ext in SUPPORTED_TEXT:
        text = _decode(data)
        if ext in ('.html', '.htm'):
            text = re.sub(r'(?is)<(script|style)\b.*?</\1>', ' ', text)
            text = re.sub(r'(?s)<[^>]+>', ' ', text)
            text = html.unescape(text)
        return text, 'extrait' if text.strip() else 'vide', ''
    return '', 'non pris en charge', 'Fichier conservé sur votre poste ; ce format n’est pas interprété par l’assistant.'


def expand_files(files):
    expanded = []
    notes = []
    total_unpacked = 0
    def add(name, data, depth=0):
        nonlocal total_unpacked
        if len(expanded) >= MAX_UPLOAD_FILES:
            return
        if PurePosixPath(name).suffix.lower() == '.rar' and depth < 2:
            entries, note = _rar_entries(data, name)
            if note:
                notes.append(note)
            if entries:
                for member, content in entries:
                    total_unpacked += len(content)
                    if total_unpacked > MAX_ARCHIVE_BYTES:
                        notes.append(f'{name} : limite d’extraction cumulée atteinte.')
                        break
                    add(name + '!/' + _safe_name(member), content, depth + 1)
                return
            expanded.append({'name': _safe_name(name), 'data': data})
            return
        if PurePosixPath(name).suffix.lower() == '.zip' and depth < 2:
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    entries = archive.infolist()
                    if len(entries) > 250:
                        notes.append(f'Archive {name} : seuls les 250 premiers éléments seront parcourus.')
                    for info in entries[:250]:
                        if info.is_dir() or info.file_size > MAX_ARCHIVE_BYTES:
                            continue
                        total_unpacked += info.file_size
                        if total_unpacked > MAX_ARCHIVE_BYTES:
                            notes.append('Une archive dépasse la limite d’extraction ; le reste a été ignoré.')
                            return
                        if info.filename.startswith('/') or '..' in PurePosixPath(info.filename).parts:
                            continue
                        try:
                            add(name + '!/' + _safe_name(info.filename), archive.read(info), depth + 1)
                        except (OSError, RuntimeError, zipfile.BadZipFile):
                            continue
                return
            except (zipfile.BadZipFile, OSError):
                notes.append(f'Archive illisible : {name}.')
        expanded.append({'name': _safe_name(name), 'data': data})
    for item in files:
        add(item['name'], item['data'])
    return expanded, notes


def _requirements(text):
    candidates = []
    for line in re.split(r'[\n\r]+|(?<=[.!?])\s+(?=[A-ZÀ-Ö])', text):
        line = re.sub(r'\s+', ' ', line).strip(' \t-•*')
        if 18 <= len(line) <= 360 and re.search(r'(?i)\b(configur\w*|install\w*|cr[ée]\w*|mettre en place|d[ée]ployer|attribu\w*|r[eé]aliser|param[ée]tr\w*|doit|devra|objectif|v[ée]rifi\w*|tester|interconnect\w*|s[ée]curis\w*|joindre|mettre en œuvre)\b', line):
            if line not in candidates:
                candidates.append(line)
        if len(candidates) >= 14:
            break
    return candidates


def _network_list(text):
    found = []
    for address, prefix in re.findall(r'(?<![\d.])((?:\d{1,3}\.){3}\d{1,3})/(\d{1,2})(?!\d)', text):
        try:
            network = ipaddress.ip_network(address + '/' + prefix, strict=False)
        except ValueError:
            continue
        if network.version == 4 and 16 <= network.prefixlen <= 30 and str(network) not in found:
            found.append(str(network))
    return found[:8]


def _vlan_list(text):
    found = {}
    for match in re.finditer(r'(?i)\bVLAN\s*(?:n[°o]\s*)?(\d{1,4})', text):
        ident = int(match.group(1))
        if 1 <= ident <= 4094:
            tail = text[match.end():match.end() + 90]
            named = re.match(r'\s*[-:–]\s*([^\n,;]{2,50})', tail)
            label = named.group(1) if named else ''
            label = re.split(r'(?i)\s+(?:et|and)\s+(?:le\s+)?VLAN\b|\s+VLAN\s+\d{1,4}\b', label)[0]
            label = re.split(r'(?i)\s+[:(/]|\s+r[ée]seau\b|\s+(?:\d{1,3}\.){3}\d{1,3}', label)[0]
            label = label.strip(' .:-')[:30]
            found.setdefault(ident, label or f'VLAN_{ident}')
    return [{'id': ident, 'name': found[ident]} for ident in sorted(found)[:16]]


def _detect(text):
    lower = text.lower()
    terms = [
        ('VLAN et trunks', r'\bvlan\b|trunk|802\.1q'), ('Routage inter-VLAN', r'inter.?vlan|router.?on.?a.?stick|sous.?interface'),
        ('DHCP', r'\bdhcp\b'), ('DNS', r'\bdns\b'), ('Active Directory', r'active directory|\bad ds\b|contr[oô]leur de domaine|gpo'),
        ('Linux', r'\blinux\b|debian|ubuntu|netplan|bash'), ('Windows Server', r'windows server|powershell|\bws\d{4}\b'),
        ('Routage dynamique', r'\bospf\b|\brip\b|eigrp'), ('ACL / filtrage', r'\bacl\b|liste de contr[oô]le|filtrage'),
        ('NAT', r'\bnat\b|\bpat\b'), ('SSH', r'\bssh\b'), ('Virtualisation', r'vmware|virtualbox|hyper.?v|proxmox|machine virtuelle|\bvm\b'),
        ('Matériel physique', r'machine physique|switch physique|routeur physique|baie|c[aâ]blage r[eé]el')]
    return [label for label, pattern in terms if re.search(pattern, lower)]



_TECHNOLOGY_COURSES = {
    'VLAN et trunks': '''### À quoi ça sert ?
Un VLAN est un réseau local logique séparé des autres VLAN, même si les appareils utilisent le même switch. Les ports d’accès relient un poste à un seul VLAN. Un trunk transporte plusieurs VLAN entre deux équipements en ajoutant une étiquette 802.1Q aux trames.

### Comment le mettre en place dans un TP
1. Dans la console du switch, créez chaque VLAN demandé avec `vlan <numéro>`, puis donnez-lui son nom avec `name <nom>`.
2. Sur le port du PC, utilisez `interface FastEthernet0/1`, `switchport mode access` puis `switchport access vlan <numéro>`.
3. Sur la liaison entre switchs ou vers le routeur, configurez un trunk avec `switchport mode trunk`. Autorisez seulement les VLAN nécessaires si le sujet le demande.
4. Reprenez les numéros de ports et VLAN de l’énoncé; adaptez les exemples aux interfaces réellement présentes.

### Vérifier et comprendre les erreurs
Utilisez `show vlan brief` pour vérifier les VLAN et les ports d’accès, puis `show interfaces trunk` pour les trunks. Deux postes du même VLAN doivent pouvoir communiquer si leurs IP et masques sont compatibles. Un VLAN absent de la liste autorisée du trunk ne traversera pas ce lien.''',
    'Routage inter-VLAN': '''### À quoi ça sert ?
Un routeur ou un switch de couche 3 permet à des machines de VLAN différents de communiquer. Dans la méthode « router-on-a-stick », un lien trunk relie le switch à un routeur; celui-ci crée une sous-interface par VLAN. L’adresse IP de chaque sous-interface devient la passerelle des machines de son VLAN.

### Étapes de configuration
1. Vérifiez que le port du switch vers le routeur est en trunk et transporte les VLAN demandés.
2. Sur le routeur, activez l’interface physique reliée au switch avec `no shutdown`.
3. Créez une sous-interface par VLAN, par exemple `interface GigabitEthernet0/0.10`, puis associez-la avec `encapsulation dot1Q 10`.
4. Attribuez à la sous-interface l’adresse de passerelle du plan avec `ip address <passerelle> <masque>`.
5. Répétez pour chaque VLAN et indiquez cette passerelle dans la configuration IP des postes.

### Tests utiles
Sur le routeur, contrôlez `show ip interface brief` et `show ip route`. Depuis chaque poste, pinguez d’abord sa passerelle, puis une machine de l’autre VLAN. Si les passerelles répondent mais que les postes ne communiquent pas entre eux, vérifiez les adresses, les VLAN autorisés sur le trunk et les éventuelles ACL.''',
    'DHCP': '''### À quoi ça sert ?
DHCP attribue automatiquement une configuration IP aux clients. Le serveur fournit généralement l’adresse, le masque, la passerelle et le serveur DNS. L’échange classique se déroule en quatre temps : le client découvre un serveur, reçoit une offre, demande le bail, puis obtient une confirmation.

### Les éléments à préparer
1. Réservez des adresses fixes pour les routeurs et serveurs; excluez-les de la plage distribuée.
2. Créez une étendue correspondant au bon réseau et au bon masque, avec une plage d’adresses utilisables.
3. Renseignez l’option passerelle et l’option DNS avec les valeurs du sujet.
4. Si serveur et client sont séparés par un routeur, vérifiez si un relais DHCP est demandé; une requête de découverte ne traverse pas normalement un routeur.

### Vérifier le bail
Sur Windows, ouvrez l’invite de commandes et utilisez `ipconfig /release`, puis `ipconfig /renew`, puis `ipconfig /all`. Sur Linux, vérifiez avec `ip -br address` et les journaux du service installé. Une adresse automatique commençant par `169.254` sous Windows indique souvent qu’aucun serveur DHCP n’a répondu. Testez ensuite la passerelle et le DNS.''',
    'DNS': '''### À quoi ça sert ?
DNS traduit un nom lisible, comme `serveur.tp.local`, en adresse IP. Le client interroge le serveur DNS configuré sur sa carte réseau. Une zone contient notamment des enregistrements A (nom vers IPv4), AAAA (nom vers IPv6) et CNAME (alias).

### Mise en place dans le TP
1. Identifiez le serveur DNS et le nom de domaine exacts dans l’énoncé.
2. Vérifiez que le serveur a une adresse stable et que les clients utilisent son adresse comme DNS.
3. Dans le gestionnaire DNS du serveur ou l’outil indiqué par le TP, créez la zone demandée puis un enregistrement correspondant au serveur.
4. Si Active Directory est utilisé, son DNS interne est essentiel pour trouver le contrôleur de domaine; les clients du domaine doivent utiliser ce DNS.

### Tester dans l’ordre
Commencez par `ping <IP du serveur DNS>` pour tester la connectivité. Puis utilisez `nslookup <nom demandé>` pour tester la résolution. Sur Windows, `ipconfig /all` affiche le DNS configuré. Si l’IP répond mais que le nom échoue, vérifiez la zone, le nom complet, l’adresse DNS du client et l’absence d’une ancienne réponse en cache (`ipconfig /flushdns`).''',
    'Active Directory': '''### À quoi ça sert ?
Active Directory Domain Services (AD DS) centralise l’identité des utilisateurs et ordinateurs Windows dans un domaine. Le contrôleur de domaine authentifie les comptes. Les unités d’organisation rangent les objets; les groupes gèrent les accès; les stratégies de groupe (GPO) appliquent des réglages. Le DNS interne aide les clients à trouver les services du domaine.

### Ordre de travail conseillé
1. Donnez au serveur une adresse fixe et configurez le DNS conformément au sujet.
2. Installez le rôle AD DS dans Server Manager seulement si l’énoncé demande un nouveau contrôleur de domaine.
3. Faites la promotion du serveur. Choisissez une nouvelle forêt uniquement si le TP demande de créer un domaine; sinon, joignez l’infrastructure existante selon les consignes.
4. Utilisez le nom de domaine et les comptes fournis par l’enseignant. N’inventez pas de mot de passe et ne réutilisez pas de secrets présents dans les documents.
5. Créez les OU, groupes, comptes et GPO demandés, puis joignez le poste client au domaine.

### Contrôles
Vérifiez la résolution avec `nslookup <nom du domaine>`, l’état du domaine avec `Get-ADDomain` dans PowerShell sur un serveur disposant des outils AD, et l’identité ouverte sur le client avec `whoami`. Une heure système très différente ou un DNS client incorrect peut empêcher l’authentification.''',
    'Linux': '''### À quoi ça sert ?
Linux est un système d’exploitation courant pour les serveurs et services réseau. On l’administre souvent avec un terminal. Les comptes et permissions contrôlent qui peut lire ou modifier les fichiers; les services démarrent en arrière-plan.

### Repères de base
1. Ouvrez un terminal depuis le menu des applications; sur un serveur sans interface graphique, connectez-vous par la console de la VM ou par SSH si le TP l’autorise.
2. Repérez les interfaces avec `ip -br link`, puis les adresses avec `ip -br address` et les routes avec `ip route`.
3. Vérifiez l’écoute d’un service avec `ss -lntup` et son état avec `systemctl status <service>`.
4. Les fichiers de réseau diffèrent selon la distribution : Ubuntu peut utiliser Netplan, d’autres systèmes NetworkManager ou des fichiers propres à la distribution. Identifiez la méthode avant de modifier un fichier.

### Précaution et dépannage
Gardez un instantané de la VM avant les changements. Utilisez les valeurs du sujet et testez une modification réseau avec l’outil adapté, par exemple `sudo netplan try` quand Netplan est réellement utilisé. Après configuration, vérifiez l’adresse, la route, le ping de la passerelle et enfin le service demandé.''',
    'Windows Server': '''### À quoi ça sert ?
Windows Server est une plateforme de serveur. Des rôles ajoutent des fonctions, par exemple DHCP pour distribuer des adresses, DNS pour résoudre des noms ou AD DS pour gérer un domaine. Installer un rôle ne suffit pas : il faut aussi le configurer et vérifier son fonctionnement.

### Préparer le serveur
1. Donnez un nom clair au serveur et configurez son adresse IP selon le plan d’adressage du TP.
2. Vérifiez la connectivité avec `ipconfig /all`, puis pinguez la passerelle si elle existe.
3. Dans Server Manager, ajoutez uniquement le rôle demandé par l’énoncé et suivez l’assistant correspondant.
4. Configurez les plages, zones, domaine ou options avec les noms et valeurs du sujet. Prenez une capture des étapes et des résultats demandés.

### Vérifier et dépanner
Utilisez `Get-Service` dans PowerShell pour contrôler un service, `Get-NetIPConfiguration` pour la configuration réseau, `ipconfig /all` pour le DNS/DHCP et `Event Viewer` pour les erreurs de service. Contrôlez d’abord le réseau et le DNS avant de conclure qu’un rôle est en panne. N’installez pas un contrôleur de domaine ou un rôle sur le réseau réel sans autorisation.''',
    'Routage dynamique': '''### À quoi ça sert ?
Un protocole de routage dynamique permet aux routeurs d’échanger automatiquement les routes. OSPF est un protocole à état de liens souvent utilisé dans les TP; RIP apprend les routes avec un nombre de sauts; EIGRP est propre à l’écosystème Cisco. Le cours et le sujet déterminent lequel utiliser.

### Mise en place d’OSPF dans un lab Cisco
1. Donnez une adresse IP correcte aux interfaces reliant les routeurs et activez-les.
2. Vérifiez que les routeurs voisins sont directement joignables par ping.
3. Dans la configuration du routeur, lancez `router ospf 1`, puis annoncez les réseaux du sujet avec `network <adresse> <masque générique> area 0`.
4. Utilisez les réseaux réellement connectés au routeur; le masque générique OSPF est l’inverse du masque réseau.

### Contrôles
Exécutez `show ip ospf neighbor` pour vérifier les voisins, `show ip route` pour voir les routes apprises et `show ip protocols` pour les réseaux annoncés. Si un voisin manque, contrôlez le réseau commun, le masque, l’aire OSPF, l’état des interfaces et les paramètres identiques requis par le TP. N’activez pas un protocole sans connaître le périmètre du lab.''',
    'ACL / filtrage': '''### À quoi ça sert ?
Une ACL (Access Control List) applique des règles qui autorisent ou bloquent du trafic. Les règles sont évaluées dans l’ordre; à la fin se trouve un refus implicite. Une ACL standard filtre surtout selon l’adresse source; une ACL étendue peut aussi tenir compte de la destination et du protocole/port.

### Méthode de travail
1. Écrivez d’abord les flux attendus : source, destination, service à autoriser ou bloquer.
2. Choisissez l’ACL adaptée, construisez les lignes dans l’ordre le plus précis, puis ajoutez seulement les autorisations nécessaires.
3. Attachez l’ACL à la bonne interface et dans la bonne direction (`in` ou `out`) selon le chemin des paquets.
4. Gardez un accès d’administration de secours dans le lab et évitez de filtrer avant d’avoir une configuration enregistrée ou récupérable.

### Exemple et validation
Un exemple de règle étendue Cisco est `access-list 110 permit icmp <réseau source> <wildcard> <réseau destination> <wildcard>`. Il autorise ICMP pour ce flux; il ne représente pas à lui seul une politique complète. Vérifiez avec `show access-lists` et `show ip interface`. Testez un flux autorisé et un flux qui doit échouer. Un refus implicite ou une ACL appliquée au mauvais sens sont des causes fréquentes.''',
    'NAT': '''### À quoi ça sert ?
NAT traduit des adresses IP. La traduction statique associe durablement une adresse privée à une adresse traduite. PAT (souvent appelé NAT overload) permet à plusieurs machines de partager une adresse traduite en distinguant leurs connexions par les ports. Dans un TP, le routeur sépare généralement une interface interne (`inside`) d’une interface externe (`outside`).

### Étapes de conception
1. Identifiez les réseaux privés, l’interface de sortie et les adresses de traduction fournies par le sujet.
2. Déclarez les interfaces interne et externe dans le sens exact du trafic.
3. Définissez les réseaux autorisés à être traduits avec une ACL dédiée; cette ACL décrit les sources NAT et ne doit pas être confondue avec une ACL de filtrage.
4. Configurez PAT ou la traduction statique demandée, puis vérifiez que la route de sortie existe.

### Vérifier
Sur Cisco, `show ip nat translations` affiche les traductions actives et `show ip nat statistics` les compteurs. Générez un trafic depuis un poste, puis testez la traduction. Vérifiez aussi la passerelle, la route par défaut et le marquage `inside/outside`. Utilisez uniquement les adresses de lab fournies; ce guide ne demande pas de connecter le TP à Internet.''',
    'SSH': '''### À quoi ça sert ?
SSH permet d’administrer une machine à distance dans une session chiffrée. Il remplace Telnet, qui transmet les échanges sans chiffrement. SSH ne dispense pas de choisir un compte autorisé, un mot de passe robuste ou une clé conformément aux consignes.

### Préparer SSH sur un switch ou routeur Cisco de lab
1. Attribuez un nom d’hôte et un nom de domaine de lab, puis créez un compte local selon les règles données par l’enseignant.
2. Générez une clé RSA avec la taille acceptée par le modèle Packet Tracer ou l’équipement du lab.
3. Sur les lignes VTY, utilisez l’authentification locale et `transport input ssh`; désactivez Telnet si le sujet le demande.
4. Assurez-vous que l’équipement possède une adresse IP de gestion joignable depuis le poste d’administration.

### Contrôles
Utilisez `show ip ssh` et `show running-config` pour contrôler le service et les lignes VTY, sans publier les secrets dans le compte rendu. Depuis un client autorisé, testez `ssh <utilisateur>@<adresse IP>`. Si la connexion échoue, vérifiez d’abord la connectivité, l’adresse de gestion, les clés et l’authentification. N’inscrivez jamais un mot de passe réel dans le document PDF.''',
    'Virtualisation': '''### À quoi ça sert ?
Un hyperviseur exécute plusieurs machines virtuelles sur un ordinateur physique. Le commutateur virtuel relie les cartes réseau virtuelles entre elles ou à un réseau externe. Les principaux modes sont réseau interne, host-only, NAT et pont/bridge; leur comportement varie selon VirtualBox, VMware ou Hyper-V.

### Raccorder les VM pour le TP
1. Faites un instantané avant les changements et notez le mode actuel de chaque carte réseau.
2. Reliez les VM du TP au même réseau interne ou au même port group si elles doivent communiquer entre elles.
3. Choisissez host-only ou NAT uniquement si ces modes correspondent au sujet. Le mode pont peut relier une VM au réseau physique de l’établissement ou du domicile; ne l’activez que si c’est autorisé.
4. Si un VLAN est demandé, vérifiez où l’ID VLAN doit être défini : dans la VM, le commutateur virtuel ou un switch physique.

### Vérifier
Démarrez les VM, contrôlez leurs adresses avec `ipconfig /all` sous Windows ou `ip -br address` sous Linux, puis testez le ping. Si deux VM ne se voient pas, comparez leur réseau virtuel, leur VLAN, leur pare-feu et leur plan IP. L’instantané permet de revenir à l’état initial si le TP le demande.''',
    'Matériel physique': '''### À quoi ça sert ?
Le matériel physique est constitué des switchs, routeurs, câbles et postes réels. Une maquette physique applique les mêmes principes que Packet Tracer, mais une erreur peut toucher d’autres appareils si l’équipement est relié au réseau de l’établissement.

### Avant de brancher ou configurer
1. Utilisez uniquement les équipements réservés au TP et suivez les consignes de l’enseignant.
2. Repérez les étiquettes, les ports et les câbles. Notez quel poste est relié à chaque interface.
3. Sauvegardez ou photographiez la configuration existante avant tout changement. N’effacez pas la configuration d’un matériel partagé.
4. Appliquez les commandes une par une dans la console prévue. Vérifiez les messages d’erreur et les numéros d’interface réels.

### Vérifier avant de rendre
Sur un switch, contrôlez `show vlan brief` et `show interfaces trunk`; sur un routeur, `show ip interface brief` et `show ip route`. Testez d’abord les liens et les pings du périmètre du TP. Ne sauvegardez pas la configuration de démarrage (`copy running-config startup-config`) avant validation et accord de l’enseignant.''',
}


def _technology_course(analysis):
    technologies = analysis.get('detected', {}).get('technologies', [])
    out = [
        '# Cours sur les technologies repérées', '',
        ('Technologies reconnues dans les documents : ' + ', '.join(technologies) + '.') if technologies else 'Aucune technologie précise n’a été reconnue automatiquement; le cours présente les bases indispensables pour commencer un TP réseau.', '',
        'Le repérage automatique utilise des mots-clés. Il indique des pistes, pas une preuve que le sujet demande chaque technologie. Comparez les cours ci-dessous avec l’énoncé et ne configurez que ce qui est demandé.',
    ]
    if not technologies:
        out += [
            '', '## Bases réseau à connaître',
            'Une adresse IP identifie une machine; le masque indique quelles adresses appartiennent au même réseau. La passerelle est le routeur qui permet de joindre un autre réseau. Un switch relie les machines d’un réseau local; un routeur fait communiquer des réseaux différents.',
            'Pour vérifier un poste, regardez son adresse et son masque (`ipconfig /all` sous Windows, `ip -br address` et `ip route` sous Linux). Testez d’abord un ping vers une machine du même réseau, puis la passerelle. DHCP peut attribuer automatiquement les paramètres IP; DNS traduit un nom en adresse IP.',
            'Dans un TP, relevez les valeurs officielles, faites une sauvegarde, appliquez une étape à la fois et notez le résultat de chaque test. Le sujet de l’enseignant fait foi si une valeur diffère des exemples.',
        ]
    for index, technology in enumerate(technologies, 1):
        lessons = _TECHNOLOGY_COURSES.get(technology)
        if lessons is None:
            lessons = 'Cette technologie a été repérée par un mot-clé, mais le cours détaillé correspondant n’est pas encore intégré. Recherchez sa définition dans le cours fourni par votre enseignant; relevez son rôle, ses prérequis, les réglages à effectuer et les commandes de contrôle. Ne déduisez pas une configuration à partir du seul nom détecté.'
        out += ['', f'## {index}. {technology}', lessons]
    return '\n'.join(out) + '\n'


def _topology(vlans, networks):
    selected = vlans[:8] or [{'id': 10, 'name': 'VLAN_10'}, {'id': 20, 'name': 'VLAN_20'}]
    plans = []
    used_networks = []
    for index, item in enumerate(selected):
        net = None
        if index < len(networks):
            candidate = ipaddress.ip_network(networks[index], strict=False)
            if candidate.prefixlen >= 24 and not any(candidate.overlaps(previous) for previous in used_networks):
                net = candidate
        if net is None:
            start = item['id'] % 254 + 1
            candidates = [ipaddress.ip_network(f'192.168.{(start + step - 1) % 254 + 1}.0/24') for step in range(254)]
            candidates += [ipaddress.ip_network(f'10.250.{step}.0/24') for step in range(256)]
            net = next(candidate for candidate in candidates if not any(candidate.overlaps(previous) for previous in used_networks))
        used_networks.append(net)
        if net.num_addresses < 8:
            net = ipaddress.ip_network('192.168.' + str(10 + index) + '.0/24')
        gateway = ipaddress.IPv4Address(int(net.network_address) + 1)
        client = ipaddress.IPv4Address(int(net.network_address) + 2)
        server = ipaddress.IPv4Address(int(net.network_address) + 3) if net.num_addresses >= 8 else None
        switch_ip = ipaddress.IPv4Address(int(net.broadcast_address) - 1)
        plans.append({'id': item['id'], 'name': item['name'], 'network': str(net), 'gateway': str(gateway), 'client': str(client), 'server': str(server) if server else '', 'switch': str(switch_ip)})
    nodes = []
    links = []
    nodes.append({'id': 'sw1', 'name': 'SW-TP', 'kind': 'switch', 'address': plans[0]['switch'] + '/' + str(ipaddress.ip_network(plans[0]['network']).prefixlen), 'vlan': plans[0]['id'], 'x': 480, 'y': 240, 'enabled': True})
    if len(plans) > 1:
        gateways = {str(p['id']): p['gateway'] + '/' + str(ipaddress.ip_network(p['network']).prefixlen) for p in plans}
        nodes.append({'id': 'r1', 'name': 'R-INTERVLAN', 'kind': 'router', 'address': gateways[str(plans[0]['id'])], 'vlan': plans[0]['id'], 'x': 760, 'y': 240, 'enabled': True, 'routing': True, 'gateways': gateways})
        links.append({'id': 'trunk1', 'a': 'sw1', 'b': 'r1', 'mode': 'trunk', 'vlans': [p['id'] for p in plans], 'enabled': True})
    for index, p in enumerate(plans):
        prefix = ipaddress.ip_network(p['network']).prefixlen
        x = 90 + (index % 4) * 245
        y = 100 + (index // 4) * 230
        entries = [('pc', f'pc{index + 1}', f'PC-VLAN-{p["id"]}', p['client'])]
        if p['server']:
            entries.append(('server', f'srv{index + 1}', f'SRV-VLAN-{p["id"]}', p['server']))
        for offset, (kind, ident, name, address) in enumerate(entries):
            node = {'id': ident, 'name': name, 'kind': kind, 'address': address + '/' + str(prefix), 'gateway': p['gateway'] if len(plans) > 1 else '', 'vlan': p['id'], 'x': x, 'y': y + offset * 100, 'enabled': True}
            nodes.append(node)
            links.append({'id': 'l' + str(len(links) + 1), 'a': ident, 'b': 'sw1', 'mode': 'access', 'vlans': [p['id']], 'enabled': True})
    return {'version': 1, 'nodes': nodes, 'links': links}, plans


def _artifacts(analysis):
    vlans = analysis['detected']['vlans']
    network_list = analysis['detected']['networks']
    graph, plans = _topology(vlans, network_list)
    def pdf_artifact(name, kind, title, markdown, visual, subtitle):
        pdf = make_pdf(title, markdown, visual=visual, subtitle=subtitle)
        return {
            'name': name,
            'kind': kind,
            'contents': base64.b64encode(pdf).decode('ascii'),
            'encoding': 'base64',
            'mime': 'application/pdf',
        }

    def tech_doc_artifact(analysis, plans):
        blocks, facts = _technical_documentation(analysis, plans)
        pdf = make_document('Documentation technique du TP', blocks,
                            subtitle='Configuration détaillée, vérifications et éléments de preuve, illustrés avec les valeurs du sujet.',
                            facts=facts)
        return {'name': TECH_DOC_NAME, 'kind': 'Documentation technique et éléments de preuve',
                'contents': base64.b64encode(pdf).decode('ascii'), 'encoding': 'base64', 'mime': 'application/pdf'}

    artifacts = [
        pdf_artifact(
            'guide-debutant-demarrer-ici.pdf', 'Guide débutant illustré',
            'Guide débutant — commencer ici', _beginner_guide(analysis, plans),
            'overview', 'Guide de démarrage avec étapes simples, repères et vérifications.'
        ),
        tech_doc_artifact(analysis, plans),
        pdf_artifact(
            'cours-technologies-tp.pdf', 'Cours débutant des technologies détectées',
            'Cours sur les technologies repérées', _technology_course(analysis),
            'overview', 'Cours adapté aux technologies détectées dans les documents du TP.'
        ),
        {'name': 'topologie-netlab.json', 'kind': 'Topologie importable dans NetLab', 'contents': json.dumps(graph, ensure_ascii=False, indent=2) + '\n'},
        pdf_artifact(
            'plan-packet-tracer.pdf', 'Guide illustré Cisco Packet Tracer',
            'Construire la maquette dans Cisco Packet Tracer', _packet_tracer_guide(plans),
            'packet_tracer', 'Pas à pas pour placer, relier, configurer et tester la maquette.'
        ),
        pdf_artifact(
            'checklist-vm-machines.pdf', 'Guide illustré VM et machines',
            'Régler les VM et machines — pas à pas', _machine_guide(analysis, plans),
            'machines', 'Étapes pour raccorder les VM, régler IP et vérifier le réseau.'
        ),
        {'name': 'switch-ios.txt', 'kind': 'Configuration Cisco IOS', 'contents': _switch_config(plans)},
    ]
    if len(plans) > 1:
        artifacts.append({'name': 'routeur-intervlan-ios.txt', 'kind': 'Configuration Cisco IOS', 'contents': _router_config(plans)})
    return artifacts


# ---------------------------------------------------------------------------
# Documentation technique et éléments de preuve (remplace l'ancienne analyse)
# ---------------------------------------------------------------------------
TECH_DOC_NAME = 'documentation-technique-tp.pdf'


def _short_port(port):
    return port.replace('GigabitEthernet', 'Gig').replace('FastEthernet', 'Fa')


def _ios_vlan_name(plan):
    if plan['id'] == 1:
        return 'default'
    return re.sub(r'[^A-Za-z0-9_-]', '_', plan['name'])[:30] or f'VLAN{plan["id"]:04d}'


def _ios_session(config_text, start_host):
    """Rejoue un fichier de configuration IOS sous forme de session console attendue."""
    host, mode, out = start_host, 'user', []
    suffix = {'user': '>', 'priv': '#', 'config': '(config)#', 'vlan': '(config-vlan)#', 'if': '(config-if)#', 'subif': '(config-subif)#'}
    current_if = ''
    for raw in config_text.splitlines():
        command = raw.strip()
        if not command or command.startswith('!'):
            continue
        if command.startswith('show '):
            break
        out.append(('cmd', host + suffix[mode] + command))
        if command == 'enable':
            mode = 'priv'
        elif command == 'configure terminal':
            out.append(('out', 'Enter configuration commands, one per line.  End with CNTL/Z.'))
            mode = 'config'
        elif command.startswith('hostname '):
            host = command.split(None, 1)[1]
        elif command.startswith('vlan '):
            mode = 'vlan'
        elif command.startswith('interface '):
            current_if = command.split(None, 1)[1]
            mode = 'subif' if '.' in current_if else 'if'
        elif command == 'exit':
            mode = 'config'
        elif command == 'end':
            mode = 'priv'
            out.append(('out', '%SYS-5-CONFIG_I: Configured from console by console'))
        elif command == 'no shutdown' and start_host == 'Router' and current_if:
            out.append(('out', ''))
            out.append(('out', f'%LINK-5-CHANGED: Interface {current_if}, changed state to up'))
            if '.' not in current_if:
                out.append(('out', ''))
                out.append(('out', f'%LINEPROTO-5-UPDOWN: Line protocol on Interface {current_if}, changed state to up'))
    return out, host


def _show_vlan_brief(prompt, plans, ports, has_trunk):
    assigned = {}
    for plan in plans:
        assigned.setdefault(plan['id'], []).extend(_short_port(p) for p in ports[plan['id']].values())
    used = {p for values in assigned.values() for p in values}
    free = [f'Fa0/{i}' for i in range(1, 25) if f'Fa0/{i}' not in used] + (['Gig0/2'] if has_trunk else ['Gig0/1', 'Gig0/2'])
    rows = [(1, 'default', 'active', free + assigned.get(1, []))]
    for plan in sorted(plans, key=lambda p: p['id']):
        if plan['id'] == 1 or 1002 <= plan['id'] <= 1005:
            continue
        rows.append((plan['id'], _ios_vlan_name(plan), 'active', assigned[plan['id']]))
    for ident, name in ((1002, 'fddi-default'), (1003, 'token-ring-default'), (1004, 'fddinet-default'), (1005, 'trnet-default')):
        rows.append((ident, name, 'act/unsup', assigned.get(ident, [])))
    lines = [('cmd', prompt + 'show vlan brief'), ('out', ''),
             ('out', 'VLAN Name                             Status    Ports'),
             ('out', '---- -------------------------------- --------- -------------------------------')]
    for ident, name, status, port_list in rows:
        chunks, current = [], ''
        for port in port_list:
            candidate = port if not current else current + ', ' + port
            if len(candidate) > 31:
                chunks.append(current + ',')
                current = port
            else:
                current = candidate
        chunks.append(current)
        lines.append(('out', f'{ident:<4} {name:<32} {status:<9} {chunks[0]}'))
        lines.extend(('out', ' ' * 48 + chunk) for chunk in chunks[1:])
    return lines


def _show_trunk(prompt, plans):
    allowed = ','.join(str(p['id']) for p in sorted(plans, key=lambda p: p['id']))
    lines = [('cmd', prompt + 'show interfaces trunk'),
             ('out', 'Port        Mode         Encapsulation  Status        Native vlan'),
             ('out', 'Gig0/1      on           802.1q         trunking      1'), ('out', '')]
    for heading in ('Vlans allowed on trunk', 'Vlans allowed and active in management domain', 'Vlans in spanning tree forwarding state and not pruned'):
        lines += [('out', f'Port        {heading}'), ('out', f'Gig0/1      {allowed}'), ('out', '')]
    return lines


def _show_ip_brief(prompt, plans):
    lines = [('cmd', prompt + 'show ip interface brief'),
             ('out', 'Interface              IP-Address      OK? Method Status                Protocol'),
             ('out', f'{"GigabitEthernet0/0":<23}{"unassigned":<16}YES unset  {"up":<22}up')]
    for plan in plans:
        lines.append(('out', f'{"GigabitEthernet0/0." + str(plan["id"]):<23}{plan["gateway"]:<16}YES manual {"up":<22}up'))
    lines.append(('out', f'{"GigabitEthernet0/1":<23}{"unassigned":<16}YES unset  {"administratively down":<22}down'))
    lines.append(('out', f'{"Vlan1":<23}{"unassigned":<16}YES unset  {"administratively down":<22}down'))
    return lines


def _show_ip_route(prompt, plans):
    lines = [('cmd', prompt + 'show ip route'),
             ('out', 'Codes: L - local, C - connected, S - static, R - RIP, M - mobile, B - BGP'),
             ('out', '       D - EIGRP, EX - EIGRP external, O - OSPF, IA - OSPF inter area'),
             ('out', '       * - candidate default, U - per-user static route, o - ODR'), ('out', ''),
             ('out', 'Gateway of last resort is not set'), ('out', '')]
    for plan in plans:
        net = ipaddress.ip_network(plan['network'])
        lines.append(('out', f'     {net} is variably subnetted, 2 subnets, 2 masks'))
        lines.append(('out', f'C       {net} is directly connected, GigabitEthernet0/0.{plan["id"]}'))
        lines.append(('out', f'L       {plan["gateway"]}/32 is directly connected, GigabitEthernet0/0.{plan["id"]}'))
    return lines


def _pc_ping(target, ttl, first_lost=False):
    lines = [('cmd', f'C:\\>ping {target}'), ('out', ''), ('out', f'Pinging {target} with 32 bytes of data:'), ('out', '')]
    received = 4
    for i in range(4):
        if first_lost and i == 0:
            lines.append(('out', 'Request timed out.'))
            received -= 1
        else:
            lines.append(('out', f'Reply from {target}: bytes=32 time<1ms TTL={ttl}'))
    lost = 4 - received
    lines += [('out', ''), ('out', f'Ping statistics for {target}:'),
              ('out', f'    Packets: Sent = 4, Received = {received}, Lost = {lost} ({lost * 25}% loss),'),
              ('out', 'Approximate round trip times in milli-seconds:'),
              ('out', '    Minimum = 0ms, Maximum = 0ms, Average = 0ms'), ('out', '')]
    return lines


def _pc_ipconfig(plan, has_router):
    return [('cmd', 'C:\\>ipconfig'), ('out', ''), ('out', 'FastEthernet0 Connection:(default port)'), ('out', ''),
            ('out', '   Connection-specific DNS Suffix..: '),
            ('out', f'   IPv4 Address....................: {plan["client"]}'),
            ('out', f'   Subnet Mask.....................: {_plan_mask(plan)}'),
            ('out', f'   Default Gateway.................: {plan["gateway"] if has_router else "0.0.0.0"}'), ('out', '')]


def _connectivity_tests(plans):
    """Liste ordonnée des tests de connectivité attendus : (source, destination, ip, ttl, attendu, premier perdu)."""
    has_router = len(plans) > 1
    tests = []
    for index, plan in enumerate(plans):
        pc = f'PC-VLAN-{plan["id"]}'
        if plan['server']:
            tests.append((pc, f'SRV-VLAN-{plan["id"]}', plan['server'], 128, 'Réponses (même VLAN)', False))
        if has_router:
            tests.append((pc, f'R-INTERVLAN ({plan["gateway"]})', plan['gateway'], 255, 'Réponses (passerelle)', False))
            other = plans[(index + 1) % len(plans)]
            tests.append((pc, f'PC-VLAN-{other["id"]}', other['client'], 127, 'Réponses via le routeur (TTL 127)', True))
    return tests


_PROOF_HINTS = [
    (r'(?i)\bping|connectivit|communiqu|joindre', 'ping'), (r'(?i)trunk|802\.1q', 'trunk'),
    (r'(?i)rout|passerelle|inter.?vlan', 'route'), (r'(?i)\bdns\b|r[ée]soudre|nslookup', 'dns'),
    (r'(?i)sauvegard|enregistr', 'save'), (r'(?i)adress|\bip\b|masque|ipv4', 'ip'),
    (r'(?i)\bvlan|\bport|interface|switch|commutateur', 'vlan'), (r'(?i)test|v[ée]rifi', 'ping'),
]


def _technical_documentation(analysis, plans):
    """Construit les blocs de la documentation technique illustrée."""
    has_router = len(plans) > 1
    ports = _access_ports(plans)
    vlans_label = ', '.join(f'VLAN {p["id"]} ({p["name"]})' for p in plans)
    pkt_name = 'Nom_Prenom_TP.pkt'
    figures, numbers = [], {}

    def figure(key, kind, data, caption):
        number = len(figures) + 1
        data = dict(data)
        data['caption'] = f'Figure {number} · {caption} Visuel reconstitué à partir des valeurs du sujet : refaites la commande et remplacez-le par votre propre capture.'
        figures.append((kind, data))
        numbers.setdefault(key, number)
        return number

    def ref(key):
        return f'figure {numbers[key]}' if key in numbers else 'capture à réaliser'

    # --- figures, créées dans l'ordre où elles apparaissent --------------------
    endpoints = []
    for index, plan in enumerate(plans):
        prefix = ipaddress.ip_network(plan['network']).prefixlen
        zone = f'VLAN {plan["id"]} {plan["name"]} · {plan["network"]}'
        endpoints.append({'name': f'PC-VLAN-{plan["id"]}', 'kind': 'pc', 'zone': zone, 'color': index,
                          'lines': [f'{plan["client"]}/{prefix}', f'Fa0 - {_short_port(ports[plan["id"]]["pc"])}']})
        if plan['server']:
            endpoints.append({'name': f'SRV-VLAN-{plan["id"]}', 'kind': 'server', 'zone': zone, 'color': index,
                              'lines': [f'{plan["server"]}/{prefix}', f'Fa0 - {_short_port(ports[plan["id"]]["server"])}']})
    router = None
    if has_router:
        router = {'name': 'R-INTERVLAN', 'lines': ['Routeur 1941 · router-on-a-stick'] + [f'G0/0.{p["id"]} : {p["gateway"]}' for p in plans[:2]]}
    figure('topology', 'topology', {
        'title': f'{pkt_name} - vue logique',
        'switch': {'name': 'SW-TP', 'lines': ['Switch 2960 · ' + str(len(plans)) + ' VLAN', 'Ports d’accès Fa0/1 à Fa0/' + str(sum(len(v) for v in ports.values()))]},
        'router': router, 'endpoints': endpoints,
        'trunk_label': ('Gig0/1 - G0/0 · trunk 802.1Q · VLAN ' + ','.join(str(p['id']) for p in plans)) if has_router else '',
    }, 'Topologie logique de la maquette : équipements, liaisons, ports et adresses du plan d’adressage.')

    switch_session, switch_host = _ios_session(_switch_config(plans), 'Switch')
    figure('switch_config', 'console', {'title': 'SW-TP', 'lines': switch_session, 'style': 'ios'},
           'Session de configuration du switch : création des VLAN, ports d’accès' + (' et trunk.' if has_router else '.'))
    sw_prompt = switch_host + '#'
    figure('vlan', 'console', {'title': 'SW-TP', 'lines': _show_vlan_brief(sw_prompt, plans, ports, has_router), 'style': 'ios'},
           'show vlan brief : chaque VLAN du sujet existe et contient ses ports d’accès.')
    if has_router:
        figure('trunk', 'console', {'title': 'SW-TP', 'lines': _show_trunk(sw_prompt, plans), 'style': 'ios'},
               'show interfaces trunk : le lien Gig0/1 vers le routeur est en mode trunk et transporte les VLAN autorisés.')
        router_session, router_host = _ios_session(_router_config(plans), 'Router')
        figure('router_config', 'console', {'title': 'R-INTERVLAN', 'lines': router_session, 'style': 'ios'},
               'Session de configuration du routeur : sous-interfaces 802.1Q et adresses des passerelles.')
        rp = router_host + '#'
        figure('route', 'console', {'title': 'R-INTERVLAN', 'lines': _show_ip_brief(rp, plans) + [('out', '')] + _show_ip_route(rp, plans), 'style': 'ios'},
               'show ip interface brief et show ip route : les sous-interfaces sont up/up et chaque réseau est directement connecté.')
    shown = plans[:4]
    for start in range(0, len(shown), 2):
        items = []
        for plan in shown[start:start + 2]:
            items.append({'title': f'PC-VLAN-{plan["id"]}', 'dhcp': False, 'fields': [
                ('IPv4 Address', plan['client']), ('Subnet Mask', _plan_mask(plan)),
                ('Default Gateway', plan['gateway'] if has_router else '0.0.0.0'), ('DNS Server', plan['server'] or '0.0.0.0')]})
        figure('ip', 'ipconfig', {'items': items}, 'Desktop > IP Configuration : adressage statique des postes '
               + ', '.join(f'PC-VLAN-{p["id"]}' for p in shown[start:start + 2]) + '.')
    tests = _connectivity_tests(plans)
    for plan in plans[:3]:
        pc = f'PC-VLAN-{plan["id"]}'
        lines = _pc_ipconfig(plan, has_router)
        for source, _dest, ip, ttl, _expected, first_lost in tests:
            if source == pc:
                lines += _pc_ping(ip, ttl, first_lost)
        figure('ping', 'console', {'title': pc, 'lines': lines, 'style': 'pc'},
               f'Desktop > Command Prompt de {pc} : ipconfig puis tests ping.'
               + (' Le premier ping vers un autre VLAN peut être perdu le temps de la résolution ARP ; c’est normal.' if has_router else ''))
    if tests:
        rows = [('Successful', source.split(' ')[0], dest.split(' ')[0], 'ICMP', f'{i * 2:.3f}') for i, (source, dest, *_rest) in enumerate(tests)]
        figure('pdu', 'pdu', {'title': 'Simple PDU · liste des événements', 'rows': rows},
               'Liste des PDU simples : chaque test de connectivité doit afficher Successful.')
    if has_router:
        save = [('cmd', 'SW-TP#copy running-config startup-config'), ('out', 'Destination filename [startup-config]? '), ('out', 'Building configuration...'), ('out', '[OK]'), ('out', ''),
                ('note', '--- même commande sur le routeur ---'),
                ('cmd', 'R-INTERVLAN#copy running-config startup-config'), ('out', 'Destination filename [startup-config]? '), ('out', 'Building configuration...'), ('out', '[OK]')]
    else:
        save = [('cmd', 'SW-TP#copy running-config startup-config'), ('out', 'Destination filename [startup-config]? '), ('out', 'Building configuration...'), ('out', '[OK]')]
    figure('save', 'console', {'title': 'SW-TP' + (' et R-INTERVLAN' if has_router else ''), 'lines': save, 'style': 'ios'},
           'Sauvegarde de la configuration après vérification.')
    queue = list(figures)

    def take(n=1):
        return [queue.pop(0) for _ in range(n) if queue]

    # --- texte -----------------------------------------------------------------
    blocks = []
    technologies = analysis['detected']['technologies']
    intro = ['## 1. Objet du document',
             'Cette documentation décrit la maquette réseau du TP, la configuration attendue de chaque équipement et les éléments de preuve qui montrent que chaque consigne est réalisée. Les valeurs (VLAN, réseaux, adresses, ports, noms) sont reprises du sujet déposé ; quand le sujet ne les donne pas, elles sont proposées par l’assistant et signalées comme telles.',
             'Les figures marquées « visuel reconstitué » montrent le résultat attendu dans le simulateur et dans les consoles. Elles servent de modèle : pour votre rendu, refaites chaque commande et faites vos propres captures, car une reconstitution n’est pas une preuve de votre travail.', '',
             '### Fichiers analysés']
    intro.append('| Fichier | Lecture |')
    intro.append('|---|---|')
    intro.extend(f'| {f["name"]} | {f["status"]}' + (f' ({f["characters"]} caractères)' if f['characters'] else '') + ' |' for f in analysis['files'])
    if not analysis['files']:
        intro.append('| aucun | |')
    if analysis.get('request'):
        intro += ['', '### Demande complémentaire', analysis['request']]
    if analysis.get('warnings'):
        intro += ['', '### Points à confirmer avec le sujet', *[f'- {w}' for w in analysis['warnings']]]
    intro += ['', '### Technologies concernées', ', '.join(technologies) + '.' if technologies else 'Aucune technologie reconnue automatiquement ; la documentation couvre la base switch, VLAN et adressage.']
    blocks.append(('md', '\n'.join(intro)))

    archi = ['', '## 2. Architecture de la maquette',
             f'La maquette comporte un switch d’accès SW-TP{" relié par un trunk 802.1Q à un routeur R-INTERVLAN qui assure le routage entre les VLAN (router-on-a-stick)" if has_router else " ; avec un seul VLAN, aucun routeur n’est nécessaire"}. Chaque VLAN regroupe un poste et, si le réseau le permet, un serveur. La figure suivante est la vue logique à obtenir dans le simulateur.']
    blocks.append(('md', '\n'.join(archi)))
    blocks += take()
    equip = ['### Inventaire des équipements', '| Équipement | Modèle conseillé | Interfaces utilisées | Adresse IP | Rôle |', '|---|---|---|---|---|']
    all_ports = ', '.join(_short_port(p) for plan in plans for p in ports[plan['id']].values())
    equip.append(f'| SW-TP | Switch 2960 | {all_ports}' + (', Gig0/1 (trunk)' if has_router else '') + ' | aucune (switch de niveau 2) | Commutation et séparation des VLAN |')
    if has_router:
        equip.append('| R-INTERVLAN | Routeur 1941 | G0/0 et sous-interfaces ' + ', '.join(f'G0/0.{p["id"]}' for p in plans) + ' | ' + ', '.join(p['gateway'] for p in plans) + ' | Passerelle de chaque VLAN, routage inter-VLAN |')
    for plan in plans:
        equip.append(f'| PC-VLAN-{plan["id"]} | PC | Fa0 vers {_short_port(ports[plan["id"]]["pc"])} | {plan["client"]} | Poste client du VLAN {plan["id"]} |')
        if plan['server']:
            equip.append(f'| SRV-VLAN-{plan["id"]} | Server | Fa0 vers {_short_port(ports[plan["id"]]["server"])} | {plan["server"]} | Serveur du VLAN {plan["id"]} |')
    equip += ['', '### Plan d’adressage', '| VLAN | Nom | Réseau | Masque | Passerelle | Poste | Serveur |', '|---|---|---|---|---|---|---|']
    for plan in plans:
        equip.append(f'| {plan["id"]} | {plan["name"]} | {plan["network"]} | {_plan_mask(plan)} | {plan["gateway"] if has_router else "aucune"} | {plan["client"]} | {plan["server"] or "aucun"} |')
    detected_nets = analysis['detected']['networks']
    equip.append('')
    equip.append(('Réseaux lus dans le sujet : ' + ', '.join(detected_nets) + '. ') if detected_nets else 'Aucun réseau n’a été lu dans le sujet : les réseaux ci-dessus sont des propositions à remplacer par ceux de l’énoncé. ')
    equip[-1] += 'Convention retenue : la première adresse de chaque réseau est la passerelle, la deuxième le poste et la troisième le serveur.'
    blocks.append(('md', '\n'.join(equip)))

    sw = ['', '## 3. Configuration du switch SW-TP',
          'Le switch est configuré en mode console (onglet CLI). Les VLAN sont créés puis chaque port d’accès est affecté à son VLAN ; spanning-tree portfast accélère la mise en service des ports reliés aux postes.' + (' Le port Gig0/1 est configuré en trunk pour transporter les VLAN ' + ', '.join(str(p['id']) for p in plans) + ' vers le routeur.' if has_router else ''),
          'Preuve attendue : la session de configuration sans message d’erreur (% Invalid input), puis la commande de vérification.']
    blocks.append(('md', '\n'.join(sw)))
    blocks += take()
    blocks.append(('md', '### Vérification des VLAN\nLa commande `show vlan brief` est la preuve principale : chaque VLAN du sujet doit apparaître avec l’état active et les bons ports. Un port absent de la ligne de son VLAN indique une erreur d’affectation.'))
    blocks += take()
    if has_router:
        blocks.append(('md', '### Vérification du trunk\nLa commande `show interfaces trunk` prouve que le lien vers le routeur est un trunk 802.1Q et que tous les VLAN nécessaires sont autorisés. Un VLAN absent de la liste « allowed » ne pourra pas joindre sa passerelle.'))
        blocks += take()
        rt = ['', '## 4. Configuration du routeur R-INTERVLAN',
              'Le routeur utilise une seule interface physique (G0/0) découpée en sous-interfaces, une par VLAN. Chaque sous-interface reçoit l’encapsulation dot1Q du VLAN et l’adresse de la passerelle. L’interface physique doit être activée par no shutdown, sinon toutes les sous-interfaces restent down.',
              '| Sous-interface | Encapsulation | Adresse | Masque |', '|---|---|---|---|']
        rt += [f'| G0/0.{p["id"]} | dot1Q {p["id"]} | {p["gateway"]} | {_plan_mask(p)} |' for p in plans]
        blocks.append(('md', '\n'.join(rt)))
        blocks += take()
        blocks.append(('md', '### Vérification du routage\n`show ip interface brief` doit afficher up / up pour G0/0 et chaque sous-interface. `show ip route` doit lister chaque réseau de VLAN en route directement connectée (code C) : c’est la preuve que le routeur peut acheminer le trafic entre les VLAN.'))
        blocks += take()
    n = 5 if has_router else 4
    pcs = ['', f'## {n}. Configuration des postes',
           'Chaque poste reçoit une adresse statique dans le menu Desktop > IP Configuration. ' + ('La passerelle est l’adresse de la sous-interface du routeur pour le VLAN du poste.' if has_router else 'Sans routeur, la passerelle reste vide.') + ' Les captures de la fenêtre de configuration et de la commande ipconfig prouvent l’adressage.']
    blocks.append(('md', '\n'.join(pcs)))
    while queue and queue[0][0] == 'ipconfig':
        blocks += take()
    if len(plans) > 4:
        blocks.append(('md', 'Les postes des VLAN suivants se configurent de la même façon avec les valeurs du plan d’adressage.'))
    n += 1
    blocks.append(('md', f'## {n}. Tests de connectivité\nLes tests se font du plus proche au plus lointain : même VLAN, puis passerelle, puis autre VLAN. Ouvrez Desktop > Command Prompt sur chaque poste. Les consoles ci-dessous montrent les résultats attendus pour ' + ', '.join(f'PC-VLAN-{p["id"]}' for p in plans[:3]) + '.'))
    while queue and queue[0][0] == 'console' and queue[0][1]['style'] == 'pc':
        blocks += take()
    if tests:
        blocks.append(('md', 'Dans le simulateur, l’outil « Add Simple PDU » (enveloppe) permet de rejouer les mêmes tests : cliquez sur la source puis sur la destination. La liste des événements constitue une preuve synthétique.'))
        blocks += take()
        table = ['### Synthèse des tests', '| N° | Source | Destination | Commande | Résultat attendu |', '|---|---|---|---|---|']
        table += [f'| {i} | {source} | {dest} | ping {ip} | {expected} |' for i, (source, dest, ip, _ttl, expected, _f) in enumerate(tests, 1)]
        blocks.append(('md', '\n'.join(table)))
    else:
        blocks.append(('md', 'Aucun test inter-machine n’est possible avec cette maquette minimale : ajoutez une deuxième machine dans le VLAN pour tester un ping.'))
    n += 1
    blocks.append(('md', f'## {n}. Sauvegarde et rendu\nUne fois toutes les vérifications réussies, enregistrez la configuration de chaque équipement, puis le fichier du simulateur avec `File > Save As`.'))
    blocks += take()
    services = [t for t in technologies if t in ('DHCP', 'DNS', 'Active Directory', 'SSH', 'ACL / filtrage', 'NAT', 'Linux', 'Windows Server')]
    if services:
        n += 1
        svc = [f'## {n}. Services repérés dans le sujet', 'Ces services sont mentionnés dans les documents. Leur configuration dépend de l’énoncé ; voici la preuve à fournir pour chacun.',
               '| Service | Commande ou écran de preuve | Ce que la capture doit montrer |', '|---|---|---|']
        proofs = {
            'DHCP': ('ipconfig /all sur un poste en DHCP', 'une adresse reçue dans la bonne plage et l’adresse du serveur DHCP'),
            'DNS': ('nslookup <nom> sur un poste', 'le nom demandé résolu vers l’adresse du serveur attendu'),
            'Active Directory': ('Utilisateurs et ordinateurs Active Directory', 'les OU, groupes et comptes créés selon le sujet'),
            'SSH': ('ssh -l <utilisateur> <adresse> depuis un poste', 'la connexion acceptée et l’invite de l’équipement'),
            'ACL / filtrage': ('show access-lists puis un ping refusé', 'les compteurs de correspondance et le trafic bloqué'),
            'NAT': ('show ip nat translations', 'les traductions créées pendant un test'),
            'Linux': ('ip -br address et ip route', 'l’adresse, le masque et la passerelle de la machine'),
            'Windows Server': ('ipconfig /all et le Gestionnaire de serveur', 'les rôles installés et l’adressage du serveur'),
        }
        svc += [f'| {s} | {proofs[s][0]} | {proofs[s][1]} |' for s in services]
        blocks.append(('md', '\n'.join(svc)))
    n += 1
    grid = [f'## {n}. Grille des éléments de preuve', 'Cochez chaque ligne quand votre capture est faite. La colonne « Modèle » renvoie à la figure qui montre le résultat attendu.',
            '| N° | Preuve | Ce qu’elle démontre | Où la produire | Modèle |', '|---|---|---|---|---|',
            f'| P1 | Topologie complète | Équipements, câblage et noms conformes | Espace de travail logique | {ref("topology")} |',
            f'| P2 | show vlan brief | VLAN {", ".join(str(p["id"]) for p in plans)} créés, ports affectés | CLI de SW-TP | {ref("vlan")} |']
    k = 3
    if has_router:
        grid.append(f'| P{k} | show interfaces trunk | Trunk 802.1Q actif vers le routeur | CLI de SW-TP | {ref("trunk")} |')
        grid.append(f'| P{k + 1} | show ip interface brief et show ip route | Passerelles actives, réseaux connectés | CLI de R-INTERVLAN | {ref("route")} |')
        k += 2
    grid.append(f'| P{k} | IP Configuration et ipconfig | Adressage statique correct des postes | Desktop de chaque PC | {ref("ip")} |')
    grid.append(f'| P{k + 1} | Pings réussis | Connectivité {"intra et inter-VLAN" if has_router else "dans le VLAN"} | Command Prompt des PC | {ref("ping")} |')
    k += 2
    if tests:
        grid.append(f'| P{k} | Liste des PDU | Tous les tests en Successful | Mode simulation / PDU | {ref("pdu")} |')
        k += 1
    grid.append(f'| P{k} | copy running-config startup-config | Configuration conservée au redémarrage | CLI de chaque équipement | {ref("save")} |')
    blocks.append(('md', '\n'.join(grid)))
    if analysis['requirements']:
        n += 1
        corr = [f'## {n}. Correspondance entre consignes et preuves', 'Chaque consigne repérée dans le sujet est reliée à la preuve qui la démontre.', '| Consigne du sujet | Preuve proposée |', '|---|---|']
        for requirement in analysis['requirements']:
            key = next((k for pattern, k in _PROOF_HINTS if re.search(pattern, requirement)), None)
            label = {'vlan': 'show vlan brief', 'trunk': 'show interfaces trunk', 'route': 'show ip route' if has_router else 'ping dans le VLAN',
                     'ping': 'pings des postes', 'ip': 'IP Configuration et ipconfig', 'save': 'copy running-config startup-config',
                     'dns': 'nslookup <nom> sur un poste'}.get(key)
            target = {'route': 'route' if has_router else 'ping', 'trunk': 'trunk' if has_router else 'vlan'}.get(key, key)
            proof = f'{label} ({ref(target)})' if label else 'capture de l’écran qui montre le résultat de la consigne'
            corr.append(f'| {requirement.replace("|", "/")} | {proof} |')
        blocks.append(('md', '\n'.join(corr)))
    n += 1
    blocks.append(('md', f'## {n}. Limites\n- Les visuels sont dessinés par NetLab à partir des valeurs du sujet ; ils ne sont pas des captures et ne doivent pas être rendus comme preuves.\n- Les numéros de ports, modèles et noms d’équipements sont des propositions cohérentes avec `switch-ios.txt`' + (' et `routeur-intervlan-ios.txt`' if has_router else '') + ' ; adaptez-les si le sujet en impose d’autres.\n- Les affichages exacts peuvent varier légèrement selon la version du simulateur et le modèle d’équipement.'))
    facts = [
        ('VLAN', vlans_label),
        ('Réseaux', ', '.join(p['network'] for p in plans)),
        ('Équipements', '1 switch' + (', 1 routeur' if has_router else '') + f', {sum(len(v) for v in ports.values())} postes et serveurs'),
        ('Technologies', ', '.join(technologies) or 'à confirmer dans le sujet'),
        ('Figures', f'{len(figures)} visuels reconstitués (simulateur, consoles IOS, invites de commande)'),
        ('Preuves', 'grille de preuves à cocher et correspondance consignes / preuves'),
    ]
    return blocks, facts


def _switch_config(plans):
    out = ['! NetLab SIO — proposition à relire avant utilisation', '! Vérifier le modèle et les interfaces (Fa0/x, Gi0/x) avant collage.', 'enable', 'configure terminal', 'hostname SW-TP']
    for p in plans:
        out += [f'vlan {p["id"]}']
        if p['id'] != 1 and not 1002 <= p['id'] <= 1005:
            out.append(f' name {re.sub(r"[^A-Za-z0-9_-]", "_", p["name"])[:30]}')
        out.append('exit')
    port = 1
    for p in plans:
        count = 2 if p['server'] else 1
        for _ in range(count):
            out += [f'interface FastEthernet0/{port}', f' description ACCES_VLAN_{p["id"]}', ' switchport mode access', f' switchport access vlan {p["id"]}', ' spanning-tree portfast', ' no shutdown', 'exit']
            port += 1
    if len(plans) > 1:
        out += ['interface GigabitEthernet0/1', ' description TRUNK_VERS_ROUTEUR', ' switchport mode trunk', ' switchport trunk allowed vlan ' + ','.join(str(p['id']) for p in plans), ' no shutdown', 'exit']
    out += ['end', 'show vlan brief', 'show interfaces trunk', '! Sauvegarder uniquement après vérification : copy running-config startup-config', '']
    return '\n'.join(out)


def _router_config(plans):
    out = ['! NetLab SIO — router-on-a-stick, à relire avant utilisation', '! Vérifier que G0/0 est le port relié au switch.', 'enable', 'configure terminal', 'hostname R-INTERVLAN', 'interface GigabitEthernet0/0', ' no shutdown', 'exit']
    for p in plans:
        prefix = ipaddress.ip_network(p['network']).prefixlen
        out += [f'interface GigabitEthernet0/0.{p["id"]}', f' encapsulation dot1Q {p["id"]}', f' ip address {p["gateway"]} {ipaddress.IPv4Network("0.0.0.0/" + str(prefix)).netmask}', ' no shutdown', 'exit']
    out += ['end', 'show ip interface brief', 'show ip route', '! Vérifier les pings avant toute sauvegarde.', '']
    return '\n'.join(out)


def _plan_mask(plan):
    prefix = ipaddress.ip_network(plan['network']).prefixlen
    return str(ipaddress.IPv4Network('0.0.0.0/' + str(prefix)).netmask)


def _access_ports(plans):
    ports = {}
    next_port = 1
    for plan in plans:
        ports[plan['id']] = {'pc': f'FastEthernet0/{next_port}'}
        next_port += 1
        if plan['server']:
            ports[plan['id']]['server'] = f'FastEthernet0/{next_port}'
            next_port += 1
    return ports


def _beginner_guide(analysis, plans):
    has_router = len(plans) > 1
    out = [
        '# Guide débutant — commencer ici', '',
        'Ce guide donne l’ordre des opérations. Gardez le sujet original ouvert : les valeurs détectées par l’assistant sont des propositions à comparer au sujet.', '',
        '## Étape 1 — Comprendre le dossier',
        '1. Ouvrez `documentation-technique-tp.pdf` : il décrit la maquette, les configurations et les preuves à fournir.',
        '2. Ouvrez `plan-packet-tracer.pdf` pour créer le réseau simulé, ou `checklist-vm-machines.pdf` pour régler les VM et machines.',
        '3. Si un avertissement dit qu’une valeur est à confirmer, cherchez-la dans le sujet ou demandez à votre enseignant. Ne devinez pas le nom d’un domaine, un mot de passe ou un port.',
        '4. En cas de différence entre le sujet et les valeurs proposées, le sujet fait foi.', '',
        '## Étape 2 — Protéger votre travail',
        '1. Faites une copie du dossier du TP avant de commencer.',
        '2. Pour une machine virtuelle, créez un instantané (snapshot) avant de changer son réseau ou son adresse IP.',
        '3. Ne branchez pas un routeur ou un switch de TP au réseau de l’établissement ou de votre domicile sans autorisation.', '',
        '## Étape 3 — Construire et configurer dans l’ordre',
        '1. Commencez par la maquette Packet Tracer si le sujet en demande une.',
        '2. Configurez d’abord le switch : les VLAN et les ports d’accès.',
        '3. S’il y a plusieurs VLAN, configurez ensuite le routeur et son trunk.',
        '4. Attribuez ensuite les adresses IP aux PC et serveurs.',
        '5. Installez les services demandés (par exemple DNS, DHCP ou Active Directory) seulement après que les pings IP fonctionnent.',
        '6. Suivez `checklist-vm-machines.pdf` si le sujet utilise des VM ou du matériel physique.', '',
        '## Étape 4 — Vérifier chaque palier',
        '1. Vérifiez que les câbles ou cartes réseau sont connectés.',
        '2. Vérifiez l’adresse IP et le masque de chaque machine.',
        '3. Testez d’abord un ping entre deux machines du même VLAN.',
        ('4. Testez ensuite la passerelle, puis une machine d’un autre VLAN.' if has_router else '4. Dans cette maquette à un seul VLAN, aucune passerelle n’est prévue ; testez le ping vers le serveur du même VLAN.'),
        '5. Testez enfin les noms DNS ou les connexions aux services si le sujet les demande.',
        '6. Si un résultat n’est pas celui attendu, utilisez la partie « Dépannage » des guides avant de passer à la suite.', '',
        '## Étape 5 — Garder les preuves et rendre le travail',
        '1. Faites les captures d’écran demandées dans le sujet.',
        '2. Gardez les sorties de commandes et les configurations finales.',
        '3. Dans Packet Tracer, utilisez `Fichier > Enregistrer sous` et donnez un nom clair au fichier `.pkt`.',
        '4. Vérifiez que le fichier enregistré s’ouvre avant de le rendre.', '',
        '## Petit vocabulaire',
        '- **Switch** : relie les équipements d’un même réseau local.',
        '- **VLAN** : sépare logiquement des groupes d’équipements sur le switch.',
        '- **Routeur / passerelle** : permet à un équipement de joindre un autre réseau.',
        '- **Adresse IP** : adresse d’une machine ; **masque** : indique la partie réseau de cette adresse.',
        '- **Ping** : vérifie si une autre machine répond sur le réseau.', '',
        'L’assistant prépare des fichiers et des étapes ; il ne modifie pas les VM ou équipements et ne peut pas valider les résultats à votre place.', ''
    ]
    if analysis.get('warnings'):
        out[3:3] = ['### Avant de commencer, lisez ces points', *[f'- {warning}' for warning in analysis['warnings']], '']
    return '\n'.join(out)


def _packet_tracer_guide(plans):
    has_router = len(plans) > 1
    ports = _access_ports(plans)
    out = [
        '# Construire la maquette dans Cisco Packet Tracer', '',
        'Suivez les étapes dans l’ordre. Les noms de menus peuvent être affichés en anglais ou en français selon votre version.',
        'Le fichier `.pkt` doit être enregistré depuis Packet Tracer ; le pack ne crée pas lui-même le fichier natif.', '',
        '## 1. Préparer Packet Tracer',
        '1. Ouvrez Cisco Packet Tracer.',
        '2. Cliquez sur `File > New` (`Fichier > Nouveau`) pour ouvrir un espace vide.',
        '3. Gardez `switch-ios.txt` et, s’il existe, `routeur-intervlan-ios.txt` ouverts dans le Bloc-notes : vous les collerez dans les consoles des équipements.', '',
        '## 2. Placer les équipements',
        '1. Dans la barre du bas, cliquez sur `Network Devices > Switches`, puis faites glisser un switch `2960` sur la zone blanche.',
        ('2. Cliquez sur `Network Devices > Routers`, puis ajoutez un routeur `1941` ou `2911`.' if has_router else '2. Cette maquette contient un seul VLAN : aucun routeur n’est nécessaire.'),
        '3. Cliquez sur `End Devices`, puis ajoutez les PC et serveurs indiqués dans le tableau plus bas.',
        '4. Pour renommer un appareil, cliquez dessus, ouvrez `Config`, puis changez son nom d’affichage si votre version le permet. Les noms du tableau servent à les repérer.',
        '5. Disposez le switch au centre, le routeur à droite si présent, et les PC/serveurs autour.', '',
        '## 3. Relier les appareils avec les câbles',
        '1. Cliquez sur l’icône éclair `Connections` en bas à gauche.',
        '2. Choisissez `Copper Straight-Through` (câble cuivre droit). Si vous ne savez pas quel câble choisir, utilisez l’icône éclair `Automatically Choose Connection Type`.',
        '3. Cliquez sur un PC, choisissez `FastEthernet0`, puis cliquez sur le switch et choisissez le port indiqué dans le tableau.',
        '4. Faites la même chose pour chaque serveur.',
        *[f'- VLAN {p["id"]} : reliez `PC-VLAN-{p["id"]}` (`FastEthernet0`) au switch `{ports[p["id"]]["pc"]}`.' for p in plans],
        *[f'- VLAN {p["id"]} : reliez `SRV-VLAN-{p["id"]}` (`FastEthernet0`) au switch `{ports[p["id"]]["server"]}`.' for p in plans if p['server']],
    ]
    if has_router:
        out += [
            '5. Pour le routeur, cliquez sur `G0/0` du routeur, puis sur `GigabitEthernet0/1` du switch. Ce lien sera le trunk qui transporte les VLAN.',
            '6. Attendez quelques secondes que les voyants des liens deviennent verts. Un voyant orange peut apparaître pendant le démarrage ; attendez avant de diagnostiquer une panne.'
        ]
    else:
        out.append('5. Attendez quelques secondes que les voyants des liens deviennent verts avant de tester.')
    out += ['', '## 4. Configurer le switch',
            '1. Cliquez sur le switch, puis sur l’onglet `CLI`.',
            '2. Appuyez sur Entrée. Si Packet Tracer demande `Would you like to enter the initial configuration dialog?`, tapez `no`, puis appuyez sur Entrée.',
            '3. Ouvrez `switch-ios.txt`, sélectionnez tout (`Ctrl+A`), copiez (`Ctrl+C`), revenez dans la fenêtre `CLI` et collez (`Ctrl+V`). Si le collage ne marche pas, saisissez les lignes une par une.',
            '4. Vérifiez que la commande `show vlan brief` affiche les VLAN du tableau. Sur un switch, `show interfaces trunk` doit aussi montrer le lien trunk si un routeur est présent.',
            '5. Si une ligne affiche une erreur, arrêtez le collage et vérifiez le modèle du switch et le nom du port indiqué dans `switch-ios.txt`.', '']
    if has_router:
        out += [
            '## 5. Configurer le routeur',
            '1. Cliquez sur le routeur, puis sur l’onglet `CLI` et appuyez sur Entrée.',
            '2. Répondez `no` à l’assistant de configuration initiale s’il apparaît.',
            '3. Ouvrez `routeur-intervlan-ios.txt`, copiez tout et collez-le dans la fenêtre `CLI`.',
            '4. Vérifiez `show ip interface brief` : les sous-interfaces `G0/0.<numéro VLAN>` doivent être `up` quand le câble est branché.',
            '5. Vérifiez `show ip route` : chaque réseau du tableau doit apparaître comme réseau connecté.', ''
        ]
    else:
        out += ['## 5. Routeur', 'Aucun routeur n’est prévu dans cette maquette à un seul VLAN. Laissez le champ passerelle vide sur les PC et le serveur.', '']
    out += [
        '## 6. Régler les adresses IP des PC et serveurs',
        'Pour chaque PC et serveur, répétez ces étapes :',
        '1. Cliquez sur l’appareil, puis sur `Desktop > IP Configuration`.',
        '2. Choisissez `Static` (adresse fixe).',
        '3. Recopiez l’adresse IP et le masque du tableau ci-dessous.',
        ('4. Dans `Default Gateway`, recopiez la passerelle du tableau.' if has_router else '4. Laissez `Default Gateway` vide : aucun routeur n’est prévu dans cette maquette.'),
        '5. Ne remplissez `DNS Server` que si le sujet vous donne l’adresse du serveur DNS. Cliquez ensuite sur la croix pour fermer la fenêtre.',
        '6. Si le sujet demande un client DHCP, choisissez DHCP pour ce client au lieu de l’adresse fixe proposée ici.', '',
        '### Valeurs à saisir',
        '| VLAN | Réseau | Masque | Passerelle | PC (adresse IP) | Serveur (adresse IP) |',
        '|---:|---|---|---|---|---|'
    ]
    out.extend(f'| {p["id"]} | {p["network"]} | {_plan_mask(p)} | {p["gateway"] if has_router else "—"} | {p["client"]} | {p["server"] or "—"} |' for p in plans)
    out += [
        '', '## 7. Tester la maquette',
        '1. Cliquez sur un PC, puis sur `Desktop > Command Prompt`.',
        '2. Tapez `ipconfig` et appuyez sur Entrée. Vérifiez que l’adresse et le masque correspondent au tableau.',
        '3. Tapez `ping <adresse IP du serveur du même VLAN>` en remplaçant le texte entre chevrons par l’adresse du tableau. Une réponse `Reply from` signifie que le ping fonctionne.',
    ]
    if has_router:
        out += [
            '4. Depuis un PC, tapez `ping <passerelle de son VLAN>`. La passerelle est l’adresse du routeur dans la ligne de son VLAN.',
            '5. Depuis le PC d’un VLAN, tapez `ping <adresse IP d’un serveur d’un autre VLAN>`. Ce test vérifie le routage inter-VLAN.',
            '6. Le tout premier ping peut expirer le temps que les appareils découvrent leurs adresses ; relancez-le une fois avant de conclure à une panne.'
        ]
    else:
        out.append('4. Si le ping échoue, vérifiez le câble, le VLAN du port et les adresses IP. Il n’y a pas de test de passerelle pour cette maquette.')
    out += [
        '', '## 8. Enregistrer le fichier Packet Tracer',
        '1. Cliquez sur `File > Save As` (`Fichier > Enregistrer sous`).',
        '2. Choisissez le dossier où vous rendez le TP.',
        '3. Donnez un nom clair, par exemple `Nom_Prenom_TP.pkt`, puis cliquez sur `Save` (`Enregistrer`).',
        '4. Vérifiez que le fichier `.pkt` apparaît dans le dossier et rouvrez-le une fois pour vérifier qu’il fonctionne.', '',
        '## Dépannage rapide',
        '| Symptôme | Vérification à faire |',
        '|---|---|',
        '| Le ping ne répond pas | Relancer le ping, vérifier l’adresse IP, le masque et les voyants des câbles. |',
        '| Même VLAN mais pas de ping | Vérifier `show vlan brief` et que le port du PC est dans le bon VLAN. |',
        '| Ping vers la passerelle impossible | Vérifier le câble routeur-switch, le trunk et `show ip interface brief`. |',
        '| Le ping entre VLAN échoue | Vérifier que le routage inter-VLAN est activé, que les deux sous-interfaces sont `up` et que chaque PC a la bonne passerelle. |',
        '', 'Les numéros de ports et les configurations sont des propositions. Si votre modèle Packet Tracer n’a pas les ports indiqués, choisissez un port équivalent et adaptez le fichier de configuration avant de le coller.', ''
    ]
    return '\n'.join(out)


def _machine_guide(analysis, plans):
    tech = analysis['detected']['technologies']
    has_router = len(plans) > 1
    out = [
        '# Régler les VM et machines — pas à pas', '',
        'Suivez uniquement les parties qui correspondent à votre sujet. Les chemins de menus peuvent varier légèrement selon Windows, Linux et l’hyperviseur.', '',
        '## 1. Repérer les machines et leurs valeurs',
        '1. Dans le sujet, repérez quel appareil est le PC client, le serveur, le routeur et le switch.',
        '2. Comparez le tableau avec le plan d’adressage officiel du sujet. Utilisez le sujet s’il donne déjà des valeurs.',
        '3. Une adresse IP est propre à chaque machine. Ne donnez pas la même adresse à deux appareils.', '',
        '### Plan proposé',
        '| VLAN | Réseau | Masque | Passerelle | PC client | Serveur |',
        '|---:|---|---|---|---|---|'
    ]
    out.extend(f'| {p["id"]} | {p["network"]} | {_plan_mask(p)} | {p["gateway"] if has_router else "—"} | {p["client"]} | {p["server"] or "—"} |' for p in plans)
    out += [
        '', '## 2. Faire une sauvegarde avant les changements',
        '1. Pour chaque VM, arrêtez-la ou mettez-la en pause si l’hyperviseur le demande.',
        '2. Créez un instantané/snapshot avec le menu de votre hyperviseur (VirtualBox, VMware ou Hyper-V). Donnez-lui un nom comme `Avant_TP`.',
        '3. Notez ou photographiez les réglages réseau actuels.', '',
        '## 3. Relier les cartes réseau des VM au bon réseau',
        '1. Dans les paramètres de la VM, ouvrez la partie `Réseau` ou `Network Adapter`.',
        '2. Reliez les machines du TP au même réseau virtuel prévu par votre sujet (réseau interne, host-only ou port group de TP).',
        '3. Ne choisissez pas `Bridge/Pont` sauf si le sujet ou l’enseignant vous le demande : ce mode peut relier la VM au vrai réseau de la salle ou de la maison.',
        '4. Si le TP utilise des VLAN dans l’hyperviseur, recopiez l’ID VLAN fourni par le sujet. Ne le devinez pas.',
        '5. Démarrez les VM une fois leurs cartes réseau raccordées.', '',
        '## 4. Mettre une adresse IP fixe dans Windows',
        'Faites cette étape seulement si le sujet demande une adresse fixe. Si le sujet utilise DHCP, choisissez plutôt « obtenir une adresse automatiquement ».',
        '1. Sur la VM Windows, appuyez sur `Windows + R`.',
        '2. Tapez `ncpa.cpl`, puis appuyez sur Entrée. La fenêtre des connexions réseau s’ouvre.',
        '3. Faites un clic droit sur `Ethernet`, puis cliquez sur `Properties` (`Propriétés`).',
        '4. Double-cliquez sur `Internet Protocol Version 4 (TCP/IPv4)` (`Protocole Internet version 4`).',
        '5. Choisissez `Use the following IP address` (`Utiliser l’adresse IP suivante`).',
        '6. Recopiez l’adresse IP, le masque et, si le tableau en donne une, la passerelle correspondant à cette machine.',
        '7. Ne saisissez un DNS que si le sujet donne une adresse DNS. Cliquez sur `OK`, puis encore sur `OK`.',
        '8. Ouvrez `Démarrer`, tapez `cmd`, ouvrez l’invite de commandes, puis tapez `ipconfig /all` pour vérifier les valeurs.', '',
        '## 5. Mettre une adresse IP dans Linux',
        '1. Sur un Linux avec bureau, ouvrez `Paramètres > Réseau` (ou `Settings > Network`).',
        '2. À côté de la connexion filaire, cliquez sur la roue dentée.',
        '3. Ouvrez `IPv4`, choisissez `Manual/Manuel` pour une adresse fixe, puis saisissez l’adresse IP, le préfixe ou masque et la passerelle du tableau.',
        '4. Cliquez sur `Apply/Appliquer`, puis désactivez et réactivez la connexion.',
        '5. Ouvrez un terminal et exécutez `ip -br address` puis `ip route` pour vérifier l’adresse et la route.',
        '6. Sur un serveur Linux sans bureau, ne modifiez pas un fichier réseau au hasard : identifiez d’abord la carte avec `ip -br link`, puis utilisez le modèle Linux de l’Atelier de scripts et testez avec `sudo netplan try` si le sujet utilise Netplan.', '',
        '## 6. Si le TP utilise un switch ou routeur physique',
        '1. Faites cette partie uniquement sur le matériel réservé au TP et avec l’autorisation de l’enseignant.',
        '2. Notez la configuration actuelle avant toute modification. Vérifiez le numéro du port où votre PC ou votre VM est branché.',
        '3. Ouvrez la console de l’équipement comme demandé en cours, puis appliquez les configurations de `switch-ios.txt` et, si présent, `routeur-intervlan-ios.txt`.',
        '4. Vérifiez les commandes `show vlan brief`, `show interfaces trunk`, `show ip interface brief` et `show ip route`.',
        '5. N’exécutez `copy running-config startup-config` qu’après que les tests fonctionnent et que l’enseignant vous demande de sauvegarder.', '',
        '## 7. Installer les services demandés',
        'Configurez les services seulement après les tests IP. Utilisez les noms, domaines, comptes et plages écrits dans le sujet.'
    ]
    if 'Active Directory' in tech:
        out += [
            '1. Pour Active Directory, vérifiez que le serveur a une adresse fixe et que son DNS pointe vers lui-même ou vers le DNS du domaine.',
            '2. Sur Windows Server, ouvrez `Server Manager > Add Roles and Features` et ajoutez `Active Directory Domain Services` si le sujet demande de créer un contrôleur de domaine.',
            '3. Après l’installation, cliquez sur la notification du Gestionnaire de serveur, puis `Promote this server to a domain controller`.',
            '4. Choisissez `New forest` seulement si le sujet demande un nouveau domaine. Si le domaine existe déjà, rejoignez le domaine existant selon le sujet.',
            '5. Recopiez le nom de domaine exact du sujet. N’inventez pas de mot de passe ; ne réutilisez pas un mot de passe trouvé dans un document.',
            '6. Après redémarrage, testez d’abord `nslookup <nom-du-domaine>`, puis la connexion d’un compte de test.'
        ]
    if 'DHCP' in tech:
        out += [
            '1. Pour DHCP, gardez les clients en obtention automatique d’adresse si le sujet demande un bail dynamique.',
            '2. Dans le service DHCP indiqué par le sujet, créez une plage avec le bon réseau et masque.',
            '3. Renseignez la passerelle et le DNS demandés, puis excluez les adresses réservées aux routeurs et serveurs.',
            '4. Sur le client Windows, ouvrez une invite de commandes et exécutez `ipconfig /release`, puis `ipconfig /renew`.',
            '5. Vérifiez avec `ipconfig /all` que le client a reçu une adresse de la bonne plage.'
        ]
    if 'DNS' in tech:
        out += [
            '1. Vérifiez que le client utilise l’adresse du serveur DNS du sujet.',
            '2. Testez d’abord le serveur par son adresse IP, puis le nom avec `nslookup <nom demandé dans le sujet>`.',
            '3. Si l’IP fonctionne mais pas le nom, vérifiez l’enregistrement DNS et l’adresse du serveur DNS configurée sur le client.'
        ]
    out += [
        '', '## 8. Vérifier que le réseau fonctionne',
        '1. Sur Windows, ouvrez `cmd` et tapez `ipconfig /all`.',
        '2. Sur Linux, ouvrez un terminal et tapez `ip -br address` puis `ip route`.',
        '3. Depuis chaque client, faites `ping <adresse IP de la passerelle>` si le tableau indique une passerelle.',
        ('4. Faites ensuite `ping <adresse IP d’une machine dans un autre VLAN>` pour vérifier le routage.' if has_router else '4. Cette maquette n’a qu’un VLAN : faites un ping vers le serveur du même VLAN.'),
        '5. Si le sujet demande DNS, testez aussi un nom avec `nslookup`. Un ping par IP qui fonctionne mais un nom qui échoue indique souvent un problème DNS.', '',
        '## Dépannage simple',
        '| Ce que vous observez | Vérifiez dans cet ordre |',
        '|---|---|',
        '| Pas d’adresse IP | Carte réseau activée, câble virtuel, mode DHCP ou adresse fixe du sujet. |',
        '| Pas de ping vers la passerelle | Même réseau virtuel, bon VLAN, adresse/masque, câble et interface routeur active. |',
        '| Ping vers la passerelle OK mais pas vers l’autre VLAN | Trunk, sous-interfaces du routeur et passerelle saisie sur les clients. |',
        '| Ping par IP OK mais nom DNS KO | Serveur DNS indiqué dans les paramètres du client et enregistrements demandés. |',
        '', '## 9. Préparer le rendu',
        '1. Faites les captures d’écran demandées par le sujet.',
        '2. Notez les commandes qui fonctionnent et les erreurs corrigées.',
        '3. Gardez les fichiers de configuration et enregistrez les VM ou la maquette selon les consignes de votre enseignant.',
        '4. L’assistant ne se connecte pas aux machines et ne peut pas vérifier leur état à distance ; validez chaque résultat vous-même.', ''
    ]
    return '\n'.join(out)


def analyze_upload(files, instruction=''):
    expanded, archive_notes = expand_files(files)
    reports, text_parts = [], []
    remaining = MAX_EXTRACTED_CHARS
    for item in expanded:
        text, status, note = _extract_one(item['name'], item['data'])
        text = text[:max(0, remaining)]
        remaining -= len(text)
        if text.strip():
            text_parts.append(f'\nSOURCE: {item["name"]}\n{text}')
        reports.append({'name': item['name'], 'status': status, 'characters': len(text), 'note': note})
    instruction = str(instruction or '').strip()[:4000]
    combined = '\n'.join(text_parts)
    if instruction:
        combined += '\nDEMANDE COMPLÉMENTAIRE DE L’ÉLÈVE\n' + instruction
    vlans = _vlan_list(combined)
    networks = _network_list(combined)
    technologies = _detect(combined)
    requirements = _requirements(combined)
    warnings = archive_notes[:]
    if not combined.strip():
        warnings.append('Aucun texte exploitable : les fichiers peuvent être scannés, chiffrés ou dans un format non pris en charge.')
    if any(PurePosixPath(f['name']).suffix.lower() in PACKET_TRACER for f in reports):
        warnings.append('Le contenu .pkt/.pka ne peut pas être converti en fichier Packet Tracer final ; seules quelques chaînes lisibles ont pu être relevées.')
    if remaining <= 0:
        warnings.append('La lecture est limitée à 300 000 caractères par dépôt.')
    if len(vlans) > 8:
        warnings.append('La topologie visuelle utilise les 8 premiers VLAN détectés ; le rapport garde tous les VLAN identifiés.')
    if not vlans:
        warnings.append('Aucun VLAN explicite détecté : VLAN 10 et 20 sont utilisés comme exemple à confirmer.')
    for network in networks[:8]:
        parsed_network = ipaddress.ip_network(network, strict=False)
        if parsed_network.num_addresses < 8:
            warnings.append(f'Le réseau {network} est trop petit pour la maquette proposée ; un /24 exemple sera utilisé pour le VLAN correspondant.')
        elif parsed_network.prefixlen < 24:
            warnings.append(f'Le réseau {network} est plus large qu’un réseau de TP simple ; des sous-réseaux /24 distincts sont proposés pour la maquette.')
    analysis = {'files': reports, 'request': instruction, 'detected': {'vlans': vlans, 'networks': networks, 'technologies': technologies}, 'requirements': requirements, 'warnings': warnings}
    analysis['artifacts'] = _artifacts(analysis)
    return analysis


def make_package(files, instruction=''):
    analysis = analyze_upload(files, instruction)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as output:
        for artifact in analysis['artifacts']:
            contents = base64.b64decode(artifact['contents']) if artifact.get('encoding') == 'base64' else artifact['contents'].encode('utf-8')
            output.writestr(artifact['name'], contents)
    return analysis, archive.getvalue()
