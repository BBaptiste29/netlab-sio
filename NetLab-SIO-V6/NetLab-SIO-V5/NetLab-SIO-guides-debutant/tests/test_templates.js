// Tests des modèles de scripts et du simulateur.
// Avec Node.js :  node tests/test_templates.js
// Sans Node : ouvrir l'appli, console du navigateur (F12), coller ce fichier (NetCore/NetTemplates sont globaux).
(function () {
  'use strict';
  const isNode = typeof module !== 'undefined' && typeof require !== 'undefined';
  let C, TL;
  if (isNode) {
    C = require('../static/core.js');
    globalThis.NetCore = C;
    TL = require('../static/templates.js');
  } else { C = window.NetCore; TL = window.NetTemplates; }
  let pass = 0; const failures = [];
  const t = (name, fn) => { try { fn(); pass++; } catch (e) { failures.push(name + ' : ' + e.message); } };
  const ok = (c, m) => { if (!c) throw new Error(m || 'assertion'); };
  const defaults = tp => Object.fromEntries(tp.fields.map(f => [f.id, f.value]));
  const gen = (id, patch = {}) => { const tp = TL.templates.find(x => x.id === id); return tp.gen({ ...defaults(tp), ...patch }); };
  const rejects = (id, patch) => { try { gen(id, patch); } catch { return; } throw new Error(id + ' a accepté ' + JSON.stringify(patch)); };

  for (const tp of TL.templates) t('défauts ' + tp.id, () => {
    const g = tp.gen(defaults(tp));
    ok(g.code && g.filename && g.notes, 'sortie incomplète');
    ok(!/undefined|NaN|\[object /.test(g.code), 'valeur non résolue');
    if (g.filename.endsWith('.txt')) ok(!/^enable$/m.test(g.code), 'enable en tête de config Cisco');
  });

  t('injections refusées', () => {
    rejects('ad-csv', { ou: "X'; rm" }); rejects('ad-csv', { csv: "C:\\a'b.csv" });
    rejects('lx-users', { list: '$(id) g' }); rejects('lx-users', { list: 'a b\nc d; rm -rf /' });
    rejects('sw-base', { banner: 'a # b' }); rejects('rt-acl', { rules: 'permit ip any any\nreload' });
    rejects('lx-backup', { src: '/--remove-files' }); rejects('lx-backup', { src: '/.' }); rejects('lx-backup', { src: '/etc/../root' });
    rejects('lx-backup', { dest: '/home/bk' }); rejects('ad-shares', { shares: 'X GG_SIO:toString' });
    rejects('lx-dns', { records: 'a;b 1.2.3.4' }); rejects('ad-dhcp', { server: '192.168.020.010' });
    rejects('cisco', { vlan: '1' }); rejects('sw-base', { vlan: '1002' });
  });
  t('regex chemin linéaire (pas de gel)', () => {
    const t0 = Date.now(); rejects('lx-backup', { src: '/' + 'a'.repeat(40) + 'é' }); ok(Date.now() - t0 < 200, 'trop lent');
  });
  t('ad-shares : un seul groupe -> hashtable', () => ok(gen('ad-shares').code.includes("@{ G = 'GG_SIO'; R = 'M' }")));
  t('acl : noms de ports convertis', () => {
    const c = gen('rt-acl', { rules: 'permit tcp any any eq ssh\npermit udp any any eq domain' }).code;
    ok(c.includes('eq 22') && c.includes('eq 53') && !c.includes('eq ssh'));
    rejects('rt-acl', { rules: 'permit udp any any eq ssh' });
  });
  t('trunk restreint', () => { const c = gen('cisco').code; ok(/allowed vlan 10,20$/m.test(c) && !c.includes('allowed vlan add') && /^vlan 20$/m.test(c)); });
  t('tar avec --', () => ok(gen('lx-backup').code.includes("--ignore-failed-read -- 'etc'")));
  t('simulateur : masques différents mais compatibles', () => {
    const g = C.initial(); g.nodes.find(n => n.id === 'pc1').address = '192.168.10.10/25';
    ok(C.ping(g, 'pc1', 'ad1').ok, '.10/25 et .20/24 se voient mutuellement');
  });
  t('simulateur : masques incohérents', () => {
    const g = C.initial(); g.nodes.find(n => n.id === 'ad1').address = '192.168.10.200/25';
    const r = C.ping(g, 'pc1', 'ad1'); ok(!r.ok && /Masques/.test(r.reason));
  });
  t('simulateur : VLAN texte normalisés à l’import', () => {
    const g = C.initial(); g.links[0].vlans = ['10']; g.nodes[0].vlan = '10'; C.validateGraph(g);
    ok(C.ping(g, 'pc1', 'ad1').ok);
  });
  t('simulateur : routage inter-VLAN', () => {
    const g = C.initial(); ok(!C.ping(g, 'pc1', 'lin1').ok); g.nodes.find(n => n.id === 'r1').routing = true; ok(C.ping(g, 'pc1', 'lin1').ok);
  });

  const summary = `${pass} réussi(s), ${failures.length} échec(s)` + (failures.length ? '\n - ' + failures.join('\n - ') : '');
  if (isNode) { console.log(summary); process.exitCode = failures.length ? 1 : 0; } else { console.log(summary); globalThis.__netlabTestResult = summary; }
})();
