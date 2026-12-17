#!/usr/bin/env python3
"""Gera o site traderdearaque.com.br a partir das edições diárias do jornal.

Uso: python3 build_site.py --repo <pasta do repositório traderdearaque.com.br>
     (as edições ficam em <repo>/edicoes/Ed_DD_MM_AA_TA.html e <repo>/edicoes/pdf/)
 ou: python3 build_site.py --edicoes <pasta com html/ e pdf/> --out <pasta do site>

A pasta de edições tem:
  html/Ed_DD_MM_AA_TA.html   (edição completa, autocontida)
  pdf/Ed_DD_MM_AA_TA.pdf     (opcional)
A edição mais recente vira a capa; cada matéria vira uma página em noticias/.
Tudo é estático: uma rodada por dia gera o site inteiro.
"""
import argparse, base64, copy, datetime as dt, html, os, re, shutil, unicodedata
from bs4 import BeautifulSoup, NavigableString, Tag

DIAS = ['segunda-feira', 'terça-feira', 'quarta-feira', 'quinta-feira', 'sexta-feira', 'sábado', 'domingo']
MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto',
         'setembro', 'outubro', 'novembro', 'dezembro']
NAV = [('index.html', 'Capa'), ('edicao.html', 'Edição completa'), ('fique-ligado.html', 'Fique ligado'),
       ('agenda.html', 'Agenda'), ('acoes.html', 'Ações'), ('resultados.html', 'Resultados'),
       ('cripto.html', 'Cripto'), ('gatilhos.html', 'Gatilhos'), ('placar.html', 'Placar'),
       ('quem-somos.html', 'Quem somos')]
NOMES = {'BBAS3': 'Banco do Brasil', 'BBDC4': 'Bradesco', 'ITUB4': 'Itaú Unibanco', 'PETR4': 'Petrobras',
         'PETR3': 'Petrobras', 'PRIO3': 'PRIO', 'VALE3': 'Vale', 'ABEV3': 'Ambev', 'ASAI3': 'Assaí',
         'RDOR3': "Rede D'Or", 'WEGE3': 'WEG', 'SUZB3': 'Suzano', 'EMBJ3': 'Embraer', 'MOTV3': 'Motiva',
         'SANB11': 'Santander', 'MGLU3': 'Magazine Luiza', 'BPAC11': 'BTG Pactual', 'ELET3': 'Eletrobras'}
TICKER = re.compile(r'\b([A-Z]{4}(?:3|4|5|6|11))\b')
DISCLAIMER = ('<b>Aviso:</b> o Trader de Araque é um jornal de informação e entretenimento. Nada aqui é '
              'recomendação de compra, venda ou investimento; palpites, vieses, termômetros e tiradas são '
              'opinião dos editores. Investir em renda variável envolve risco de perda, e opções podem perder '
              'todo o valor investido.')


def esc(s):
    return html.escape(s, quote=True)


def slugify(s, n=70):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    s = re.sub(r'[^a-zA-Z0-9]+', '-', s.lower()).strip('-')
    return s[:n].rstrip('-')


def ed_date(code):
    m = re.match(r'Ed_(\d\d)_(\d\d)_(\d\d)_TA', code)
    d, mo, a = map(int, m.groups())
    return dt.date(2000 + a, mo, d)


def data_longa(d):
    return f'{DIAS[d.weekday()]}, {d.day} de {MESES[d.month - 1]} de {d.year}'


def text(el):
    return re.sub(r'\s+', ' ', el.get_text()).strip()


def has_cls(el, c):
    return isinstance(el, Tag) and c in (el.get('class') or [])


# ---------------------------------------------------------------- leitura da edição
class Edicao:
    def __init__(self, path, pdf_dir):
        self.path = path
        self.code = os.path.basename(path)[:-5]
        self.date = ed_date(self.code)
        self.raw = open(path, encoding='utf-8').read()
        self.soup = BeautifulSoup(self.raw, 'lxml')
        h = self.soup.select_one('.headline')
        self.manchete = text(h) if h else self.code
        pdf = os.path.join(pdf_dir, self.code + '.pdf')
        self.pdf = pdf if os.path.exists(pdf) else None


def extrai_assets(ed, out):
    """Fontes, caricatura e favicon saem do HTML da edição para arquivos do site."""
    os.makedirs(os.path.join(out, 'assets', 'fonts'), exist_ok=True)
    css = ed.soup.find('style').string
    faces = []
    for face in re.findall(r'@font-face\{[^}]*\}', css):
        fam = re.search(r"font-family:'([^']+)'", face).group(1)
        wt = re.search(r'font-weight:([^;]+)', face).group(1).strip()
        st = re.search(r'font-style:([^;]+)', face).group(1).strip()
        b64 = re.search(r'base64,([A-Za-z0-9+/=]+)', face).group(1)
        nome = f"{slugify(fam)}-{wt.replace(' ', '-')}-{st}.woff2"
        open(os.path.join(out, 'assets', 'fonts', nome), 'wb').write(base64.b64decode(b64))
        faces.append(f"@font-face{{font-family:'{fam}';font-style:{st};font-weight:{wt};font-display:swap;"
                     f"src:url(fonts/{nome}) format('woff2')}}")
    jornal_css = re.sub(r'@font-face\{[^}]*\}', '', css).strip()
    imgs = re.findall(r'data:image/jpeg;base64,([A-Za-z0-9+/=]+)', ed.raw)
    # a maior imagem é a caricatura do selo; a menor, o favicon
    imgs.sort(key=len)
    open(os.path.join(out, 'assets', 'favicon.jpg'), 'wb').write(base64.b64decode(imgs[0]))
    open(os.path.join(out, 'assets', 'caricatura.jpg'), 'wb').write(base64.b64decode(imgs[-1]))
    return '\n'.join(faces), jornal_css


def le_materias(ed):
    """Cada <h3 class="art"> vira uma matéria; o que fica sem título entra como 'na mesma seção'."""
    materias = []
    for sec in ed.soup.select('section.section'):
        if not sec.select('h3.art') or sec.select('.gat'):
            continue
        h2 = sec.select_one('.sec-head h2')
        nome = text(h2) if h2 else ''
        no = text(sec.select_one('.sec-no')) if sec.select_one('.sec-no') else ''
        piada = None
        extras, sec_mats = [], []
        blocos = []
        for ch in sec.find_all(recursive=False):
            if has_cls(ch, 'sec-head'):
                continue
            if has_cls(ch, 'joke'):
                piada = ch
            elif has_cls(ch, 'two'):
                blocos += ch.find_all(recursive=False)
            else:
                extras.append(ch)
        for col in blocos:
            atual, primeira, dateline, soltos = None, None, None, []
            for el in col.find_all(recursive=False):
                if el.name == 'p' and has_cls(el, 'dateline'):
                    dateline = el
                    continue
                if el.name == 'h3' and has_cls(el, 'art'):
                    atual = {'titulo': text(el), 'dateline': dateline, 'nodes': [], 'secao': nome,
                             'sec_no': no, 'extras': [], 'piada': None}
                    primeira = primeira or atual
                    sec_mats.append(atual)
                    dateline = None
                    continue
                if has_cls(el, 'joke'):
                    piada = piada or el
                    continue
                (atual['nodes'] if atual else soltos).append(el)
            if primeira is None:
                extras += soltos   # coluna só de tabelas/quadros: vai para "na mesma seção"
            else:
                primeira['nodes'] = soltos + primeira['nodes']
        if sec_mats:
            sec_mats[0]['extras'] = extras
            for m in sec_mats:
                m['piada'] = piada
        materias += sec_mats
    usados = set()
    for m in materias:
        s = slugify(m['titulo'])
        while s in usados:
            s += '-2'
        usados.add(s)
        m['slug'] = s
        p = next((n for n in m['nodes'] if n.name == 'p'), None)
        m['resumo'] = resumo(p) if p else ''
    return materias


def resumo(p, lim=190):
    p = copy.copy(p)
    for s in p.select('.src'):
        s.decompose()
    t = text(p)
    if len(t) <= lim:
        return t
    corte = t.rfind('. ', 0, lim)
    return t[:corte + 1] if corte > 80 else t[:lim].rsplit(' ', 1)[0] + '…'


def le_acoes(ed):
    """Junta, por ticker, as frases da edição que falam do papel."""
    mencoes = {}
    nomes = dict(NOMES)
    for m in re.finditer(r'\b([A-Z]{4}(?:3|4|5|6|11))\s*·\s*([A-ZÀ-Ú][\wÀ-ú .&]+?)(?=<|\s{2}|$)', ed.raw):
        if not TICKER.search(m.group(2)):
            nomes.setdefault(m.group(1), m.group(2).strip())
    body = ed.soup.select_one('.sheet') or ed.soup.body
    secao = 'Capa'
    for el in body.find_all(['h2', 'p', 'li', 'tr', 'dd']):
        if el.name == 'h2' and el.find_parent(class_='sec-head'):
            secao = text(el)
            continue
        if (el.find_parent(['p', 'li', 'tr', 'dd']) or el.find_parent(class_='sources') or el.find_parent('footer')
                or el.find_parent(class_='gat')):
            continue
        t = text(el)
        if el.name == 'tr':
            t = ' | '.join(text(c) for c in el.find_all(['td', 'th']))
            frases = [t]
        else:
            frases = re.split(r'(?<=[.;!?])\s+(?=[A-ZÀ-Ú(])', t)
        for f in frases:
            for tk in set(TICKER.findall(f)):
                lst = mencoes.setdefault(tk, [])
                if (secao, f) not in lst:
                    lst.append((secao, f))
    gats = {}
    for g in ed.soup.select('.gat'):
        for tk in TICKER.findall(text(g.select_one('.hd .tk'))):
            gats.setdefault(tk, []).append(g)
    return nomes, mencoes, gats


# ---------------------------------------------------------------- moldura das páginas
SEARCH = ('Site do Trader de Araque, jornal diário do mercado financeiro com cara de jornal impresso: '
          'capa com manchetes que abrem as matérias, edição completa para ler ou imprimir, páginas por ação, '
          'gatilhos da semana e placar de acertos. Informação séria com humor de boteco, atualizada uma vez por dia.')


def seal(root):
    return (f'<svg class="seal" viewBox="0 0 200 200" role="img" aria-label="Selo do Trader de Araque com a caricatura '
            f'dos editores" xmlns="http://www.w3.org/2000/svg"><defs><clipPath id="sc"><circle cx="100" cy="100" r="64"/>'
            f'</clipPath><path id="st" d="M 24,100 A 76,76 0 0,1 176,100"/><path id="sb" d="M 11,100 A 89,89 0 0,0 189,100"/>'
            f'</defs><circle cx="100" cy="100" r="99" fill="#17140f"/><circle cx="100" cy="100" r="94" fill="none" '
            f'stroke="#f6f1e5" stroke-width="1"/><circle cx="100" cy="100" r="68" fill="none" stroke="#f6f1e5" stroke-width="1"/>'
            f'<text fill="#f6f1e5" font-family="Franklin,Arial,sans-serif" font-weight="800" font-size="15.5" letter-spacing="2.2" '
            f'text-anchor="middle"><textPath href="#st" startOffset="50%">TRADER DE ARAQUE</textPath></text>'
            f'<text fill="#f6f1e5" font-family="Franklin,Arial,sans-serif" font-weight="700" font-size="10" letter-spacing="1.4" '
            f'text-anchor="middle"><textPath href="#sb" startOffset="50%">JORNAL DE MERCADO · DESDE 2026</textPath></text>'
            f'<text x="16" y="104" fill="#b7852a" font-size="11" text-anchor="middle" font-family="serif">★</text>'
            f'<text x="184" y="104" fill="#b7852a" font-size="11" text-anchor="middle" font-family="serif">★</text>'
            f'<image href="{root}assets/caricatura.jpg" x="36" y="36" width="128" height="128" clip-path="url(#sc)" '
            f'preserveAspectRatio="xMidYMid slice"/><circle cx="100" cy="100" r="64" fill="none" stroke="#f6f1e5" '
            f'stroke-width="2.5"/></svg>')


def pagina(ed, root, ativo, titulo, corpo, capa=False):
    corpo = traduz_html(corpo)
    alerta = bool(itens_ligado(ed))
    nav = ''.join(f'<a href="{root}{h}"{" aria-current=page" if h == ativo else ""}'
                  f'{" class=alerta" if (h == "fique-ligado.html" and alerta) else ""}>{esc(n)}</a>' for h, n in NAV)
    topbar = ed.soup.select_one('.topbar')
    topbar = str(topbar) if topbar else ''
    if capa:
        mast = copy.copy(ed.soup.select_one('header.masthead'))
        mast.select_one('.medal').clear()
        mast.select_one('.medal').append(BeautifulSoup(seal(root), 'html.parser'))
        mast.select_one('aside.mico').name = 'a'
        a = mast.select_one('a.mico')
        a['href'] = root + 'placar.html'
        cab = str(mast)
    else:
        cab = (f'<header class="masthead mini"><a class="mlink" href="{root}index.html"><span class="medal">{seal(root)}</span>'
               f'<span class="mtitle"><span class="mkicker"><span>Jornal diário do mercado financeiro</span></span>'
               f'<span class="h1">Trader de Araque</span></span></a></header>')
    carimbo = (f'<p class="stamp"><b>Bom dia do Araque:</b> {esc(bom_dia(ed))}'
               f'<span class="ed">Edição de {data_longa(ed.date)} · 6h · {ed.code} · O Araque sai uma vez por dia, '
               f'às 6h. Fora disso, é você e o mercado.</span></p>')
    return f'''<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titulo)}</title>
<meta name="claude:search" content="{esc(SEARCH)}">
<meta name="description" content="Trader de Araque — jornal diário do mercado financeiro. {esc(ed.manchete)}">
<link rel="icon" type="image/jpeg" href="{root}assets/favicon.jpg">
<link rel="stylesheet" href="{root}assets/site.css">
</head>
<body>
<div class="sheet">
{topbar}
{cab}
<nav class="nav" aria-label="Menu do site">{nav}</nav>
{carimbo}
<main>
{corpo}
</main>
<footer class="footer sitefoot">
<p class="disclaimer">{DISCLAIMER}</p>
<p class="sign">Trader de Araque · traderdearaque.com.br · Editores: Felipe Matos e Luiz Otávio</p>
<p class="contato">Fale com o Araque: <a href="mailto:traderdearaque@outlook.com">traderdearaque@outlook.com</a></p>
</footer>
</div>
<script>{{const a=document.querySelector('.nav [aria-current]');if(a){{const n=a.parentElement;n.scrollLeft=a.offsetLeft-(n.clientWidth-a.offsetWidth)/2}}}}</script>
</body>
</html>
'''


BOM_DIA_PADRAO = 'Saiu às 6h, antes do café e depois do Fed. Se o mercado mudar até as 10h, a culpa é dele.'


def bom_dia(ed):
    """Frase do dia escrita pelo jornal em <span class="bomdia"> na Nota do editor; sem ela, a frase padrão."""
    el = ed.soup.select_one('.bomdia')
    if not el:
        return BOM_DIA_PADRAO
    t = re.sub(r'^\s*Bom dia do Araque\s*:?\s*', '', text(el), flags=re.I).strip()
    return t or BOM_DIA_PADRAO


def link_mat(m, root):
    return f'{root}noticias/{m["slug"]}.html'


# ---------------------------------------------------------------- páginas
def capa(ed, mats, nomes, mencoes):
    s = ed.soup
    partes = []
    for sel in ['.datanote', '.ticker', '.tickernote']:
        el = s.select_one(sel)
        if el:
            el = copy.copy(el)
            for b in el.select('.bomdia'):
                b.decompose()
            partes.append(str(el))
    lead = copy.copy(s.select_one('article.lead'))
    h = lead.select_one('.headline')
    h.string = text(h)
    h.wrap(s.new_tag('a', href='noticias/manchete.html', **{'class': 'hlink'}))
    lede = lead.select_one('.lede')
    mais = BeautifulSoup('<p class="leiamais"><a href="noticias/manchete.html">Leia a matéria completa →</a></p>',
                         'html.parser')
    lede.insert_after(mais)
    # "Em 30 segundos" fica na matéria; na capa, só a manchete, o lide e a tirada
    for el in lead.select('.bullets'):
        el.decompose()
    for el in lead.select('p.kicker'):
        if 'segundos' in text(el):
            el.decompose()
    side = s.select_one('aside.side')
    partes.append(f'<section class="front">{lead}{side}</section>')

    trio = copy.copy(s.select_one('.trio'))
    if trio:
        for b in trio.select('.box.sec'):
            b.decompose()
        for r in trio.select('.regua'):
            r.decompose()
        trio.append(BeautifulSoup(
            '<div class="box sec"><h3>Placar do Araque</h3><p>Todo palpite tem régua de conferência, e o '
            'resultado sai no dia seguinte, com acerto, erro e sem desculpa.</p>'
            '<p class="leiamais"><a href="placar.html">Ver o placar →</a></p>'
            '<p class="leiamais"><a href="gatilhos.html">Gatilhos da semana →</a></p></div>', 'html.parser'))
        partes.append(str(trio))

    cards = ''.join(
        f'<article class="card"><p class="kicker">{esc(m["secao"])}</p>'
        f'<h3><a href="{link_mat(m, "")}">{esc(m["titulo"])}</a></h3><p>{esc(m["resumo"])}</p></article>'
        for m in mats)
    partes.append(f'<section class="section"><div class="sec-head"><h2>Nesta edição</h2>'
                  f'<span class="sub">Clique na manchete para ler a matéria</span></div><div class="cards">{cards}</div></section>')

    gats = s.select('.gat')
    if gats:
        itens = ''
        for g in gats:
            hd = copy.copy(g.select_one('.hd'))
            itens += f'<a class="gatlink" href="gatilhos.html">{hd.decode_contents()}</a>'
        partes.append(f'<section class="section"><div class="sec-head"><h2>Gatilhos do Araque</h2>'
                      f'<span class="sub">O viés da semana, com dados e risco do contrário</span></div>'
                      f'<div class="gatlist">{itens}</div></section>')
    canto = s.select_one('footer .joke')
    if canto:
        partes.append(str(canto))
    return '\n'.join(partes)


def materia_html(m, mats, root, ed, manchete=False):
    nodes = ''.join(str(n) for n in m['nodes'])
    extras = ''
    if m.get('extras'):
        extras = ('<aside class="extras"><h2 class="sidehead">Na mesma seção</h2>'
                  + ''.join(str(e) for e in m['extras']) + '</aside>')
    piada = str(m['piada']) if m.get('piada') else ''
    outras = ''.join(f'<li><a href="{root}noticias/{o["slug"]}.html">{esc(o["titulo"])}</a> '
                     f'<span class="small">{esc(o["secao"])}</span></li>' for o in mats if o is not m)
    dl = str(m['dateline']) if m.get('dateline') else ''
    kick = 'Manchete do dia' if manchete else f'Seção {esc(m["sec_no"])} · {esc(m["secao"])}'
    return f'''<article class="artpage">
<p class="kicker">{kick}</p>
{dl}
<h1 class="arth1">{esc(m["titulo"])}</h1>
<div class="artbody">{nodes}</div>
{piada}
</article>
{extras}
<section class="section"><div class="sec-head"><h2>Mais desta edição</h2></div>
<ul class="maislist">{outras}</ul>
<p class="leiamais"><a href="{root}edicao.html">Prefere ler como jornal? Abra a edição completa →</a></p></section>'''


def manchete_mat(ed):
    lead = ed.soup.select_one('article.lead')
    nodes = [el for el in lead.find_all(recursive=False)
             if not has_cls(el, 'headline') and not (el.name == 'p' and has_cls(el, 'kicker') and 'Manchete' in text(el))]
    piada = next((n for n in nodes if has_cls(n, 'joke')), None)
    nodes = [n for n in nodes if n is not piada]
    return {'titulo': ed.manchete, 'dateline': None, 'nodes': nodes, 'secao': 'Manchete', 'sec_no': '',
            'extras': [], 'piada': piada, 'slug': 'manchete', 'resumo': ''}


def pagina_edicao(eds):
    hoje = eds[0]
    pdf = (f'<a class="btn alt" href="edicoes/pdf/{hoje.code}.pdf">Baixar PDF</a>' if hoje.pdf else '')
    linhas = ''.join(
        f'<tr><td>{e.date.strftime("%d/%m/%Y")}<br><span class="small">{DIAS[e.date.weekday()]}</span></td>'
        f'<td>{esc(e.manchete)}</td><td class="n"><a href="edicoes/{e.code}.html">Ler</a>'
        + (f' · <a href="edicoes/pdf/{e.code}.pdf">PDF</a>' if e.pdf else '') + '</td></tr>'
        for e in eds)
    return f'''<section class="hero">
<div><p class="kicker">Edição completa de hoje</p>
<h1 class="arth1">{esc(hoje.manchete)}</h1>
<p>A edição inteira numa página só, do jeito que sai no papel: sem menu, sem cliques, rolando de cima a baixo. Boa para ler com o café ou mandar imprimir.</p>
<p class="btns"><a class="btn" href="edicoes/{hoje.code}.html">Ler como jornal</a>{pdf}</p>
<p class="small">{hoje.code} · {data_longa(hoje.date)}</p></div>
<a class="thumb" href="edicoes/{hoje.code}.html" aria-label="Abrir a edição completa">{seal("")}</a>
</section>
<section class="section"><div class="sec-head"><h2>Edições anteriores</h2><span class="sub">Arquivo do jornal, da mais nova para a mais antiga</span></div>
<table class="tbl"><tr><th>Data</th><th>Manchete</th><th class="n">Abrir</th></tr>{linhas}</table>
<p class="small">O site guarda os PDFs dos últimos meses; as edições mais antigas seguem disponíveis para leitura no navegador.</p></section>'''


def pagina_acoes(ed, nomes, mencoes, gats):
    tks = sorted(mencoes, key=lambda t: (-len(mencoes[t]), t))
    cards = ''
    for t in tks:
        nome = nomes.get(t, '')
        tag = '<span class="lado call">gatilho</span>' if t in gats else ''
        cards += (f'<a class="tcard" href="acoes/{t}.html"><span class="tk">{t}</span>{tag}'
                  f'<span class="nm">{esc(nome)}</span><span class="small">{len(mencoes[t])} menç'
                  f'{"ão" if len(mencoes[t]) == 1 else "ões"} hoje</span></a>')
    return f'''<section class="section first"><div class="sec-head"><h2>Ações</h2><span class="sub">Os papéis que apareceram na edição de hoje. Clique para ver tudo o que o jornal disse sobre cada um.</span></div>
<div class="tgrid">{cards}</div>
<div class="devnote"><b>Próxima etapa do site:</b> cada página de ação ganha a visão de longo prazo, os fatos do trimestre, o gráfico do fechamento com suportes e resistências e a opinião do Araque, vindos do painel Análise Ações (atualização de sexta).</div></section>'''


def pagina_acao(t, ed, nomes, mencoes, gats, mats):
    nome = nomes.get(t, '')
    itens = ''.join(f'<li><span class="dateline">{esc(sec)}</span><br>{esc(f)}</li>' for sec, f in mencoes[t])
    g = ''.join(str(x) for x in gats.get(t, []))
    gsec = (f'<section class="section"><div class="sec-head"><h2>Gatilho da semana</h2></div>{g}</section>' if g else '')
    return f'''<article class="artpage">
<p class="kicker">Ações · {esc(ed.date.strftime("%d/%m/%Y"))}</p>
<h1 class="arth1">{t}{" · " + esc(nome) if nome else ""}</h1>
<section class="section first"><div class="sec-head"><h2>Na edição de hoje</h2><span class="sub">Tudo o que o jornal falou do papel</span></div>
<ul class="mencoes">{itens}</ul></section>
{gsec}
<div class="devnote"><b>Em construção:</b> visão de longo prazo · fatos do trimestre · gráfico com suportes e resistências · tendência após o resultado · posição dos editores.</div>
<p class="leiamais"><a href="../acoes.html">← Todas as ações</a></p>
</article>'''


def pagina_gatilhos(ed):
    sec = next((x for x in ed.soup.select('section.section') if x.select('.gat')), None)
    dic = next((x for x in ed.soup.select('section.section') if 'Dicionário' in text(x.select_one('.sec-head') or x)), None)
    corpo = ''
    if sec:
        sec = copy.copy(sec)
        n = sec.select_one('.sec-no')
        if n:
            n.decompose()
        sec['class'] = sec.get('class', []) + ['first']
        corpo += str(sec)
    if dic:
        dic = copy.copy(dic)
        n = dic.select_one('.sec-no')
        if n:
            n.decompose()
        corpo += str(dic)
    return corpo


def pagina_resultados(ed):
    cal = next((x for x in ed.soup.select('section.section') if 'Calendário' in text(x.select_one('.sec-head') or x)), None)
    corpo = ('<section class="section first"><div class="sec-head"><h2>Resultados</h2><span class="sub">'
             'Temporada de balanços: a leitura antes, a conferência depois</span></div>'
             '<div class="devnote"><b>Em construção:</b> calendário da temporada do 4T26 com a leitura de cada empresa '
             'antes do balanço (do Banco de dados 4T26) e a conferência no pregão seguinte, com o "eu avisei" ou o '
             '"perdeu o bonde".</div></section>')
    if cal:
        cal = copy.copy(cal)
        n = cal.select_one('.sec-no')
        if n:
            n.decompose()
        corpo += str(cal)
    return corpo


def pagina_placar(ed):
    s = ed.soup
    mico = s.select_one('aside.mico.placar')
    reguas = s.select('.box.palpite .regua')
    pal = s.select_one('.box.palpite')
    pal = copy.copy(pal) if pal else None
    if pal:
        for r in pal.select('.regua'):
            r.decompose()
    big = ''
    if mico:
        g = lambda c: re.sub(r'\s+', ' ', mico.select_one('.' + c).get_text(' ')).strip() if mico.select_one('.' + c) else ''
        big = (f'<div class="placarbig"><p class="kicker">Placar do Araque · {esc(g("me"))}</p>'
               f'<p class="pct">{esc(g("mv"))}</p><p class="ult">{esc(g("mp"))}</p>'
               f'<div class="joke"><span class="jh">Tirada do Araque</span><p>{esc(g("mc").strip("“”"))}</p></div></div>')
    regs = ''.join(str(r) for r in reguas)
    return f'''<section class="section first"><div class="sec-head"><h2>Placar do Araque</h2><span class="sub">O jornal confere os próprios palpites, todo dia, em público</span></div>
<div class="placargrid">{big}<div>
<h3 class="art">Como funciona</h3>
<p>Todo palpite sai com uma <b>régua de conferência</b>: a faixa do Ibovespa e o viés do dia. No dia seguinte o jornal confere com o fechamento e anota acerto ou erro. Os gatilhos da semana têm régua própria, com data e preço. Neutro não pontua.</p>
{regs}
</div></div></section>
<section class="section"><div class="sec-head"><h2>Palpite de hoje</h2><span class="sub">Conferido no placar de amanhã</span></div>{pal or ""}</section>'''


def pagina_quem(root=''):
    return f'''<section class="section first quem">
<div class="quemfoto"><img src="assets/caricatura.jpg" alt="Caricatura de Felipe Matos e Luiz Otávio, editores do Trader de Araque" width="420" height="420"></div>
<div>
<p class="kicker">Quem somos</p>
<h1 class="arth1">Dois amigos, um jornal e nenhuma promessa de ficar rico</h1>
<p>O <b>Trader de Araque</b> é um jornal diário do mercado financeiro feito por <b>Felipe Matos</b> e <b>Luiz Otávio</b>, no Rio de Janeiro. Sai cedo, antes do pregão, com o que mexeu na bolsa, o cenário no Brasil e nos Estados Unidos, inflação, política, a agenda do dia e os gatilhos da semana.</p>
<p>A informação é séria: número conferido, fonte citada e dado que não foi achado não entra. A tirada no fim é a parte de boteco, porque mercado sem humor ninguém aguenta.</p>
<div class="joke"><span class="jh">Alerta do jornal</span><p>As melhores coisas da vida são de graça. Este jornal também.</p></div>
<h3 class="art">Como ler o Araque</h3>
<ul>
<li><b>Opinião, não recomendação.</b> Falamos de tendência, níveis do gráfico e cenário. Nunca dizemos "compre" ou "venda".</li>
<li><b>Placar aberto.</b> Todo palpite tem régua e é conferido no dia seguinte, acerte ou erre.</li>
<li><b>Transparência.</b> Quando os editores estão posicionados num ativo comentado, o jornal avisa.</li>
<li><b>Uma edição por dia.</b> Nada aqui é ao vivo; cada página mostra a data e a hora da edição.</li>
</ul>
<h3 class="art">Fale com a gente</h3>
<p>Sugestão, crítica, errata ou só para dizer que o palpite de ontem foi um desastre: <a href="mailto:traderdearaque@outlook.com">traderdearaque@outlook.com</a>. A gente lê tudo, e as melhores reclamações viram tirada.</p>
</div></section>'''


SITE_CSS = r'''
/* ---- site: o que o jornal não tinha ---- */
:root{color-scheme:light}
body{overflow-x:clip}
img{max-width:100%;height:auto}
main{display:block}
.masthead .mico{text-decoration:none;color:inherit}
.masthead a.mico:hover{background:#fff}
.masthead.mini{padding:8px 0 8px;border-bottom:4px double var(--ink)}
.mlink{display:flex;align-items:center;gap:14px;text-decoration:none;color:inherit;justify-content:center}
.mini .medal{width:64px;flex:0 0 64px}
.mini .medal svg{display:block;width:100%;height:auto}
.mini .mtitle{flex:0 1 auto;text-align:left}
.mini .h1{display:block;font-family:'Gotisch','Old English Text MT',var(--serif);font-weight:700;font-size:clamp(34px,6vw,58px);line-height:1.02}
.mini .mkicker::before,.mini .mkicker::after{display:none}
.gat .hd .tk{padding:0;border:0}
.nav{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;background:var(--ink);margin:0 0 0;padding:0 6px;position:sticky;top:0;z-index:5}
.nav::-webkit-scrollbar{display:none}
.nav a{flex:none;color:var(--paper);text-decoration:none;font-family:var(--display);text-transform:uppercase;letter-spacing:.07em;font-size:15px;padding:11px 12px 10px;border-bottom:3px solid transparent}
.nav a:hover{border-bottom-color:var(--gold)}
.nav a[aria-current]{border-bottom-color:var(--red);color:#fff}
.nav a:focus-visible,.btn:focus-visible,a:focus-visible{outline:3px solid var(--gold);outline-offset:2px}
.stamp{font-size:14px;color:var(--ink);font-style:italic;margin:8px 0 0;padding:5px 10px;background:var(--paper2);border-left:4px solid var(--gold)}
.stamp b{color:var(--red);font-family:'Franklin',var(--serif);font-weight:800;letter-spacing:.04em}
.stamp .ed{display:block;font-size:12px;margin-top:2px}
.hlink{text-decoration:none}.hlink:hover .headline{text-decoration:underline;text-decoration-thickness:2px}
.leiamais{margin:4px 0 12px;font-family:'Franklin',var(--serif);font-weight:700;font-size:14px}
.leiamais a{color:var(--red);text-decoration:none}.leiamais a:hover{text-decoration:underline}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:0;border-top:1px solid var(--rule);border-left:1px solid var(--line)}
.card{padding:12px 16px 14px;border-bottom:1px solid var(--line);border-right:1px solid var(--line)}
.card .kicker{font-size:12.5px;margin:0 0 2px}
.card h3{font-family:var(--serif);font-weight:700;font-size:20px;line-height:1.2;margin:0 0 6px}
.card h3 a{text-decoration:none}.card h3 a:hover{text-decoration:underline}
.card p{margin:0;font-size:15px;color:#2c2820}
.gatlist{display:grid;gap:6px}
.gatlink{display:flex;align-items:center;gap:8px;flex-wrap:wrap;border:1px solid var(--rule);background:var(--card);padding:8px 12px;text-decoration:none}
.gatlink:hover{background:#fff}
.gatlink .tk{padding:0;border:0;font-family:var(--display);text-transform:uppercase;letter-spacing:.07em;font-size:19px}
.gatlink .lado,.tcard .lado{font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:#fff;padding:1px 8px;font-weight:700}
.lado.call{background:var(--green)}.lado.put{background:var(--red)}.lado.mix{background:var(--ink)}
.gatlink .ttl{font-weight:700;font-size:14px}
.section.first{margin-top:14px}
.artpage{max-width:760px;margin:18px auto 0}
.arth1{font-family:var(--serif);font-weight:700;font-size:clamp(30px,4.4vw,46px);line-height:1.08;margin:4px 0 14px;letter-spacing:-.01em}
.artbody{font-size:18px}
.artbody p{margin:0 0 14px}
.artbody .lede::first-letter{font-family:var(--display);float:left;font-size:64px;line-height:.82;padding:5px 7px 0 0;color:var(--red)}
.extras{max-width:760px;margin:22px auto 0;border-top:4px double var(--ink);padding-top:8px}
.extras .box{margin:10px 0}
.maislist{columns:2;column-gap:28px;padding-left:18px;margin:4px 0 10px}
.maislist li{break-inside:avoid;margin:0 0 8px}
.maislist a{font-weight:700;text-decoration:none}.maislist a:hover{text-decoration:underline}
.hero{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:28px;align-items:center;margin-top:18px}
.hero .thumb{display:block;max-width:300px;justify-self:center;width:100%}
.hero .thumb svg{width:100%;height:auto;display:block}
.btns{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0 8px}
.btn{display:inline-block;background:var(--ink);color:var(--paper);text-decoration:none;font-family:var(--display);text-transform:uppercase;letter-spacing:.07em;font-size:17px;padding:12px 20px;min-height:44px}
.btn:hover{background:var(--red)}
.btn.alt{background:var(--card);color:var(--ink);border:2px solid var(--ink)}
.btn.alt:hover{background:#fff}
.tgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin:8px 0 16px}
.tcard{display:flex;flex-direction:column;gap:2px;border:1px solid var(--rule);background:var(--card);padding:10px 12px;text-decoration:none;border-top:4px solid var(--ink)}
.tcard:hover{background:#fff;border-top-color:var(--red)}
.tcard .tk{font-family:var(--display);letter-spacing:.06em;font-size:24px;line-height:1}
.tcard .lado{align-self:flex-start}
.tcard .nm{font-size:14px;font-weight:600}
.mencoes{padding-left:18px}.mencoes li{margin:0 0 10px}
.devnote{border:2px dashed var(--gold);background:#fbf3df;padding:9px 13px;font-size:14.5px;margin:14px 0}
.placargrid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.3fr);gap:28px;align-items:start}
.placarbig{border:2px solid var(--ink);outline:1px solid var(--ink);outline-offset:4px;background:var(--card);padding:16px 18px;text-align:center}
.placarbig .pct{font-family:'Franklin',var(--serif);font-weight:800;font-size:84px;line-height:1;color:var(--green);margin:6px 0}
.placarbig .ult{font-style:italic;margin:0 0 6px}
.placarbig .joke{text-align:left}
.quem{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.4fr);gap:30px;align-items:start}
.quemfoto img{display:block;width:100%;border:2px solid var(--ink);outline:1px solid var(--ink);outline-offset:4px}
.quem ul{padding-left:18px}.quem li{margin:0 0 6px}
.sitefoot .disclaimer{font-size:13px}
.contato{text-align:center;margin:6px 0 0;font-size:14px}.contato a{color:var(--red);font-weight:700}
@media (max-width:760px){
  .hero,.placargrid,.quem{grid-template-columns:1fr}
  .hero .thumb{max-width:180px}
  .maislist{columns:1}
  .artbody{font-size:17px}
  .card{border-right:0}
  .nav a{font-size:14px;padding:10px 10px 9px}
  .topbar span:nth-child(3){display:none}
}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}}
@media print{.nav,.stamp,.sitefoot{display:none}}
'''


# ---------------------------------------------------------------- linguagem do viés (alta/baixa, nunca call/put)
TROCAS_VIES = [
    (r'viés do editor para call ou put', 'viés do editor: alta, baixa ou neutro'),
    (r'o viés de call ou put', 'o viés de alta ou de baixa'),
    (r'Para surfar o movimento é preciso estar posicionado antes, sabendo que o prêmio já embute a expectativa\.',
     'O preço já embute parte da expectativa antes do evento.'),
    (r'\b([Vv]iés(?: hoje)?:) call leve\b', r'\1 alta leve'), (r'\b([Vv]iés(?: hoje)?:) put leve\b', r'\1 baixa leve'),
    (r'\b([Vv]iés(?: hoje)?:) call\b', r'\1 alta'), (r'\b([Vv]iés(?: hoje)?:) put\b', r'\1 baixa'),
    (r'\bPut registrado', 'Viés de baixa registrado'), (r'\bCall registrado', 'Viés de alta registrado'),
    (r'\bput registrado', 'viés de baixa registrado'), (r'\bcall registrado', 'viés de alta registrado'),
    (r'\bput leve\b', 'baixa leve'), (r'\bcall leve\b', 'alta leve'),
    (r'\bfavorece o put\b', 'favorece a queda'), (r'\bfavorece o call\b', 'favorece a alta'),
    (r'\bbom para call em ', 'bom para '), (r'\bbom para put em ', 'ruim para '),
    (r'\bO put (em|de|teria)\b', r'O viés de baixa \1'), (r'\bo put (em|de|teria)\b', r'o viés de baixa \1'),
    (r'\bO call (em|de|teria)\b', r'O viés de alta \1'), (r'\bo call (em|de|teria)\b', r'o viés de alta \1'),
    (r'\bviés call\b', 'viés de alta'), (r'\bviés put\b', 'viés de baixa'),
    (r'\bput acerta\b', 'viés de baixa acerta'), (r'\bcall acerta\b', 'viés de alta acerta'),
    (r'\bo call é de preço\b', 'o viés de alta é de preço'), (r'\bo put é de preço\b', 'o viés de baixa é de preço'),
    (r'\bcall ou put\b', 'alta ou baixa'), (r'\bcall e put\b', 'alta e baixa'),
    (r'^put$', 'baixa'), (r'^call$', 'alta'),
]


def traduz_texto(t):
    for a, b in TROCAS_VIES:
        t = re.sub(a, b, t)
    return t


def traduz_html(fragmento):
    """Troca call/put por alta/baixa no texto visível. Ficam como estão as tiradas (bordões 'toma lê call/put')
    e o Dicionário do Araque."""
    sp = BeautifulSoup(fragmento, 'html.parser')
    for node in sp.find_all(string=True):
        if node.parent and node.parent.name in ('script', 'style'):
            continue
        if any(has_cls(a, 'joke') for a in node.parents):
            continue
        sec = node.find_parent('section')
        if sec is not None and sec.select_one('.sec-head h2') and 'Dicionário' in text(sec.select_one('.sec-head h2')):
            continue
        novo = traduz_texto(str(node))
        if novo != str(node):
            node.replace_with(NavigableString(novo))
    return str(sp)


# ---------------------------------------------------------------- dados (Banco de dados 4T26 e Placar)
import json

LP = {'sim': ('Positiva', 'up'), 'parcial': ('Moderada', 'up'), 'observar': ('Em observação', 'fl'),
      'nao': ('Negativa', 'dn')}
PIADA_ACERTO = ['Acertou. Pode comemorar, mas a cerveja é por sua conta.',
                'Na mosca. Até o garçom ficou impressionado.',
                'Acertou e já está se achando o Buffett de Madureira. Calma.',
                'Certinho. Hoje o Araque merece um pastel de queijo.',
                'Acertou. Relógio parado também acerta, mas esse aqui funciona.']
PIADA_ERRO = ['Errou feio, mas errou com convicção.',
              'Erramos. A culpa é do Nasdaq, como sempre.',
              'Errou. Fica registrado, porque aqui não tem borracha.',
              'Passou longe. Pede mais uma que passa.',
              'Errou. Toma lê put na nossa cara, e a gente aceita.']


def carrega_dados(pasta):
    ativos, placar = {'ativos': []}, None
    if pasta and os.path.isdir(pasta):
        f = os.path.join(pasta, 'ativos.json')
        if os.path.exists(f):
            ativos = json.load(open(f, encoding='utf-8'))
        f = os.path.join(pasta, 'placar.json')
        if os.path.exists(f):
            placar = json.load(open(f, encoding='utf-8'))
    return ativos, placar


def num(v, casas=2, sinal=False):
    if v is None:
        return ''
    t = f'{v:+,.{casas}f}' if (sinal and v != 0) else f'{v:,.{casas}f}'
    return t.replace(',', '§').replace('.', ',').replace('§', '.').replace('-', '−')


def cls_var(v):
    return 'up' if v and v > 0 else ('dn' if v and v < 0 else 'fl')


# ---------------------------------------------------------------- Fique ligado
def itens_ligado(ed):
    box = ed.soup.select_one('.ligado')
    if not box:
        return []
    itens = [li.decode_contents() for li in box.select('li')]
    return [i for i in itens if 'nada que mereça alarme' not in i.lower()]


PIADA_SEM_ALERTA = ['Hoje não tem nada para ficar ligado. Pode desligar e pedir mais uma.',
                    'Nenhum alarme hoje. O mercado está quieto como sala de espera de dentista.',
                    'Sem alerta hoje. Fazer nada também é investimento.']


def pagina_ligado(eds):
    hoje = eds[0]
    itens = itens_ligado(hoje)
    if itens:
        corpo = '<div class="ligado big"><span class="lh">⚠ Fique ligado hoje</span><ul>' + ''.join(
            f'<li>{i}</li>' for i in itens) + '</ul></div>'
    else:
        corpo = (f'<div class="joke"><span class="jh">Fique ligado</span><p>'
                 f'{PIADA_SEM_ALERTA[hoje.date.toordinal() % len(PIADA_SEM_ALERTA)]}</p></div>')
    antes = ''
    for e in eds[1:]:
        its = itens_ligado(e)
        if its:
            antes += (f'<div class="ligado old"><span class="lh">{e.date.strftime("%d/%m/%Y")} · '
                      f'<a href="edicoes/{e.code}.html">{e.code}</a></span><ul>'
                      + ''.join(f'<li>{i}</li>' for i in its) + '</ul></div>')
    return (f'<section class="section first"><div class="sec-head"><h2>Fique ligado</h2><span class="sub">'
            f'Só o que passa da régua do jornal: movimento forte, dado fora do esperado, fato relevante grande</span></div>'
            f'{corpo}</section>'
            + (f'<section class="section"><div class="sec-head"><h2>Alertas das últimas edições</h2>'
               f'<span class="sub">Para quem perdeu</span></div>{antes}</section>' if antes else ''))


# ---------------------------------------------------------------- Agenda
def pagina_agenda(ed):
    sec = next((x for x in ed.soup.select('section.section')
                if x.select_one('.sec-head h2') and 'Agenda' in text(x.select_one('.sec-head h2'))), None)
    if not sec:
        return ('<section class="section first"><div class="sec-head"><h2>Agenda</h2></div>'
                '<div class="joke"><span class="jh">Agenda</span><p>Hoje a agenda está mais vazia que pregão de '
                'Quarta-feira de Cinzas.</p></div></section>')
    tabs = ''.join(f'<div class="scroll">{t}</div>' for t in sec.select('table.tbl'))
    olho = next((str(p) for p in sec.select('p.small') if 'olho' in text(p).lower()), '')
    return (f'<section class="section first"><div class="sec-head"><h2>Agenda</h2><span class="sub">'
            f'Só o que mexe com o mercado. Hoje, o que se espera; ontem, o que saiu.</span></div>{tabs}{olho}'
            f'<p class="small">O jornal sai às 6h, antes dos dados do dia. O resultado de hoje aparece amanhã, '
            f'na tabela de ontem.</p></section>')


# ---------------------------------------------------------------- Cripto
def tile(ed, rotulo):
    for t in ed.soup.select('.ticker .tk'):
        l = t.select_one('.l')
        if l and rotulo.lower() in text(l).lower():
            g = lambda c: text(t.select_one('.' + c)) if t.select_one('.' + c) else ''
            dcls = 'up' if t.select_one('.d.up') else ('dn' if t.select_one('.d.dn') else 'fl')
            return {'v': g('v'), 'd': g('d'), 's': g('s'), 'cls': dcls}
    return None


CRIPTO_RE = re.compile(r'(?i)bitcoin|\bbtc\b|cripto|ether|stablecoin|\betf')


def pagina_cripto(eds, mats):
    ed = eds[0]
    q = tile(ed, 'Bitcoin')
    quadro = ''
    if q:
        quadro = (f'<div class="btcbox"><p class="kicker">Bitcoin (BTC)</p><p class="btcv">{esc(q["v"])}</p>'
                  f'<p class="{q["cls"]} btcd">{esc(q["d"])}</p><p class="small">{esc(q["s"])}</p></div>')
    arts = [m for m in mats if 'cripto' in m['secao'].lower()
            and (CRIPTO_RE.search(m['titulo']) or any(CRIPTO_RE.search(text(n)) for n in m['nodes']))]
    corpo_art = ''
    for m in arts:
        corpo_art += (f'<article class="artpage wide">{str(m["dateline"]) if m.get("dateline") else ""}'
                      f'<h2 class="arth2"><a href="noticias/{m["slug"]}.html">{esc(m["titulo"])}</a></h2>'
                      f'<div class="artbody">{"".join(str(n) for n in m["nodes"])}</div></article>')
        if m.get('piada'):
            corpo_art += str(m['piada'])
    alertas = [i for i in itens_ligado(ed) if CRIPTO_RE.search(BeautifulSoup(i, 'html.parser').get_text())]
    al = ('<div class="ligado"><span class="lh">⚠ Fique ligado</span><ul>' + ''.join(f'<li>{i}</li>' for i in alertas)
          + '</ul></div>') if alertas else ''
    hist = ''
    for e in eds:
        t = tile(e, 'Bitcoin')
        if t:
            hist += (f'<tr><td>{e.date.strftime("%d/%m/%Y")}</td><td class="n">{esc(t["v"])}</td>'
                     f'<td class="n {t["cls"]}">{esc(t["d"])}</td><td>{esc(t["s"])}</td></tr>')
    hist = (f'<section class="section"><div class="sec-head"><h2>O BTC nas edições</h2><span class="sub">'
            f'A leitura de cada manhã, edição por edição</span></div><div class="scroll"><table class="tbl">'
            f'<tr><th>Edição</th><th class="n">Preço</th><th class="n">Variação</th><th>Leitura</th></tr>{hist}'
            f'</table></div></section>') if hist else ''
    return (f'<section class="section first"><div class="sec-head"><h2>Cripto</h2><span class="sub">Foco no Bitcoin. '
            f'Outras criptos só aparecem quando tem notícia que importa.</span></div>'
            f'<div class="criptogrid">{quadro}<div>{al}<p class="small">Cripto negocia 24 horas, 7 dias por semana. '
            f'O preço aqui é o da leitura da madrugada, com o horário indicado; até a abertura da B3 ele já pode ser outro.'
            f'</p></div></div>{corpo_art}</section>{hist}')


# ---------------------------------------------------------------- Ações (30 do estudo + citadas no jornal)
def faixa52(a):
    lo, hi, p = a.get('lo'), a.get('hi'), a.get('p')
    if not (lo and hi and p) or hi <= lo:
        return ''
    pos = max(0, min(100, (p - lo) / (hi - lo) * 100))
    return (f'<div class="faixa"><div class="fx-l"><span>Mín. 52 sem.</span><b>R$ {num(lo)}</b></div>'
            f'<div class="fx-bar"><div class="fx-pt" style="left:{pos:.1f}%"></div></div>'
            f'<div class="fx-r"><span>Máx. 52 sem.</span><b>R$ {num(hi)}</b></div></div>'
            f'<p class="small">Hoje a {pos:.0f}% do caminho entre a mínima e a máxima de 52 semanas.</p>')


def pagina_acoes2(ed, dados, nomes, mencoes, gats):
    ats = sorted(dados.get('ativos', []), key=lambda a: a['t'])
    cards = ''
    for a in ats:
        nm = len(mencoes.get(a['t'], []))
        cards += (f'<a class="tcard" href="acoes/{a["t"]}.html"><span class="tk">{a["t"]}</span>'
                  f'<span class="nm">{esc(a["n"])}</span><span class="pr">R$ {num(a["p"])} '
                  f'<i class="{cls_var(a["d"])}">{num(a["d"], 2, True)}%</i></span>'
                  f'<span class="small">12 meses: <i class="{cls_var(a["a12"])}">{num(a["a12"], 1, True)}%</i>'
                  f'{" · no jornal hoje" if nm else ""}</span></a>')
    cobertos = {a['t'] for a in ats}
    outros = sorted(t for t in mencoes if t not in cobertos)
    outros_html = ''.join(f'<a class="tcard mini" href="acoes/{t}.html"><span class="tk">{t}</span>'
                          f'<span class="nm">{esc(nomes.get(t, ""))}</span></a>' for t in outros)
    data = esc(dados.get('precos', ''))
    return (f'<section class="section first"><div class="sec-head"><h2>Ações</h2><span class="sub">As 30 ações '
            f'acompanhadas pelo Araque. Clique para ver números, fatos e a visão de longo prazo.</span></div>'
            f'<div class="tgrid">{cards}</div><p class="small">Preços: {data}. Banco de dados do Araque atualizado em '
            f'{esc(dados.get("atualizado", ""))}.</p></section>'
            + (f'<section class="section"><div class="sec-head"><h2>Também no jornal de hoje</h2><span class="sub">'
               f'O jornal fala de qualquer ação quando tem notícia</span></div><div class="tgrid">{outros_html}</div>'
               f'</section>' if outros else ''))


def pagina_acao2(t, a, ed, nomes, mencoes, gats, dados):
    cab = f'<p class="kicker">Ações · {esc(a["setor"]) if a else ""}</p><h1 class="arth1">{t}' + (
        f' · {esc(a["n"])}' if a else (f' · {esc(nomes[t])}' if t in nomes else '')) + '</h1>'
    corpo = ''
    if a:
        corpo += (f'<div class="quadro"><div><span>Preço</span><b>R$ {num(a["p"])}</b><small>{esc(a["dt"])}</small></div>'
                  f'<div><span>Dia</span><b class="{cls_var(a["d"])}">{num(a["d"], 2, True)}%</b></div>'
                  f'<div><span>No mês</span><b class="{cls_var(a["mes"])}">{num(a["mes"], 2, True)}%</b></div>'
                  f'<div><span>12 meses</span><b class="{cls_var(a["a12"])}">{num(a["a12"], 2, True)}%</b></div></div>'
                  + faixa52(a))
        if a.get('resumo'):
            corpo += f'<p class="lead2">{esc(a["resumo"])}</p>'
        lp = LP.get(a.get('lp'))
        if lp:
            corpo += (f'<div class="box visao"><h3>Visão de longo prazo do Araque <span class="tag">opinião</span></h3>'
                      f'<p class="{lp[1]} vbig">{lp[0]}</p><p class="small">Leitura dos editores sobre a empresa no longo '
                      f'prazo, com base nos fundamentos abaixo. Não é recomendação de compra ou venda.</p></div>')
        if a.get('pos') or a.get('neg'):
            corpo += ('<div class="pn"><div class="box pos"><h3>A favor</h3><ul>' + ''.join(
                f'<li>{esc(x)}</li>' for x in a['pos']) + '</ul></div><div class="box neg"><h3>Contra</h3><ul>' + ''.join(
                f'<li>{esc(x)}</li>' for x in a['neg']) + '</ul></div></div>')
        if a.get('fund'):
            corpo += '<section class="section"><div class="sec-head"><h2>Fundamentos</h2><span class="sub">' + esc(
                'Fundamentus, ' + a.get('fund_dt', '')) + '</span></div><div class="fgrid">'
            for grupo, linhas in a['fund'].items():
                corpo += (f'<table class="tbl"><caption>{esc(grupo)}</caption>' + ''.join(
                    f'<tr><td>{esc(k)}</td><td class="n">{esc(v)}</td></tr>' for k, v in linhas) + '</table>')
            corpo += '</div></section>'
        if a.get('ev'):
            corpo += ('<section class="section"><div class="sec-head"><h2>Fatos recentes</h2></div><ul class="mencoes">'
                      + ''.join(f'<li><span class="dateline">{esc(dt_)}</span><br>{esc(tx)}</li>'
                                for dt_, tx in a['ev'][-8:][::-1]) + '</ul></section>')
        corpo += (f'<p class="leiamais"><a href="../resultados/{t}.html">Resultado do 4T26: fatos e direção esperada →</a></p>')
    if mencoes.get(t):
        corpo += ('<section class="section"><div class="sec-head"><h2>No jornal de hoje</h2></div><ul class="mencoes">'
                  + ''.join(f'<li><span class="dateline">{esc(sec)}</span><br>{esc(f)}</li>' for sec, f in mencoes[t])
                  + '</ul></section>')
    if gats.get(t):
        corpo += ('<section class="section"><div class="sec-head"><h2>Gatilho da semana</h2></div>'
                  + ''.join(str(g) for g in gats[t]) + '</section>')
    if a:
        corpo += (f'<p class="small">Dados do Banco de dados do Araque ({esc(dados.get("atualizado", ""))}); preços: '
                  f'{esc(dados.get("precos", ""))}.</p>')
    return f'<article class="artpage">{cab}{corpo}<p class="leiamais"><a href="../acoes.html">← Todas as ações</a></p></article>'


# ---------------------------------------------------------------- Resultados (calendário confirmado + ranking)
def direcao(pl):
    if pl is None:
        return ('Sem leitura', 'fl')
    return ('Alta', 'up') if pl > 0 else (('Baixa', 'dn') if pl < 0 else ('Neutro', 'fl'))


def ranking(dados):
    ats = [a for a in dados.get('ativos', []) if a.get('bal', {}).get('placar') is not None]
    ats.sort(key=lambda a: (-abs(a['bal']['placar']), -a['bal']['placar'], a['t']))
    return [{'t': a['t'], 'placar': a['bal']['placar']} for a in ats]


def pagina_resultados2(dados, rank, anterior):
    ats = {a['t']: a for a in dados.get('ativos', [])}
    conf = sorted([a for a in ats.values() if a['bal'].get('data_confirmada')],
                  key=lambda a: a['bal']['data_confirmada'])
    if conf:
        cal = '<div class="scroll"><table class="tbl"><tr><th>Data</th><th>Empresa</th><th>Direção esperada</th></tr>' + ''.join(
            f'<tr><td>{esc(a["bal"]["data_confirmada"])}</td><td><a href="resultados/{a["t"]}.html">{a["t"]} · {esc(a["n"])}</a></td>'
            f'<td class="{direcao(a["bal"]["placar"])[1]}">{direcao(a["bal"]["placar"])[0]}</td></tr>' for a in conf) + '</table></div>'
    else:
        cal = ('<div class="joke"><span class="jh">Calendário</span><p>Nenhuma empresa da lista confirmou ainda a data do '
               'balanço do 4T26. Quando confirmar, entra aqui na hora. Até lá, é como esperar o Copom: todo mundo palpita, '
               'ninguém sabe.</p></div>')
    pos_ant = {r['t']: i for i, r in enumerate(anterior or [])}
    pl_ant = {r['t']: r['placar'] for r in (anterior or [])}
    linhas = ''
    for i, r in enumerate(rank):
        a = ats[r['t']]
        dlab, dcls = direcao(r['placar'])
        w = abs(r['placar']) * 10
        barra = (f'<div class="dbar"><div class="dneg">{f"<i style=width:{w*2}%></i>" if r["placar"] < 0 else ""}</div>'
                 f'<div class="dpos">{f"<i style=width:{w*2}%></i>" if r["placar"] > 0 else ""}</div></div>')
        if r['t'] in pos_ant:
            dp = pos_ant[r['t']] - i
            mud = ('▲ ' + str(dp) if dp > 0 else ('▼ ' + str(-dp) if dp < 0 else '='))
            if pl_ant.get(r['t']) != r['placar']:
                mud += f' (placar {num(pl_ant[r["t"]], 0, True)} → {num(r["placar"], 0, True)})'
        else:
            mud = 'estreia'
        linhas += (f'<tr><td class="n">{i + 1}</td><td><a href="resultados/{r["t"]}.html"><b>{r["t"]}</b></a>'
                   f'<br><span class="small">{esc(a["n"])}</span><span class="small rv"><br>revisado em {esc(a["bal"].get("revisado") or "")}</span></td><td class="{dcls}"><b>{dlab}</b></td>'
                   f'<td>{barra}<span class="small">{num(r["placar"], 0, True)} de 5</span></td>'
                   f'<td class="small">{esc(mud)}</td><td class="small">{esc(a["bal"].get("revisado") or "")}</td></tr>')
    tab = (f'<div class="scroll"><table class="tbl rank"><tr><th class="n">#</th><th>Ação</th><th>Direção</th><th>Força</th>'
           f'<th>Mudança</th><th>Revisado em</th></tr>{linhas}</table></div>')
    return (f'<section class="section first"><div class="sec-head"><h2>Resultados</h2><span class="sub">Temporada do '
            f'4T26: a leitura antes do balanço, a conferência depois</span></div>'
            f'<h3 class="art">Calendário de divulgação (só datas confirmadas pela empresa)</h3>{cal}</section>'
            f'<section class="section"><div class="sec-head"><h2>Ranking da direção</h2><span class="sub">Quem está com a '
            f'direção mais definida para o dia seguinte ao balanço</span></div>{tab}'
            f'<p class="small">Como funciona: cada empresa tem um placar de −5 a +5 montado com os fatos do Banco de dados do '
            f'Araque (resultado esperado, preços das matérias-primas, dólar, juros, dívida, notícias). Quanto mais longe do zero, '
            f'mais definida a direção. O ranking muda quando os fatos mudam. É opinião dos editores, não recomendação.</p></section>')


def pagina_resultado2(a, rank):
    b = a['bal']
    dlab, dcls = direcao(b.get('placar'))
    pos = next((i + 1 for i, r in enumerate(rank) if r['t'] == a['t']), None)
    marca = {1: ('✔', 'up', 'positivo'), -1: ('✘', 'dn', 'negativo'), 0: ('•', 'fl', 'neutro')}
    crit = ''.join(f'<li class="{marca.get(c, marca[0])[1]}"><b>{marca.get(c, marca[0])[0]}</b> {esc(tx)}</li>'
                   for c, tx in b.get('criterios', []))
    corpo = (f'<p class="kicker">Resultados · 4T26</p><h1 class="arth1">{a["t"]} · {esc(a["n"])}</h1>'
             f'<div class="box visao"><h3>Direção esperada para o pregão seguinte ao resultado <span class="tag">opinião</span></h3>'
             f'<p class="{dcls} vbig">{dlab} <span class="small">placar {num(b.get("placar"), 0, True)} de 5'
             f'{f" · {pos}º no ranking" if pos else ""}</span></p>'
             f'<p class="small">Revisado em {esc(b.get("revisado") or "")}. Data do balanço: '
             f'{esc(b["data_confirmada"]) if b.get("data_confirmada") else "a empresa ainda não anunciou"}.</p></div>')
    if crit:
        corpo += f'<section class="section"><div class="sec-head"><h2>O que pesa no resultado</h2></div><ul class="crit">{crit}</ul></section>'
    if a.get('pos') or a.get('neg'):
        corpo += ('<div class="pn"><div class="box pos"><h3>Fatos a favor</h3><ul>' + ''.join(
            f'<li>{esc(x)}</li>' for x in a['pos']) + '</ul></div><div class="box neg"><h3>Fatos contra</h3><ul>' + ''.join(
            f'<li>{esc(x)}</li>' for x in a['neg']) + '</ul></div></div>')
    if b.get('olhar'):
        corpo += ('<section class="section"><div class="sec-head"><h2>O que olhar no balanço</h2></div><ul>'
                  + ''.join(f'<li>{esc(x)}</li>' for x in b['olhar']) + '</ul></section>')
    if b.get('reacao'):
        corpo += f'<p><b>Como a ação reagiu no último balanço:</b> {esc(b["reacao"])}</p>'
    if a.get('ev'):
        corpo += ('<section class="section"><div class="sec-head"><h2>Todos os fatos do trimestre</h2><span class="sub">'
                  'Do Banco de dados do Araque, do mais novo para o mais antigo</span></div><ul class="mencoes">'
                  + ''.join(f'<li><span class="dateline">{esc(d_)}</span><br>{esc(tx)}</li>' for d_, tx in a['ev'][::-1])
                  + '</ul></section>')
    corpo += (f'<p class="leiamais"><a href="../acoes/{a["t"]}.html">Página da ação →</a> · '
              f'<a href="../resultados.html">← Ranking completo</a></p>')
    return f'<article class="artpage">{corpo}</article>'


# ---------------------------------------------------------------- Placar completo
TIPO = {'palpite_faixa': ('Palpite', 'Faixa do Ibovespa'), 'palpite_vies': ('Palpite', 'Viés do Ibovespa'),
        'palpite': ('Palpite', 'Palpite do dia'), 'gatilho': ('Gatilho', 'Gatilho da semana'),
        'cripto': ('Cripto', 'Viés do Bitcoin'), 'resultado': ('Resultado', 'Direção pós-balanço')}


def br_data(iso):
    m = re.match(r'(\d{4})-(\d\d)-(\d\d)$', iso or '')
    return f'{m.group(3)}/{m.group(2)}/{m.group(1)}' if m else (iso or '')


def plural(n, s1, s2):
    return f'{n} {s1 if n == 1 else s2}'


def cat_de(item):
    c = item.get('categoria') or item.get('tipo') or ''
    return TIPO.get(c, (c.capitalize() or 'Outro', c))


def pagina_placar2(ed, placar):
    s = ed.soup
    mico = s.select_one('aside.mico.placar')
    g = (lambda c: re.sub(r'\s+', ' ', mico.select_one('.' + c).get_text(' ')).strip()
         if mico and mico.select_one('.' + c) else '')
    if not placar:
        return pagina_placar(ed)
    conf = sorted(placar.get('conferidos', []), key=lambda x: (x.get('conferido_em', ''), x.get('conferir_em', '')))
    ac = sum(1 for x in conf if x.get('resultado') == 'acerto')
    er = sum(1 for x in conf if x.get('resultado') == 'erro')
    pct = round(100 * ac / (ac + er)) if ac + er else 0
    seq, tipo_seq = 0, None
    for x in reversed(conf):
        r = x.get('resultado')
        if tipo_seq is None:
            tipo_seq = r
        if r == tipo_seq:
            seq += 1
        else:
            break
    seq_txt = (f'{seq} acerto{"s" if seq > 1 else ""} seguido{"s" if seq > 1 else ""}' if tipo_seq == 'acerto'
               else (f'{seq} erro{"s" if seq > 1 else ""} seguido{"s" if seq > 1 else ""}' if tipo_seq == 'erro' else '—'))
    cats = {}
    for x in conf:
        c = cat_de(x)[0]
        cats.setdefault(c, [0, 0])
        cats[c][0 if x.get('resultado') == 'acerto' else 1] += 1
    catrows = ''.join(f'<tr><td>{esc(c)}</td><td class="n up">{v[0]}</td><td class="n dn">{v[1]}</td>'
                      f'<td class="n">{round(100 * v[0] / (v[0] + v[1])) if sum(v) else 0}%</td></tr>' for c, v in cats.items())
    topo = (f'<div class="placargrid"><div class="placarbig"><p class="kicker">Placar do Araque · aproveitamento</p>'
            f'<p class="pct {"dn" if pct < 50 else ""}">{pct}%</p><p class="ult">{plural(ac, "acerto", "acertos")} · {plural(er, "erro", "erros")} · '
            f'sequência atual: {esc(seq_txt)}</p>'
            + (f'<div class="joke"><span class="jh">Tirada do Araque</span><p>{esc(g("mc").strip("“”"))}</p></div>' if g('mc') else '')
            + f'</div><div><h3 class="art">Por tipo de opinião</h3><table class="tbl"><tr><th>Tipo</th><th class="n">Acertos</th>'
              f'<th class="n">Erros</th><th class="n">Aproveit.</th></tr>{catrows}</table>'
              f'<p class="small">Só conta o que nasce com régua: preço ou faixa e data de conferência, escritos na edição. '
              f'Neutro não pontua. O placar do mês zera no primeiro pregão de cada mês; o histórico fica guardado.</p></div></div>')
    cards = ''
    for i, x in enumerate(reversed(conf)):
        cat, sub = cat_de(x)
        okk = x.get('resultado') == 'acerto'
        piada = (PIADA_ACERTO if okk else PIADA_ERRO)[i % 5]
        org = x.get('origem', '')
        pg = f', página {x["pagina"]}' if x.get('pagina') else ''
        cards += (f'<div class="pcard {"ok" if okk else "nok"}"><div class="pc-h"><span class="res">{"✔ Acertou" if okk else "✘ Errou"}</span>'
                  f'<span class="cat">{esc(cat)} · {esc(sub)}</span><span class="small">conferido em {esc(br_data(x.get("conferido_em", "")))}</span></div>'
                  f'<p><b>O que o jornal disse:</b> {esc(traduz_texto(x.get("regra", "")))}'
                  f' <span class="small">(<a href="edicoes/{esc(org)}.html">{esc(org)}</a>{esc(pg)})</span></p>'
                  f'<p><b>O que aconteceu:</b> {esc(x.get("numero_real", ""))}</p>'
                  f'<p class="pc-j">{esc(piada)}</p></div>')
    pend = ''.join(f'<div class="pcard open"><div class="pc-h"><span class="res">⏳ Em aberto</span>'
                   f'<span class="cat">{esc(cat_de(x)[0])}{(" · " + esc(x["ativo"])) if x.get("ativo") else ""}</span>'
                   f'<span class="small">confere em {esc(br_data(x.get("conferir_em", "")))}</span></div>'
                   f'<p>{esc(traduz_texto(x.get("regra", "")))} <span class="small">(<a href="edicoes/{esc(x.get("origem", ""))}.html">'
                   f'{esc(x.get("origem", ""))}</a>)</span></p></div>' for x in placar.get('pendentes', []))
    neutros = ''.join(f'<li>{esc(traduz_texto(t))}</li>' for t in placar.get('nao_pontuam', []))
    return (f'<section class="section first"><div class="sec-head"><h2>Placar do Araque</h2><span class="sub">O jornal '
            f'confere os próprios palpites, todo dia, em público. Acerto e erro.</span></div>{topo}</section>'
            f'<section class="section"><div class="sec-head"><h2>Conferidos</h2><span class="sub">Do mais novo para o mais '
            f'antigo</span></div><div class="pcards">{cards}</div></section>'
            + (f'<section class="section"><div class="sec-head"><h2>Em aberto</h2><span class="sub">Esperando a data da '
               f'régua</span></div><div class="pcards">{pend}</div></section>' if pend else '')
            + (f'<section class="section"><div class="sec-head"><h2>Neutros (não pontuam)</h2></div><ul>{neutros}</ul>'
               f'</section>' if neutros else ''))


SITE_CSS2 = r"""
.nav a.alerta{color:#ffd9d9}.nav a.alerta::after{content:"●";color:#ff4d4d;margin-left:5px;font-size:11px;vertical-align:2px}
.ligado.big li{font-size:17px}.ligado.old{background:var(--card);border-left-color:var(--gold)}
.ligado.old .lh{color:var(--ink)}
.scroll{overflow-x:auto}
.criptogrid{display:grid;grid-template-columns:minmax(0,300px) minmax(0,1fr);gap:22px;align-items:start;margin:10px 0 14px}
.btcbox{border:2px solid var(--ink);outline:1px solid var(--ink);outline-offset:4px;background:var(--card);padding:14px 16px;text-align:center}
.btcv{font-family:'Franklin',var(--serif);font-weight:800;font-size:42px;line-height:1.05;margin:4px 0}
.btcd{font-weight:700;margin:0 0 4px}
.artpage.wide{max-width:none;margin-top:10px}
.arth2{font-family:var(--serif);font-weight:700;font-size:26px;line-height:1.15;margin:4px 0 10px}
.arth2 a{text-decoration:none}.arth2 a:hover{text-decoration:underline}
.tcard .pr{font-weight:700;font-size:15px}.tcard i{font-style:normal}
.tcard.mini{border-top-width:2px}
.quadro{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border:1px solid var(--rule);background:var(--card);margin:6px 0 12px}
.quadro>div{padding:8px 12px;border-right:1px solid var(--line);display:flex;flex-direction:column}
.quadro>div:last-child{border-right:0}
.quadro span{font-family:var(--display);letter-spacing:.06em;text-transform:uppercase;font-size:12.5px;color:var(--muted)}
.quadro b{font-size:22px}.quadro small{font-size:12px;color:var(--muted)}
.faixa{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:12px;align-items:center;margin:4px 0 2px}
.faixa span{display:block;font-size:12px;color:var(--muted)}.fx-r{text-align:right}
.fx-bar{height:10px;background:linear-gradient(90deg,#e8c9c4,#f0ead8,#c8dccb);border:1px solid var(--line);position:relative}
.fx-pt{position:absolute;top:-6px;width:4px;height:20px;background:var(--ink);transform:translateX(-2px)}
.lead2{font-size:19px;font-style:italic;margin:12px 0}
.vbig{font-family:var(--display);font-size:30px;letter-spacing:.04em;text-transform:uppercase;margin:4px 0}
.vbig .small{font-family:var(--serif);font-size:14px;letter-spacing:0;text-transform:none;color:var(--muted);margin-left:8px}
.box.visao{border-top:5px solid var(--ink);margin:12px 0}
.pn{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:12px 0}
.box.pos{border-top:5px solid var(--green)}.box.neg{border-top:5px solid var(--red)}
.box ul{margin:4px 0;padding-left:18px}.box li{margin:0 0 5px}
.fgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
.fgrid .tbl{margin:0}
ul.crit{list-style:none;padding:0}ul.crit li{padding:6px 0;border-bottom:1px solid var(--line)}ul.crit li b{display:inline-block;width:22px}
.dbar{display:grid;grid-template-columns:1fr 1fr;width:140px;height:10px;border:1px solid var(--line);background:var(--paper2)}
.dneg{display:flex;justify-content:flex-end;border-right:1px solid var(--ink)}.dpos{display:flex}
.dneg i{display:block;background:var(--red);height:100%}.dpos i{display:block;background:var(--green);height:100%}
.tbl.rank td{vertical-align:middle}
.tbl.rank .rv{display:none}
@media (max-width:640px){.tbl.rank th:nth-child(5),.tbl.rank td:nth-child(5),.tbl.rank th:nth-child(6),.tbl.rank td:nth-child(6){display:none}.tbl.rank .rv{display:inline}}
.pcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.pcard{border:1px solid var(--rule);background:var(--card);padding:10px 14px;border-top:5px solid var(--ink)}
.pcard.ok{border-top-color:var(--green)}.pcard.nok{border-top-color:var(--red)}.pcard.open{border-top-color:var(--gold)}
.pc-h{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;margin-bottom:6px}
.pc-h .res{font-family:var(--display);letter-spacing:.06em;text-transform:uppercase;font-size:17px}
.pcard.ok .res{color:var(--green)}.pcard.nok .res{color:var(--red)}.pcard.open .res{color:var(--gold)}
.pc-h .cat{font-weight:700;font-size:13px}
.pcard p{margin:4px 0;font-size:15px}
.pc-j{font-style:italic;color:var(--red);border-top:1px dashed var(--red);padding-top:5px;margin-top:8px!important}
@media (max-width:760px){
  .criptogrid,.pn{grid-template-columns:1fr}
  .quadro{grid-template-columns:repeat(2,minmax(0,1fr))}
  .quadro>div:nth-child(2){border-right:0}
  .quadro>div:nth-child(-n+2){border-bottom:1px solid var(--line)}
  .dbar{width:90px}
  .btcv{font-size:34px}
}
"""


def gerar(edicoes_dir, out, dados_dir=None, ranking_info=None):
    hdir, pdir = os.path.join(edicoes_dir, 'html'), os.path.join(edicoes_dir, 'pdf')
    eds = [Edicao(os.path.join(hdir, f), pdir) for f in os.listdir(hdir) if re.match(r'Ed_\d\d_\d\d_\d\d_TA\.html$', f)]
    eds.sort(key=lambda e: e.date, reverse=True)
    ed = eds[0]
    if os.path.exists(out):
        shutil.rmtree(out)
    for sub in ['noticias', 'acoes', 'resultados', os.path.join('edicoes', 'pdf')]:
        os.makedirs(os.path.join(out, sub))

    faces, jornal_css = extrai_assets(ed, out)
    open(os.path.join(out, 'assets', 'site.css'), 'w', encoding='utf-8').write(
        faces + '\n' + jornal_css + '\n' + SITE_CSS + '\n' + SITE_CSS2)

    dados, placar = carrega_dados(dados_dir)
    mats = le_materias(ed)
    nomes, mencoes, gats = le_acoes(ed)
    for a in dados.get('ativos', []):
        nomes.setdefault(a['t'], a['n'])
    w = lambda rel, conteudo: open(os.path.join(out, rel), 'w', encoding='utf-8').write(conteudo)

    w('index.html', pagina(ed, '', 'index.html', 'Trader de Araque · jornal diário do mercado financeiro',
                           capa(ed, mats, nomes, mencoes), capa=True))
    man = manchete_mat(ed)
    w('noticias/manchete.html', pagina(ed, '../', '', f'{ed.manchete} · Trader de Araque',
                                       materia_html(man, mats, '../', ed, manchete=True)))
    for m in mats:
        w(f'noticias/{m["slug"]}.html', pagina(ed, '../', '', f'{m["titulo"]} · Trader de Araque',
                                               materia_html(m, mats, '../', ed)))
    w('edicao.html', pagina(ed, '', 'edicao.html', 'Edição completa · Trader de Araque', pagina_edicao(eds)))
    w('fique-ligado.html', pagina(ed, '', 'fique-ligado.html', 'Fique ligado · Trader de Araque', pagina_ligado(eds)))
    w('agenda.html', pagina(ed, '', 'agenda.html', 'Agenda · Trader de Araque', pagina_agenda(ed)))
    w('cripto.html', pagina(ed, '', 'cripto.html', 'Cripto · Trader de Araque', pagina_cripto(eds, mats)))

    cobertos = {a['t']: a for a in dados.get('ativos', [])}
    if cobertos:
        w('acoes.html', pagina(ed, '', 'acoes.html', 'Ações · Trader de Araque', pagina_acoes2(ed, dados, nomes, mencoes, gats)))
    else:
        w('acoes.html', pagina(ed, '', 'acoes.html', 'Ações · Trader de Araque', pagina_acoes(ed, nomes, mencoes, gats)))
    for t in sorted(set(cobertos) | set(mencoes)):
        w(f'acoes/{t}.html', pagina(ed, '../', 'acoes.html', f'{t} · Trader de Araque',
                                    pagina_acao2(t, cobertos.get(t), ed, nomes, mencoes, gats, dados)))

    rank = ranking(dados)
    anterior = []
    if ranking_info:
        # "Mudança" compara com a última vez em que o ranking mudou de verdade (rodada do Banco de dados),
        # não com a geração anterior: o site é refeito pelo jornal (6h) e pelo Banco de dados (seg/qua/sex).
        chave = lambda rr: [(r.get('t'), r.get('placar')) for r in (rr or [])]
        if chave(ranking_info.get('ranking')) == chave(rank):
            anterior = ranking_info.get('anterior', [])
        else:
            anterior = ranking_info.get('ranking', [])
    if cobertos:
        w('resultados.html', pagina(ed, '', 'resultados.html', 'Resultados · Trader de Araque',
                                    pagina_resultados2(dados, rank, anterior)))
        for t, a in cobertos.items():
            w(f'resultados/{t}.html', pagina(ed, '../', 'resultados.html', f'Resultado 4T26 de {t} · Trader de Araque',
                                             pagina_resultado2(a, rank)))
    else:
        w('resultados.html', pagina(ed, '', 'resultados.html', 'Resultados · Trader de Araque', pagina_resultados(ed)))
    w('gatilhos.html', pagina(ed, '', 'gatilhos.html', 'Gatilhos da semana · Trader de Araque', pagina_gatilhos(ed)))
    w('placar.html', pagina(ed, '', 'placar.html', 'Placar do Araque · Trader de Araque', pagina_placar2(ed, placar)))
    w('quem-somos.html', pagina(ed, '', 'quem-somos.html', 'Quem somos · Trader de Araque', pagina_quem()))
    for e in eds:
        shutil.copy(e.path, os.path.join(out, 'edicoes', e.code + '.html'))
        if e.pdf:
            shutil.copy(e.pdf, os.path.join(out, 'edicoes', 'pdf', e.code + '.pdf'))
    w('CNAME', 'traderdearaque.com.br\n')
    print(f'Site gerado a partir de {ed.code}: {len(mats)} matérias, {len(cobertos)} ações acompanhadas, '
          f'{len(mencoes)} citadas, {len(eds)} edições, placar {"ok" if placar else "ausente"}.')
    return {'edicao': ed.code, 'ranking': rank, 'anterior': anterior}


def gerar_no_repo(repo):
    """Modo da tarefa diária: as edições ficam em <repo>/edicoes (HTML) e <repo>/edicoes/pdf.
    Gera o site numa pasta temporária e troca só as páginas geradas; edicoes/, CNAME, README,
    .nojekyll, _ferramentas/ e .git ficam como estão."""
    import tempfile
    tmp = tempfile.mkdtemp()
    src = os.path.join(tmp, 'src')
    os.makedirs(os.path.join(src, 'html'))
    os.makedirs(os.path.join(src, 'pdf'))
    ed_dir = os.path.join(repo, 'edicoes')
    for f in os.listdir(ed_dir):
        if f.endswith('.html'):
            shutil.copy(os.path.join(ed_dir, f), os.path.join(src, 'html', f))
    pdf_dir = os.path.join(ed_dir, 'pdf')
    if os.path.isdir(pdf_dir):
        for f in os.listdir(pdf_dir):
            shutil.copy(os.path.join(pdf_dir, f), os.path.join(src, 'pdf', f))
    out = os.path.join(tmp, 'out')
    dados_dir = os.path.join(repo, '_dados')
    rfile = os.path.join(dados_dir, 'ranking.json')
    rinfo = json.load(open(rfile, encoding='utf-8')) if os.path.exists(rfile) else None
    novo_rank = gerar(src, out, dados_dir, rinfo)
    if os.path.isdir(dados_dir):
        json.dump(novo_rank, open(rfile, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        pf = os.path.join(dados_dir, 'placar.json')
        if os.path.exists(pf):   # versão pública do placar sempre na linguagem alta/baixa
            txt = open(pf, encoding='utf-8').read()
            pl = json.loads(txt)
            def tr(o):
                if isinstance(o, dict):
                    return {k: tr(v) for k, v in o.items()}
                if isinstance(o, list):
                    return [tr(v) for v in o]
                return traduz_texto(o) if isinstance(o, str) else o
            json.dump(tr(pl), open(pf, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    manter = {'edicoes', 'CNAME', 'README.md', '.nojekyll', '_ferramentas', '_dados', '.git'}
    for nome in os.listdir(repo):
        if nome not in manter:
            alvo = os.path.join(repo, nome)
            shutil.rmtree(alvo) if os.path.isdir(alvo) else os.remove(alvo)
    for nome in os.listdir(out):
        if nome not in manter:
            orig = os.path.join(out, nome)
            (shutil.copytree if os.path.isdir(orig) else shutil.copy)(orig, os.path.join(repo, nome))
    shutil.rmtree(tmp)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--edicoes', help='pasta com html/ e pdf/ (gera um site novo em --out)')
    ap.add_argument('--out')
    ap.add_argument('--dados', help='pasta com ativos.json e placar.json (modo --edicoes)')
    ap.add_argument('--repo', help='pasta do repositório traderdearaque.com.br (modo da tarefa diária)')
    a = ap.parse_args()
    if a.repo:
        gerar_no_repo(a.repo)
    else:
        gerar(a.edicoes, a.out, a.dados)


if __name__ == '__main__':
    main()
