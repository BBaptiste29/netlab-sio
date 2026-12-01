"""Small dependency-free PDF renderer for NetLab SIO teaching guides."""
from __future__ import annotations

import re

PAGE_W, PAGE_H = 595.28, 841.89
MARGIN = 46
INK = (0.12, 0.17, 0.23)
MUTED = (0.39, 0.45, 0.51)
TEAL = (0.02, 0.48, 0.45)
PALE = (0.91, 0.97, 0.96)
LINE = (0.82, 0.87, 0.89)
ORANGE = (0.92, 0.47, 0.17)


def _rgb(color):
    return " ".join(f"{c:.3f}" for c in color)


def _pdf_text(value):
    data = str(value).encode("cp1252", "replace")
    return "<" + data.hex().upper() + ">"


def _clean(value):
    value = re.sub(r"\*\*(.*?)\*\*", r"\1", value)
    value = value.replace("`", "")
    value = re.sub(r"\[(.*?)\]\([^)]*\)", r"\1", value)
    return value.strip()


def _width(text, size, font="F1"):
    if font.startswith("F3") or font.startswith("F4"):
        return len(text) * size * 0.60
    total = 0.0
    for ch in text:
        if ch in " il.,:;!'|`":
            total += 0.25
        elif ch in "mwMW@%&":
            total += 0.82
        elif ch.isupper() or ch.isdigit():
            total += 0.59
        else:
            total += 0.49
    return total * size


def _wrap(text, size, max_width, font="F1"):
    words = str(text).split()
    if not words:
        return [""]
    lines, line = [], ""
    for word in words:
        if _width(word, size, font) > max_width:
            if line:
                lines.append(line)
                line = ""
            chunk = ""
            for char in word:
                if chunk and _width(chunk + char, size, font) > max_width:
                    lines.append(chunk)
                    chunk = char
                else:
                    chunk += char
            line = chunk
            continue
        candidate = word if not line else line + " " + word
        if line and _width(candidate, size, font) > max_width:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines


class _PDF:
    HEADER = "NETLAB SIO  /  GUIDE PAS A PAS"
    FOOTER = "NetLab SIO - document pédagogique à vérifier avec le sujet"

    def __init__(self, title):
        self.title = title
        self.pages = []
        self.cmd = None
        self.y = 0
        self.page_number = 0

    def raw(self, command):
        self.cmd.append(command)

    def text(self, value, x, y, size=10, font="F1", color=INK):
        self.raw(f"{_rgb(color)} rg BT /{font} {size:.2f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm {_pdf_text(value)} Tj ET")

    def rect(self, x, y, w, h, fill=None, stroke=None, width=1):
        parts = ["q"]
        if fill:
            parts.append(f"{_rgb(fill)} rg")
        if stroke:
            parts.extend([f"{_rgb(stroke)} RG", f"{width:.2f} w"])
        parts.append(f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re")
        parts.append("B" if fill and stroke else "f" if fill else "S")
        parts.append("Q")
        self.raw(" ".join(parts))

    def line(self, x1, y1, x2, y2, color=LINE, width=1):
        self.raw(f"q {_rgb(color)} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q")

    def new_page(self, header=True):
        self.page_number += 1
        self.cmd = []
        self.pages.append(self.cmd)
        if header:
            self.text(self.HEADER, MARGIN, PAGE_H - 28, 8, "F2", TEAL)
            self.line(MARGIN, PAGE_H - 38, PAGE_W - MARGIN, PAGE_H - 38, LINE, 0.7)
            self.y = PAGE_H - 59
        else:
            self.y = PAGE_H - MARGIN

    def ensure(self, amount):
        if self.y - amount < 48:
            self.new_page()

    def paragraph(self, text, size=9.4, leading=13, font="F1", color=INK, indent=0, after=4):
        max_width = PAGE_W - MARGIN * 2 - indent
        for line in _wrap(_clean(text), size, max_width, font):
            self.ensure(leading)
            self.text(line, MARGIN + indent, self.y, size, font, color)
            self.y -= leading
        self.y -= after

    def heading(self, text, level):
        size = {1: 16, 2: 12.4, 3: 10.2}.get(level, 10)
        gap = {1: 20, 2: 16, 3: 13}.get(level, 12)
        self.ensure(gap + 40)  # avoid a heading alone at the bottom of a page
        self.y -= 4
        color = TEAL if level <= 2 else INK
        self.text(_clean(text), MARGIN, self.y, size, "F2", color)
        self.y -= gap

    def bullet(self, text, marker="•", number=None):
        size, leading = 9.2, 12.4
        label = f"{number}." if number else marker
        x = MARGIN + (10 if number else 5)
        max_width = PAGE_W - MARGIN * 2 - 30
        lines = _wrap(_clean(text), size, max_width)
        self.ensure(max(1, len(lines)) * leading + 3)
        self.text(label, MARGIN, self.y, size, "F2", TEAL)
        for i, line in enumerate(lines):
            self.text(line, x, self.y, size, "F1", INK)
            self.y -= leading
        self.y -= 3

    def table(self, rows):
        if not rows:
            return
        n = max(len(row) for row in rows)
        widths = [((PAGE_W - 2 * MARGIN) / n) for _ in range(n)]
        if n == 2:
            widths = [(PAGE_W - 2 * MARGIN) * 0.32, (PAGE_W - 2 * MARGIN) * 0.68]
        xstarts, xx = [], MARGIN
        for width in widths:
            xstarts.append(xx)
            xx += width
        for ridx, row in enumerate(rows):
            if all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in row):
                continue
            cells = (row + [""] * n)[:n]
            wrapped = []
            for i, cell in enumerate(cells):
                wrapped.append(_wrap(_clean(cell), 7.1 if n >= 4 else 7.6, widths[i] - 8))
            height = max(1, max(map(len, wrapped))) * (9.3 if n >= 4 else 10) + 8
            # keep the header row with at least the first data row
            self.ensure(height + (34 if ridx == 0 and len(rows) > 2 else 1))
            top = self.y + 3
            if ridx == 0:
                self.rect(MARGIN, top - height, PAGE_W - 2 * MARGIN, height, PALE)
            yy = top - 11
            for i, lines in enumerate(wrapped):
                for j, line in enumerate(lines):
                    self.text(line, xstarts[i] + 4, yy - j * (9.3 if n >= 4 else 10), 7.1 if n >= 4 else 7.6, "F2" if ridx == 0 else "F1", TEAL if ridx == 0 else INK)
            self.line(MARGIN, top - height, PAGE_W - MARGIN, top - height, LINE, 0.45)
            self.y -= height
        self.y -= 5

    def cover(self, subtitle, visual, notes=None, facts=None):
        self.new_page(header=False)
        self.rect(0, PAGE_H - 305, PAGE_W, 305, PALE)
        self.rect(0, PAGE_H - 305, 10, 305, TEAL)
        self.text("NETLAB SIO  /  BTS SIO OPTION SISR", MARGIN, PAGE_H - 57, 9, "F2", TEAL)
        self.y = PAGE_H - 132
        for line in _wrap(self.title, 27, PAGE_W - MARGIN * 2 - 12, "F2"):
            self.text(line, MARGIN, self.y, 27, "F2", INK)
            self.y -= 35
        self.y -= 7
        for line in _wrap(subtitle, 12, PAGE_W - MARGIN * 2 - 12):
            self.text(line, MARGIN, self.y, 12, "F1", MUTED)
            self.y -= 17
        self.rect(MARGIN, 380, PAGE_W - 2 * MARGIN, 90, (1, 1, 1), LINE, 0.8)
        self.text("COMMENT UTILISER CE DOCUMENT", MARGIN + 16, 445, 9, "F2", TEAL)
        notes = notes or [
            "1. Gardez l’énoncé original ouvert et comparez chaque valeur proposée.",
            "2. Suivez les étapes dans l’ordre et vérifiez le résultat avant de continuer.",
            "3. Les illustrations sont des schémas pédagogiques; les menus peuvent varier selon la version.",
        ]
        for i, note in enumerate(notes):
            self.text(note, MARGIN + 16, 425 - i * 17, 8.7, "F1", INK)
        self.text("Document préparé localement à partir des fichiers déposés.", MARGIN, 88, 8, "F1", MUTED)
        if facts:
            self.cover_facts(facts)
        if visual:
            self.illustration(visual)

    def illustration(self, kind):
        if kind == "packet_tracer":
            self.packet_tracer_illustration()
        elif kind == "machines":
            self.machine_illustration()
        elif kind == "analysis":
            self.overview_illustration("Ce que l’analyse prépare", ["Sujet et fichiers", "Valeurs à vérifier", "Plan de travail", "Tests et preuves"])
        else:
            self.overview_illustration("Le chemin du TP", ["Lire le sujet", "Construire la maquette", "Configurer", "Tester", "Garder les preuves"])

    def illustration_page(self, title, note):
        self.new_page()
        self.heading(title, 1)
        self.paragraph(note, 9, 13, color=MUTED, after=14)

    def overview_illustration(self, title, steps):
        self.illustration_page(title, "Repère visuel : suivez le parcours de gauche à droite. Chaque proposition est à comparer avec l’énoncé du TP.")
        x = MARGIN
        y = 492
        gap = 7
        box_w = (PAGE_W - 2 * MARGIN - gap * (len(steps) - 1)) / len(steps)
        for index, step in enumerate(steps):
            self.rect(x, y, box_w, 88, PALE if index % 2 == 0 else (0.97, 0.98, 0.98), LINE, 0.8)
            self.rect(x, y + 58, 24, 24, TEAL)
            self.text(str(index + 1), x + 8, y + 65, 9, "F2", (1, 1, 1))
            for j, line in enumerate(_wrap(step, 8, box_w - 14)):
                self.text(line, x + 7, y + 43 - j * 12, 8, "F2", INK)
            if index < len(steps) - 1:
                self.text(">", x + box_w + 1, y + 35, 10, "F2", ORANGE)
            x += box_w + gap
        self.rect(MARGIN, 350, PAGE_W - 2 * MARGIN, 64, (1, 1, 1), LINE, 0.8)
        self.text("Repère important", MARGIN + 12, 391, 9, "F2", ORANGE)
        self.text("Si une valeur proposée diffère de l’énoncé, retenez celle de l’énoncé.", MARGIN + 12, 371, 9, "F1", INK)
        self.y = 320

    def packet_tracer_illustration(self):
        self.illustration_page("Repère visuel - Cisco Packet Tracer", "Schéma pédagogique d’une fenêtre Packet Tracer. Ce n’est pas une capture d’écran d’une version précise.")
        x, y, w, h = MARGIN, 342, PAGE_W - 2 * MARGIN, 365
        self.rect(x, y, w, h, (1, 1, 1), LINE, 1)
        self.rect(x, y + h - 25, w, 25, (0.13, 0.20, 0.28))
        self.text("Cisco Packet Tracer     File   Edit   Options   View   Tools", x + 10, y + h - 17, 8, "F2", (1, 1, 1))
        side_w = 112
        self.rect(x, y + 48, side_w, h - 73, (0.95, 0.97, 0.98), LINE, 0.6)
        self.text("1  Choisir un appareil", x + 8, y + h - 47, 8, "F2", TEAL)
        for i, label in enumerate(["Network Devices", "Switches", "Routers", "End Devices", "Connections"]):
            self.text(label, x + 11, y + h - 68 - i * 20, 7.7, "F1", INK)
        self.rect(x + 8, y + 70, side_w - 16, 30, PALE, TEAL, 0.8)
        self.text("Glisser vers la zone", x + 13, y + 82, 7, "F2", TEAL)
        cx, cy = x + side_w + 15, y + 50
        self.rect(cx, cy, w - side_w - 30, h - 82, (0.99, 1, 1), LINE, 0.6)
        self.text("2  Zone de travail : placer et relier les équipements", cx + 9, y + h - 48, 7.7, "F2", TEAL)
        # topology devices and connecting links
        node_y = y + 205
        node_boxes = [(cx + 20, "PC0"), (cx + 128, "SW1"), (cx + 234, "R1")]
        for nx, label in node_boxes:
            self.rect(nx, node_y, 67, 35, PALE if label == "SW1" else (1, 1, 1), TEAL, 1)
            self.text(label, nx + 18, node_y + 13, 9, "F2", INK)
        self.line(cx + 87, node_y + 17, cx + 128, node_y + 17, MUTED, 1.3)
        self.line(cx + 195, node_y + 17, cx + 234, node_y + 17, ORANGE, 1.3)
        self.text("Copper", cx + 90, node_y + 25, 6.5, "F1", MUTED)
        self.text("Trunk si plusieurs VLAN", cx + 195, node_y + 26, 6.2, "F1", ORANGE)
        # CLI panel
        cli_y = y + 62
        self.rect(cx + 8, cli_y, w - side_w - 46, 72, (0.10, 0.13, 0.16), (0.10, 0.13, 0.16), 0.5)
        self.text("3  Cliquer sur SW1 > onglet CLI", cx + 17, cli_y + 53, 7.5, "F2", (0.55, 0.90, 0.82))
        self.text("Switch> enable", cx + 17, cli_y + 34, 8, "F3", (1, 1, 1))
        self.text("Switch# configure terminal", cx + 17, cli_y + 21, 8, "F3", (1, 1, 1))
        self.text("4  Coller ici switch-ios.txt", cx + 17, cli_y + 7, 7.7, "F2", (1, 0.72, 0.35))
        self.rect(MARGIN, 205, PAGE_W - 2 * MARGIN, 86, PALE, LINE, 0.8)
        self.text("Où saisir les commandes ?", MARGIN + 12, 266, 9, "F2", TEAL)
        self.text("Cliquez sur le switch (ou le routeur), ouvrez l’onglet CLI, puis cliquez dans la zone noire.", MARGIN + 12, 246, 8.5, "F1", INK)
        self.text("Collez le fichier IOS correspondant. Appuyez sur Entrée si l’équipement attend une commande.", MARGIN + 12, 230, 8.5, "F1", INK)
        self.text("5  Enregistrer : File > Save As > Nom_Prenom_TP.pkt", MARGIN + 12, 213, 8.5, "F2", INK)
        self.y = 180

    def machine_illustration(self):
        self.illustration_page("Repère visuel - VM et saisie des paramètres", "Schéma générique : les intitulés exacts changent selon VirtualBox, VMware, Hyper-V et la version de Windows ou Linux.")
        left_x, top = MARGIN, 675
        half = (PAGE_W - 2 * MARGIN - 16) / 2
        self.rect(left_x, 410, half, 250, (0.97, 0.98, 0.99), LINE, 0.8)
        self.text("1  Réseau de la machine virtuelle", left_x + 12, top, 8.8, "F2", TEAL)
        self.rect(left_x + 12, 565, half - 24, 69, (1, 1, 1), LINE, 0.7)
        for i, text in enumerate(["Paramètres de la VM", "Carte réseau activée : oui", "Réseau : réseau interne du TP", "Mode pont : seulement si autorisé"]):
            self.text(text, left_x + 21, 615 - i * 14, 7.5, "F1", INK)
        self.text("Snapshot conseillé avant le TP", left_x + 12, 538, 7.5, "F2", ORANGE)
        self.text("Reliez les VM au même réseau isolé prévu", left_x + 12, 518, 7, "F1", MUTED)
        self.text("dans le sujet. Ne choisissez pas le mode pont", left_x + 12, 505, 7, "F1", MUTED)
        self.text("sans l’accord de l’enseignant.", left_x + 12, 492, 7, "F1", MUTED)
        right_x = left_x + half + 16
        self.rect(right_x, 410, half, 250, (1, 1, 1), LINE, 0.8)
        self.text("2  Windows > IPv4 > adresse fixe", right_x + 12, top, 8.8, "F2", TEAL)
        rows = [("Adresse IP", "192.168.10.10"), ("Masque", "255.255.255.0"), ("Passerelle", "192.168.10.1"), ("DNS", "selon l’énoncé")]
        ry = 612
        for label, value in rows:
            self.text(label, right_x + 13, ry, 7, "F1", MUTED)
            self.rect(right_x + 98, ry - 5, half - 112, 19, (0.98, 0.99, 1), LINE, 0.6)
            self.text(value, right_x + 105, ry + 1, 7.1, "F1", INK)
            ry -= 34
        self.text("Remplacez ces exemples par les valeurs du TP.", right_x + 12, 463, 6.8, "F1", ORANGE)
        self.rect(MARGIN, 245, PAGE_W - 2 * MARGIN, 125, (0.10, 0.13, 0.16), (0.10, 0.13, 0.16), 0.5)
        self.text("3  Où saisir les commandes de vérification ?", MARGIN + 13, 348, 9, "F2", (0.55, 0.90, 0.82))
        self.text("Windows : Démarrer > cmd > tapez ipconfig /all > Entrée", MARGIN + 13, 320, 8.2, "F3", (1, 1, 1))
        self.text("Linux : Applications > Terminal > tapez ip -br address > Entrée", MARGIN + 13, 298, 8.2, "F3", (1, 1, 1))
        self.text("Puis testez : ping <adresse de la passerelle>   |   nslookup <nom> si DNS demandé", MARGIN + 13, 275, 7.5, "F3", (1, 0.78, 0.43))
        self.text("Les commandes de changement réseau ne doivent être lancées que sur le lab autorisé.", MARGIN, 220, 8, "F1", MUTED)
        self.y = 190

    def render_markdown(self, markdown):
        lines = str(markdown).splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i].strip()
            i += 1
            if not raw:
                self.y -= 3
                continue
            if raw.startswith("# "):
                continue
            if raw.startswith("## "):
                self.heading(raw[3:], 2)
                continue
            if raw.startswith("### "):
                self.heading(raw[4:], 3)
                continue
            if raw.startswith("|"):
                rows = []
                while i - 1 < len(lines) and lines[i - 1].strip().startswith("|"):
                    table_line = lines[i - 1].strip()
                    rows.append([cell.strip() for cell in table_line.strip("|").split("|")])
                    if i < len(lines) and lines[i].strip().startswith("|"):
                        i += 1
                    else:
                        break
                self.table(rows)
                continue
            numbered = re.match(r"^(\d+)\.\s+(.*)$", raw)
            bullet = re.match(r"^[-*]\s+(.*)$", raw)
            if numbered:
                self.bullet(numbered.group(2), number=numbered.group(1))
            elif bullet:
                self.bullet(bullet.group(1))
            else:
                self.paragraph(raw)

    def bytes(self):
        count = len(self.pages)
        for index, page in enumerate(self.pages, 1):
            page.extend([
                "q", f"{_rgb(TEAL)} RG 1 w {MARGIN} 31 m {PAGE_W - MARGIN} 31 l S", "Q",
                f"{_rgb(MUTED)} rg BT /F1 7 Tf 1 0 0 1 {MARGIN} 18 Tm {_pdf_text(self.FOOTER)} Tj ET",
                f"{_rgb(MUTED)} rg BT /F1 7 Tf 1 0 0 1 {PAGE_W - MARGIN - 56} 18 Tm {_pdf_text(f'{index} / {count}')} Tj ET",
            ])
        objects = [None, None, None]
        # objects 3-6 are the standard PDF base fonts
        for name, base in [("F1", "Helvetica"), ("F2", "Helvetica-Bold"), ("F3", "Courier"), ("F4", "Courier-Bold")]:
            objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>".encode("ascii"))
        page_ids = []
        for page in self.pages:
            stream = "\n".join(page).encode("ascii")
            stream_id = len(objects)
            objects.append(b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream")
            page_id = len(objects)
            page_ids.append(page_id)
            objects.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W:.2f} {PAGE_H:.2f}] /Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R /F4 6 0 R >> >> /Contents {stream_id} 0 R >>").encode("ascii"))
        objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
        kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
        objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = [0]
        for obj_id, body in enumerate(objects[1:], 1):
            offsets.append(len(out))
            out.extend(f"{obj_id} 0 obj\n".encode("ascii"))
            out.extend(body)
            out.extend(b"\nendobj\n")
        xref = len(out)
        out.extend(f"xref\n0 {len(objects)}\n0000000000 65535 f \n".encode("ascii"))
        for offset in offsets[1:]:
            out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        out.extend(f"trailer\n<< /Size {len(objects)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
        return bytes(out)


def make_pdf(title, markdown, visual="overview", subtitle="Guide pratique pour réaliser le TP étape par étape"):
    """Render Markdown generated by assistant.py into a self-contained A4 PDF."""
    pdf = _PDF(title)
    pdf.cover(subtitle, visual)
    pdf.new_page()
    pdf.render_markdown(markdown)
    return pdf.bytes()


# ---------------------------------------------------------------------------
# Documentation technique : visuels reconstitués (fenêtres de simulateur réseau
# et consoles) dessinés en vectoriel. Chaque visuel porte la mention
# « VISUEL RECONSTITUÉ » pour ne jamais passer pour une vraie capture d'écran.
# Le style évoque un simulateur réseau sans reprendre de logo ni de marque.
# ---------------------------------------------------------------------------
RECON_LABEL = "VISUEL RECONSTITUÉ"
WIN_BAR = (0.85, 0.87, 0.90)
WIN_EDGE = (0.58, 0.62, 0.67)
WIN_BG = (0.94, 0.95, 0.96)
SHADOW = (0.86, 0.88, 0.90)
WHITE = (1, 1, 1)
CONSOLE_BG = (0.04, 0.05, 0.06)
CONSOLE_FG = (0.86, 0.88, 0.90)
LINK_OK = (0.13, 0.70, 0.29)
BADGE = (0.78, 0.30, 0.05)
DEVICE_BLUE = (0.16, 0.42, 0.68)
DEVICE_GREY = (0.62, 0.66, 0.70)
ZONE_COLORS = [(0.90, 0.95, 1.00), (0.93, 0.98, 0.92), (1.00, 0.95, 0.89), (0.96, 0.93, 1.00),
               (0.92, 0.98, 0.98), (1.00, 0.93, 0.95), (0.97, 0.97, 0.90), (0.93, 0.94, 0.98)]
ZONE_EDGES = [(0.40, 0.58, 0.85), (0.38, 0.68, 0.40), (0.88, 0.55, 0.20), (0.58, 0.45, 0.82),
              (0.25, 0.62, 0.62), (0.82, 0.35, 0.45), (0.62, 0.60, 0.25), (0.40, 0.45, 0.70)]
PDU_COLORS = [(0.20, 0.60, 0.25), (0.85, 0.30, 0.25), (0.20, 0.45, 0.85), (0.90, 0.65, 0.10),
              (0.55, 0.30, 0.75), (0.15, 0.65, 0.70)]


def _fit(text, size, max_width, font="F1"):
    """Shorten a single line so that it fits in max_width."""
    text = str(text)
    if _width(text, size, font) <= max_width:
        return text
    while text and _width(text + "...", size, font) > max_width:
        text = text[:-1]
    return text + "..."


class _TechPDF(_PDF):
    HEADER = "NETLAB SIO  /  DOCUMENTATION TECHNIQUE ET ÉLÉMENTS DE PREUVE"
    FOOTER = "NetLab SIO - visuels reconstitués à partir du sujet : remplacez-les par vos propres captures"

    def __init__(self, title):
        super().__init__(title)
        self.visuals = 0

    # -- primitives -------------------------------------------------------
    def _paint(self, path, fill=None, stroke=None, width=0.8):
        parts = ["q"]
        if fill:
            parts.append(f"{_rgb(fill)} rg")
        if stroke:
            parts.extend([f"{_rgb(stroke)} RG", f"{width:.2f} w"])
        parts.append(path)
        parts.append("B" if fill and stroke else "f" if fill else "S")
        parts.append("Q")
        self.raw(" ".join(parts))

    def circle(self, cx, cy, r, fill=None, stroke=None, width=0.8):
        k = 0.5523 * r
        path = (f"{cx + r:.2f} {cy:.2f} m "
                f"{cx + r:.2f} {cy + k:.2f} {cx + k:.2f} {cy + r:.2f} {cx:.2f} {cy + r:.2f} c "
                f"{cx - k:.2f} {cy + r:.2f} {cx - r:.2f} {cy + k:.2f} {cx - r:.2f} {cy:.2f} c "
                f"{cx - r:.2f} {cy - k:.2f} {cx - k:.2f} {cy - r:.2f} {cx:.2f} {cy - r:.2f} c "
                f"{cx + k:.2f} {cy - r:.2f} {cx + r:.2f} {cy - k:.2f} {cx + r:.2f} {cy:.2f} c h")
        self._paint(path, fill, stroke, width)

    def polygon(self, points, fill=None, stroke=None, width=0.8):
        first, rest = points[0], points[1:]
        path = f"{first[0]:.2f} {first[1]:.2f} m " + " ".join(f"{x:.2f} {y:.2f} l" for x, y in rest) + " h"
        self._paint(path, fill, stroke, width)

    def dashed(self, x1, y1, x2, y2, color, width=0.8):
        self.raw(f"q [3 2] 0 d {_rgb(color)} RG {width:.2f} w {x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S Q")

    # -- chrome -----------------------------------------------------------
    def badge(self, right, top):
        size = 5.6
        bw = _width(RECON_LABEL, size, "F2") + 10
        self.rect(right - bw, top - 11.5, bw, 10, (1, 0.95, 0.89), BADGE, 0.6)
        self.text(RECON_LABEL, right - bw + 5, top - 8.6, size, "F2", BADGE)
        return bw

    def window(self, x, top, w, h, title, tabs=None, active=None):
        """Generic desktop window. Returns the y of the top of the client area."""
        y = top - h
        self.rect(x + 2.5, y - 2.5, w, h, SHADOW)
        self.rect(x, y, w, h, WIN_BG, WIN_EDGE, 0.8)
        self.rect(x, top - 17, w, 17, WIN_BAR, WIN_EDGE, 0.8)
        # generic window controls (minimise, maximise, close)
        bx = x + w - 13
        self.line(bx - 3.5, top - 12, bx + 3.5, top - 5, INK, 0.8)
        self.line(bx - 3.5, top - 5, bx + 3.5, top - 12, INK, 0.8)
        self.rect(bx - 17.5, top - 12, 7, 7, None, INK, 0.7)
        self.line(bx - 31.5, top - 11, bx - 24.5, top - 11, INK, 0.8)
        bw = self.badge(bx - 42, top - 2.5)
        self.text(_fit(title, 7.6, w - bw - 70, "F2"), x + 8, top - 11.6, 7.6, "F2", INK)
        client_top = top - 17
        if tabs:
            tx = x + 6
            for tab in tabs:
                tw = _width(tab, 7, "F2") + 14
                is_active = tab == active
                self.rect(tx, client_top - 15, tw, 13, WHITE if is_active else (0.90, 0.91, 0.93), WIN_EDGE, 0.5)
                self.text(tab, tx + 7, client_top - 11, 7, "F2" if is_active else "F1", INK)
                tx += tw + 2
            self.line(x, client_top - 15, x + w, client_top - 15, WIN_EDGE, 0.5)
            client_top -= 15
        return client_top

    def caption(self, text):
        self.visuals += 1
        for line in _wrap(text, 7.3, PAGE_W - 2 * MARGIN):
            self.text(line, MARGIN, self.y, 7.3, "F1", MUTED)
            self.y -= 9.4
        self.y -= 9

    # -- cover ------------------------------------------------------------
    def cover_facts(self, facts):
        top = 352
        self.text("CE QUE CONTIENT LA DOCUMENTATION", MARGIN, top, 9, "F2", TEAL)
        y = top - 22
        for label, value in facts[:9]:
            self.text(label, MARGIN, y, 8.4, "F2", INK)
            lines = _wrap(value, 8.4, PAGE_W - 2 * MARGIN - 130)[:2]
            for j, line in enumerate(lines):
                self.text(line, MARGIN + 130, y - j * 11, 8.4, "F1", INK)
            y -= 11 * len(lines) + 9
            self.line(MARGIN, y + 6, PAGE_W - MARGIN, y + 6, LINE, 0.4)

    # -- device icons (generic shapes) -------------------------------------
    def icon_switch(self, cx, cy):
        self.rect(cx - 24, cy - 10, 48, 20, DEVICE_BLUE, (0.08, 0.25, 0.45), 0.8)
        for dy, direction in ((4, 1), (-4, -1)):
            x1, x2 = (cx - 14, cx + 10) if direction > 0 else (cx + 14, cx - 10)
            self.line(x1, cy + dy, x2, cy + dy, WHITE, 1.2)
            tip = x2 + 4 * direction
            self.polygon([(tip, cy + dy), (x2, cy + dy + 2.5), (x2, cy + dy - 2.5)], WHITE)

    def icon_router(self, cx, cy):
        self.circle(cx, cy, 15, DEVICE_BLUE, (0.08, 0.25, 0.45), 0.8)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            self.line(cx + dx * 3, cy + dy * 3, cx + dx * 9, cy + dy * 9, WHITE, 1.3)
            tx, ty = cx + dx * 12, cy + dy * 12
            px, py = -dy, dx
            self.polygon([(tx, ty), (cx + dx * 9 + px * 2.6, cy + dy * 9 + py * 2.6), (cx + dx * 9 - px * 2.6, cy + dy * 9 - py * 2.6)], WHITE)

    def icon_pc(self, cx, cy):
        self.rect(cx - 13, cy - 4, 26, 18, DEVICE_GREY, (0.35, 0.38, 0.42), 0.7)
        self.rect(cx - 10.5, cy - 1.5, 21, 13, (0.20, 0.42, 0.62))
        self.rect(cx - 2, cy - 8, 4, 4, DEVICE_GREY)
        self.rect(cx - 8, cy - 10, 16, 2.5, (0.35, 0.38, 0.42))

    def icon_server(self, cx, cy):
        self.rect(cx - 9, cy - 13, 18, 28, DEVICE_GREY, (0.35, 0.38, 0.42), 0.7)
        for i in range(4):
            self.rect(cx - 6, cy + 8 - i * 6, 12, 3, (0.30, 0.33, 0.37))
            self.circle(cx + 4, cy + 9.5 - i * 6, 0.9, LINK_OK)

    def link(self, x1, y1, x2, y2, label=None):
        self.line(x1, y1, x2, y2, (0.10, 0.10, 0.10), 0.9)
        length = max(((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5, 1)
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        for (px, py), sign in (((x1, y1), 1), ((x2, y2), -1)):
            d = 15 if length > 45 else length / 3
            mx, my = px + ux * d * sign, py + uy * d * sign
            tip = (mx + ux * 3.4 * sign, my + uy * 3.4 * sign)
            nx, ny = -uy, ux
            self.polygon([tip, (mx + nx * 2.6, my + ny * 2.6), (mx - nx * 2.6, my - ny * 2.6)], LINK_OK)

    # -- visual blocks -------------------------------------------------------
    def topology_view(self, title, switch, endpoints, router=None, trunk_label="", caption=""):
        endpoints = endpoints[:16]
        rows = 1 if len(endpoints) <= 8 else 2
        h = 318 + (66 if rows == 2 else 0) - (50 if not router else 0)
        self.ensure(h + 40)
        x, w, top = MARGIN, PAGE_W - 2 * MARGIN, self.y
        client = self.window(x, top, w, h, title)
        # toolbar with logical / physical workspace selector
        self.rect(x, client - 18, w, 18, (0.91, 0.92, 0.94), WIN_EDGE, 0.4)
        self.rect(x + 6, client - 15, 46, 12, WHITE, WIN_EDGE, 0.5)
        self.text("Logical", x + 13, client - 11.5, 6.8, "F2", INK)
        self.text("Physical", x + 60, client - 11.5, 6.8, "F1", MUTED)
        self.text("Root", x + 112, client - 11.5, 6.8, "F1", MUTED)
        for i in range(7):
            self.rect(x + w - 120 + i * 16, client - 15, 12, 12, (0.97, 0.97, 0.98), WIN_EDGE, 0.4)
        canvas_top, canvas_bottom = client - 18, top - h + 34
        self.rect(x + 1, canvas_bottom, w - 2, canvas_top - canvas_bottom, WHITE)
        # bottom bar: device categories and real-time / simulation toggle
        self.rect(x, top - h, w, 34, (0.91, 0.92, 0.94), WIN_EDGE, 0.4)
        for i in range(9):
            self.rect(x + 8 + i * 22, top - h + 9, 17, 17, (0.97, 0.97, 0.98), WIN_EDGE, 0.4)
            self.circle(x + 16.5 + i * 22, top - h + 17.5, 4, DEVICE_BLUE if i < 4 else DEVICE_GREY)
        self.text("Time: 00:12:47", x + w - 190, top - h + 14, 6.8, "F1", INK)
        self.rect(x + w - 112, top - h + 8, 52, 16, WHITE, LINK_OK, 0.8)
        self.text("Realtime", x + w - 104, top - h + 13, 6.8, "F2", INK)
        self.text("Simulation", x + w - 54, top - h + 13, 6.8, "F1", MUTED)
        cx = x + w / 2
        if router:
            ry = canvas_top - 36
            sy = canvas_top - 112
            self.link(cx, ry - 15, cx, sy + 10)
            self.icon_router(cx, ry)
            self.text(router["name"], cx + 22, ry + 4, 7.4, "F2", INK)
            for j, line in enumerate(router.get("lines", [])[:3]):
                self.text(_fit(line, 6.2, w / 2 - 30), cx + 22, ry - 6 - j * 8, 6.2, "F1", MUTED)
            if trunk_label:
                self.text(_fit(trunk_label, 6.2, w / 2 - 30), cx + 8, (ry + sy) / 2 - 8, 6.2, "F2", ORANGE)
        else:
            sy = canvas_top - 58
        self.icon_switch(cx, sy)
        self.text(switch["name"], cx + 30, sy + 2, 7.4, "F2", INK)
        for j, line in enumerate(switch.get("lines", [])[:2]):
            self.text(_fit(line, 6.2, w / 2 - 40), cx + 30, sy - 7 - j * 8, 6.2, "F1", MUTED)
        if not endpoints:
            self.y = top - h - 10
            self.caption(caption)
            return
        per_row = min(8, len(endpoints)) if rows == 1 else (len(endpoints) + 1) // 2
        slot = (w - 20) / per_row
        row_y = [sy - 92, sy - 92 - 92]
        # VLAN zones (drawn first so that devices and links sit on top)
        positions = []
        for i, ep in enumerate(endpoints):
            r, c = divmod(i, per_row)
            positions.append((x + 10 + slot * c + slot / 2, row_y[r]))
        groups = []
        for i, ep in enumerate(endpoints):
            r = i // per_row
            if groups and groups[-1]["zone"] == ep.get("zone") and groups[-1]["row"] == r:
                groups[-1]["items"].append(i)
            else:
                groups.append({"zone": ep.get("zone"), "row": r, "items": [i], "color": ep.get("color", 0)})
        for g in groups:
            first, last = positions[g["items"][0]], positions[g["items"][-1]]
            gx1, gx2 = first[0] - slot / 2 + 3, last[0] + slot / 2 - 3
            gy = first[1]
            color = g["color"] % len(ZONE_COLORS)
            self.rect(gx1, gy - 50, gx2 - gx1, 82, ZONE_COLORS[color], ZONE_EDGES[color], 0.6)
            if g["zone"]:
                self.text(_fit(g["zone"], 6, gx2 - gx1 - 6, "F2"), gx1 + 3, gy + 25, 6, "F2", ZONE_EDGES[color])
        for (px, py) in positions:
            self.link(cx, sy - 10, px, py + 16)
        self.icon_switch(cx, sy)
        for ep, (px, py) in zip(endpoints, positions):
            (self.icon_server if ep.get("kind") == "server" else self.icon_pc)(px, py)
            name = _fit(ep["name"], 6.4, slot - 4, "F2")
            self.text(name, px - _width(name, 6.4, "F2") / 2, py - 21, 6.4, "F2", INK)
            for j, line in enumerate(ep.get("lines", [])[:3]):
                line = _fit(line, 5.8, slot - 4)
                self.text(line, px - _width(line, 5.8) / 2, py - 29 - j * 7, 5.8, "F1", MUTED)
        self.y = top - h - 12
        self.caption(caption)

    def console(self, title, lines, style="ios", caption=""):
        """Console window. lines: list of (kind, text) with kind 'cmd', 'out' or 'note'."""
        size, lead = 7.1, 8.9
        w = PAGE_W - 2 * MARGIN
        max_chars = int((w - 26) / (size * 0.60))
        expanded = []
        for kind, text in lines:
            text = str(text).rstrip()
            if not text:
                expanded.append((kind, ""))
            while text:
                expanded.append((kind, text[:max_chars]))
                text = text[max_chars:]
        tabs = ["Physical", "Config", "CLI", "Attributes"] if style == "ios" else ["Physical", "Config", "Desktop", "Programming", "Attributes"]
        active = "CLI" if style == "ios" else "Desktop"
        chrome = 17 + 15 + 18 + 16
        index, first = 0, True
        while index < len(expanded) or first:
            available = self.y - 48 - chrome - 34
            count = int(available // lead)
            if count < 8 and (len(expanded) - index) > count:
                self.new_page()
                continue
            chunk = expanded[index:index + count]
            h = chrome + max(1, len(chunk)) * lead
            top = self.y
            client = self.window(MARGIN, top, w, h, title + ("" if first else "  (suite)"), tabs, active)
            inner_top = client - 4
            if style == "ios":
                self.text("IOS Command Line Interface", MARGIN + w / 2 - 50, inner_top - 9, 7, "F2", INK)
                area_bg, out_color, cmd_color, note_color = WHITE, INK, (0, 0, 0), TEAL
            else:
                self.rect(MARGIN + 8, inner_top - 13, w - 16, 13, (0.30, 0.47, 0.72))
                self.text("Command Prompt", MARGIN + w / 2 - 28, inner_top - 9.6, 7, "F2", WHITE)
                self.text("X", MARGIN + w - 18, inner_top - 9.6, 7, "F2", WHITE)
                area_bg, out_color, cmd_color, note_color = CONSOLE_BG, CONSOLE_FG, WHITE, (0.55, 0.90, 0.82)
            area_top = inner_top - 14
            area_h = area_top - (top - h + 6)
            self.rect(MARGIN + 8, top - h + 6, w - 16, area_h, area_bg, WIN_EDGE, 0.5)
            ty = area_top - 9
            for kind, text in chunk:
                if kind == "cmd":
                    self.text(text, MARGIN + 13, ty, size, "F4", cmd_color)
                elif kind == "note":
                    self.text(text, MARGIN + 13, ty, size, "F3", note_color)
                elif text:
                    self.text(text, MARGIN + 13, ty, size, "F3", out_color)
                ty -= lead
            self.y = top - h - 9
            index += max(count, 1)
            first = False
            if index >= len(expanded):
                break
            self.new_page()
        self.y -= 3
        self.caption(caption)

    def ip_config_pair(self, items, caption=""):
        """One or two 'IP Configuration' windows side by side.
        items: list of dicts {title, fields: [(label, value)], dhcp: bool}."""
        h = 168
        self.ensure(h + 40)
        gap = 14
        w = (PAGE_W - 2 * MARGIN - gap) / 2
        top = self.y
        for k, item in enumerate(items[:2]):
            x = MARGIN + k * (w + gap)
            client = self.window(x, top, w, h, item["title"], ["Physical", "Config", "Desktop"], "Desktop")
            self.rect(x + 7, client - 17, w - 14, 13, (0.30, 0.47, 0.72))
            self.text("IP Configuration", x + w / 2 - 28, client - 13, 7, "F2", WHITE)
            self.rect(x + 7, top - h + 7, w - 14, client - 17 - (top - h + 7), WHITE, WIN_EDGE, 0.5)
            ry = client - 32
            self.text("IP Configuration", x + 14, ry, 6.8, "F2", INK)
            ry -= 14
            dhcp = bool(item.get("dhcp"))
            for j, label in enumerate(("DHCP", "Static")):
                rx = x + 20 + j * 60
                self.circle(rx, ry + 2.5, 3.6, WHITE, INK, 0.6)
                if (label == "DHCP") == dhcp:
                    self.circle(rx, ry + 2.5, 1.8, INK)
                self.text(label, rx + 7, ry, 6.8, "F1", INK)
            ry -= 16
            for label, value in item["fields"]:
                self.text(label, x + 14, ry, 6.6, "F1", INK)
                self.rect(x + 92, ry - 4, w - 106, 13, (0.99, 0.99, 1), WIN_EDGE, 0.5)
                self.text(_fit(value, 7, w - 112, "F3"), x + 96, ry, 7, "F3", INK)
                ry -= 17
        self.y = top - h - 12
        self.caption(caption)

    def pdu_list(self, title, rows, caption=""):
        rows = rows[:12]
        cols = [("Fire", 26), ("Last Status", 66), ("Source", 92), ("Destination", 92), ("Type", 40), ("Color", 36), ("Time(sec)", 52), ("Periodic", 46), ("Num", 30)]
        w = PAGE_W - 2 * MARGIN
        h = 17 + 22 + 14 + len(rows) * 13 + 30
        self.ensure(h + 40)
        top = self.y
        client = self.window(MARGIN, top, w, h, title)
        self.text("Scenario 0", MARGIN + 10, client - 14, 7, "F2", INK)
        self.text("New    Delete    Toggle PDU List Window", MARGIN + 80, client - 14, 6.8, "F1", MUTED)
        ty = client - 26
        self.rect(MARGIN + 6, ty - 10, w - 12, 13, (0.88, 0.90, 0.93), WIN_EDGE, 0.4)
        xx = MARGIN + 9
        for name, cw in cols:
            self.text(name, xx, ty - 6, 6.4, "F2", INK)
            xx += cw
        ty -= 13
        for i, row in enumerate(rows):
            self.rect(MARGIN + 6, ty - 10, w - 12, 13, WHITE if i % 2 == 0 else (0.97, 0.98, 0.99), LINE, 0.3)
            values = ["", row[0], row[1], row[2], row[3], "", row[4], "N", str(i)]
            xx = MARGIN + 9
            for (name, cw), value in zip(cols, values):
                if name == "Fire":
                    self.circle(xx + 6, ty - 3.5, 3.2, LINK_OK if row[0] == "Successful" else (0.85, 0.20, 0.20))
                elif name == "Color":
                    self.rect(xx + 4, ty - 7, 14, 7, PDU_COLORS[i % len(PDU_COLORS)])
                else:
                    color = LINK_OK if value == "Successful" else (0.80, 0.15, 0.15) if value == "Failed" else INK
                    self.text(_fit(value, 6.4, cw - 4), xx, ty - 6, 6.4, "F2" if name == "Last Status" else "F1", color)
                xx += cw
            ty -= 13
        self.y = top - h - 12
        self.caption(caption)


def make_document(title, blocks, subtitle="", facts=None):
    """Render a technical documentation made of Markdown and visual blocks.

    blocks: list of tuples (kind, data). kind is 'md' (Markdown text),
    'page' (new page), 'topology', 'console', 'ipconfig' or 'pdu' (dict of
    keyword arguments for the matching drawing method).
    """
    pdf = _TechPDF(title)
    notes = [
        "1. Chaque partie décrit une étape du TP et la preuve qui montre qu’elle est réussie.",
        "2. Les figures marquées VISUEL RECONSTITUÉ montrent le résultat attendu avec les valeurs du sujet.",
        "3. Elles ne remplacent pas vos captures : refaites chaque commande et capturez votre propre écran.",
    ]
    pdf.cover(subtitle, None, notes=notes, facts=facts)
    pdf.new_page()
    drawers = {"topology": pdf.topology_view, "console": pdf.console, "ipconfig": pdf.ip_config_pair, "pdu": pdf.pdu_list}
    for kind, data in blocks:
        if kind == "md":
            pdf.render_markdown(data)
        elif kind == "page":
            pdf.new_page()
        elif kind in drawers:
            drawers[kind](**data)
        else:
            raise ValueError(f"bloc inconnu : {kind}")
    return pdf.bytes()
