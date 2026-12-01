(function (root) {
  'use strict';
  const fail = m => { throw new Error(m); };
  function ip(s) {
    // Pas de zéro en tête : « 010 » serait lu en octal par certains outils (.NET, glibc).
    if (typeof s !== 'string' || !/^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$/.test(s)) fail('Adresse IPv4 invalide (4 nombres de 0 à 255, sans zéro en tête).');
    const a = s.split('.').map(Number);
    return a.reduce((n,x) => n*256+x,0);
  }
  function cidr(s) {
    const a = String(s).split('/');
    if(a.length!==2 || !/^\d+$/.test(a[1]) || +a[1]<1 || +a[1]>30) fail('Préfixe attendu : /1 à /30.');
    const value=ip(a[0]), prefix=+a[1], size=2**(32-prefix), network=Math.floor(value/size)*size;
    if(value===network || value===network+size-1) fail('Utiliser une adresse hôte, pas réseau ou broadcast.');
    return {value,prefix,network,size,address:a[0]};
  }
  const sameSubnet=(a,b)=>a.prefix===b.prefix && a.network===b.network;
  function text(v, re, label) { v=String(v||''); if(!re.test(v)) fail(label+' invalide.'); return v; }
  const name=(v,label='Nom')=>text(v,/^[A-Za-z][A-Za-z0-9_-]{0,30}$/,label);
  function vlan(v) { if(!/^\d+$/.test(String(v)) || +v<1 || +v>4094) fail('VLAN : entier entre 1 et 4094.'); return +v; }
  // VLAN que l'on peut créer et nommer : IOS refuse « name » sur 1 et 1002-1005.
  function userVlan(v) { const n=vlan(v); if(n===1||(n>=1002&&n<=1005)) fail('VLAN '+n+' réservé : choisir 2-1001 ou 1006-4094.'); return n; }
  function vlanList(s) { const a=String(s).split(',').map(x=>vlan(x.trim())); if(a.length>32) fail('32 VLAN maximum.'); return [...new Set(a)]; }
  function generate(type,p) {
    if(type==='cisco') {
      const host=name(p.host,'Hostname'), id=userVlan(p.vlan), label=name(p.label,'Nom du VLAN');
      const access=text(p.access,/^(?:GigabitEthernet|FastEthernet|TenGigabitEthernet)\d+(?:\/\d+){1,2}$/,'Interface access');
      const trunk=text(p.trunk,/^(?:GigabitEthernet|FastEthernet|TenGigabitEthernet)\d+(?:\/\d+){1,2}$/,'Interface trunk');
      if(access===trunk) fail('Les ports access et trunk doivent être différents.');
      const allowed=vlanList(p.allowed); if(!allowed.includes(id)) fail('Le trunk doit transporter le VLAN créé.');
      const others=allowed.filter(v=>v!==id&&v!==1&&(v<1002||v>1005));
      return {ext:'txt',filename:'switch-ios.txt',title:'VLAN, port access et trunk',code:`! LAB Cisco IOS / IOS XE — vérifier les noms de ports
! À coller en mode privilégié (invite se terminant par #).
! Sauvegarder d'abord : show running-config
! Le hostname et les ports indiqués seront modifiés.
configure terminal
hostname ${host}
vlan ${id}
 name ${label}
exit
${others.map(v=>`vlan ${v}\nexit`).join('\n')}${others.length?'\n':''}interface ${access}
 description POSTE_${label}
 switchport mode access
 switchport access vlan ${id}
 spanning-tree portfast
 spanning-tree bpduguard enable
 no shutdown
exit
interface ${trunk}
 description UPLINK_LAB
 switchport mode trunk
 switchport trunk allowed vlan ${allowed.join(',')}
 no shutdown
exit
end
show vlan brief
show interfaces trunk
show interfaces ${access} switchport
! Après validation seulement : copy running-config startup-config
`,notes:'Par défaut un trunk transporte tous les VLAN (1-4094) : la liste « allowed vlan » la restreint aux VLAN indiqués (remplace la liste existante ; « allowed vlan add » ajouterait sans restreindre). Les VLAN de la liste sont créés. Sur un switch multicouche (3560, 3650…), ajouter « switchport trunk encapsulation dot1q » avant « switchport mode trunk ». PortFast et BPDU Guard uniquement sur un port de poste, jamais entre switchs.'};
    }
    if(type==='ad') {
      const domain=text(p.domain,/^(?=.{3,190}$)[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?)+$/,'Domaine');
      const ou=name(p.ou,'OU'), user=text(p.user,/^[a-z][a-z0-9._-]{0,19}$/,'Identifiant'), group=name(p.group,'Groupe');
      const dn=domain.split('.').map(x=>'DC='+x).join(','), path=`OU=${ou},${dn}`;
      return {filename:'provision-ad.ps1',ext:'ps1',title:'OU, groupe et utilisateur AD',code:`# Windows PowerShell 5.1 + module ActiveDirectory (RSAT)
# Domaine AD DS existant. Exécuter avec les droits délégués nécessaires.
# Aperçu : .\\provision-ad.ps1 | Application : .\\provision-ad.ps1 -Apply
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
Import-Module ActiveDirectory
if ((Get-ADDomain).DNSRoot -ne '${domain}') { throw 'Le domaine actif ne correspond pas au domaine demandé.' }
$OuPath = '${path}'
if (-not $Apply) {
    Write-Output 'Créer si absent : OU ${ou}, groupe ${group}, utilisateur ${user} ; ajouter cet utilisateur au groupe.'
    Write-Output 'Aucun changement. Relancer avec -Apply pour appliquer.'
    return
}
if (-not (Get-ADOrganizationalUnit -Filter "DistinguishedName -eq '$OuPath'")) {
    New-ADOrganizationalUnit -Name '${ou}' -Path '${dn}' -ProtectedFromAccidentalDeletion $true
}
$GroupDn = 'CN=${group},${path}'
if (-not (Get-ADGroup -Filter "DistinguishedName -eq '$GroupDn'")) {
    New-ADGroup -Name '${group}' -SamAccountName '${group}' -GroupScope Global -GroupCategory Security -Path $OuPath
}
$User = Get-ADUser -Filter "SamAccountName -eq '${user}'"
if (-not $User) {
    $Password = Read-Host 'Mot de passe initial conforme à la politique du domaine' -AsSecureString
    New-ADUser -Name '${user}' -SamAccountName '${user}' -UserPrincipalName '${user}@${domain}' -Path $OuPath -AccountPassword $Password -Enabled $true -ChangePasswordAtLogon $true
    $User = Get-ADUser -Identity '${user}'
} elseif ($User.DistinguishedName -ne 'CN=${user},${path}') {
    throw 'Ce compte existe ailleurs : arrêt sans réaffecter ses droits.'
}
Add-ADGroupMember -Identity $GroupDn -Members $User
Get-ADUser -Identity '${user}' -Properties Enabled,MemberOf | Select-Object SamAccountName,Enabled,MemberOf
`,notes:'Domaine existant uniquement : ce script ne crée pas de contrôleur de domaine. Le mot de passe est demandé à l’exécution et n’est jamais enregistré ici. Une erreur peut laisser des objets déjà créés : vérifier avant de relancer.'};
    }
    if(type==='linux') {
      const user=text(p.user,/^[a-z][a-z0-9_-]{0,30}$/,'Utilisateur');
      if(['root','daemon','nobody'].includes(user)) fail('Choisir un compte pédagogique non système.');
      return {filename:'compte-linux.sh',ext:'sh',title:'Compte Linux et service SSH',code:`#!/usr/bin/env bash
# Debian / Ubuntu avec systemd. Relire avant exécution.
# sudo bash compte-linux.sh ; aucun droit sudo attribué au nouveau compte.
set -euo pipefail
if [[ "$EUID" -ne 0 ]]; then echo "Exécuter avec sudo." >&2; exit 1; fi
if id '${user}' &>/dev/null; then
  echo 'Compte déjà présent : aucun mot de passe ni droit modifié.'
else
  useradd --create-home --shell /bin/bash '${user}'
  passwd '${user}'
fi
apt-get update
apt-get install -y openssh-server
systemctl enable --now ssh
systemctl is-active ssh
id '${user}'
ss -lnt | grep ':22 ' || true
# Vérifier ensuite le pare-feu local et tester SSH depuis un poste du lab.
# Les règles du pare-feu et la politique d'authentification SSH restent à configurer.
`,notes:'Installe OpenSSH et active son service sur Debian/Ubuntu. Requiert root et l’accès aux dépôts APT. Ne modifie ni le pare-feu, ni la politique SSH, ni les droits sudo.'};
    }
    if(type==='netplan') {
      const iface=text(p.iface,/^[a-z][a-z0-9]{0,14}$/,'Interface'), address=cidr(p.address), gw=ip(p.gateway), dns=ip(p.dns);
      if(Math.floor(gw/address.size)*address.size!==address.network || gw===address.network || gw===address.network+address.size-1 || gw===address.value) fail('Passerelle : une autre adresse hôte dans le même sous-réseau.');
      return {filename:'60-netlab.yaml',ext:'yaml',title:'Adresse statique Ubuntu / Netplan',code:`# Exemple Ubuntu Server avec systemd-networkd
# Identifier l'interface : ip -br link
# Sauvegarder /etc/netplan et vérifier les fichiers existants avant installation.
network:
  version: 2
  renderer: networkd
  ethernets:
    ${iface}:
      dhcp4: false
      addresses:
        - ${address.address}/${address.prefix}
      routes:
        - to: default
          via: ${p.gateway}
      nameservers:
        addresses: [${p.dns}]
`,notes:'Netplan fusionne tous les fichiers YAML : résoudre les configurations existantes avant d’ajouter ce fichier. Sauvegarder /etc/netplan, installer avec des droits 600, puis sudo netplan generate et sudo netplan try depuis une console locale. Vérifier ip -br address et ip route avant confirmation.'};
    }
    fail('Modèle inconnu.');
  }
  function initial() { return {nodes:[
    {id:'pc1',name:'PC-ÉTUDIANT',kind:'pc',address:'192.168.10.10/24',gateway:'192.168.10.1',vlan:10,x:160,y:155,enabled:true},
    {id:'sw1',name:'SW-ACCÈS',kind:'switch',address:'192.168.10.2/24',vlan:10,x:395,y:245,enabled:true},
    {id:'ad1',name:'SRV-AD',kind:'server',address:'192.168.10.20/24',gateway:'192.168.10.1',vlan:10,x:160,y:360,enabled:true},
    {id:'r1',name:'R-INTERVLAN',kind:'router',address:'192.168.10.1/24',vlan:10,x:640,y:245,enabled:true,routing:false,gateways:{10:'192.168.10.1/24',20:'192.168.20.1/24'}},
    {id:'lin1',name:'SRV-LINUX',kind:'server',address:'192.168.20.20/24',gateway:'192.168.20.1',vlan:20,x:865,y:245,enabled:true}
  ],links:[{id:'l1',a:'pc1',b:'sw1',mode:'access',vlans:[10],enabled:true},{id:'l2',a:'ad1',b:'sw1',mode:'access',vlans:[10],enabled:true},{id:'l3',a:'sw1',b:'r1',mode:'trunk',vlans:[10,20],enabled:true},{id:'l4',a:'r1',b:'lin1',mode:'access',vlans:[20],enabled:true}]}; }
  function validateGraph(g) {
    if(!g || !Array.isArray(g.nodes) || !Array.isArray(g.links) || g.nodes.length>30 || g.links.length>80) fail('Projet invalide : 30 équipements et 80 liens maximum.');
    const ids=new Set();
    for(const n of g.nodes) {
      text(n.id,/^[a-zA-Z0-9_-]{1,40}$/,'ID'); if(ids.has(n.id)) fail('Identifiant dupliqué.'); ids.add(n.id);
      if(typeof n.name!=='string'||n.name.length<1||n.name.length>40||!['pc','server','switch','router'].includes(n.kind)) fail('Équipement invalide.');
      cidr(n.address); n.vlan=vlan(n.vlan); if(n.gateway)ip(n.gateway);
      if(typeof n.enabled!=='boolean'||!Number.isFinite(n.x)||!Number.isFinite(n.y)||n.x<40||n.x>960||n.y<50||n.y>450) fail('Position ou état invalide.');
      if(n.kind==='router') {
        if(typeof n.routing!=='boolean'||!n.gateways||typeof n.gateways!=='object'||Object.keys(n.gateways).length>16)fail('Interfaces du routeur invalides.');
        for(const [v,a] of Object.entries(n.gateways)){vlan(v);cidr(a);}
      }
    }
    const lids=new Set();
    for(const l of g.links){text(l.id,/^[a-zA-Z0-9_-]{1,40}$/,'ID lien'); if(lids.has(l.id))fail('ID lien dupliqué.');lids.add(l.id);
      if(!ids.has(l.a)||!ids.has(l.b)||l.a===l.b||!['access','trunk'].includes(l.mode)||!Array.isArray(l.vlans)||l.vlans.length<1||l.vlans.length>32||typeof l.enabled!=='boolean')fail('Liaison invalide.');
      l.vlans=l.vlans.map(vlan); if(l.mode==='access'&&l.vlans.length!==1)fail('Un lien access transporte un seul VLAN.');}
    return g;
  }
  function segment(g,from,to,v) {
    const q=[[from]],seen=new Set([from]);
    while(q.length){const path=q.shift(),id=path[path.length-1];if(id===to)return path;
      const n=g.nodes.find(n=>n.id===id); if(!n?.enabled || (id!==from && n.kind!=='switch'))continue;
      for(const l of g.links.filter(l=>l.enabled&&l.vlans.includes(v)&&(l.a===id||l.b===id))){const next=l.a===id?l.b:l.a, dest=g.nodes.find(n=>n.id===next);
        if(!dest?.enabled||seen.has(next))continue;seen.add(next);q.push([...path,next]);}
    }return null;
  }
  function ping(g,from,to) {
    validateGraph(g);
    const a=g.nodes.find(n=>n.id===from),b=g.nodes.find(n=>n.id===to),bad=m=>({ok:false,reason:m,path:[]});
    if(!a||!b||a===b||['switch','router'].includes(a.kind)||['switch','router'].includes(b.kind))return bad('Choisir deux hôtes distincts (PC ou serveur).');
    if(!a.enabled||!b.enabled)return bad('Un des deux hôtes est éteint.');
    const ai=cidr(a.address),bi=cidr(b.address);
    if(g.nodes.some(n=>n.id!==a.id&&n.vlan===a.vlan&&cidr(n.address).value===ai.value)||g.nodes.some(n=>n.id!==b.id&&n.vlan===b.vlan&&cidr(n.address).value===bi.value))return bad('Conflit IPv4 dans le VLAN : deux équipements partagent une adresse.');
    // Chaque hôte juge avec SON masque si l'autre est local (comme le vrai calcul ET logique).
    const local=(me,other)=>Math.floor(other.value/me.size)*me.size===me.network, ab=local(ai,bi), ba=local(bi,ai);
    if(ab!==ba)return bad('Masques incohérents : un hôte croit l’autre sur son réseau, l’autre l’envoie à sa passerelle. Harmoniser les préfixes.');
    if(ab&&ba){
      if(a.vlan!==b.vlan)return bad('Même sous-réseau IP, mais VLAN différents : la résolution ARP ne traverse pas les VLAN.');
      const path=segment(g,a.id,b.id,a.vlan);return path?{ok:true,reason:`Même VLAN ${a.vlan} et même sous-réseau : livraison directe via le switch.`,path}:bad('Pas de chemin de niveau 2 : vérifier les liens actifs et les VLAN autorisés.');
    }
    for(const r of g.nodes.filter(n=>n.kind==='router'&&n.enabled&&n.routing)){
      const ga=r.gateways[a.vlan],gb=r.gateways[b.vlan]; if(!ga||!gb)continue;
      if(!sameSubnet(cidr(ga),ai)||!sameSubnet(cidr(gb),bi)||a.gateway!==ga.split('/')[0]||b.gateway!==gb.split('/')[0])continue;
      const p1=segment(g,a.id,r.id,a.vlan),p2=segment(g,r.id,b.id,b.vlan);
      if(p1&&p2)return {ok:true,reason:`Sous-réseaux différents : passerelles valides et routage activé sur ${r.name}.`,path:[...p1,...p2.slice(1)]};
    }
    return bad('Sous-réseaux différents : vérifier routage, interfaces du routeur, passerelles et transport des VLAN.');
  }
  const api={ip,cidr,vlan,userVlan,vlanList,name,text,fail,generate,initial,validateGraph,ping};
  if(typeof module!=='undefined')module.exports=api; else root.NetCore=api;
})(typeof window!=='undefined'?window:globalThis);
