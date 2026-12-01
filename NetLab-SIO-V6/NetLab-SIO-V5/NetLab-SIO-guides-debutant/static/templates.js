/* NetLab SIO — bibliothèque de modèles de scripts.
 * Chaque modèle valide strictement ses paramètres (listes blanches) avant de générer du texte :
 * aucune valeur saisie ne peut injecter de commande, de guillemet ou de saut de ligne.
 * Les scripts sont générés seulement : jamais envoyés ni exécutés par l'application. */
(function (root) {
  'use strict';
  const C = root.NetCore || (typeof require !== 'undefined' ? require('./core.js') : null);
  const fail = m => { throw new Error(m); };

  /* ------------------------------------------------------------ validation */
  const IFS = '(?:GigabitEthernet|FastEthernet|TenGigabitEthernet|Ethernet|Serial|Gig|Gi|Fa|Te|Eth|Et|Se)\\d+(?:\\/\\d+){1,2}';
  const RX = {
    name: /^[A-Za-z][A-Za-z0-9_-]{0,30}$/,
    iface: new RegExp('^' + IFS + '$', 'i'),
    ifrange: new RegExp('^' + IFS + '(?:\\s*-\\s*\\d+)?(?:\\s*,\\s*' + IFS + '(?:\\s*-\\s*\\d+)?){0,4}$', 'i'),
    domain: /^(?=.{3,190}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?)+$/,
    host: /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i,
    login: /^[a-z][a-z0-9._-]{0,19}$/,
    winpath: /^[A-Za-z]:\\(?:[A-Za-z0-9_.-]+\\)*[A-Za-z0-9_.-]+$/,
    unc: /^\\\\[A-Za-z0-9_-]{1,15}\\[A-Za-z0-9_-]{1,40}\$?$/,
    // Linéaire (pas de retour arrière exponentiel) ; un segment ne peut pas commencer par « - » (option tar).
    lnxpath: /^(?:\/(?!-)[A-Za-z0-9_.-]+)+\/?$/,
    banner: /^[A-Za-z0-9 .,'!:()_-]{1,80}$/,
  };
  const val = (v, rx, label) => {
    const s = String(v ?? '').trim();
    if (!rx.test(s)) fail(label + ' invalide.');
    return s;
  };
  const lines = s => String(s || '').split(/\r?\n/).map(l => l.trim()).filter(l => l && !l.startsWith('#'));
  const words = l => l.split(/\s+/);
  function rows(s, label, max = 20, min = 1) {
    const a = lines(s);
    if (a.length < min) fail(label + ' : au moins ' + min + ' ligne.');
    if (a.length > max) fail(label + ' : ' + max + ' lignes maximum.');
    return a;
  }
  function int(v, min, max, label) {
    const s = String(v ?? '').trim();
    if (!/^\d+$/.test(s) || +s < min || +s > max) fail(`${label} : entier entre ${min} et ${max}.`);
    return +s;
  }
  const toIp = n => [24, 16, 8, 0].map(s => Math.floor(n / 2 ** s) % 256).join('.');
  const mask = p => toIp(p ? 2 ** 32 - 2 ** (32 - p) : 0);
  const wild = p => toIp(2 ** (32 - p) - 1);
  function ipv4(s, label) { try { return C.ip(String(s ?? '').trim()); } catch (e) { fail(label + ' : ' + e.message); } }
  function net(s, label = 'Réseau') {
    const a = String(s ?? '').trim().split('/');
    if (a.length !== 2 || !/^\d+$/.test(a[1]) || +a[1] < 8 || +a[1] > 30) fail(label + ' : format 192.168.10.0/24 attendu (/8 à /30).');
    const v = ipv4(a[0], label), p = +a[1], size = 2 ** (32 - p);
    if (v % size !== 0) fail(`${label} : ${a[0]}/${p} n’est pas une adresse de réseau (essayer ${toIp(Math.floor(v / size) * size)}/${p}).`);
    return { value: v, network: v, prefix: p, size, address: a[0], mask: mask(p), wild: wild(p), first: v + 1, last: v + size - 2 };
  }
  function hostCidr(s, label) {
    try { const c = C.cidr(String(s ?? '').trim()); return { ...c, mask: mask(c.prefix), wild: wild(c.prefix), first: c.network + 1, last: c.network + c.size - 2 }; }
    catch (e) { fail(label + ' : ' + e.message); }
  }
  function inNet(v, n, label) { if (v < n.first || v > n.last) fail(`${label} : ${toIp(v)} hors de ${toIp(n.network)}/${n.prefix}.`); return v; }
  const overlap = (a, b) => a.network < b.network + b.size && b.network < a.network + a.size;
  function noOverlap(list, label) {
    for (let i = 0; i < list.length; i++) for (let j = i + 1; j < list.length; j++)
      if (overlap(list[i], list[j])) fail(label + ' : réseaux qui se chevauchent.');
  }
  // Source/destination d'ACL : any | IP (host) | réseau/préfixe
  function aclAddr(s, label) {
    if (s === 'any') return 'any';
    if (s.includes('/')) { const n = net(s, label); return n.prefix === 32 ? 'host ' + n.address : `${n.address} ${n.wild}`; }
    ipv4(s, label); return 'host ' + s;
  }
  // Noms de ports convertis en numéros : IOS n'accepte pas « ssh » et réserve certains mots-clés à tcp ou udp.
  const PORT_NUM = {
    tcp: { ftp: 21, ssh: 22, telnet: 23, smtp: 25, domain: 53, www: 80, http: 80, pop3: 110, https: 443 },
    udp: { domain: 53, bootps: 67, bootpc: 68, tftp: 69, ntp: 123, snmp: 161 },
  };
  const header = (c, t) => `${c} ${t} — généré par NetLab SIO\n${c} Relire, adapter puis tester sur une maquette avant tout usage réel.` +
    (c === '!' ? '\n! À coller en mode privilégié (invite terminée par #) : taper « enable » avant si besoin.' : '');
  const checkDomain = d => `if ((Get-ADDomain).DNSRoot -ne '${d}') { throw 'Le domaine actif ne correspond pas au domaine demandé (${d}).' }`;

  /* ------------------------------------------------------------ modèles */
  const T = [];
  const add = t => T.push(t);

  // ===== Switch Cisco =====
  add({ id: 'cisco', cat: 'switch', label: 'VLAN, port access et trunk', fields: [
    { id: 'host', label: 'Nom du switch', value: 'SW-SIO' }, { id: 'vlan', label: 'ID du VLAN', value: '10' },
    { id: 'label', label: 'Nom du VLAN', value: 'ETUDIANTS' }, { id: 'access', label: 'Port access', value: 'GigabitEthernet0/1' },
    { id: 'trunk', label: 'Port trunk', value: 'GigabitEthernet0/24' }, { id: 'allowed', label: 'VLAN du trunk (virgules)', value: '10,20' }],
    gen: p => C.generate('cisco', p) });

  add({ id: 'sw-base', cat: 'switch', label: 'Configuration de base sécurisée + SSH', fields: [
    { id: 'host', label: 'Nom du switch', value: 'SW-SIO' },
    { id: 'domain', label: 'Domaine (pour la clé SSH)', value: 'sio.test' },
    { id: 'user', label: 'Compte administrateur local', value: 'admin' },
    { id: 'vlan', label: 'VLAN de gestion', value: '99' },
    { id: 'ip', label: 'IP de gestion / préfixe', value: '192.168.99.2/24' },
    { id: 'gw', label: 'Passerelle par défaut', value: '192.168.99.1' },
    { id: 'banner', label: 'Bannière', value: 'Acces reserve au personnel autorise' }],
    gen: p => {
      const host = val(p.host, RX.name, 'Nom'), dom = val(p.domain, RX.domain, 'Domaine'), user = val(p.user, RX.name, 'Compte');
      const v = C.userVlan(p.vlan), ip = hostCidr(p.ip, 'IP de gestion'), gw = inNet(ipv4(p.gw, 'Passerelle'), ip, 'Passerelle');
      if (gw === ip.value) fail('La passerelle doit être différente de l’IP du switch.');
      const banner = val(p.banner, RX.banner, 'Bannière');
      return { filename: `${host}-base.txt`, title: 'Configuration de base sécurisée', code: `${header('!', 'Base sécurisée Cisco IOS (switch L2)')}
! >>> AVANT DE COLLER : remplacer REMPLACER_SECRET_ENABLE et REMPLACER_MDP_ADMIN
!     par des mots de passe robustes (12 caractères minimum).
configure terminal
hostname ${host}
no ip domain-lookup
ip domain-name ${dom}
service password-encryption
enable secret REMPLACER_SECRET_ENABLE
username ${user} privilege 15 secret REMPLACER_MDP_ADMIN
banner motd # ${banner} #
login block-for 120 attempts 3 within 60
!
line console 0
 login local
 logging synchronous
 exec-timeout 10 0
exit
!
vlan ${v}
 name GESTION
exit
interface vlan ${v}
 description GESTION
 ip address ${ip.address} ${ip.mask}
 no shutdown
exit
ip default-gateway ${toIp(gw)}
!
crypto key generate rsa general-keys modulus 2048
ip ssh version 2
ip ssh time-out 60
ip ssh authentication-retries 3
line vty 0 15
 login local
 transport input ssh
 exec-timeout 10 0
exit
end
show ip ssh
show ip interface brief
! Tester : ssh -l ${user} ${ip.address} depuis un poste du VLAN ${v}
! Après validation seulement : copy running-config startup-config
`, notes: 'L’interface VLAN ' + v + ' ne monte que si un port actif (access ou trunk) transporte ce VLAN. Telnet est désactivé : seules les connexions SSH sont acceptées sur les lignes VTY. Sur IOS 15.3 et plus, préférer « algorithm-type scrypt secret ».' };
    } });

  add({ id: 'sw-security', cat: 'switch', label: 'Sécurité des ports (port-security, DHCP snooping)', fields: [
    { id: 'range', label: 'Ports utilisateurs (range)', value: 'FastEthernet0/1 - 20', help: 'Ex. Fa0/1 - 20, Fa0/22' },
    { id: 'max', label: 'Adresses MAC max par port', value: '2' },
    { id: 'violation', label: 'Action en cas de violation', value: 'restrict', type: 'select', options: [['shutdown', 'shutdown (port coupé)'], ['restrict', 'restrict (trame bloquée + log)'], ['protect', 'protect (trame bloquée)']] },
    { id: 'sticky', label: 'Apprendre les MAC (sticky)', value: true, type: 'check' },
    { id: 'unused', label: 'Ports inutilisés à désactiver', value: 'FastEthernet0/21 - 23', help: 'Vide = ignorer' },
    { id: 'parking', label: 'VLAN parking', value: '999' },
    { id: 'snoop', label: 'VLAN protégés par DHCP snooping', value: '10,20', help: 'Vide = ignorer' },
    { id: 'uplink', label: 'Port de confiance (vers le serveur DHCP)', value: 'GigabitEthernet0/1' }],
    gen: p => {
      const range = val(p.range, RX.ifrange, 'Ports utilisateurs'), max = int(p.max, 1, 20, 'MAC max');
      const viol = ['shutdown', 'restrict', 'protect'].includes(p.violation) ? p.violation : fail('Violation invalide.');
      const unused = String(p.unused || '').trim() ? val(p.unused, RX.ifrange, 'Ports inutilisés') : '';
      const parking = C.userVlan(p.parking);
      const snoop = String(p.snoop || '').trim() ? C.vlanList(p.snoop) : [];
      const uplink = snoop.length ? val(p.uplink, RX.iface, 'Port de confiance') : '';
      let code = `${header('!', 'Sécurité des ports Cisco IOS')}
configure terminal
interface range ${range}
 switchport mode access
 switchport port-security
 switchport port-security maximum ${max}
 switchport port-security violation ${viol}
${p.sticky ? ' switchport port-security mac-address sticky\n' : ''} spanning-tree portfast
 spanning-tree bpduguard enable
exit
`;
      if (unused) code += `!
vlan ${parking}
 name PARKING
exit
interface range ${unused}
 description NON_UTILISE
 switchport mode access
 switchport access vlan ${parking}
 shutdown
exit
`;
      if (snoop.length) code += `!
ip dhcp snooping
ip dhcp snooping vlan ${snoop.join(',')}
no ip dhcp snooping information option
interface ${uplink}
 ip dhcp snooping trust
exit
`;
      code += `end
show port-security
show port-security address
${snoop.length ? 'show ip dhcp snooping\n' : ''}! Après validation seulement : copy running-config startup-config
`;
      return { filename: 'securite-ports.txt', title: 'Sécurité des ports', code, notes: 'Un port en violation « shutdown » passe en err-disabled : le réactiver par « shutdown » puis « no shutdown ». Le port de confiance DHCP snooping doit mener au vrai serveur DHCP, sinon les clients n’obtiennent plus d’adresse. Ne jamais appliquer ces commandes à une liaison entre switchs.' };
    } });

  add({ id: 'sw-etherchannel', cat: 'switch', label: 'EtherChannel LACP en trunk', fields: [
    { id: 'range', label: 'Ports agrégés (range)', value: 'GigabitEthernet0/1 - 2' },
    { id: 'group', label: 'Numéro du port-channel', value: '1' },
    { id: 'mode', label: 'Protocole', value: 'active', type: 'select', options: [['active', 'LACP (802.3ad) — active'], ['passive', 'LACP — passive'], ['desirable', 'PAgP (Cisco) — desirable']] },
    { id: 'allowed', label: 'VLAN autorisés', value: '10,20,99' },
    { id: 'native', label: 'VLAN natif', value: '99' }],
    gen: p => {
      const range = val(p.range, RX.ifrange, 'Ports'), g = int(p.group, 1, 48, 'Port-channel');
      const mode = ['active', 'passive', 'desirable'].includes(p.mode) ? p.mode : fail('Protocole invalide.');
      const allowed = C.vlanList(p.allowed), nat = C.vlan(p.native);
      return { filename: `etherchannel-po${g}.txt`, title: 'EtherChannel', code: `${header('!', 'EtherChannel Cisco IOS')}
! À appliquer sur LES DEUX switchs avec les mêmes VLAN ; au moins un côté en mode active (LACP) ou desirable (PAgP).
configure terminal
interface range ${range}
 shutdown
 switchport mode trunk
 switchport trunk native vlan ${nat}
 switchport trunk allowed vlan ${allowed.join(',')}
 channel-group ${g} mode ${mode}
 no shutdown
exit
interface port-channel ${g}
 description AGREGAT_INTER_SWITCH
 switchport mode trunk
 switchport trunk native vlan ${nat}
 switchport trunk allowed vlan ${allowed.join(',')}
exit
end
show etherchannel summary
show interfaces trunk
! Après validation seulement : copy running-config startup-config
`, notes: 'Les ports agrégés doivent avoir la même vitesse, le même duplex et la même configuration. LACP « passive » des deux côtés ne monte jamais l’agrégat : au moins un côté en « active ». Sur un switch L3 (3560/3650), ajouter « switchport trunk encapsulation dot1q » avant « switchport mode trunk ».' };
    } });

  // ===== Routeur Cisco =====
  add({ id: 'rt-ros', cat: 'router', label: 'Routage inter-VLAN (router-on-a-stick)', fields: [
    { id: 'iface', label: 'Interface physique vers le switch', value: 'GigabitEthernet0/0' },
    { id: 'subs', label: 'Sous-interfaces : VLAN IP/préfixe NOM', value: '10 192.168.10.1/24 ETUDIANTS\n20 192.168.20.1/24 SERVEURS\n99 192.168.99.1/24 GESTION', type: 'area' },
    { id: 'helper', label: 'Relais DHCP (IP du serveur DHCP)', value: '', help: 'Vide = pas de relais' }],
    gen: p => {
      const iface = val(p.iface, RX.iface, 'Interface');
      const subs = rows(p.subs, 'Sous-interfaces', 16).map(l => {
        const [v, ipc, nm = 'VLAN'] = words(l);
        return { vlan: C.vlan(v), ip: hostCidr(ipc, 'Ligne « ' + l + ' »'), name: val(nm, RX.name, 'Nom') };
      });
      if (new Set(subs.map(s => s.vlan)).size !== subs.length) fail('VLAN en double.');
      noOverlap(subs.map(s => s.ip), 'Sous-interfaces');
      const helper = String(p.helper || '').trim() ? (ipv4(p.helper, 'Relais DHCP'), p.helper.trim()) : '';
      let code = `${header('!', 'Router-on-a-stick Cisco IOS')}
configure terminal
interface ${iface}
 description TRUNK_VERS_SWITCH
 no ip address
 no shutdown
exit
`;
      for (const s of subs) code += `interface ${iface}.${s.vlan}
 description ${s.name}
 encapsulation dot1Q ${s.vlan}
 ip address ${s.ip.address} ${s.ip.mask}
${helper && !(C.ip(helper) >= s.ip.network && C.ip(helper) < s.ip.network + s.ip.size) ? ' ip helper-address ' + helper + '\n' : ''}exit
`;
      code += `end
show ip interface brief
show ip route connected
! Côté switch : le port vers ${iface} doit être en trunk et autoriser les VLAN ${subs.map(s => s.vlan).join(',')}.
! Après validation seulement : copy running-config startup-config
`;
      return { filename: 'router-on-a-stick.txt', title: 'Router-on-a-stick', code, notes: 'Chaque poste d’un VLAN utilise l’IP de sa sous-interface comme passerelle. Le relais DHCP n’est pas ajouté dans le VLAN où se trouve déjà le serveur DHCP.' };
    } });

  add({ id: 'rt-dhcp', cat: 'router', label: 'Serveur DHCP sur le routeur', fields: [
    { id: 'pools', label: 'Pools : NOM réseau/préfixe passerelle', value: 'ETUDIANTS 192.168.10.0/24 192.168.10.1\nSERVEURS 192.168.20.0/24 192.168.20.1', type: 'area' },
    { id: 'excl', label: 'Adresses réservées en début de plage', value: '20', help: 'Exclues pour les serveurs, imprimantes…' },
    { id: 'dns', label: 'Serveur DNS', value: '192.168.20.10' },
    { id: 'domain', label: 'Nom de domaine', value: 'sio.test' },
    { id: 'lease', label: 'Durée du bail (jours)', value: '1' }],
    gen: p => {
      const excl = int(p.excl, 0, 200, 'Adresses réservées'), dns = (ipv4(p.dns, 'DNS'), p.dns.trim());
      const dom = val(p.domain, RX.domain, 'Domaine'), lease = int(p.lease, 1, 30, 'Bail');
      const pools = rows(p.pools, 'Pools', 16).map(l => {
        const [nm, n, gw] = words(l); const nt = net(n, 'Ligne « ' + l + ' »');
        return { name: val(nm, RX.name, 'Nom du pool'), net: nt, gw: inNet(ipv4(gw, 'Passerelle'), nt, 'Passerelle') };
      });
      noOverlap(pools.map(x => x.net), 'Pools');
      let code = `${header('!', 'DHCP Cisco IOS')}
configure terminal
service dhcp
`;
      for (const x of pools) {
        const end = Math.min(x.net.first + excl - 1, x.net.last);
        const exclRange = excl > 0 ? `ip dhcp excluded-address ${toIp(x.net.first)} ${toIp(end)}\n` : '';
        const exclGw = excl === 0 || x.gw > end ? `ip dhcp excluded-address ${toIp(x.gw)}\n` : '';
        code += `!
${exclRange}${exclGw}ip dhcp pool ${x.name}
 network ${x.net.address} ${x.net.mask}
 default-router ${toIp(x.gw)}
 dns-server ${dns}
 domain-name ${dom}
 lease ${lease}
exit
`;
      }
      code += `end
show ip dhcp pool
show ip dhcp binding
! Après validation seulement : copy running-config startup-config
`;
      return { filename: 'dhcp-routeur.txt', title: 'Serveur DHCP Cisco', code, notes: 'Les réseaux doivent être directement connectés au routeur (interface ou sous-interface), ou atteints par un relais « ip helper-address ». La passerelle est toujours exclue de la distribution.' };
    } });

  add({ id: 'rt-routing', cat: 'router', label: 'Routage statique ou OSPF', fields: [
    { id: 'proto', label: 'Protocole', value: 'static', type: 'select', options: [['static', 'Routes statiques'], ['ospf', 'OSPF (aire unique)']] },
    { id: 'routes', label: 'Statique : réseau/préfixe prochain-saut', value: '192.168.30.0/24 10.0.0.2\n192.168.40.0/24 10.0.0.2', type: 'area' },
    { id: 'def', label: 'Route par défaut via', value: '10.0.0.2', help: 'Vide = aucune. En OSPF : seulement sur le routeur de bord, vers le fournisseur (pas vers un voisin OSPF).' },
    { id: 'pid', label: 'OSPF : n° de processus', value: '1' },
    { id: 'rid', label: 'OSPF : router-id', value: '1.1.1.1' },
    { id: 'nets', label: 'OSPF : réseaux annoncés (réseau/préfixe aire)', value: '192.168.10.0/24 0\n10.0.0.0/30 0', type: 'area' },
    { id: 'passive', label: 'OSPF : interfaces passives (virgules)', value: 'GigabitEthernet0/0.10', help: 'Côté LAN, sans voisin OSPF' },
    { id: 'originate', label: 'OSPF : annoncer la route par défaut (routeur de bord uniquement)', value: false, type: 'check' }],
    gen: p => {
      const def = String(p.def || '').trim() ? (ipv4(p.def, 'Route par défaut'), p.def.trim()) : '';
      const subIf = new RegExp('^' + IFS + '(?:\\.\\d{1,4})?$', 'i');
      let code = `${header('!', p.proto === 'ospf' ? 'OSPF Cisco IOS' : 'Routes statiques Cisco IOS')}
configure terminal
`;
      if (p.proto === 'ospf') {
        const pid = int(p.pid, 1, 65535, 'Processus'); ipv4(p.rid, 'Router-id');
        const nets = rows(p.nets, 'Réseaux OSPF', 20).map(l => { const [n, a = '0'] = words(l); return { n: net(n, 'Ligne « ' + l + ' »'), area: int(a, 0, 4294967295, 'Aire') }; });
        const passive = String(p.passive || '').split(',').map(s => s.trim()).filter(Boolean).map(s => val(s, subIf, 'Interface passive'));
        if (p.originate && !def) fail('Annoncer la route par défaut exige une route par défaut (champ « via »).');
        code += `router ospf ${pid}
 router-id ${p.rid.trim()}
${nets.map(x => ` network ${x.n.address} ${x.n.wild} area ${x.area}`).join('\n')}
${passive.map(i => ` passive-interface ${i}`).join('\n')}${passive.length ? '\n' : ''}${p.originate ? ' default-information originate\n' : ''}exit
${def ? `ip route 0.0.0.0 0.0.0.0 ${def}\n` : ''}end
show ip ospf neighbor
show ip route ospf
`;
      } else {
        const routes = rows(p.routes, 'Routes statiques', 30, def ? 0 : 1).map(l => { const [n, h] = words(l); return { n: net(n, 'Ligne « ' + l + ' »'), hop: (ipv4(h, 'Prochain saut'), h) }; });
        code += routes.map(r => `ip route ${r.n.address} ${r.n.mask} ${r.hop}`).join('\n') + (routes.length ? '\n' : '');
        code += `${def ? `ip route 0.0.0.0 0.0.0.0 ${def}\n` : ''}end
show ip route static
`;
      }
      code += `! Tester : ping et traceroute vers un hôte de chaque réseau distant.
! Après validation seulement : copy running-config startup-config
`;
      return { filename: p.proto === 'ospf' ? 'ospf.txt' : 'routes-statiques.txt', title: p.proto === 'ospf' ? 'OSPF' : 'Routes statiques', code, notes: p.proto === 'ospf' ? 'Le router-id doit être unique dans le domaine OSPF. Les deux voisins doivent annoncer leur réseau commun dans la même aire. Les interfaces passives n’envoient pas de messages Hello (côté postes).' : 'Le prochain saut doit appartenir à un réseau directement connecté. Penser aux routes de retour sur l’autre routeur.' };
    } });

  add({ id: 'rt-nat', cat: 'router', label: 'NAT/PAT vers Internet', fields: [
    { id: 'inside', label: 'Interfaces internes (virgules)', value: 'GigabitEthernet0/0.10, GigabitEthernet0/0.20' },
    { id: 'outside', label: 'Interface externe', value: 'GigabitEthernet0/1' },
    { id: 'nets', label: 'Réseaux internes à traduire', value: '192.168.10.0/24\n192.168.20.0/24', type: 'area' },
    { id: 'fwd', label: 'Redirections : tcp|udp IP-interne port', value: 'tcp 192.168.20.30 80', type: 'area', help: 'Vide = aucune. Le port externe est identique.' }],
    gen: p => {
      const sub = new RegExp('^' + IFS + '(?:\\.\\d{1,4})?$', 'i');
      const inside = String(p.inside || '').split(',').map(s => s.trim()).filter(Boolean).map(s => val(s, sub, 'Interface interne'));
      if (!inside.length) fail('Au moins une interface interne.');
      const outside = val(p.outside, sub, 'Interface externe');
      const nets = rows(p.nets, 'Réseaux internes', 16).map(l => net(l, 'Réseau interne'));
      const fwd = lines(p.fwd).map(l => {
        const [pr, ip, port] = words(l);
        if (!['tcp', 'udp'].includes(pr)) fail('Redirection : tcp ou udp attendu.');
        ipv4(ip, 'IP interne'); return { pr, ip, port: int(port, 1, 65535, 'Port') };
      });
      return { filename: 'nat-pat.txt', title: 'NAT / PAT', code: `${header('!', 'NAT/PAT Cisco IOS')}
configure terminal
${inside.map(i => `interface ${i}\n ip nat inside\nexit`).join('\n')}
interface ${outside}
 ip nat outside
exit
ip access-list standard NAT_LAN
${nets.map(n => ` permit ${n.address} ${n.wild}`).join('\n')}
exit
ip nat inside source list NAT_LAN interface ${outside} overload
${fwd.map(f => `ip nat inside source static ${f.pr} ${f.ip} ${f.port} interface ${outside} ${f.port}`).join('\n')}${fwd.length ? '\n' : ''}end
show ip nat translations
show ip nat statistics
! Après validation seulement : copy running-config startup-config
`, notes: 'Le routeur doit avoir une route par défaut vers le fournisseur (ip route 0.0.0.0 0.0.0.0 …). Les redirections publient un service interne : n’ouvrir que le strict nécessaire.' };
    } });

  add({ id: 'rt-acl', cat: 'router', label: 'Liste de contrôle d’accès (ACL étendue)', fields: [
    { id: 'name', label: 'Nom de l’ACL', value: 'FILTRE_ETUDIANTS' },
    { id: 'rules', label: 'Règles : action proto source destination [eq port]', value: 'permit udp 192.168.10.0/24 192.168.20.10 eq domain\npermit tcp 192.168.10.0/24 192.168.20.30 eq 80\npermit tcp 192.168.10.0/24 192.168.20.30 eq 443\ndeny ip 192.168.10.0/24 192.168.20.0/24\npermit ip any any', type: 'area', help: 'Source/destination : any, une IP, ou réseau/préfixe' },
    { id: 'iface', label: 'Interface d’application', value: 'GigabitEthernet0/0.10' },
    { id: 'dir', label: 'Sens', value: 'in', type: 'select', options: [['in', 'in (entrant, recommandé)'], ['out', 'out (sortant)']] }],
    gen: p => {
      const name = val(p.name, RX.name, 'Nom de l’ACL');
      const iface = val(p.iface, new RegExp('^' + IFS + '(?:\\.\\d{1,4})?$', 'i'), 'Interface');
      const dir = p.dir === 'out' ? 'out' : 'in';
      const rules = rows(p.rules, 'Règles', 40).map((l, i) => {
        const w = words(l);
        if (!['permit', 'deny'].includes(w[0])) fail(`Règle ${i + 1} : permit ou deny attendu.`);
        if (!['ip', 'tcp', 'udp', 'icmp'].includes(w[1])) fail(`Règle ${i + 1} : protocole ip, tcp, udp ou icmp.`);
        if (w.length < 4) fail(`Règle ${i + 1} : source et destination attendues.`);
        let out = `${w[0]} ${w[1]} ${aclAddr(w[2], 'Règle ' + (i + 1))} ${aclAddr(w[3], 'Règle ' + (i + 1))}`;
        if (w.length > 4) {
          if (!['tcp', 'udp'].includes(w[1]) || w[4] !== 'eq' || w.length !== 6) fail(`Règle ${i + 1} : « eq port » seulement pour tcp/udp.`);
          const names = PORT_NUM[w[1]];
          out += ' eq ' + (Object.prototype.hasOwnProperty.call(names, w[5]) ? names[w[5]] : int(w[5], 1, 65535, `Règle ${i + 1} port (${w[1]})`));
        }
        return ` ${(i + 1) * 10} ${out}`;
      });
      return { filename: `acl-${name}.txt`, title: 'ACL étendue', code: `${header('!', 'ACL étendue Cisco IOS')}
! Attention : la liste existante du même nom est remplacée.
configure terminal
no ip access-list extended ${name}
ip access-list extended ${name}
${rules.join('\n')}
exit
interface ${iface}
 ip access-group ${name} ${dir}
exit
end
show access-lists ${name}
show ip interface ${iface} | include access list
! Après validation seulement : copy running-config startup-config
`, notes: 'Les règles sont lues dans l’ordre ; un « deny any any » implicite termine toute ACL. Placer une ACL étendue au plus près de la source. Garder un accès console : une erreur peut couper la session SSH.' };
    } });

  // ===== Active Directory (PowerShell) =====
  add({ id: 'ad', cat: 'ad', label: 'OU, groupe et utilisateur', fields: [
    { id: 'domain', label: 'Domaine AD existant', value: 'sio.test' }, { id: 'ou', label: 'Unité d’organisation', value: 'BTS_SIO' },
    { id: 'group', label: 'Groupe de sécurité', value: 'GG_SIO' }, { id: 'user', label: 'Identifiant utilisateur', value: 'eleve01' }],
    gen: p => C.generate('ad', p) });

  add({ id: 'ad-csv', cat: 'ad', label: 'Import d’utilisateurs en masse (CSV)', fields: [
    { id: 'domain', label: 'Domaine AD existant', value: 'sio.test' },
    { id: 'ou', label: 'OU racine (créée si absente)', value: 'BTS_SIO' },
    { id: 'csv', label: 'Chemin du fichier CSV', value: 'C:\\Scripts\\utilisateurs.csv' },
    { id: 'format', label: 'Format de l’identifiant', value: 'p.nom', type: 'select', options: [['prenom.nom', 'prenom.nom'], ['p.nom', 'p.nom (initiale)'], ['nom.p', 'nom.p']] },
    { id: 'home', label: 'Dossiers personnels (partage UNC)', value: '', help: 'Ex. \\\\SRV-AD\\Perso$ — vide = aucun' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Domaine'), ou = val(p.ou, RX.name, 'OU'), csv = val(p.csv, RX.winpath, 'Chemin CSV');
      const fmt = { 'prenom.nom': '"$p.$n"', 'p.nom': '"$($p.Substring(0,1)).$n"', 'nom.p': '"$n.$($p.Substring(0,1))"' }[p.format] || fail('Format invalide.');
      const home = String(p.home || '').trim() ? val(p.home, RX.unc, 'Partage UNC') : '';
      return { filename: 'import-utilisateurs.ps1', title: 'Import d’utilisateurs AD', code: String.raw`${header('#', 'Import d’utilisateurs Active Directory depuis un CSV')}
# Windows PowerShell 5.1 + module ActiveDirectory (RSAT). Domaine existant.
# Fichier CSV en UTF-8, séparateur ; avec cette première ligne :
#   Prenom;Nom;Service
#   Jean;Dupont;Compta
#   Élodie;Martin;Direction
# Aperçu : .\import-utilisateurs.ps1     |   Application : .\import-utilisateurs.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
Import-Module ActiveDirectory
${checkDomain(dom)}
$Domain   = Get-ADDomain
$BaseOu   = "OU=${ou},$($Domain.DistinguishedName)"
$CsvPath  = '${csv}'
$HomeRoot = '${home}'
$LogFile  = Join-Path $PSScriptRoot ("import-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".log")

function Write-Log([string]$Message) {
    $line = (Get-Date -Format 'HH:mm:ss') + ' ' + $Message
    Write-Output $line
    if ($Apply) { Add-Content -Path $LogFile -Value $line -Encoding UTF8 }
}
function ConvertTo-Ascii([string]$Text) {
    $d = $Text.Normalize([Text.NormalizationForm]::FormD)
    $s = -join ($d.ToCharArray() | Where-Object { [Globalization.CharUnicodeInfo]::GetUnicodeCategory($_) -ne 'NonSpacingMark' })
    return ($s.ToLower() -replace '[^a-z0-9]', '')
}
function New-Login([string]$Prenom, [string]$Nom) {
    $p = ConvertTo-Ascii $Prenom
    $n = ConvertTo-Ascii $Nom
    if (-not $p -or -not $n) { return $null }
    $login = ${fmt}
    if ($login.Length -gt 20) { $login = $login.Substring(0, 20) }
    return $login.Trim('.')
}

$rows = @(Import-Csv -Path $CsvPath -Delimiter ';' -Encoding UTF8)
if ($rows.Count -eq 0) { throw 'Le fichier CSV est vide.' }
foreach ($col in 'Prenom', 'Nom', 'Service') {
    if ($rows[0].PSObject.Properties.Name -notcontains $col) { throw "Colonne manquante dans le CSV : $col" }
}

if ($Apply) {
    $Password = Read-Host 'Mot de passe initial commun (à changer à la 1re connexion)' -AsSecureString
    if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$BaseOu'")) {
        New-ADOrganizationalUnit -Name '${ou}' -Path $Domain.DistinguishedName
        Write-Log "OU créée : ${ou}"
    }
}

$created = 0
foreach ($r in $rows) {
    $prenom  = "$($r.Prenom)".Trim()
    $nom     = "$($r.Nom)".Trim()
    $service = "$($r.Service)".Trim()
    if ($service -notmatch '^[A-Za-z][A-Za-z0-9_-]{0,30}$') { Write-Log "IGNORÉ (service invalide) : $prenom $nom" ; continue }
    $login = New-Login $prenom $nom
    if (-not $login) { Write-Log "IGNORÉ (nom ou prénom vide) : $prenom $nom" ; continue }
    if (Get-ADUser -Filter "SamAccountName -eq '$login'") { Write-Log "EXISTE DÉJÀ : $login (inchangé)" ; continue }
    $ouDn  = "OU=$service,$BaseOu"
    $group = "GG_$service"
    if (-not $Apply) { Write-Log "APERÇU : $login ($prenom $nom) -> $ouDn, groupe $group" ; continue }
    try {
        if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$ouDn'")) {
            New-ADOrganizationalUnit -Name $service -Path $BaseOu
            Write-Log "OU créée : $service"
        }
        if (-not (Get-ADGroup -Filter "SamAccountName -eq '$group'")) {
            New-ADGroup -Name $group -SamAccountName $group -GroupScope Global -GroupCategory Security -Path $ouDn
            Write-Log "Groupe créé : $group"
        }
        $params = @{
            Name = "$prenom $nom ($login)"; GivenName = $prenom; Surname = $nom; DisplayName = "$prenom $nom"
            SamAccountName = $login; UserPrincipalName = "$login@$($Domain.DNSRoot)"; Department = $service
            Path = $ouDn; AccountPassword = $Password; Enabled = $true; ChangePasswordAtLogon = $true
        }
        if ($HomeRoot) { $params.HomeDirectory = "$HomeRoot\$login"; $params.HomeDrive = 'H:' }
        New-ADUser @params
        Add-ADGroupMember -Identity $group -Members $login
        if ($HomeRoot) {
            $dir = "$HomeRoot\$login"
            if (-not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir | Out-Null }
            icacls $dir /grant "$($Domain.NetBIOSName)\$($login):(OI)(CI)M" | Out-Null
            if ($LASTEXITCODE -ne 0) { Write-Log "ATTENTION : droits NTFS non appliqués sur $dir" }
        }
        $created++
        Write-Log "CRÉÉ : $login ($prenom $nom) dans $service"
    } catch {
        Write-Log "ERREUR $login : $($_.Exception.Message)"
    }
}
if ($Apply) { Write-Log "$created compte(s) créé(s). Journal : $LogFile" } else { Write-Output 'Aucun changement. Relancer avec -Apply pour appliquer.' }
`, notes: 'Mode aperçu par défaut : rien n’est modifié sans -Apply. Une OU et un groupe global GG_<Service> sont créés par service. Les comptes existants ne sont jamais modifiés ; deux homonymes produisent le même identifiant : le second est signalé et ignoré. Le mot de passe initial est demandé à l’exécution et jamais écrit sur disque.' };
    } });

  add({ id: 'ad-shares', cat: 'ad', label: 'Partages et droits NTFS (AGDLP)', fields: [
    { id: 'base', label: 'Dossier racine sur le serveur', value: 'D:\\Partages' },
    { id: 'shares', label: 'Partages : NOM GROUPE:droit …', value: 'Commun GG_SIO:M\nCompta GG_Compta:M GG_Direction:R\nDirection GG_Direction:M', type: 'area', help: 'Droits : R = lecture, M = modification, F = contrôle total' },
    { id: 'abe', label: 'Masquer les dossiers non autorisés (ABE)', value: true, type: 'check' }],
    gen: p => {
      const base = val(p.base, RX.winpath, 'Dossier racine');
      const map = { R: 'RX', M: 'M', F: 'F' };
      const shares = rows(p.shares, 'Partages', 20).map(l => {
        const [nm, ...acl] = words(l);
        if (!acl.length) fail(`« ${l} » : au moins un GROUPE:droit.`);
        return { name: val(nm, RX.name, 'Nom du partage'), acl: acl.map(a => {
          const [g, r] = a.split(':'); if (!Object.prototype.hasOwnProperty.call(map, r)) fail(`« ${a} » : droit R, M ou F attendu.`);
          return [val(g, RX.name, 'Groupe'), map[r]];
        }) };
      });
      // Hashtables (et non tableaux imbriqués) : PowerShell aplatit @(@('a','b')) en deux chaînes.
      const list = shares.map(s => `    @{ Name = '${s.name}'; Rights = @(${s.acl.map(([g, r]) => `@{ G = '${g}'; R = '${r}' }`).join(', ')}) }`).join("\n");
      return { filename: 'partages-ntfs.ps1', title: 'Partages et droits NTFS', code: String.raw`${header('#', 'Partages SMB et droits NTFS')}
# À exécuter en administrateur sur le serveur de fichiers membre du domaine (module ActiveDirectory requis).
# Bonne pratique AGDLP : les droits sont donnés à des groupes, jamais à des utilisateurs.
# Aperçu : .\partages-ntfs.ps1     |   Application : .\partages-ntfs.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
Import-Module ActiveDirectory
$NetBios = (Get-ADDomain).NetBIOSName
$Base = '${base}'
$Shares = @(
${list}
)
# SID universels : fonctionnent quelle que soit la langue de Windows
$AuthUsers = ([Security.Principal.SecurityIdentifier]'S-1-5-11').Translate([Security.Principal.NTAccount]).Value

foreach ($s in $Shares) {
    foreach ($r in $s.Rights) {
        if (-not (Get-ADGroup -Filter "SamAccountName -eq '$($r.G)'")) { throw "Groupe introuvable dans l'AD : $($r.G)" }
    }
}
foreach ($s in $Shares) {
    $path = Join-Path $Base $s.Name
    if (-not $Apply) {
        Write-Output ("APERÇU : $path -> \\$env:COMPUTERNAME\$($s.Name) ; " + (($s.Rights | ForEach-Object { "$($_.G)=$($_.R)" }) -join ', '))
        continue
    }
    New-Item -ItemType Directory -Path $path -Force | Out-Null
    # Coupe l'héritage puis ne garde que Administrateurs, SYSTEM et les groupes choisis
    icacls $path /inheritance:r /grant:r '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-18:(OI)(CI)F' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "icacls a échoué sur $path" }
    foreach ($r in $s.Rights) {
        icacls $path /grant:r "$NetBios\$($r.G):(OI)(CI)$($r.R)" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "Droit non appliqué : $($r.G) sur $path" }
    }
    if (-not (Get-SmbShare -Name $s.Name -ErrorAction SilentlyContinue)) {
        New-SmbShare -Name $s.Name -Path $path -FullAccess $AuthUsers${p.abe ? ' -FolderEnumerationMode AccessBased' : ''} | Out-Null
        Write-Output "Partage créé : \\$env:COMPUTERNAME\$($s.Name)"
    } else {
        Write-Output "Partage déjà présent (droits NTFS mis à jour) : $($s.Name)"
    }
}
if ($Apply) { Get-SmbShare | Where-Object { $_.Path -like "$Base*" } | Format-Table Name, Path, FolderEnumerationMode } else { Write-Output 'Aucun changement. Relancer avec -Apply pour appliquer.' }
`, notes: 'Les droits de partage sont ouverts aux utilisateurs authentifiés : la sécurité repose sur les droits NTFS, plus fins. Les groupes doivent exister avant l’exécution. L’héritage est coupé sur chaque dossier : vérifier avec « icacls <dossier> ».' };
    } });

  add({ id: 'ad-dhcp', cat: 'ad', label: 'Rôle DHCP Windows Server', fields: [
    { id: 'domain', label: 'Domaine AD', value: 'sio.test' },
    { id: 'server', label: 'IP de ce serveur DHCP', value: '192.168.20.10' },
    { id: 'dns', label: 'Serveur DNS distribué', value: '192.168.20.10' },
    { id: 'scopes', label: 'Étendues : NOM réseau/préfixe début fin passerelle', value: 'ETUDIANTS 192.168.10.0/24 192.168.10.100 192.168.10.200 192.168.10.1\nSERVEURS 192.168.20.0/24 192.168.20.100 192.168.20.150 192.168.20.1', type: 'area' },
    { id: 'lease', label: 'Durée du bail (jours)', value: '1' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Domaine'), srv = (ipv4(p.server, 'IP serveur'), p.server.trim()), dns = (ipv4(p.dns, 'DNS'), p.dns.trim());
      const lease = int(p.lease, 1, 30, 'Bail');
      const scopes = rows(p.scopes, 'Étendues', 16).map(l => {
        const [nm, n, a, b, gw] = words(l); const nt = net(n, 'Ligne « ' + l + ' »');
        const s = inNet(ipv4(a, 'Début'), nt, 'Début'), e = inNet(ipv4(b, 'Fin'), nt, 'Fin'), g = inNet(ipv4(gw, 'Passerelle'), nt, 'Passerelle');
        if (s > e) fail(`${nm} : début après la fin.`);
        if (g >= s && g <= e) fail(`${nm} : la passerelle est dans la plage distribuée.`);
        return { name: val(nm, RX.name, 'Nom'), nt, s: toIp(s), e: toIp(e), gw: toIp(g) };
      });
      noOverlap(scopes.map(x => x.nt), 'Étendues');
      return { filename: 'dhcp-windows.ps1', title: 'DHCP Windows Server', code: String.raw`${header('#', 'Rôle DHCP Windows Server')}
# Windows Server 2016+ membre du domaine. Autoriser un serveur DHCP dans l'AD exige un compte
# membre de « Administrateurs de l'entreprise » (Enterprise Admins).
# Le serveur doit avoir une IP fixe. Aperçu : .\dhcp-windows.ps1  |  Application : .\dhcp-windows.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$Scopes = @(
${scopes.map(x => `    @{ Name = '${x.name}'; Id = '${x.nt.address}'; Mask = '${x.nt.mask}'; Start = '${x.s}'; End = '${x.e}'; Router = '${x.gw}' }`).join('\n')}
)
if (-not $Apply) {
    $Scopes | ForEach-Object { Write-Output "APERÇU : étendue $($_.Name) $($_.Start) -> $($_.End), passerelle $($_.Router)" }
    Write-Output 'Aucun changement. Relancer avec -Apply pour appliquer.'
    return
}
Install-WindowsFeature DHCP -IncludeManagementTools | Out-Null
try { Add-DhcpServerSecurityGroup } catch { Write-Output 'Groupes de sécurité DHCP déjà présents.' }
Restart-Service DHCPServer
if (-not (Get-DhcpServerInDC | Where-Object { $_.IPAddress -eq '${srv}' })) {
    Add-DhcpServerInDC -DnsName "$env:COMPUTERNAME.${dom}" -IPAddress '${srv}'
}
# Supprime l'avertissement « configuration post-installation » du Gestionnaire de serveur
Set-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\ServerManager\Roles\12' -Name ConfigurationState -Value 2 -ErrorAction SilentlyContinue
Set-DhcpServerv4OptionValue -DnsServer '${dns}' -DnsDomain '${dom}' -Force
foreach ($s in $Scopes) {
    if (-not (Get-DhcpServerv4Scope -ScopeId $s.Id -ErrorAction SilentlyContinue)) {
        Add-DhcpServerv4Scope -Name $s.Name -StartRange $s.Start -EndRange $s.End -SubnetMask $s.Mask -LeaseDuration (New-TimeSpan -Days ${lease}) -State Active
        Write-Output "Étendue créée : $($s.Name)"
    }
    Set-DhcpServerv4OptionValue -ScopeId $s.Id -Router $s.Router
}
Get-DhcpServerv4Scope | Format-Table ScopeId, Name, StartRange, EndRange, State
`, notes: 'Les étendues des VLAN distants ne servent que si le routeur relaie les requêtes (ip helper-address vers ce serveur). Un seul serveur DHCP doit répondre par réseau : désactiver le DHCP du routeur ou de la box du lab.' };
    } });

  add({ id: 'ad-gpo', cat: 'ad', label: 'Mots de passe et GPO de restrictions', fields: [
    { id: 'domain', label: 'Domaine AD', value: 'sio.test' },
    { id: 'group', label: 'Groupe soumis à la politique de mot de passe', value: 'GG_SIO' },
    { id: 'minlen', label: 'Longueur minimale', value: '12' },
    { id: 'lockout', label: 'Verrouillage après N échecs (0 = jamais)', value: '5' },
    { id: 'maxage', label: 'Expiration du mot de passe (jours)', value: '365', help: 'L’ANSSI recommande une expiration longue plutôt que des changements fréquents.' },
    { id: 'ou', label: 'OU ciblée par la GPO', value: 'BTS_SIO' },
    { id: 'gpo', label: 'Nom de la GPO', value: 'GPO_Restrictions_Etudiants' },
    { id: 'cpl', label: 'Bloquer le Panneau de configuration', value: true, type: 'check' },
    { id: 'cmd', label: 'Bloquer l’invite de commandes', value: true, type: 'check' },
    { id: 'lock', label: 'Verrouillage écran après (minutes, 0 = non)', value: '10' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Domaine'), group = val(p.group, RX.name, 'Groupe'), ou = val(p.ou, RX.name, 'OU');
      const gpo = val(p.gpo, RX.name, 'Nom de GPO'), min = int(p.minlen, 8, 64, 'Longueur'), lock = int(p.lockout, 0, 50, 'Verrouillage');
      const age = int(p.maxage, 2, 999, 'Expiration'), scr = int(p.lock, 0, 120, 'Verrouillage écran');
      const reg = [];
      if (p.cpl) reg.push(String.raw`Set-GPRegistryValue -Name $GpoName -Key 'HKCU\Software\Microsoft\Windows\CurrentVersion\Policies\Explorer' -ValueName 'NoControlPanel' -Type DWord -Value 1 | Out-Null`);
      if (p.cmd) reg.push(String.raw`Set-GPRegistryValue -Name $GpoName -Key 'HKCU\Software\Policies\Microsoft\Windows\System' -ValueName 'DisableCMD' -Type DWord -Value 2 | Out-Null  # 2 = scripts .bat toujours autorisés`);
      if (scr) reg.push(...['ScreenSaveActive|1', 'ScreenSaverIsSecure|1', 'ScreenSaveTimeOut|' + scr * 60, 'SCRNSAVE.EXE|scrnsave.scr'].map(x => { const [n, v] = x.split('|'); return String.raw`Set-GPRegistryValue -Name $GpoName -Key 'HKCU\Software\Policies\Microsoft\Windows\Control Panel\Desktop' -ValueName '${n}' -Type String -Value '${v}' | Out-Null`; }));
      return { filename: 'gpo-securite.ps1', title: 'Mots de passe et GPO', code: String.raw`${header('#', 'Politique de mots de passe (PSO) et GPO de restrictions')}
# Contrôleur de domaine ou poste RSAT, en administrateur du domaine. Niveau fonctionnel 2008 minimum.
# Aperçu : .\gpo-securite.ps1     |   Application : .\gpo-securite.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
Import-Module ActiveDirectory, GroupPolicy
${checkDomain(dom)}
$Domain  = Get-ADDomain
$Target  = "OU=${ou},$($Domain.DistinguishedName)"
$GpoName = '${gpo}'
if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$Target'")) { throw "OU introuvable : $Target" }
if (-not (Get-ADGroup -Filter "SamAccountName -eq '${group}'")) { throw 'Groupe introuvable : ${group}' }
if (-not $Apply) {
    Write-Output 'APERÇU : politique de mot de passe affinée PSO_${group} (${min} caractères, verrouillage ${lock || 'désactivé'}) appliquée au groupe ${group}.'
    Write-Output "APERÇU : GPO $GpoName liée à $Target (${reg.length} paramètre(s))."
    Write-Output 'Aucun changement. Relancer avec -Apply pour appliquer.'
    return
}
# 1. Politique de mot de passe affinée (Fine-Grained Password Policy) pour le groupe
$pso = Get-ADFineGrainedPasswordPolicy -Filter "Name -eq 'PSO_${group}'"
$psoParams = @{
    MinPasswordLength = ${min}; ComplexityEnabled = $true; PasswordHistoryCount = 12; ReversibleEncryptionEnabled = $false
    MinPasswordAge = (New-TimeSpan -Days 1); MaxPasswordAge = (New-TimeSpan -Days ${age})
    LockoutThreshold = ${lock}; LockoutDuration = (New-TimeSpan -Minutes 15); LockoutObservationWindow = (New-TimeSpan -Minutes 15)
}
if (-not $pso) {
    New-ADFineGrainedPasswordPolicy -Name 'PSO_${group}' -Precedence 10 @psoParams
} else {
    Set-ADFineGrainedPasswordPolicy -Identity 'PSO_${group}' @psoParams
}
Add-ADFineGrainedPasswordPolicySubject -Identity 'PSO_${group}' -Subjects '${group}'
# 2. GPO de restrictions utilisateur, liée à l'OU
if (-not (Get-GPO -Name $GpoName -ErrorAction SilentlyContinue)) { New-GPO -Name $GpoName -Comment 'Généré par NetLab SIO' | Out-Null }
${reg.join('\n') || '# Aucun paramètre de restriction choisi.'}
if (-not ((Get-GPInheritance -Target $Target).GpoLinks | Where-Object { $_.DisplayName -eq $GpoName })) {
    New-GPLink -Name $GpoName -Target $Target -LinkEnabled Yes | Out-Null
}
Get-ADFineGrainedPasswordPolicy -Identity 'PSO_${group}' | Format-List Name, MinPasswordLength, LockoutThreshold, MaxPasswordAge
Get-GPInheritance -Target $Target
# Côté poste client : gpupdate /force puis gpresult /r
`, notes: 'La PSO s’applique au groupe sans toucher la Default Domain Policy. Les restrictions sont des paramètres « Utilisateur » : elles visent les comptes placés dans l’OU (ou ses sous-OU), pas les ordinateurs.' };
    } });

  add({ id: 'ad-audit', cat: 'ad', label: 'Audit des comptes inactifs', fields: [
    { id: 'domain', label: 'Domaine AD', value: 'sio.test' },
    { id: 'days', label: 'Inactif depuis (jours)', value: '90' },
    { id: 'report', label: 'Rapport CSV', value: 'C:\\Scripts\\audit-comptes.csv' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Domaine'), days = int(p.days, 15, 730, 'Jours'), rep = val(p.report, RX.winpath, 'Chemin du rapport');
      return { filename: 'audit-comptes.ps1', title: 'Audit des comptes', code: String.raw`${header('#', 'Audit des comptes utilisateurs Active Directory')}
# Rapport : comptes actifs sans connexion depuis ${days} jours, et mots de passe qui n'expirent jamais.
# Rapport seul : .\audit-comptes.ps1     |   Rapport + désactivation des inactifs : .\audit-comptes.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
Import-Module ActiveDirectory
${checkDomain(dom)}
$Limit = (Get-Date).AddDays(-${days})
$users = Get-ADUser -Filter 'Enabled -eq $true' -Properties LastLogonDate, PasswordLastSet, PasswordNeverExpires, whenCreated, SID
$report = foreach ($u in $users) {
    $inactive = ($u.LastLogonDate -and $u.LastLogonDate -lt $Limit) -or (-not $u.LastLogonDate -and $u.whenCreated -lt $Limit)
    if ($inactive -or $u.PasswordNeverExpires) {
        [pscustomobject]@{
            Login = $u.SamAccountName; Nom = $u.Name; DerniereConnexion = $u.LastLogonDate
            MotDePasseChange = $u.PasswordLastSet; MdpNExpireJamais = $u.PasswordNeverExpires
            Inactif = [bool]$inactive; Builtin = $u.SID.Value -match '-(500|501|502)$'
            Emplacement = ($u.DistinguishedName -replace '^CN=.+?,(?=(OU|CN)=)', '')
        }
    }
}
$report = @($report)
$report | Export-Csv -Path '${rep}' -NoTypeInformation -Delimiter ';' -Encoding UTF8
$report | Format-Table Login, DerniereConnexion, Inactif, MdpNExpireJamais -AutoSize
Write-Output "$($report.Count) compte(s) signalé(s). Rapport : ${rep}"
if ($Apply) {
    foreach ($r in $report | Where-Object { $_.Inactif -and -not $_.Builtin }) {
        Disable-ADAccount -Identity $r.Login
        Set-ADUser -Identity $r.Login -Description ("Désactivé par audit le " + (Get-Date -Format 'dd/MM/yyyy'))
        Write-Output "Désactivé : $($r.Login)"
    }
}
`, notes: 'LastLogonDate est répliqué avec un retard possible de 9 à 14 jours : prévoir une marge. Les comptes intégrés (Administrateur, Invité, krbtgt) ne sont jamais désactivés. Désactiver plutôt que supprimer : un compte désactivé se réactive en un clic.' };
    } });

  // ===== Linux (Bash) =====
  add({ id: 'linux', cat: 'linux', label: 'Compte et service SSH', fields: [{ id: 'user', label: 'Compte à créer', value: 'eleve01' }], gen: p => C.generate('linux', p) });
  add({ id: 'netplan', cat: 'linux', label: 'Adresse IP fixe (Netplan, Ubuntu)', fields: [
    { id: 'iface', label: 'Interface réseau', value: 'ens33' }, { id: 'address', label: 'IPv4 / préfixe', value: '192.168.10.30/24' },
    { id: 'gateway', label: 'Passerelle', value: '192.168.10.1' }, { id: 'dns', label: 'Serveur DNS', value: '192.168.10.20' }],
    gen: p => C.generate('netplan', p) });

  add({ id: 'lx-ifupdown', cat: 'linux', label: 'Adresse IP fixe (Debian, ifupdown)', fields: [
    { id: 'host', label: 'Nom de la machine', value: 'srv-web' },
    { id: 'iface', label: 'Interface réseau', value: 'ens18' },
    { id: 'address', label: 'IPv4 / préfixe', value: '192.168.20.30/24' },
    { id: 'gateway', label: 'Passerelle', value: '192.168.20.1' },
    { id: 'dns', label: 'Serveur DNS', value: '192.168.20.10' },
    { id: 'domain', label: 'Domaine de recherche', value: 'sio.test' }],
    gen: p => {
      const host = val(p.host, RX.host, 'Nom'), iface = val(p.iface, /^[a-z][a-z0-9]{0,14}$/, 'Interface'), a = hostCidr(p.address, 'Adresse');
      const gw = inNet(ipv4(p.gateway, 'Passerelle'), a, 'Passerelle'); if (gw === a.value) fail('Passerelle identique à l’adresse.');
      ipv4(p.dns, 'DNS'); const dom = val(p.domain, RX.domain, 'Domaine');
      return { filename: 'ip-fixe-debian.sh', title: 'IP fixe Debian', code: `#!/usr/bin/env bash
${header('#', 'Adresse IP fixe Debian 12 (ifupdown)')}
# À lancer depuis la CONSOLE de la VM (la connexion SSH peut être coupée).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
ip link show '${iface}' >/dev/null || { echo "Interface ${iface} introuvable (voir : ip -br link)." >&2; exit 1; }
STAMP=$(date +%Y%m%d-%H%M%S)
cp -a /etc/network/interfaces "/etc/network/interfaces.bak-$STAMP"
cp -a /etc/resolv.conf "/etc/resolv.conf.bak-$STAMP" 2>/dev/null || true
# Arrêter l'interface AVEC l'ancienne configuration (stoppe aussi le client DHCP éventuel)
ifdown '${iface}' 2>/dev/null || true
pkill -f "dhclient.*${iface}" 2>/dev/null || true
ip addr flush dev '${iface}'
cat > /etc/network/interfaces <<'EOF'
# Généré par NetLab SIO
source /etc/network/interfaces.d/*

auto lo
iface lo inet loopback

auto ${iface}
iface ${iface} inet static
    address ${a.address}/${a.prefix}
    gateway ${toIp(gw)}
EOF
cat > /etc/resolv.conf <<'EOF'
domain ${dom}
search ${dom}
nameserver ${p.dns.trim()}
EOF
hostnamectl set-hostname '${host}'
sed -i '/^127\\.0\\.1\\.1/d' /etc/hosts
echo "127.0.1.1 ${host}.${dom} ${host}" >> /etc/hosts
ifup '${iface}'
ip -br address show '${iface}'
ip route
ping -c 2 '${toIp(gw)}' || echo "La passerelle ne répond pas : vérifier le câblage / VLAN."
# Retour arrière : ifdown ${iface}; cp /etc/network/interfaces.bak-$STAMP /etc/network/interfaces; ifup ${iface}
`, notes: 'Si NetworkManager gère l’interface (Debian avec bureau), utiliser nmcli à la place. Le fichier /etc/resolv.conf peut être réécrit par un client DHCP restant : vérifier qu’aucun dhclient ne tourne.' };
    } });

  add({ id: 'lx-users', cat: 'linux', label: 'Création de comptes en masse', fields: [
    { id: 'list', label: 'Comptes : login groupe', value: 'jdupont etudiants\nemartin etudiants\npprof profs', type: 'area' },
    { id: 'sudo', label: 'Groupe ayant les droits sudo', value: '', help: 'Ex. profs — vide = aucun' }],
    gen: p => {
      const list = rows(p.list, 'Comptes', 200).map(l => { const [u, g] = words(l); return [val(u, /^[a-z][a-z0-9_-]{0,30}$/, 'Login'), val(g, /^[a-z][a-z0-9_-]{0,30}$/, 'Groupe')]; });
      if (list.some(([u]) => ['root', 'daemon', 'nobody', 'bin', 'sys'].includes(u))) fail('Compte système interdit.');
      if (new Set(list.map(x => x[0])).size !== list.length) fail('Login en double.');
      const sudo = String(p.sudo || '').trim() ? val(p.sudo, /^[a-z][a-z0-9_-]{0,30}$/, 'Groupe sudo') : '';
      return { filename: 'comptes-linux.sh', title: 'Comptes Linux en masse', code: `#!/usr/bin/env bash
${header('#', 'Création de comptes Linux en masse')}
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
umask 077
OUT="/root/comptes-$(date +%Y%m%d-%H%M%S).csv"
echo "login;groupe;mot_de_passe_temporaire" > "$OUT"

genpass() { head -c 48 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 14; }

creer() {
  local login="$1" groupe="$2" mdp
  getent group "$groupe" >/dev/null || { groupadd "$groupe"; echo "Groupe créé : $groupe"; }
  if id "$login" &>/dev/null; then echo "EXISTE : $login (inchangé)"; return 0; fi
  useradd --create-home --shell /bin/bash --groups "$groupe" "$login"
  mdp="$(genpass)"
  echo "$login:$mdp" | chpasswd
  chage -d 0 "$login"            # changement obligatoire à la 1re connexion
  chmod 750 "/home/$login"
  echo "$login;$groupe;$mdp" >> "$OUT"
  echo "CRÉÉ : $login ($groupe)"
}

${list.map(([u, g]) => `creer '${u}' '${g}'`).join('\n')}
${sudo ? `
getent group '${sudo}' >/dev/null || groupadd '${sudo}'
echo '%${sudo} ALL=(ALL:ALL) ALL' > /etc/sudoers.d/60-netlab-${sudo}
chmod 440 /etc/sudoers.d/60-netlab-${sudo}
visudo -cf /etc/sudoers.d/60-netlab-${sudo} || { rm -f /etc/sudoers.d/60-netlab-${sudo}; echo "Règle sudo invalide, supprimée." >&2; exit 1; }
echo "Droits sudo donnés au groupe ${sudo}"
` : ''}
echo
echo "Mots de passe temporaires : $OUT (lisible par root uniquement)."
echo "Les transmettre aux utilisateurs puis supprimer le fichier : shred -u $OUT"
`, notes: 'Chaque compte reçoit un mot de passe aléatoire à changer à la première connexion. Le fichier des mots de passe n’est lisible que par root : le supprimer après distribution. Les comptes existants ne sont pas modifiés.' };
    } });

  add({ id: 'lx-ssh', cat: 'linux', label: 'Durcissement SSH + pare-feu UFW + Fail2ban', fields: [
    { id: 'port', label: 'Port SSH', value: '22' },
    { id: 'group', label: 'Groupe autorisé en SSH', value: 'sshusers', help: 'Vide = tous les comptes. L’utilisateur sudo courant y est ajouté.' },
    { id: 'pwd', label: 'Autoriser les mots de passe (sinon clés uniquement)', value: true, type: 'check' },
    { id: 'ports', label: 'Autres ports à ouvrir (tcp, virgules)', value: '80,443', help: 'Vide = aucun' },
    { id: 'f2b', label: 'Installer Fail2ban', value: true, type: 'check' }],
    gen: p => {
      const port = int(p.port, 1, 65535, 'Port SSH');
      if (port !== 22 && port < 1024) fail('Port SSH : 22 ou supérieur à 1023.');
      const group = String(p.group || '').trim() ? val(p.group, /^[a-z][a-z0-9_-]{0,30}$/, 'Groupe') : '';
      const extra = String(p.ports || '').split(',').map(s => s.trim()).filter(Boolean).map(x => int(x, 1, 65535, 'Port'));
      return { filename: 'durcissement-ssh.sh', title: 'Durcissement SSH', code: `#!/usr/bin/env bash
${header('#', 'Durcissement SSH, pare-feu UFW et Fail2ban — Debian 12 / Ubuntu 22.04+')}
# Garder une console locale ouverte pendant l'exécution (risque de perte d'accès distant).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
# Préfixe 00 : sshd garde la PREMIÈRE valeur lue, et lit sshd_config.d par ordre alphabétique
# (sinon 50-cloud-init.conf d'Ubuntu pourrait imposer PasswordAuthentication yes).
CONF=/etc/ssh/sshd_config.d/00-netlab.conf
grep -qE '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\\.d/' /etc/ssh/sshd_config \\
  || { echo "sshd_config n'inclut pas sshd_config.d : version trop ancienne, arrêt." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y openssh-server ufw${p.f2b ? ' fail2ban python3-systemd' : ''}
${group ? `
getent group '${group}' >/dev/null || groupadd '${group}'
if [[ -n "\${SUDO_USER:-}" ]]; then usermod -aG '${group}' "$SUDO_USER"; echo "$SUDO_USER ajouté à ${group}"; fi
` : ''}
cat > "$CONF" <<'EOF'
# Généré par NetLab SIO
Port ${port}
PermitRootLogin no
PasswordAuthentication ${p.pwd ? 'yes' : 'no'}
KbdInteractiveAuthentication no
PubkeyAuthentication yes
MaxAuthTries 3
LoginGraceTime 30
X11Forwarding no
ClientAliveInterval 300
ClientAliveCountMax 2
${group ? `AllowGroups ${group}\n` : ''}EOF
chmod 644 "$CONF"
install -d -m 755 /run/sshd
if ! sshd -t; then rm -f "$CONF"; echo "Configuration SSH invalide : annulée." >&2; exit 1; fi
echo "Configuration effective :"
sshd -T | grep -Ei '^(port|permitrootlogin|passwordauthentication|allowgroups) '

ufw default deny incoming
ufw default allow outgoing
ufw allow ${port}/tcp comment 'SSH'
${extra.map(x => `ufw allow ${x}/tcp`).join('\n')}
ufw --force enable

# Ubuntu 22.10+ : SSH est démarré par ssh.socket
if systemctl is-active --quiet ssh.socket; then
  systemctl daemon-reload
  systemctl restart ssh.socket
else
  systemctl restart ssh
fi
${p.f2b ? `
cat > /etc/fail2ban/jail.d/60-netlab-sshd.conf <<'EOF'
[sshd]
enabled  = true
port     = ${port}
backend  = systemd
maxretry = 5
findtime = 10m
bantime  = 30m
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban
sleep 3
fail2ban-client status sshd || echo "Fail2ban démarre encore : vérifier avec fail2ban-client status sshd"
` : ''}
ss -lntp | grep -E ':${port}\\b' || echo "ATTENTION : sshd n'écoute pas sur ${port}."
ufw status verbose
echo "Tester DEPUIS UN AUTRE TERMINAL avant de fermer cette session : ssh -p ${port} <utilisateur>@<ip>"
`, notes: (p.pwd ? '' : 'Mots de passe désactivés : déposer d’abord une clé publique (ssh-copy-id) sinon plus personne ne pourra se connecter. ') + 'Les comptes qui doivent se connecter en SSH doivent appartenir au groupe autorisé (usermod -aG). En cas de blocage : depuis la console, supprimer /etc/ssh/sshd_config.d/00-netlab.conf et redémarrer ssh.' };
    } });

  add({ id: 'lx-dhcp', cat: 'linux', label: 'Serveur DHCP (isc-dhcp-server)', fields: [
    { id: 'iface', label: 'Interface d’écoute', value: 'ens18' },
    { id: 'subnets', label: 'Réseaux : réseau/préfixe début fin passerelle', value: '192.168.10.0/24 192.168.10.100 192.168.10.200 192.168.10.1', type: 'area' },
    { id: 'dns', label: 'Serveur DNS', value: '192.168.20.10' },
    { id: 'domain', label: 'Nom de domaine', value: 'sio.test' },
    { id: 'lease', label: 'Bail (heures)', value: '24' }],
    gen: p => {
      const iface = val(p.iface, /^[a-z][a-z0-9]{0,14}$/, 'Interface'); ipv4(p.dns, 'DNS'); const dom = val(p.domain, RX.domain, 'Domaine');
      const lease = int(p.lease, 1, 720, 'Bail') * 3600;
      const subs = rows(p.subnets, 'Réseaux', 16).map(l => {
        const [n, a, b, gw] = words(l); const nt = net(n, 'Ligne « ' + l + ' »');
        const s = inNet(ipv4(a, 'Début'), nt, 'Début'), e = inNet(ipv4(b, 'Fin'), nt, 'Fin'), g = inNet(ipv4(gw, 'Passerelle'), nt, 'Passerelle');
        if (s > e) fail('Début après la fin.'); if (g >= s && g <= e) fail('La passerelle est dans la plage distribuée.');
        return `subnet ${nt.address} netmask ${nt.mask} {\n  range ${toIp(s)} ${toIp(e)};\n  option routers ${toIp(g)};\n}`;
      });
      return { filename: 'dhcp-linux.sh', title: 'Serveur DHCP Linux', code: `#!/usr/bin/env bash
${header('#', 'Serveur DHCP isc-dhcp-server — Debian 12')}
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
ip link show '${iface}' >/dev/null || { echo "Interface ${iface} introuvable." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y isc-dhcp-server || true   # le 1er démarrage échoue tant qu'il n'est pas configuré
dpkg -s isc-dhcp-server >/dev/null
[[ -f /etc/dhcp/dhcpd.conf ]] && cp -a /etc/dhcp/dhcpd.conf "/etc/dhcp/dhcpd.conf.bak-$(date +%Y%m%d-%H%M%S)"
cat > /etc/dhcp/dhcpd.conf <<'EOF'
# Généré par NetLab SIO
option domain-name "${dom}";
option domain-name-servers ${p.dns.trim()};
default-lease-time ${lease};
max-lease-time ${lease * 2};
authoritative;
log-facility local7;

${subs.join('\n\n')}
EOF
sed -i 's/^INTERFACESv4=.*/INTERFACESv4="${iface}"/' /etc/default/isc-dhcp-server
sed -i 's/^INTERFACESv6=.*/INTERFACESv6=""/' /etc/default/isc-dhcp-server
dhcpd -t -cf /etc/dhcp/dhcpd.conf
systemctl enable isc-dhcp-server
systemctl restart isc-dhcp-server
systemctl --no-pager --lines=5 status isc-dhcp-server
echo "Baux attribués : cat /var/lib/dhcp/dhcpd.leases"
`, notes: 'Le serveur doit avoir une IP fixe dans un des réseaux déclarés (celui de l’interface d’écoute). Les autres réseaux sont servis via un relais (ip helper-address sur le routeur). isc-dhcp-server n’est plus développé (successeur : Kea) mais reste disponible dans Debian 12.' };
    } });

  add({ id: 'lx-dns', cat: 'linux', label: 'Serveur DNS (Bind9) : zone directe et inverse', fields: [
    { id: 'domain', label: 'Zone (domaine)', value: 'sio.lan' },
    { id: 'ns', label: 'Nom de ce serveur', value: 'srv-dns' },
    { id: 'nsip', label: 'IP de ce serveur', value: '192.168.20.11' },
    { id: 'rev', label: 'Réseau de la zone inverse (/24)', value: '192.168.20.0/24' },
    { id: 'records', label: 'Enregistrements A : nom IP', value: 'srv-web 192.168.20.30\nsrv-ad 192.168.20.10\nwww CNAME srv-web', type: 'area', help: 'Alias : nom CNAME cible' },
    { id: 'fwd', label: 'Redirecteur (DNS externe)', value: '1.1.1.1' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Zone').toLowerCase(), ns = val(p.ns, RX.host, 'Nom du serveur').toLowerCase();
      const nsip = ipv4(p.nsip, 'IP serveur'), rev = net(p.rev, 'Réseau inverse'); if (rev.prefix !== 24) fail('Zone inverse : réseau en /24 uniquement.');
      const fwd = String(p.fwd || '').trim() ? (ipv4(p.fwd, 'Redirecteur'), p.fwd.trim()) : '';
      const recs = [{ n: ns, t: 'A', v: toIp(nsip), ip: nsip }];
      for (const l of rows(p.records, 'Enregistrements', 100, 0)) {
        const w = words(l), n = val(w[0], RX.host, 'Nom').toLowerCase();
        if (w[1] === 'CNAME') recs.push({ n, t: 'CNAME', v: val(w[2], RX.host, 'Cible CNAME').toLowerCase() });
        else recs.push({ n, t: 'A', v: (ipv4(w[1], 'IP de ' + n), w[1]), ip: C.ip(w[1]) });
      }
      if (new Set(recs.map(r => r.n)).size !== recs.length) fail('Nom en double dans les enregistrements.');
      const revZone = rev.address.split('.').slice(0, 3).reverse().join('.') + '.in-addr.arpa';
      const soa = `@ IN SOA ${ns}.${dom}. hostmaster.${dom}. ( SERIAL_NETLAB 3600 900 604800 3600 )\n@ IN NS ${ns}.${dom}.`;
      const ptr = recs.filter(r => r.t === 'A' && r.ip >= rev.network && r.ip < rev.network + 256).map(r => `${r.ip % 256} IN PTR ${r.n}.${dom}.`);
      return { filename: 'dns-bind9.sh', title: 'DNS Bind9', code: `#!/usr/bin/env bash
${header('#', 'Serveur DNS Bind9 — Debian 12')}
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y bind9 bind9-utils bind9-dnsutils
STAMP=$(date +%Y%m%d-%H%M%S)
cp -a /etc/bind/named.conf.local "/etc/bind/named.conf.local.bak-$STAMP"
cp -a /etc/bind/named.conf.options "/etc/bind/named.conf.options.bak-$STAMP"
install -d -o root -g bind -m 750 /etc/bind/zones
SERIAL=$(date +%Y%m%d)01

cat > /etc/bind/named.conf.options <<'EOF'
options {
    directory "/var/cache/bind";
    recursion yes;
    allow-recursion { 127.0.0.1; localnets; };
    allow-transfer { none; };
${fwd ? `    forwarders { ${fwd}; };\n` : ''}    dnssec-validation auto;
    listen-on { any; };
    listen-on-v6 { any; };
};
EOF

cat > /etc/bind/named.conf.local <<'EOF'
zone "${dom}" { type primary; file "/etc/bind/zones/db.${dom}"; };
zone "${revZone}" { type primary; file "/etc/bind/zones/db.${revZone}"; };
EOF

cat > /etc/bind/zones/db.${dom} <<'EOF'
$TTL 3600
${soa}
${recs.map(r => `${r.n.padEnd(15)} IN ${r.t.padEnd(5)} ${r.t === 'CNAME' ? r.v + '.' + dom + '.' : r.v}`).join('\n')}
EOF

cat > /etc/bind/zones/db.${revZone} <<'EOF'
$TTL 3600
${soa}
${ptr.join('\n')}
EOF

sed -i "s/SERIAL_NETLAB/$SERIAL/" /etc/bind/zones/db.${dom} /etc/bind/zones/db.${revZone}
chown root:bind /etc/bind/zones/db.*
chmod 640 /etc/bind/zones/db.*
named-checkconf
named-checkzone '${dom}' /etc/bind/zones/db.${dom}
named-checkzone '${revZone}' /etc/bind/zones/db.${revZone}
systemctl enable named
systemctl restart named
dig @127.0.0.1 ${ns}.${dom} +short
dig @127.0.0.1 -x ${toIp(nsip)} +short
echo "À chaque modification d'une zone : incrémenter le numéro de série puis : rndc reload"
`, notes: 'Les clients doivent utiliser ce serveur comme DNS (DHCP ou configuration manuelle). Ne pas utiliser le même domaine qu’un Active Directory existant : l’AD gère déjà sa propre zone DNS. Zone inverse limitée ici à un /24.' };
    } });

  add({ id: 'lx-backup', cat: 'linux', label: 'Sauvegarde automatique (tar + cron)', fields: [
    { id: 'src', label: 'Dossiers à sauvegarder (espaces)', value: '/etc /home /var/www' },
    { id: 'dest', label: 'Dossier de destination', value: '/srv/sauvegardes' },
    { id: 'keep', label: 'Conservation (jours)', value: '14' },
    { id: 'hour', label: 'Heure d’exécution (0-23)', value: '2' }],
    gen: p => {
      const src = String(p.src || '').trim().split(/\s+/).filter(Boolean).map(s => val(s, RX.lnxpath, 'Dossier source'));
      const dest = val(p.dest, RX.lnxpath, 'Destination').replace(/\/+$/, '');
      if (!src.length || src.length > 20) fail('Entre 1 et 20 dossiers à sauvegarder.');
      if ([...src, dest].some(s => s.split('/').some(x => x === '.' || x === '..')) || !dest) fail('Chemin interdit (. ou ..).');
      if (src.some(s => s === '/' || dest === s.replace(/\/+$/, '') || dest.startsWith(s.replace(/\/+$/, '') + '/'))) fail('La destination ne doit pas être à l’intérieur d’un dossier sauvegardé.');
      const keep = int(p.keep, 1, 365, 'Conservation'), hour = int(p.hour, 0, 23, 'Heure');
      const rel = src.map(s => "'" + s.replace(/^\/+/, '').replace(/\/+$/, '') + "'").join(' ');
      return { filename: 'sauvegarde.sh', title: 'Sauvegarde automatique', code: `#!/usr/bin/env bash
${header('#', 'Sauvegarde automatique tar + cron — Debian / Ubuntu')}
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
command -v cron >/dev/null || { apt-get update && apt-get install -y cron; }
install -d -m 700 '${dest}'

cat > /usr/local/sbin/netlab-sauvegarde.sh <<'EOF'
#!/usr/bin/env bash
# Sauvegarde générée par NetLab SIO
set -uo pipefail
DEST='${dest}'
ARCHIVE="$DEST/sauvegarde-$(hostname -s)-$(date +%Y%m%d-%H%M%S).tar.gz"
tar --create --gzip --file "$ARCHIVE" --directory / --ignore-failed-read -- ${rel}
rc=$?
# Code 1 = fichiers modifiés pendant la lecture : sauvegarde utilisable
if [[ $rc -gt 1 ]]; then logger -t netlab-sauvegarde "ECHEC ($rc) $ARCHIVE"; exit $rc; fi
chmod 600 "$ARCHIVE"
find "$DEST" -maxdepth 1 -name 'sauvegarde-*.tar.gz' -mtime +${keep} -delete
logger -t netlab-sauvegarde "OK $ARCHIVE ($(du -h "$ARCHIVE" | cut -f1))"
EOF
chmod 700 /usr/local/sbin/netlab-sauvegarde.sh

echo "0 ${hour} * * * root /usr/local/sbin/netlab-sauvegarde.sh" > /etc/cron.d/netlab-sauvegarde
chmod 644 /etc/cron.d/netlab-sauvegarde

echo "Premier essai..."
/usr/local/sbin/netlab-sauvegarde.sh
ls -lh '${dest}'
echo "Journal : journalctl -t netlab-sauvegarde"
echo "Restaurer (dans un dossier de test) : mkdir -p /tmp/restau && tar -xzf <archive> -C /tmp/restau"
`, notes: 'Une sauvegarde sur le même disque ne protège pas d’une panne disque : copier aussi les archives ailleurs (NAS, autre serveur, règle 3-2-1). Tester régulièrement une restauration. Pour une base MariaDB, ajouter un mysqldump avant l’archive.' };
    } });

  add({ id: 'lx-adjoin', cat: 'linux', label: 'Intégrer un Linux au domaine AD (realmd/SSSD)', fields: [
    { id: 'domain', label: 'Domaine AD', value: 'sio.test' },
    { id: 'admin', label: 'Compte autorisé à joindre', value: 'Administrateur' },
    { id: 'dc', label: 'IP du contrôleur de domaine (source NTP)', value: '192.168.20.10' },
    { id: 'group', label: 'Groupe AD autorisé à se connecter', value: 'GG_SIO', help: 'Vide = tous les comptes du domaine' }],
    gen: p => {
      const dom = val(p.domain, RX.domain, 'Domaine').toLowerCase(), admin = val(p.admin, RX.name, 'Compte');
      ipv4(p.dc, 'IP du contrôleur'); const dc = p.dc.trim();
      const group = String(p.group || '').trim() ? val(p.group, RX.name, 'Groupe') : '';
      return { filename: 'jonction-ad.sh', title: 'Linux dans le domaine AD', code: `#!/usr/bin/env bash
${header('#', 'Jonction d\u2019un serveur Debian/Ubuntu au domaine Active Directory')}
# Prérequis : le DNS de cette machine pointe vers le contrôleur de domaine, et l'heure est synchronisée.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Exécuter avec sudo." >&2; exit 1; }
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y realmd sssd sssd-tools libnss-sss libpam-sss adcli samba-common-bin oddjob oddjob-mkhomedir krb5-user chrony
# Heure synchronisée sur le contrôleur de domaine (Kerberos refuse un écart de plus de 5 minutes)
install -d /etc/chrony/conf.d
grep -q '^confdir /etc/chrony/conf.d' /etc/chrony/chrony.conf || echo 'confdir /etc/chrony/conf.d' >> /etc/chrony/chrony.conf
echo "server ${dc} iburst prefer" > /etc/chrony/conf.d/60-netlab-dc.conf
systemctl restart chrony
sleep 2
chronyc sources || true
realm discover '${dom}' >/dev/null || { echo "Domaine ${dom} introuvable : vérifier le DNS (resolvectl status / /etc/resolv.conf)." >&2; exit 1; }
if realm list | grep -q "domain-name: ${dom}"; then
  echo "Déjà membre de ${dom}."
else
  echo "Mot de passe du compte ${admin} demandé :"
  realm join --user='${admin}' '${dom}'
fi
pam-auth-update --enable mkhomedir
${group ? `realm deny --all
realm permit --groups '${group}@${dom}'` : 'realm permit --all'}
systemctl restart sssd
realm list
id '${admin.toLowerCase()}@${dom}' || echo "Utilisateur non résolu : attendre quelques secondes puis réessayer."
echo "Connexion : ssh '<utilisateur>@${dom}'@<ip-de-ce-serveur>"
`, notes: 'Un écart d’horloge de plus de 5 minutes avec le contrôleur fait échouer Kerberos (chrony est installé pour cela). Le compte ordinateur est créé dans le conteneur « Computers » de l’AD. Le mot de passe d’administration est demandé à l’exécution, jamais stocké.' };
    } });

  const CATS = { switch: ['Switch Cisco', 'VLAN, sécurité, agrégation', '▧'], router: ['Routeur Cisco', 'Inter-VLAN, DHCP, NAT, ACL', '⇄'], ad: ['Active Directory', 'PowerShell Windows Server', '▦'], linux: ['Linux', 'Bash Debian / Ubuntu', '⌘'] };
  const api = { templates: T, cats: CATS, helpers: { net, hostCidr, mask, wild, toIp, lines } };
  if (typeof module !== 'undefined') module.exports = api; else root.NetTemplates = api;
})(typeof window !== 'undefined' ? window : globalThis);
