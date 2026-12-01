# NetLab SIO

Atelier réseau local pour le **BTS SIO option SISR (2e année)**. Aucune installation : Python 3.10+ suffit, rien n'est envoyé sur Internet.

## Installer sur un autre PC

1. Copier tout le dossier `NetLab-SIO` sur le PC (clé USB, partage…).
2. Double-cliquer sur **`Installer.cmd`**. Le script :
   - vérifie Python 3.10+ et propose de l'installer avec winget s'il manque ;
   - copie l'appli dans `C:\Users\<vous>\NetLab-SIO` ;
   - crée les raccourcis « NetLab SIO » et « Arrêter NetLab » sur le Bureau ;
   - propose (droits administrateur demandés) d'autoriser le port 8765 dans le pare-feu,
     sur les **réseaux privés** et le sous-réseau local uniquement.
3. Pour tout retirer : `Desinstaller.cmd` dans le dossier installé.

## Lancer

- Double-cliquer sur `Lancer.cmd` (raccourci « NetLab SIO »). Une seule appli : elle s'ouvre sur ce PC
  **et** sur tous les PC de la salle.
- La fenêtre noire affiche l'adresse à donner aux élèves (`>>> ADRESSE À DONNER AUX ÉLÈVES : http://…:8765/`),
  aussi visible en haut de la page. Garder la fenêtre ouverte, `Ctrl+C` pour arrêter.
- Le lanceur arrête d'abord un NetLab resté ouvert (fenêtre cachée, double lancement).
  Pour l'arrêter à la main : `Arreter-NetLab.cmd` (raccourci « Arrêter NetLab »).
- Si Windows demande l'accès au réseau pour Python : cocher **Réseaux privés** uniquement.
- Chaque élève a son propre lab, enregistré dans son navigateur (exporter le JSON pour le rendre).
- Le scanner est utilisable par tous ; il s'exécute depuis le PC qui fait tourner NetLab, un scan à la fois.
- Pas de mot de passe ni de HTTPS : prévu pour un **réseau fermé** de salle de classe, jamais exposé à Internet.
- Pour un usage strictement local (ce PC seul) : `python server.py` ; autre port : `--port 8766`.

## Les cinq espaces

| Espace | Ce qu'on y fait |
|---|---|
| **Topologie** | Simulateur logique : PC, serveurs, switchs, routeurs, VLAN, trunks, routage inter-VLAN. Glisser pour déplacer, cliquer pour configurer, tester un trajet entre deux hôtes avec l'explication. |
| **Atelier de scripts** | 24 modèles paramétrables, générés en direct, à copier ou télécharger. |
| **Travaux pratiques** | 3 TP guidés (VLAN, liaison coupée, routage inter-VLAN) avec validation automatique. |
| **Assistant de TP** | Dépôt de fichiers ou d’un dossier, repérage des consignes et génération d’un pack de travail pour NetLab, Packet Tracer, Cisco IOS et les VM. |
| **Découverte réseau** | Inventaire de 1 à 8 réseaux privés (VLAN) : ping, 6 ports TCP, table ARP (MAC + constructeur), nom DNS, carte par VLAN, export CSV/JSON, envoi vers la topologie (un switch par VLAN + routeur). « Chercher » trouve les sous-réseaux /24 joignables d'une plage /16 à /23 en pingant leurs passerelles probables (.1 et .254). |

### Assistant de TP

- Déposer jusqu’à 50 fichiers (24 Mo au total) ou sélectionner un dossier. Formats texte, PDF, DOCX, PPTX, XLSX, ODT, VSDX, ZIP, RAR et Packet Tracer `.pkt`/`.pka` acceptés ; les formats non lisibles sont signalés. Les archives RAR sont lues avec bsdtar/libarchive si disponible.
- Ajouter une demande (facultative) pour préciser le livrable ou la partie du TP à privilégier.
- L’analyse est locale et déterministe : elle extrait du texte, repère des consignes, VLAN, réseaux et technologies courantes, puis propose cinq PDF (guide débutant, documentation technique illustrée avec éléments de preuve, Packet Tracer, VM/machines et cours des technologies détectées), un graphe JSON importable dans NetLab et les configurations IOS. Le cours présente pour chaque technologie reconnue son rôle, ses notions clés, une méthode de configuration et les vérifications utiles. Les PDF détaillent aussi les étapes, les commandes à saisir et les zones de l’interface. Leur génération est intégrée et ne demande aucun package supplémentaire.
- Les fichiers sont traités en mémoire et ne sont pas conservés. En mode réseau, ils sont transmis à l’ordinateur qui héberge NetLab. Ne pas déposer de mots de passe ni de données personnelles.
- Un `.pkt` est repéré, mais sa topologie n’est pas reconstruite. Le pack ne contient pas de fichier Cisco Packet Tracer natif : ouvrir Packet Tracer, réaliser ou compléter la maquette, puis l’enregistrer dans Packet Tracer au format `.pkt`.
- Les éléments repérés automatiquement restent à comparer au sujet. Le générateur n’exécute aucun script et ne configure pas les VM ou équipements.

### Modèles de scripts

- **Switch Cisco** : VLAN/access/trunk · base sécurisée + SSH · port-security + DHCP snooping · EtherChannel LACP
- **Routeur Cisco** : router-on-a-stick · DHCP · routes statiques / OSPF · NAT/PAT · ACL étendue
- **Active Directory (PowerShell)** : OU/groupe/utilisateur · import CSV en masse · partages + NTFS (AGDLP) · DHCP Windows · PSO + GPO · audit des comptes inactifs
- **Linux (Bash)** : compte + SSH · IP fixe Netplan / ifupdown · comptes en masse · durcissement SSH + UFW + Fail2ban · DHCP isc · DNS Bind9 · sauvegarde tar + cron · jonction AD (realmd/SSSD)

Les scripts PowerShell s'exécutent d'abord en **aperçu** (aucune modification) ; ajouter `-Apply` pour appliquer.
Aucun mot de passe n'est saisi dans l'application : ils sont demandés par le script au moment de l'exécution
(ou à remplacer dans les configurations Cisco : `REMPLACER_…`).

## Sécurité et limites

- Serveur accessible uniquement depuis ce PC (127.0.0.1), jeton de session, contrôle Host/Origin.
- Scan limité aux réseaux privés (10/8, 172.16/12, 192.168/16) et à l'espace partagé 100.64/10 (CGNAT, Tailscale), de /24 à /30, après confirmation d'autorisation.
  Scanner un réseau sans autorisation est une infraction (art. 323-1 du Code pénal).
- Le « rôle probable » d'une machine est déduit des ports ouverts : c'est un indice. La carte montre l'appartenance
  au sous-réseau, pas le câblage physique.
- Le simulateur n'émule pas IOS : pas de STP, ARP détaillé, DHCP ou ACL simulés. Pour cela : Packet Tracer, GNS3, VM.
- Toujours relire un script et le tester sur une maquette avant un équipement réel.

## Tests

```
python -m unittest discover -s tests -v
```
