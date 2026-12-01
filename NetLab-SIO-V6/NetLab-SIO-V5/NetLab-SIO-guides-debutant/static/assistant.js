'use strict';
(() => {
  const stylesheet = document.createElement('link');
  stylesheet.rel = 'stylesheet';
  stylesheet.href = '/assistant.css';
  document.head.appendChild(stylesheet);
  const requestStylesheet = document.createElement('link');
  requestStylesheet.rel = 'stylesheet';
  requestStylesheet.href = '/assistant-request.css';
  document.head.appendChild(requestStylesheet);
  const nav = document.querySelector('nav[aria-label="Navigation principale"]');
  const item = document.createElement('button');
  item.className = 'nav';
  item.dataset.page = 'assistant';
  item.setAttribute('aria-label', 'Assistant de TP');
  item.innerHTML = '<span>✦</span>Assistant de TP <kbd>04</kbd>';
  const scanNav = nav.querySelector('[data-page="scan"]');
  nav.insertBefore(item, scanNav);
  scanNav.querySelector('kbd').textContent = '05';

  const page = document.createElement('section');
  page.id = 'page-assistant';
  page.className = 'page';
  page.hidden = true;
  page.innerHTML = `
    <div class="assistant-intro"><span class="tag purple">BTS SIO · SISR</span><h2>Déposez les fichiers du TP.</h2><p>L’assistant repère les consignes, les réseaux et les services, puis prépare des guides PDF illustrés et un cours sur les technologies détectées, une topologie et des configurations pour Packet Tracer et vos machines.</p></div>
    <article class="panel assistant-upload">
      <div class="assistant-drop" id="tp-drop" tabindex="0" role="region" aria-label="Zone de dépôt des fichiers du TP">
        <div class="assistant-drop-icon">↥</div><h3>Déposez vos documents ici</h3><p>PDF, Word, PowerPoint, Excel, texte, ZIP, RAR et fichiers Packet Tracer</p>
        <div class="button-row assistant-pick"><button type="button" class="button secondary" id="tp-pick-files">Choisir des fichiers</button><button type="button" class="button secondary" id="tp-pick-folder">Choisir un dossier</button></div>
      </div>
      <input hidden id="tp-files" type="file" multiple accept=".pdf,.docx,.pptx,.xlsx,.odt,.vsdx,.txt,.md,.csv,.json,.xml,.html,.htm,.conf,.cfg,.ini,.yaml,.yml,.log,.ps1,.sh,.py,.ios,.drawio,.vbox,.pkt,.pka,.zip,.rar">
      <input hidden id="tp-folder" type="file" multiple webkitdirectory directory>
      <div id="tp-file-list" class="assistant-files" hidden></div>
      <label class="assistant-request">Ce que vous voulez obtenir (facultatif)<textarea id="tp-request" rows="2" maxlength="4000" placeholder="Ex. prépare la configuration VLAN et explique les contrôles à faire sur mes VM."></textarea><small>Cette demande aide à repérer les consignes. Les livrables restent des propositions à vérifier.</small></label>
      <div class="assistant-upload-footer"><p class="field-help">50 fichiers et 24 Mo maximum par dépôt. Les formats non reconnus sont signalés. Analyse déterministe, sans IA distante et sans exécution de fichier.</p><button class="button primary" id="tp-analyze" disabled>Analyser le TP</button></div>
    </article>
    <div class="assistant-privacy"><span>ⓘ</span><p>Les fichiers sont traités en mémoire par l’instance NetLab et ne sont pas conservés. En mode salle, ils sont transmis à l’ordinateur qui héberge NetLab. N’incluez pas de mots de passe ou de données personnelles.</p></div>
    <section id="tp-results" class="assistant-results" hidden>
      <article class="panel assistant-result-head"><div><span class="eyebrow">RÉSULTAT DE L’ANALYSE</span><h2 id="tp-result-title">Votre plan de travail est prêt.</h2><p id="tp-result-summary"></p></div><button class="button primary" id="tp-download-all">↓ Télécharger le dossier</button></article>
      <div id="tp-warnings" class="assistant-warnings" hidden></div>
      <div class="assistant-grid">
        <article class="panel assistant-result-block"><div class="panel-head"><div><h2>Consignes repérées</h2><p>À comparer au sujet original.</p></div><span class="tag purple" id="tp-req-count"></span></div><ol id="tp-requirements" class="assistant-requirements"></ol></article>
        <article class="panel assistant-result-block"><div class="panel-head"><div><h2>Technologies détectées</h2><p>Réseaux et services reconnus dans les fichiers.</p></div></div><div id="tp-detected" class="assistant-chips"></div><div class="assistant-files-read" id="tp-file-results"></div></article>
      </div>
      <article class="panel assistant-artifacts"><div class="panel-head"><div><h2>Fichiers préparés</h2><p>Guides, documentation technique illustrée avec éléments de preuve et cours des technologies en PDF, topologie NetLab et configurations IOS.</p></div><button class="button secondary small" id="tp-use-topology">Ouvrir la topologie dans NetLab</button></div><div id="tp-artifact-list" class="assistant-artifact-list"></div></article>
      <p class="assistant-native-note">Le dossier généré prépare la maquette et les configurations. Pour obtenir un vrai fichier Cisco Packet Tracer <code>.pkt</code>, ouvrez Packet Tracer, réalisez ou complétez la maquette, puis enregistrez-la depuis l’application.</p>
    </section>`;
  document.querySelector('#page-labs').after(page);
  const guideHeading = document.querySelector('#help-dialog h3');
  if (guideHeading) {
    guideHeading.textContent = 'Cinq espaces';
    const assistantHelp = document.createElement('p');
    assistantHelp.textContent = 'Assistant de TP : déposer les documents, préciser le résultat souhaité, puis comparer les consignes détectées au sujet. Le pack prépare des fichiers NetLab, Packet Tracer, IOS et une checklist VM.';
    guideHeading.after(assistantHelp);
  }

  titles.assistant = ['Votre assistant de TP.', 'Analysez les consignes et préparez votre laboratoire.', 'Assistant de TP'];
  if (Array.isArray(labs) && labs.length >= 3) {
    labs[0].steps = [
      'Dans le menu de gauche, cliquez sur Travaux pratiques, puis sur Ouvrir le TP sous « Un VLAN, deux postes ».',
      'Cliquez sur Charger le scénario et confirmez. La topologie de départ remplace le dessin actuel.',
      'Dans le menu de gauche, ouvrez Topologie. Dans les menus Source et Destination, choisissez PC-ÉTUDIANT puis SRV-AD, et cliquez sur Tester le trajet. Le test doit échouer au départ.',
      'Cliquez sur SRV-AD dans le dessin. Dans Inspecteur, remplacez VLAN 20 par VLAN 10, puis cliquez sur Appliquer au simulateur.',
      'Relancez Tester le trajet. Le résultat doit maintenant indiquer que le trajet est possible.',
      'Retournez dans Travaux pratiques et cliquez sur Vérifier ma solution. Le TP est validé si le test de connectivité réussit.'
    ];
    labs[1].steps = [
      'Dans Travaux pratiques, cliquez sur Ouvrir le TP sous « La liaison silencieuse », puis sur Charger le scénario et confirmez.',
      'Ouvrez Topologie. Choisissez PC-ÉTUDIANT comme Source et SRV-AD comme Destination, puis cliquez sur Tester le trajet. Le test doit échouer.',
      'Dans le dessin, repérez la liaison rouge en pointillés entre PC-ÉTUDIANT et SW-ACCÈS. Cliquez sur cette liaison.',
      'Dans Inspecteur, cochez Liaison active, puis cliquez sur Appliquer au simulateur. La liaison doit redevenir active.',
      'Relancez Tester le trajet et vérifiez que le résultat indique un trajet possible.',
      'Retournez dans Travaux pratiques et cliquez sur Vérifier ma solution.'
    ];
    labs[2].steps = [
      'Dans Travaux pratiques, ouvrez « D’un réseau à l’autre », cliquez sur Charger le scénario et confirmez.',
      'Ouvrez Topologie. Choisissez PC-ÉTUDIANT comme Source et SRV-LINUX comme Destination, puis cliquez sur Tester le trajet. Le test échoue car le routage est désactivé.',
      'Cliquez sur R-INTERVLAN dans le dessin. Dans Inspecteur, cochez Routage inter-VLAN et cliquez sur Appliquer au simulateur.',
      'Relancez Tester le trajet. Vérifiez que le trajet devient possible et que les VLAN 10 et 20 restent séparés.',
      'Retournez dans Travaux pratiques et cliquez sur Vérifier ma solution.'
    ];
    renderLabs();
  }
  item.onclick = () => navigate('assistant');
  if (document.currentScript?.dataset.initialPage === 'assistant') navigate('assistant');

  const $ = id => document.getElementById(id);
  const filesInput = $('tp-files'), folderInput = $('tp-folder'), drop = $('tp-drop');
  let files = [], analysis = null;
  const maxBytes = 24 * 1024 * 1024;
  function clearResult() { analysis = null; $('tp-results').hidden = true; }
  function addFiles(list) {
    const incoming = Array.from(list || []);
    if (!incoming.length) return;
    const merged = [...files];
    const known = new Set(merged.map(f => f._path));
    for (const file of incoming) {
      const path = file.webkitRelativePath || file.name;
      if (!known.has(path)) { file._path = path; merged.push(file); known.add(path); }
    }
    if (merged.length > 50) { toast('50 fichiers maximum par dépôt.'); return; }
    if (merged.reduce((sum, file) => sum + file.size, 0) > maxBytes) { toast('Les fichiers dépassent la limite de 24 Mo.'); return; }
    files = merged;
    clearResult();
    renderFiles();
  }
  function renderFiles() {
    const box = $('tp-file-list');
    box.hidden = files.length === 0;
    $('tp-analyze').disabled = files.length === 0;
    box.innerHTML = files.map((file, i) => `<div class="assistant-file"><span class="assistant-file-icon">${esc(file.name.split('.').pop().slice(0, 4).toUpperCase() || 'FILE')}</span><span class="assistant-file-name" title="${esc(file._path)}">${esc(file._path)}</span><small>${(file.size / 1024).toFixed(0)} Ko</small><button type="button" class="assistant-remove" data-remove-file="${i}" aria-label="Retirer ${esc(file.name)}">×</button></div>`).join('');
    box.querySelectorAll('[data-remove-file]').forEach(button => button.onclick = () => { files.splice(+button.dataset.removeFile, 1); clearResult(); renderFiles(); });
  }
  $('tp-pick-files').onclick = () => filesInput.click();
  $('tp-pick-folder').onclick = () => folderInput.click();
  drop.onclick = event => { if (!event.target.closest('button')) filesInput.click(); };
  drop.onkeydown = event => { if (['Enter', ' '].includes(event.key)) { event.preventDefault(); filesInput.click(); } };
  filesInput.onchange = event => { addFiles(event.target.files); filesInput.value = ''; };
  folderInput.onchange = event => { addFiles(event.target.files); folderInput.value = ''; };
  for (const name of ['dragenter', 'dragover']) drop.addEventListener(name, event => { event.preventDefault(); drop.classList.add('dragging'); });
  for (const name of ['dragleave', 'drop']) drop.addEventListener(name, event => { event.preventDefault(); drop.classList.remove('dragging'); });
  drop.addEventListener('drop', event => addFiles(event.dataTransfer.files));

  async function sendFiles(path) {
    const form = new FormData();
    files.forEach(file => form.append('files', file, file._path || file.name));
    form.append('instruction', $('tp-request').value.trim());
    const response = await fetch(path, { method: 'POST', headers: { 'X-NetLab-Token': token }, body: form });
    if (!response.ok) {
      let message = 'Erreur pendant le traitement des fichiers.';
      try { message = (await response.json()).error || message; } catch {}
      throw new Error(message);
    }
    return response;
  }
  $('tp-analyze').onclick = async () => {
    if (!files.length) return;
    $('tp-analyze').disabled = true;
    $('tp-analyze').textContent = 'Analyse en cours…';
    try {
      const response = await sendFiles('/api/analyze');
      analysis = await response.json();
      renderAnalysis();
      toast('Analyse terminée. Vérifiez les éléments proposés avec le sujet.');
    } catch (error) { toast(error.message); }
    finally { $('tp-analyze').disabled = files.length === 0; $('tp-analyze').textContent = 'Analyser le TP'; }
  };
  $('tp-request').oninput = clearResult;
  $('tp-download-all').onclick = async () => {
    const button = $('tp-download-all');
    button.disabled = true;
    try {
      const response = await sendFiles('/api/package');
      download('dossier-tp-sisr.zip', await response.blob(), 'application/zip');
      toast('Dossier du TP téléchargé.');
    } catch (error) { toast(error.message); }
    finally { button.disabled = false; }
  };
  function renderAnalysis() {
    if (!analysis) return;
    const detected = analysis.detected || { vlans: [], networks: [], technologies: [] };
    const readable = analysis.files.filter(file => file.characters > 0).length;
    $('tp-result-summary').textContent = `${analysis.files.length} fichier(s) reçu(s), ${readable} avec du texte exploitable, ${analysis.requirements.length} consigne(s) repérée(s).`;
    $('tp-req-count').textContent = `${analysis.requirements.length} repérée(s)`;
    $('tp-requirements').innerHTML = analysis.requirements.length ? analysis.requirements.map(line => `<li>${esc(line)}</li>`).join('') : '<li>Aucune consigne reconnue. Relisez le sujet et utilisez les documents générés comme trame à compléter.</li>';
    const chips = [...(detected.technologies || []), ...(detected.vlans || []).map(vlan => `VLAN ${vlan.id} · ${vlan.name}`), ...(detected.networks || [])];
    $('tp-detected').innerHTML = chips.length ? chips.map(value => `<span class="assistant-chip">${esc(value)}</span>`).join('') : '<p class="field-help">Aucun service, VLAN ou réseau précis repéré.</p>';
    $('tp-file-results').innerHTML = '<h3>Fichiers analysés</h3>' + analysis.files.map(file => `<div class="assistant-file-result"><span>${esc(file.name)}</span><b>${esc(file.status)}</b>${file.note ? `<small>${esc(file.note)}</small>` : ''}</div>`).join('');
    const warningBox = $('tp-warnings');
    warningBox.hidden = !(analysis.warnings || []).length;
    warningBox.innerHTML = (analysis.warnings || []).map(warning => `<p>ⓘ ${esc(warning)}</p>`).join('');
    $('tp-artifact-list').innerHTML = analysis.artifacts.map((artifact, index) => `<div class="assistant-artifact"><div><b>${esc(artifact.name)}</b><small>${esc(artifact.kind)}</small></div><button class="button secondary small" data-download-artifact="${index}">Télécharger</button></div>`).join('');
    $('tp-artifact-list').querySelectorAll('[data-download-artifact]').forEach(button => button.onclick = () => {
      const artifact = analysis.artifacts[+button.dataset.downloadArtifact];
      let contents = artifact.contents;
      const mime = artifact.mime || (artifact.name.endsWith('.json') ? 'application/json' : 'text/plain;charset=utf-8');
      if (artifact.encoding === 'base64') {
        const binary = atob(contents);
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        contents = new Blob([bytes], { type: mime });
      }
      download(artifact.name, contents, mime);
    });
    $('tp-use-topology').onclick = () => {
      try {
        const file = analysis.artifacts.find(artifact => artifact.name === 'topologie-netlab.json');
        const next = C.validateGraph(JSON.parse(file.contents));
        if (!confirm('Remplacer la topologie NetLab actuelle par la maquette proposée ?')) return;
        graph = next;
        selected = { type: 'node', id: graph.nodes[0]?.id };
        changed();
        navigate('topologie');
        toast('Topologie du TP chargée dans NetLab.');
      } catch (error) { toast('La topologie n’a pas pu être chargée : ' + error.message); }
    };
    $('tp-results').hidden = false;
    $('tp-results').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
})();
