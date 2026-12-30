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
    pdf = (f'<a class="btn alt" href="edicoes/pdf/{hoje.code}.pdf" target="_blank" rel="noopener">Baixar PDF</a>' if hoje.pdf else '')
    linhas = ''.join(
        f'<tr><td>{e.date.strftime("%d/%m/%Y")}<br><span class="small">{DIAS[e.date.weekday()]}</span></td>'
        f'<td>{esc(e.manchete)}</td><td class="n"><a href="edicoes/{e.code}.html" target="_blank" rel="noopener">Ler</a>'
        + (f' · <a href="edicoes/pdf/{e.code}.pdf" target="_blank" rel="noopener">PDF</a>' if e.pdf else '') + '</td></tr>'
        for e in eds)
    return f'''<section class="hero">
<div><p class="kicker">Edição completa de hoje</p>
<h1 class="arth1">{esc(hoje.manchete)}</h1>
<p>A edição inteira numa página só, do jeito que sai no papel: sem menu, sem cliques, rolando de cima a baixo. Boa para ler com o café ou mandar imprimir.</p>
<p class="btns"><a class="btn" href="edicoes/{hoje.code}.html" target="_blank" rel="noopener">Ler como jornal</a>{pdf}</p>
<p class="small">{hoje.code} · {data_longa(hoje.date)}</p></div>
<a class="thumb" href="edicoes/{hoje.code}.html" target="_blank" rel="noopener" aria-label="Abrir a edição completa">{seal("")}</a>
</section>
<section class="section"><div class="sec-head"><h2>Edições anteriores</h2><span class="sub">Últimos 30 dias, da mais nova para a mais antiga</span></div>
<table class="tbl"><tr><th>Data</th><th>Manchete</th><th class="n">Abrir</th></tr>{linhas}</table>
<p class="small">O site guarda as edições dos últimos 30 dias, para ler e baixar. Edições com mais de 30 dias saem do site; o Placar guarda o histórico de acertos.</p></section>''' + dicionario(hoje)


def dicionario(ed):
    dic = next((x for x in ed.soup.select('section.section') if 'Dicionário' in text(x.select_one('.sec-head') or x)), None)
    if not dic:
        return ''
    dic = copy.copy(dic)
    n = dic.select_one('.sec-no')
    if n:
        n.decompose()
    return str(dic)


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
        corpo += (f'<p class="leiamais"><a href="../resultados/{t}.html">Resultado do 4T26: fatos e direção esperada →</a>'
                  + (f' · <a href="../{tri_acao("1T27", t)}">1T27: fatos do trimestre →</a>'
                     if EXTRA.get('coleta_1t27') or EXTRA.get('direcao_1t27') else '') + '</p>')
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


TIPOS_PLACAR = ['Direção do Ibovespa', 'Faixa do Ibovespa', 'Gatilhos do dia', 'Gatilhos da semana', 'Direção do Bitcoin',
                'Faixa do Bitcoin', 'Resultados']
SEM_ATIVO = ('Direção do Ibovespa', 'Faixa do Ibovespa', 'Direção do Bitcoin', 'Faixa do Bitcoin')
MESES_CURTO = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez']


def tipo_placar(x):
    t = (x.get('tipo') or '').lower()
    c = (x.get('categoria') or '').lower()
    if t == 'palpite_vies':
        return 'Direção do Ibovespa'
    if t == 'palpite_faixa':
        return 'Faixa do Ibovespa'
    if t == 'gatilho_dia':
        return 'Gatilhos do dia'
    if t in ('gatilho_semana', 'gatilho') or c == 'gatilho':
        return 'Gatilhos da semana'
    if t == 'cripto_faixa':
        return 'Faixa do Bitcoin'
    if t == 'cripto' or c == 'cripto':
        return 'Direção do Bitcoin'
    if t == 'resultado' or c == 'resultado':
        return 'Resultados'
    return 'Direção do Ibovespa' if 'vi' in t else 'Faixa do Ibovespa'


def _conta(itens):
    c = {k: [0, 0] for k in TIPOS_PLACAR}
    for x in itens:
        if x.get('resultado') in ('acerto', 'erro'):
            c[tipo_placar(x)][0 if x['resultado'] == 'acerto' else 1] += 1
    return c


def _pct(a, e):
    return f'{round(100 * a / (a + e))}%' if a + e else '—'


def pagina_placar2(ed, placar):
    s = ed.soup
    mico = s.select_one('aside.mico.placar')
    g = (lambda c: re.sub(r'\s+', ' ', mico.select_one('.' + c).get_text(' ')).strip()
         if mico and mico.select_one('.' + c) else '')
    if not placar:
        return pagina_placar(ed)
    conf = sorted(placar.get('conferidos', []), key=lambda x: (x.get('conferido_em', ''), x.get('conferir_em', '')))
    conf = [x for x in conf if x.get('resultado') in ('acerto', 'erro')]
    mes = placar.get('mes') or ed.date.strftime('%Y-%m')
    nome_mes = MESES[int(mes[5:7]) - 1].capitalize() + ' de ' + mes[:4]
    ac = sum(1 for x in conf if x['resultado'] == 'acerto')
    er = len(conf) - ac
    pct = round(100 * ac / (ac + er)) if ac + er else 0
    cnt = _conta(conf)
    catrows = ''.join(f'<tr><td>{esc(k)}</td><td class="n up">{v[0]}</td><td class="n dn">{v[1]}</td>'
                      f'<td class="n">{_pct(*v)}</td></tr>' for k, v in cnt.items())
    topo = (f'<div class="placargrid"><div class="placarbig"><p class="kicker">Placar de {esc(nome_mes)}</p>'
            f'<p class="pct {"dn" if pct < 50 else ""}">{pct if ac + er else "—"}{"%" if ac + er else ""}</p>'
            f'<p class="ult">{plural(ac, "acerto", "acertos")} · {plural(er, "erro", "erros")} no mês</p>'
            + (f'<div class="joke"><span class="jh">Tirada do Araque</span><p>{esc(g("mc").strip("“”"))}</p></div>' if g('mc') else '')
            + f'</div><div><h3 class="art">Por tipo de opinião</h3><table class="tbl"><tr><th>Tipo</th><th class="n">Acertos</th>'
              f'<th class="n">Erros</th><th class="n">Aproveit.</th></tr>{catrows}</table></div></div>'
              '<div class="box regraspl"><h3>Como o Araque confere</h3><ul>'
              '<li><b>Direção e faixa do Ibovespa:</b> pelo fechamento do dia da edição.</li>'
              '<li><b>Gatilhos do dia:</b> pelo fechamento do mesmo dia, contra o fechamento anterior. O alerta "dia de volatilidade" não pontua.</li>'
              '<li><b>Gatilhos da semana:</b> pelo fechamento do último pregão da semana, contra o preço do dia em que o gatilho saiu pela primeira vez. Conta uma vez só; se o viés virar no meio da semana, o antigo é fechado naquele dia.</li>'
              '<li><b>Faixa do Bitcoin:</b> pela leitura das 5h do dia seguinte. A largura sai da oscilação dos últimos 20 dias, calibrada para acertar perto de 3 em cada 4; faixa é mais fácil de acertar do que direção, por isso conta separado.</li>'
              '<li><b>Direção do Bitcoin:</b> só quando há sinal forte, um palpite aberto por vez, conferido 3 dias depois, às 5h. Sem sinal, o viés é neutro e não pontua. Até 30/12/2026 o jornal dava direção todo dia.</li>'
              '<li><b>Resultados:</b> pela abertura do pregão seguinte à divulgação do balanço, contra o fechamento da véspera.</li>'
              '<li>Neutro não pontua. O placar do mês zera no primeiro pregão de cada mês; o histórico fica na tabela abaixo.</li>'
              '</ul></div>')
    # lista detalhada: últimos 30 dias (mês atual + histórico)
    todos = list(conf)
    hist = placar.get('historico', []) or []
    for h in hist:
        if isinstance(h, dict):
            todos += [x for x in h.get('conferidos', []) if x.get('resultado') in ('acerto', 'erro')]
    limite = (ed.date - dt.timedelta(days=30)).strftime('%Y-%m-%d')
    recentes = sorted([x for x in todos if (x.get('conferido_em') or x.get('conferir_em') or '') >= limite],
                      key=lambda x: (x.get('conferido_em', ''), x.get('conferir_em', '')), reverse=True)
    cards = ''
    for i, x in enumerate(recentes):
        okk = x['resultado'] == 'acerto'
        piada = (PIADA_ACERTO if okk else PIADA_ERRO)[i % 5]
        org = x.get('origem', '')
        pg = f', página {x["pagina"]}' if x.get('pagina') else ''
        atv = f' · {x["ativo"]}' if x.get('ativo') and tipo_placar(x) not in SEM_ATIVO else ''
        cards += (f'<div class="pcard {"ok" if okk else "nok"}"><div class="pc-h"><span class="res">{"✔ Acertou" if okk else "✘ Errou"}</span>'
                  f'<span class="cat">{esc(tipo_placar(x))}{esc(atv)}</span><span class="small">conferido em {esc(br_data(x.get("conferido_em", "")))}</span></div>'
                  f'<p><b>O que o jornal disse:</b> {esc(traduz_texto(x.get("regra", "")))}'
                  f' <span class="small">(<a href="edicoes/{esc(org)}.html">{esc(org)}</a>{esc(pg)})</span></p>'
                  f'<p><b>O que aconteceu:</b> {esc(x.get("numero_real", ""))}</p>'
                  f'<p class="pc-j">{esc(piada)}</p></div>')
    pend = ''.join(f'<div class="pcard open"><div class="pc-h"><span class="res">⏳ Em aberto</span>'
                   f'<span class="cat">{esc(tipo_placar(x))}{(" · " + esc(x["ativo"])) if x.get("ativo") and tipo_placar(x) not in SEM_ATIVO else ""}</span>'
                   f'<span class="small">confere em {esc(br_data(x.get("conferir_em", "")))}</span></div>'
                   f'<p>{esc(traduz_texto(x.get("regra", "")))} <span class="small">(<a href="edicoes/{esc(x.get("origem", ""))}.html">'
                   f'{esc(x.get("origem", ""))}</a>)</span></p></div>'
                   for x in sorted(placar.get('pendentes', []), key=lambda x: x.get('conferir_em', '')))
    # histórico: uma linha por mês + total desde o início
    meses = []
    for h in hist:
        if isinstance(h, dict) and h.get('mes'):
            if h.get('conferidos'):
                c = _conta(h['conferidos'])
            else:
                c = {k: list(h.get('por_tipo', {}).get(k) or (h.get('por_tipo', {}).get('Bitcoin') if k == 'Direção do Bitcoin' else None) or [0, 0]) for k in TIPOS_PLACAR}
            meses.append((h['mes'], c))
    meses.append((mes, cnt))
    meses.sort(key=lambda m: m[0], reverse=True)
    tot = {k: [0, 0] for k in TIPOS_PLACAR}
    for _, c in meses:
        for k in TIPOS_PLACAR:
            tot[k][0] += c[k][0]
            tot[k][1] += c[k][1]
    def linha(rot, c, cls=''):
        a_ = sum(v[0] for v in c.values())
        e_ = sum(v[1] for v in c.values())
        cel = ''.join(f'<td class="n tc">{(str(v[0]) + "/" + str(v[0] + v[1])) if sum(v) else "—"}</td>' for v in c.values())
        return f'<tr{cls}><td>{rot}</td>{cel}<td class="n"><b>{a_}/{a_ + e_}</b></td><td class="n"><b>{_pct(a_, e_)}</b></td></tr>'
    th = ''.join(f'<th class="n tc">{esc(k)}</th>' for k in TIPOS_PLACAR)
    linhas = ''.join(linha(f'{MESES_CURTO[int(m[5:7]) - 1]}/{m[2:4]}', c) for m, c in meses)
    linhas += linha('Desde 15/12/2026', tot, ' class="total"')
    historico = (f'<section class="section"><div class="sec-head"><h2>Histórico</h2><span class="sub">Uma linha por mês: '
                 f'acertos sobre o total conferido</span></div><p class="small somecel">No celular aparece só o total do mês; '
                 f'a divisão por tipo está no computador.</p><div class="tblwrap"><table class="tbl hist"><tr><th>Mês</th>{th}'
                 f'<th class="n">Total</th><th class="n">Aproveit.</th></tr>{linhas}</table></div></section>')
    return (f'<section class="section first"><div class="sec-head"><h2>Placar do Araque</h2><span class="sub">O jornal '
            f'confere os próprios palpites, todo dia, em público. Acerto e erro.</span></div>{topo}</section>'
            + (f'<section class="section"><div class="sec-head"><h2>Em aberto</h2><span class="sub">Esperando a data da '
               f'régua</span></div><div class="pcards">{pend}</div></section>' if pend else '')
            + f'<section class="section"><div class="sec-head"><h2>Conferidos</h2><span class="sub">Últimos 30 dias, do mais novo '
              f'para o mais antigo</span></div><div class="pcards">{cards or "<p>Nada conferido nos últimos 30 dias.</p>"}</div></section>'
            + historico)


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



# ================================================================ versão 2 do site (capa nova, busca, cripto)
NOINDEX = True          # enquanto o site estiver em teste: robots noindex e robots.txt fechado
EXTRA = {}              # precos.json, cripto.json e direcao.json lidos em gerar()
NAV2 = [('index.html', 'Capa'), ('acoes.html', 'Ações'), ('resultados.html', 'Resultados'), ('cripto.html', 'Cripto'),
        ('gatilhos.html', 'Gatilhos'), ('agenda.html', 'Agenda'), ('placar.html', 'Placar'),
        ('edicao.html', 'O jornal'), ('quem-somos.html', 'Quem somos')]
COT_ORDEM = ['Ibovespa', 'Dólar', 'S&P 500', 'Brent', 'Bitcoin', 'Minério']
LUPA_SVG = ('<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><circle cx="10" cy="10" r="6.5" fill="none" '
            'stroke="currentColor" stroke-width="2.4"/><line x1="15" y1="15" x2="21" y2="21" stroke="currentColor" '
            'stroke-width="2.6" stroke-linecap="round"/></svg>')
_GERADO = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3)))
VERSAO = _GERADO.strftime('%Y%m%d%H%M')   # muda a cada geração: o celular não fica preso em arquivo velho guardado


def norm(s):
    s = unicodedata.normalize('NFD', s or '')
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn').lower()


def seta(v):
    return '▲' if v > 0 else ('▼' if v < 0 else '■')


def mcap(v):
    if v >= 1e12:
        return f'US$ {num(v / 1e12, 2)} tri'
    if v >= 1e9:
        return f'US$ {num(v / 1e9, 1)} bi'
    return f'US$ {num(v / 1e6, 0)} mi'


def preco_cr(p):
    if p >= 1000:
        return 'US$ ' + f'{p:,.0f}'.replace(',', '.')
    if p >= 1:
        return 'US$ ' + num(p, 2)
    return 'US$ ' + num(p, 4)


_DADOS_ED = {}


def dados_ed(ed):
    """Dados da edição: edicoes/dados/<código>.json (gravado pelo conferidor) ou extraídos na hora."""
    if ed.code in _DADOS_ED:
        return _DADOS_ED[ed.code]
    f = os.path.join(os.path.dirname(ed.path), 'dados', ed.code + '.json')
    d = None
    if os.path.exists(f):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            d = None
    if d is None:
        try:
            import sys
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from extrai_edicao import extrai
            d = extrai(ed.raw, ed.code)
        except Exception:
            d = {}
    _DADOS_ED[ed.code] = d
    return d


def cotacoes(ed):
    """As 6 cotações fixas: precos.json do dia; sem ele, os quadros da edição."""
    pr = EXTRA.get('precos')
    if pr and pr.get('cotacoes'):
        return [c for c in pr['cotacoes'] if c['k'] in COT_ORDEM]
    itens = []
    for c in dados_ed(ed).get('cotacoes', []):
        k = 'Dólar' if c['k'].lower().startswith('dólar') else c['k']
        if k in COT_ORDEM:
            m = re.search(r'([\d.,]+)%', c.get('var', ''))
            v = float(m.group(1).replace('.', '').replace(',', '.')) if m else 0.0
            if '▼' in c.get('var', '') or '−' in c.get('var', ''):
                v = -v
            dtm = re.search(r'\(([^)]+)\)', c.get('var', ''))
            itens.append({'k': k, 'v': c['v'], 'var': v, 'dt': dtm.group(1) if dtm else ''})
    itens.sort(key=lambda c: COT_ORDEM.index(c['k']))
    return itens


def faixa_cot(ed):
    itens = cotacoes(ed)
    if not itens:
        return ''
    lis = ''.join(f'<li><span class="ck">{esc(c["k"])}</span><b>{esc(c["v"])}</b><i class="{cls_var(c["var"])}">'
                  f'{seta(c["var"])} {num(abs(c["var"]))}%</i><small>{esc(c.get("dt", ""))}</small></li>' for c in itens)
    return f'<div class="cot" role="region" aria-label="Cotações"><ul>{lis}</ul></div>'


JS2 = '''<script>
(function(){
var b=document.querySelector('.menubtn'),n=document.querySelector('.nav');
if(b){b.addEventListener('click',function(){var o=n.classList.toggle('aberto');b.setAttribute('aria-expanded',o?'true':'false')})}
var l=document.querySelector('.lupa'),f=document.getElementById('buscanav');
if(l&&f){l.addEventListener('click',function(){f.hidden=!f.hidden;l.setAttribute('aria-expanded',f.hidden?'false':'true');if(!f.hidden)f.querySelector('input').focus()})}
var a=document.querySelector('.menu [aria-current]');if(a&&window.innerWidth>760){var m=a.parentElement;m.scrollLeft=a.offsetLeft-(m.clientWidth-a.offsetWidth)/2}
var g=document.querySelector('meta[name="araque:gerado"]');
if(g){var t=new Date(g.content),h=(Date.now()-t.getTime())/36e5;
if(h>26){var v=document.getElementById('velho');v.hidden=false;
v.textContent='Atenção: este site não é atualizado desde '+t.toLocaleDateString('pt-BR')+' às '+t.getHours()+'h. Os números podem estar velhos.'}}
})();
</script>'''


def pagina2(ed, root, ativo, titulo, corpo, capa=False):
    corpo = traduz_html(corpo)
    aqui = next((n for h, n in NAV2 if h == ativo), 'Menu')
    menu = ''.join(f'<a href="{root}{h}"{" aria-current=page" if h == ativo else ""}>{esc(n)}</a>' for h, n in NAV2)
    nav = (f'<nav class="nav" aria-label="Menu do site"><button class="menubtn" type="button" aria-expanded="false" '
           f'aria-controls="menu">☰ Menu<span class="aqui">{esc(aqui)}</span></button><div class="menu" id="menu">{menu}</div>'
           f'<button class="lupa" type="button" aria-label="Buscar no site" aria-expanded="false" aria-controls="buscanav">'
           f'{LUPA_SVG}</button></nav>\n'
           f'<form class="buscanav" id="buscanav" action="{root}busca.html" method="get" role="search" hidden><input name="q" '
           f'type="search" placeholder="Buscar ação, notícia ou edição… ex.: PETR4, Copom" aria-label="Buscar no site" '
           f'autocomplete="off"><button type="submit">Buscar</button></form>')
    topbar = ed.soup.select_one('.topbar')
    topbar = str(topbar) if topbar else ''
    if capa:
        mast = copy.copy(ed.soup.select_one('header.masthead'))
        mast.select_one('.medal').clear()
        mast.select_one('.medal').append(BeautifulSoup(seal(root), 'html.parser'))
        for el in mast.select('.mp, .mc, .tagline .alerta, .byline'):
            el.decompose()
        mast.select_one('aside.mico').name = 'a'
        a = mast.select_one('a.mico')
        a['href'] = root + 'placar.html'
        cab = str(mast)
    else:
        cab = (f'<header class="masthead mini"><a class="mlink" href="{root}index.html"><span class="medal">{seal(root)}</span>'
               f'<span class="mtitle"><span class="mkicker"><span>Jornal diário do mercado financeiro</span></span>'
               f'<span class="h1">Trader de Araque</span></span></a></header>')
    carimbo = (f'<p class="stamp"><b>Bom dia do Araque:</b> {esc(bom_dia(ed))}'
               f'<span class="ed">Edição de {data_longa(ed.date)} · 6h · {ed.code}</span></p>') if capa else ''
    robots = '<meta name="robots" content="noindex,nofollow">\n' if NOINDEX else ''
    g = _GERADO
    return f'''<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(titulo)}</title>
{robots}<meta name="claude:search" content="{esc(SEARCH)}">
<meta name="description" content="Trader de Araque — jornal diário do mercado financeiro. {esc(ed.manchete)}">
<meta name="araque:gerado" content="{g.strftime('%Y-%m-%dT%H:%M')}-03:00">
<link rel="icon" type="image/jpeg" href="{root}assets/favicon.jpg">
<link rel="stylesheet" href="{root}assets/site.css?v={VERSAO}">
</head>
<body>
<div class="sheet">
<div id="velho" class="velho" hidden></div>
{topbar}
{cab}
{nav}
{faixa_cot(ed)}
{carimbo}
<main>
{corpo}
</main>
<footer class="footer sitefoot">
<p class="disclaimer">{DISCLAIMER}</p>
<p class="contato"><a href="{root}como-confere.html">Como o Araque confere</a> · Fale com o Araque: <a href="mailto:traderdearaque@outlook.com">traderdearaque@outlook.com</a></p>
<p class="sign">Trader de Araque · traderdearaque.com.br · Editores: Felipe Matos e Luiz Otávio</p>
<p class="small gerado">Página gerada em {g.strftime('%d/%m/%Y')} às {g.hour}h{g.minute:02d} (horário de Brasília).</p>
</footer>
</div>
{JS2}
</body>
</html>
'''


# ---------------------------------------------------------------- capa nova
def ligados(ed):
    """Itens do Fique ligado: (título curto, texto completo do item)."""
    out = []
    for li in ed.soup.select('.ligado li'):
        b = li.find(['b', 'strong'])
        curto = text(b).rstrip(':').strip() if b else ''
        if not curto:
            curto = text(li).split(':')[0].strip()
        out.append((curto, li))
    return out


def slug_ligado(curto):
    return 'fique-ligado-' + slugify(curto)


def curta(s, n=120):
    s = (s or '').strip()
    if len(s) <= n:
        return s
    return s[:n].rsplit(' ', 1)[0].rstrip(' ,;:.') + '…'


_BR = re.compile(r'(?i)\bbrasil|ibovespa|\bb3\b|\bbc\b|copom|ipca|congresso|lula|haddad|orçamento|recesso|fgts|petrobras|'
                 r'selic|\bdi\b|senado|câmara|real\b|tesouro nacional|stf')
_MUNDO = re.compile(r'(?i)\beua\b|nova york|\bfed\b|s&p|nasdaq|china|japão|europa|londres|irã|ormuz|brent|trump|nvidia|'
                    r'lutnick|treasury|payroll|wall street|xi\b')
_MERC = re.compile(r'(?i)ibovespa|bolsa|ações|dólar|pregão|petróleo|índice|juros futuros|opções|vencimento')


def etiquetas(m):
    sec = norm(m['secao'])
    tit = m['titulo']
    corpo = ' '.join(text(n) for n in m['nodes'][:2])
    tags = []
    if 'agenda' in sec:
        return 'Mercado'
    if 'cripto' in sec:
        tags.append('Cripto')
    if 'brasil' in sec or _BR.search(tit):
        tags.append('Brasil')
    if 'cripto' in sec or 'bolsa' in sec or _MERC.search(tit):
        tags.append('Mercado')
    if 'estados unidos' in sec or _MUNDO.search(tit) or ('commodities' in norm(tit) and _MUNDO.search(corpo)) \
            or ('bolsa' in sec and _MUNDO.search(tit)):
        tags.append('Mundo')
    if not tags:
        tags.append('Brasil' if _BR.search(corpo) else 'Mundo')
    vistos = []
    for t in ['Cripto', 'Brasil', 'Mercado', 'Mundo']:
        if t in tags and t not in vistos:
            vistos.append(t)
    return ' · '.join(vistos)


def capa2(ed, mats, placar):
    lig = ligados(ed)
    if lig:
        alerta = ('<div class="alerta curto" role="note"><span class="ah">⚠ Fique ligado</span><ul>'
                  + ''.join(f'<li><a href="noticias/{slug_ligado(c)}.html">{esc(c)}</a></li>' for c, _ in lig)
                  + '</ul></div>')
    else:
        alerta = ('<div class="alerta curto" role="note"><span class="ah">Fique ligado</span><ul><li>'
                  'Hoje nada que mereça alarme. Hoje é ficar quietinho.</li></ul></div>')
    lf = dados_ed(ed).get('linha_fina') or ''
    man = (f'<div class="cman"><article class="man"><p class="kicker">Manchete do dia</p><h1 class="manh">'
           f'<a href="noticias/manchete.html">{esc(ed.manchete)}</a></h1>'
           + (f'<p class="mlf">{esc(lf)}</p>' if lf else '')
           + '<p class="leiamais"><a href="noticias/manchete.html">Leia a matéria →</a></p></article></div>')
    dest = [m for m in mats if 'agenda' not in norm(m['secao'])][:3]
    lado = ''.join(f'<article class="dest"><p class="kicker">{esc(etiquetas(m))}</p><h2><a href="noticias/{m["slug"]}.html">'
                   f'{esc(m["titulo"])}</a></h2><p>{esc(curta(m.get("resumo") or "", 120))}</p></article>' for m in dest)
    resto = [m for m in mats if m not in dest]
    grade = ''.join(f'<li><span class="etq">{esc(etiquetas(m))}</span><a href="noticias/{m["slug"]}.html">{esc(m["titulo"])}</a></li>'
                    for m in resto)
    return (f'{alerta}<section class="capa3">{man}<aside class="clado">{lado}</aside></section>'
            f'<section class="section mais"><div class="sec-head"><h2>Mais notícias</h2></div><ul class="grade">{grade}</ul>'
            f'<p class="leiamais"><a href="edicao.html">Ler o jornal inteiro →</a></p></section>')


def pagina_ligado(curto, li, ed, mats):
    t = text(li)
    t = t[len(curto):].lstrip(' :') if t.startswith(curto) else t.split(':', 1)[-1].strip()
    partes = re.split(r'\s*O que observar\s*:\s*', t, maxsplit=1)
    p0 = partes[0].strip()
    corpo = f'<p>{esc(p0[:1].upper() + p0[1:])}</p>'
    if len(partes) > 1 and partes[1].strip():
        o = partes[1].strip()
        corpo += f'<div class="box"><h3>O que observar</h3><p>{esc(o[:1].upper() + o[1:])}</p></div>'
    outras = (f'<li><a href="manchete.html">{esc(ed.manchete)}</a> <span class="small">Manchete</span></li>'
              + ''.join(f'<li><a href="{m["slug"]}.html">{esc(m["titulo"])}</a> <span class="small">{esc(m["secao"])}</span></li>'
                        for m in mats))
    return (f'<article class="artpage"><p class="kicker">⚠ Fique ligado · {data_longa(ed.date)}</p><h1 class="arth1">{esc(curto)}</h1>'
            f'<div class="artbody">{corpo}</div></article><section class="section"><div class="sec-head"><h2>Mais desta edição</h2>'
            f'</div><ul class="maislist">{outras}</ul><p class="leiamais"><a href="../index.html">← Voltar para a capa</a></p></section>')


# ---------------------------------------------------------------- busca
def indice_busca(eds, mats, dados, direcao):
    """Índice da busca. Cada item: t título, u link, k tipo, d data, x resumo, h texto do título (normalizado),
    n texto completo (normalizado), o ordem (data AAAAMMDD, para mostrar os mais novos primeiro)."""
    L = []
    def add(t, u, k, dd, x, titulo, corpo, ordem):
        L.append({'t': t, 'u': u, 'k': k, 'd': dd, 'x': x, 'h': norm(titulo), 'n': norm(titulo + ' ' + corpo), 'o': ordem})
    for i, e in enumerate(eds):
        d = e.date.strftime('%d/%m/%Y')
        o = int(e.date.strftime('%Y%m%d'))
        hoje = i == 0
        ms = mats if hoje else le_materias(e)
        lf = dados_ed(e).get('linha_fina') or ''
        # manchete: só o título e a linha fina (a página da manchete repete a capa inteira)
        add(e.manchete, 'noticias/manchete.html' if hoje else f'edicoes/{e.code}.html', 'Notícia', d, lf,
            e.manchete, lf, o)
        for m in ms:
            corpo = ' '.join(text(n) for n in m['nodes'])
            add(m['titulo'], f'noticias/{m["slug"]}.html' if hoje else f'edicoes/{e.code}.html', 'Notícia', d,
                m.get('resumo') or '', m['titulo'], corpo, o)
        for c, li in ligados(e):
            add(c, f'noticias/{slug_ligado(c)}.html' if hoje else f'edicoes/{e.code}.html', 'Fique ligado', d, '',
                c, text(li), o)
        add(f'Edição de {d}: {e.manchete}', f'edicoes/{e.code}.html', 'Edição', d, '', e.manchete + ' ' + d, '', o - 1)
    for a in dados.get('ativos', []):
        x = f'{a.get("resumo", "")} {a.get("setor", "")}'.strip()
        add(f'{a["t"]} · {a["n"]}', f'acoes/{a["t"]}.html', 'Ação', '', x, f'{a["t"]} {a["n"]}', x, 0)
    if direcao:
        for a in direcao.get('ativos', []):
            mot = a.get('motivo') or a.get('resumo') or ''
            add(f'Resultado 4T26 · {a["ticker"]} · {a.get("empresa", "")}', f'resultados/{a["ticker"]}.html', 'Resultado', '',
                mot, f'{a["ticker"]} {a.get("empresa", "")}', mot, 0)
    for a in (EXTRA.get('coleta_1t27') or {}).get('ativos', []):
        corpo = ' '.join(a['vem'] + a['pos'] + a['neg'] + [x for _, x in a['ev']])
        add(f'Resultado 1T27 · {a["t"]} · {a["n"]}', tri_acao('1T27', a['t']), 'Resultado', '', corpo[:200],
            f'{a["t"]} {a["n"]}', corpo, 0)
    return 'window.BUSCA=' + json.dumps(L, ensure_ascii=False, separators=(',', ':')) + ';'


BUSCA_JS = ('<script>(function(){function n(s){return s.normalize("NFD").replace(/[\\u0300-\\u036f]/g,"").toLowerCase()}'
            'function esc(s){return s.replace(/[.*+?^${}()|[\\]\\\\]/g,"\\\\$&")}'
            'var q=document.getElementById("q"),r=document.getElementById("res"),inf=document.getElementById("rinfo");'
            'var PESO={"Notícia":0,"Fique ligado":0,"Ação":1,"Resultado":2,"Edição":3};'
            'function e(s){var d=document.createElement("div");d.textContent=s;return d.innerHTML}function go(){var t=n(q.value.trim());'
            'r.innerHTML="";if(!t){inf.textContent="";return}var ps=t.split(/\\s+/).map(function(p){return new RegExp("(^|[^a-z0-9])"+esc(p))});'
            'var a=(window.BUSCA||[]).filter(function(i){return ps.every(function(p){return p.test(i.n)})});'
            'a.forEach(function(i){i.s=(ps.every(function(p){return p.test(i.h||\"\")})?0:1)});'
            'a.sort(function(x,y){return (PESO[x.k]-PESO[y.k])||(x.s-y.s)||(y.o-x.o)});'
            'inf.textContent=a.length?(a.length+" resultado"+(a.length>1?"s":"")):"Nada encontrado. Tente outra palavra.";'
            'a.slice(0,60).forEach(function(i){var li=document.createElement("li");'
            'li.innerHTML="<span class=k>"+e(i.k)+(i.d?" · "+e(i.d):"")+"</span><a href=\\""+i.u+"\\">"+e(i.t)+"</a>"+(i.x?"<p>"'
            '+e(i.x.slice(0,160))+"</p>":"");r.appendChild(li)})}var p=new URLSearchParams(location.search).get("q");'
            'if(p){q.value=p;go()}q.addEventListener("input",go)})();</script>')


def pagina_busca():
    return ('<section class="section first"><div class="sec-head"><h2>Buscar</h2><span class="sub">Ações, notícias de hoje, '
            'resultados e todas as edições do jornal</span></div><form action="busca.html" class="busca grande" method="get" '
            'role="search"><label for="q">O que você procura?</label><div><input autocomplete="off" id="q" name="q" '
            'placeholder="ex.: PETR4, Copom, inflação" type="search"/><button type="submit">Buscar</button></div></form>'
            '<p aria-live="polite" class="small" id="rinfo"></p><ul class="resbusca" id="res"></ul></section>'
            f'<script src="assets/busca.js?v={VERSAO}"></script>' + BUSCA_JS)


# ---------------------------------------------------------------- cripto
def termometro(v, rotulo):
    ang = round(-90 + max(0, min(100, v)) * 1.8)
    return (f'<svg aria-label="Índice de medo e ganância: {v} de 100, {esc(rotulo)}" role="img" viewBox="0 0 200 120">'
            '<path d="M20 100 A80 80 0 0 1 180 100" fill="none" stroke="#e4ddcc" stroke-width="18"></path>'
            '<path d="M20 100 A80 80 0 0 1 52 36" fill="none" stroke="#b3261e" stroke-width="18"></path>'
            '<path d="M52 36 A80 80 0 0 1 100 20" fill="none" stroke="#e07a4f" stroke-width="18"></path>'
            '<path d="M100 20 A80 80 0 0 1 148 36" fill="none" stroke="#c9b458" stroke-width="18"></path>'
            '<path d="M148 36 A80 80 0 0 1 180 100" fill="none" stroke="#1e7a3c" stroke-width="18"></path>'
            f'<line stroke="#17140f" stroke-linecap="round" stroke-width="5" transform="rotate({ang} 100 100)" x1="100" x2="100" '
            'y1="100" y2="34"></line><circle cx="100" cy="100" fill="#17140f" r="8"></circle></svg>')


def pagina_cripto2(eds, mats):
    ed = eds[0]
    cr = EXTRA.get('cripto') or {}
    cj = dados_ed(ed).get('cripto') or {}
    top = [x for x in cr.get('top10', []) if not x.get('stable')][:10]
    btc = next((x for x in top if x['s'] == 'BTC'), None)
    # quadro do Bitcoin: preço do dia (cripto.json) + leitura do jornal das 6h
    linhas = ''.join(f'<tr><td>{esc(a)}</td><td class="n">{esc(b)}</td></tr>' for a, b in (cj.get('quadro') or [])[1:])
    tabela = f'<table class="tbl mini"><caption>Leitura do jornal (6h)</caption>{linhas}</table>' if linhas else ''
    if btc:
        grande = (f'<div class="btcgrande"><p class="kicker">Bitcoin (BTC)</p><p class="btcv">{preco_cr(btc["p"])}</p>'
                  f'<p class="btcd"><span class="{cls_var(btc["d24"])}">{seta(btc["d24"])} {num(abs(btc["d24"]))}% em 24h</span>'
                  + (f' · <span class="{cls_var(btc["d7"])}">{seta(btc["d7"])} {num(abs(btc["d7"]))}% em 7 dias</span>'
                     if btc.get('d7') is not None else '')
                  + f'</p><p class="small">Valor de mercado {mcap(btc["mc"])} · {esc(cr.get("fonte_precos", ""))}</p>{tabela}</div>')
    else:
        q = tile(ed, 'Bitcoin')
        grande = (f'<div class="btcgrande"><p class="kicker">Bitcoin (BTC)</p><p class="btcv">{esc(q["v"]) if q else ""}</p>'
                  f'{tabela}</div>')
    fg = cr.get('medo_ganancia')
    fng = ''
    if fg:
        serie = ' · '.join(str(x) for x in fg.get('serie', []))
        fng = (f'<div class="fngbox"><p class="kicker">Termômetro do medo e da ganância</p><div class="fng">'
               f'{termometro(fg["valor"], fg["rotulo"])}<p class="fngv"><b>{fg["valor"]}</b> de 100 · {esc(fg["rotulo"])}</p></div>'
               f'<p class="small">0 = medo extremo, 100 = ganância extrema.'
               + (f' Últimos {len(fg.get("serie", []))} dias: {serie}.' if serie else '')
               + f' Fonte: {esc(cr.get("fonte_medo", ""))}, {esc(fg.get("data", ""))}.</p></div>')
    blocos = grande + fng
    tend = ''
    if cj.get('leitura') or cj.get('vies'):
        tend = ('<div class="box tend"><h3>Tendência e viés do Araque <span class="tag">opinião</span></h3>'
                + (f'<p>{esc(cj["leitura"])}</p>' if cj.get('leitura') else '')
                + (f'<p class="vies">{esc(cj["vies"])}</p>' if cj.get('vies') else '') + '</div>')
    halv = ''
    if cr.get('halving'):
        halv = (f'<div class="box halv"><h3>Próximo halving <span class="tag">estimativa</span></h3><p>{esc(cr["halving"]["texto"])}'
                '</p><p class="small">No halving, a recompensa de quem minera cai pela metade e entra menos bitcoin novo no '
                'mercado.</p></div>')
    tiles = ''
    for i, x in enumerate(top, 1):
        tiles += (f'<div class="ctile"><span class="cr">{i}º</span><b>{esc(x["s"])}</b><span class="cn">{esc(x["n"])}</span>'
                  f'<span class="cp">{preco_cr(x["p"])}</span><i class="{cls_var(x["d24"])}">{seta(x["d24"])} '
                  f'{num(abs(x["d24"]))}%</i><span class="cm">{mcap(x["mc"])}</span></div>')
    top_html = (f'<section class="section"><div class="sec-head"><h2>As 10 maiores</h2><span class="sub">Por valor de mercado · '
                f'{esc(cr.get("fonte_precos", ""))}</span></div><div class="ctiles">{tiles}</div>'
                f'<p class="small">{esc(cr.get("regra_top10", ""))} Lista informativa: o Araque não indica moeda.</p></section>') if tiles else ''
    arts = [m for m in mats if 'cripto' in m['secao'].lower()
            and (CRIPTO_RE.search(m['titulo']) or any(CRIPTO_RE.search(text(n)) for n in m['nodes']))]
    piada = next((m['piada'] for m in arts if m.get('piada')), None)
    corpo = ''
    if cr.get('analise'):
        # texto próprio do Araque (tarefa Site diário): foco no bitcoin, outras moedas só se forem relevantes
        for a in cr['analise']:
            corpo += (f'<article class="artpage wide"><h3 class="art">{esc(a["titulo"])}</h3><div class="artbody">'
                      + ''.join(f'<p>{esc(p)}</p>' for p in a['texto']) + '</div></article>')
        fb = cr.get('fora_btc')
        if fb:
            corpo += f'<div class="box"><h3>{esc(fb["titulo"])}</h3><p>{esc(fb["texto"])}</p></div>'
        if cr.get('observar'):
            corpo += ('<div class="box"><h3>O que observar</h3><ul>'
                      + ''.join(f'<li>{esc(o)}</li>' for o in cr['observar']) + '</ul></div>')
        if piada:
            corpo += str(piada)
        if cr.get('fontes'):
            corpo += f'<p class="small">Fontes consultadas: {esc(cr["fontes"])}</p>'
    else:
        for m in arts:
            nos = [n for n in m['nodes'] if not (n.name == 'table' or has_cls(n, 'vies') or text(n).startswith('Leitura gráfica'))]
            corpo += (f'<article class="artpage wide"><h2 class="arth2"><a href="noticias/{m["slug"]}.html">{esc(m["titulo"])}</a></h2>'
                      f'<div class="artbody">{"".join(str(n) for n in nos)}</div></article>')
            if m.get('piada'):
                corpo += str(m['piada'])
    return (f'<section class="section first"><div class="sec-head"><h2>Cripto</h2><span class="sub">Foco no Bitcoin, com o '
            f'humor do mercado e as 10 maiores</span></div><div class="cgrid">{blocos}</div>{tend}{halv}</section>'
            f'<section class="section"><div class="sec-head"><h2>Análise do Araque</h2><span class="sub">O que mexeu com o '
            f'bitcoin, escrito pelo Araque</span></div>{corpo}<p class="small">Cripto negocia 24 horas, 7 dias por semana: '
            f'cada número mostra a hora da leitura.</p></section>{top_html}')


def chave_gat(g):
    return norm(re.sub(r'[^\w]+', ' ', g.get('tema', ''))).strip()


def historico_gatilhos(eds):
    """Para cada tema da edição de hoje: desde quando aparece e se o texto mudou em relação à edição anterior."""
    hoje = dados_ed(eds[0]).get('gatilhos', [])
    ant = dados_ed(eds[1]).get('gatilhos', []) if len(eds) > 1 else []
    ant_k = {chave_gat(g): g for g in ant}
    situ = []
    for g in hoje:
        k = chave_gat(g)
        desde = eds[0].date
        for e in eds[1:]:
            if any(chave_gat(x) == k for x in dados_ed(e).get('gatilhos', [])):
                desde = e.date
            else:
                break
        if k not in ant_k:
            s = ('NOVO', 'novo')
        elif norm(' '.join(g.get('vies', [])) + g.get('titulo', '')) != norm(' '.join(ant_k[k].get('vies', [])) + ant_k[k].get('titulo', '')):
            s = (f'ATUALIZADO HOJE · desde {desde.strftime("%d/%m")}', 'atu')
        else:
            s = (f'MANTIDO desde {desde.strftime("%d/%m")}', 'man')
        situ.append((g, s, desde))
    saiu = [g for k, g in ant_k.items() if k not in {chave_gat(x) for x in hoje}]
    return situ, saiu


BOTECO_SEM_GATILHO = [
    'Hoje o mercado está sem compromisso marcado. Fazer nada também é investimento.',
    'Nenhum evento com hora marcada hoje. Dia de olhar o preço, tomar um café e não inventar moda.',
    'Agenda vazia: hoje quem mexe no preço é o humor do mercado. Minha paz não tem preço.',
    'Sem gatilho hoje. Quem quiser emoção que vá ao jogo; aqui é dia de ficar quietinho.',
    'Hoje não tem dado, decisão nem vencimento. O mercado vai ter que se virar sozinho.',
    'Calendário em branco. Se alguém te disser que hoje é dia de oportunidade única, desconfie.',
    'Nada marcado para hoje. O Araque recomenda o de sempre: paciência e um pastel.',
]
_DM = re.compile(r'\b(\d{1,2})/(\d{1,2})\b')


def data_evento(card, g, ed):
    """Data do evento do cartão: atributo data-evento (AAAA-MM-DD) do jornal; sem ele, a 1ª data DD/MM do título."""
    v = card.get('data-evento') if card is not None else None
    if v:
        try:
            return dt.date.fromisoformat(v[:10])
        except ValueError:
            pass
    t = g.get('titulo', '')
    m = _DM.search(t)
    if m:
        d, mm = int(m.group(1)), int(m.group(2))
        ano = ed.date.year + (1 if mm < ed.date.month - 6 else 0)
        try:
            return dt.date(ano, mm, d)
        except ValueError:
            pass
    if re.search(r'(?i)\bhoje\b', t):
        return ed.date.date() if hasattr(ed.date, 'date') else ed.date
    return None


def pagina_gatilhos2(eds):
    ed = eds[0]
    hoje = ed.date.date() if hasattr(ed.date, 'date') else ed.date
    situ, saiu = historico_gatilhos(eds)
    sec = next((x for x in ed.soup.select('section.section') if x.select('.gat')), None)
    if not sec:
        return pagina_gatilhos(ed)
    sec = copy.copy(sec)
    cards = sec.select('.gat')
    do_dia, da_semana, fora = [], [], []
    for card, (g, sit, desde) in zip(cards, situ):
        card.extract()
        hd = card.select_one('.hd')
        if hd and sit[1] == 'novo':
            hd.insert(0, BeautifulSoup('<span class="gnovo">Novo</span>', 'html.parser'))
        elif sit[1] != 'novo':
            card.append(BeautifulSoup(f'<p class="gdesde">No radar desde {desde.strftime("%d/%m")}</p>', 'html.parser'))
        lados = card.select('.hd .lado')
        neutro = bool(lados) and all('neutr' in norm(text(x)) for x in lados)
        quando = data_evento(card, g, ed)
        if quando == hoje:
            if neutro:
                for x in lados:
                    x.string = 'Atenção: dia de volatilidade'
                    x['class'] = ['lado', 'vol']
            do_dia.append(card)
        elif quando is not None and quando < hoje:
            fora.append((g, 'evento já passou'))
        elif neutro:
            fora.append((g, 'sem direção clara; fica na Agenda'))
        else:
            da_semana.append((quando or dt.date.max, card))
    da_semana.sort(key=lambda x: x[0])
    head = sec.select_one('.sec-head')
    sub = head.select_one('.sub') if head else None
    if sub:
        sub.string = 'O que pode fazer o preço subir ou cair, com o viés do editor: alta ou baixa'
    regras = sec.select_one('.regras')
    pe = sec.select_one('p.small')
    for el in (regras, pe):
        if el:
            el.extract()
    for el in list(sec.children):
        if getattr(el, 'name', None) and el is not head:
            el.extract()
    dia = ''.join(str(c) for c in do_dia) or (
        f'<div class="boteco"><p>{esc(BOTECO_SEM_GATILHO[hoje.toordinal() % len(BOTECO_SEM_GATILHO)])}</p></div>')
    sem = ''.join(str(c) for _, c in da_semana) or (
        '<div class="boteco"><p>Nenhum gatilho com direção clara nos próximos dias. O jornal procura todo dia e não '
        'inventa gatilho para encher página.</p></div>')
    notas = []
    if saiu:
        notas.append('Saiu da lista: ' + '; '.join(f'{g["tema"]} ({g.get("titulo", "")})' for g in saiu) + '.')
    if fora:
        notas.append('Fora da lista hoje: ' + '; '.join(f'{g["tema"]}, {m}' for g, m in fora) + '.')
    notas_html = ''.join(f'<p class="gnota">{esc(n)}</p>' for n in notas)
    corpo = (f'<h3 class="gpart">Gatilhos do dia <span>{data_longa(ed.date)}</span></h3>{dia}'
             f'<h3 class="gpart">Gatilhos da semana <span>dos próximos dias</span></h3>{sem}{notas_html}'
             + (str(regras) if regras else '') + (str(pe) if pe else ''))
    sec.append(BeautifulSoup(corpo, 'html.parser'))
    n = sec.select_one('.sec-no')
    if n:
        n.decompose()
    sec['class'] = sec.get('class', []) + ['first']
    out = str(sec)
    return out


# ---------------------------------------------------------------- Ações com preço datado
def preco_acao(a):
    """Preço do dia: precos.json da tarefa Site diário, se mais novo; senão, o do Banco de dados. Sempre com data."""
    pr = (EXTRA.get('precos') or {}).get('acoes', {}).get(a['t'])
    if pr and pr.get('p'):
        return pr['p'], pr.get('d'), pr.get('dt', '')
    m = re.search(r'(\d\d/\d\d)', a.get('dt', ''))
    return a.get('p'), a.get('d'), (m.group(1) + '/' + str(dt.date.today().year)) if m else a.get('dt', '')


def pagina_acoes3(ed, dados, nomes, mencoes, direcao):
    dirs = {x['ticker']: x for x in (direcao or {}).get('ativos', [])}
    ats = sorted(dados.get('ativos', []), key=lambda a: a['t'])
    cards = ''
    for a in ats:
        p, d_, dt_ = preco_acao(a)
        dr = dirs.get(a['t'])
        tag = (f'<span class="dtag {"up" if dr["direcao"] == "alta" else ("dn" if dr["direcao"] == "baixa" else "fl")}">4T26: '
               f'{dr["direcao"]}</span>') if dr else ''
        cards += (f'<a class="tcard" href="acoes/{a["t"]}.html"><span class="tk">{a["t"]}</span>'
                  f'<span class="nm">{esc(a["n"])}</span><span class="pr">R$ {num(p)} '
                  f'<i class="{cls_var(d_)}">{seta(d_)} {num(abs(d_ or 0))}%</i></span>'
                  f'<span class="small">fech. {esc(dt_[:5])}</span></a>')
    datas = sorted({preco_acao(a)[2] for a in ats})
    return (f'<section class="section first"><div class="sec-head"><h2>Ações</h2><span class="sub">As 30 ações '
            f'acompanhadas pelo Araque, com o fechamento do último pregão</span></div>'
            f'<div class="tgrid">{cards}</div><p class="small">Preços de fechamento de {esc(", ".join(datas))}. Cada preço '
            f'mostra a data do pregão: se uma fonte falhar, fica o último preço conferido, com a data dele.</p></section>')


# ---------------------------------------------------------------- Resultados (Análise de resultados 4T26)
TRIS = ['4T26', '1T27']                    # abas da página Resultados, em ordem
TRI_VIRA = {'1T27': dt.date(2027, 4, 1)}   # a partir desta data (edição), o trimestre vira o principal em resultados.html
TRI_INFO = {'4T26': 'O trimestre vai até 31/12/2026, e os balanços saem de fevereiro a março de 2027. Até cada balanço, a leitura '
                    'ainda muda com prévias, consenso e datas confirmadas.'}


def tri_atual(d):
    atual = TRIS[0]
    for tr in TRIS:
        if tr in TRI_VIRA and d >= TRI_VIRA[tr]:
            atual = tr
    return atual


def tri_pag(tr):
    return f'resultados-{tr.lower()}.html'


def tri_acao(tr, t_):
    """Página da ação no trimestre. O 4T26 fica no endereço de sempre; os seguintes, numa pasta própria."""
    return f'resultados/{t_}.html' if tr == '4T26' else f'resultados/{tr.lower()}/{t_}.html'


def abas_tri(tr, root='', t_=None):
    """Menu dos trimestres: na lista leva à lista; na página da ação, à mesma ação no outro trimestre."""
    sub = {'4T26': 'balanços de fev. a mar.', '1T27': 'em coleta' if not EXTRA.get('direcao_1t27') else 'balanços de abr. a mai.'}
    its = ''.join(f'<a href="{root}{tri_acao(x, t_) if t_ else tri_pag(x)}"{" aria-current=page" if x == tr else ""}><b>{x}</b>'
                  f'<span>{esc(sub.get(x, ""))}</span></a>' for x in TRIS if x == '4T26' or EXTRA.get('coleta_' + x.lower())
                  or EXTRA.get('direcao_' + x.lower()))
    return f'<nav class="abas" aria-label="Trimestres">{its}</nav>'


def data_bal(a, tr):
    return a.get('data_balanco_' + tr.lower()) or ''


def dia_br(s):
    m = re.search(r'(\d\d)/(\d\d)/(\d{4})', s or '')
    return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else dt.date.max


def gap_curto(a):
    g = (a.get('operacao') or {}).get('gaps_historicos')
    if not g:
        return 'gaps: em levantamento'
    return f'gap médio {num(g.get("media_abs", 0), 1)}% · {g.get("altas", 0)}↑ {g.get("baixas", 0)}↓'


def pagina_resultados3(dr, tr='4T26'):
    ats = dr['ativos']
    linhas = ''
    for r in dr['ranking']:
        a = next(x for x in ats if x['ticker'] == r['ticker'])
        cl = 'up' if a['direcao'] == 'alta' else ('dn' if a['direcao'] == 'baixa' else 'fl')
        w = min(100, abs(a['nota']) * 20)
        barra = (f'<div class="dbar"><div class="dneg">{f"<i style=width:{w}%></i>" if a["nota"] < 0 else ""}</div>'
                 f'<div class="dpos">{f"<i style=width:{w}%></i>" if a["nota"] > 0 else ""}</div></div>')
        linhas += (f'<tr><td class="n">{r["pos"]}</td><td><a href="{tri_acao(tr, a["ticker"])}"><b>{a["ticker"]}</b></a>'
                   f'<br><span class="small">{esc(a["empresa"])}</span></td><td class="{cl}"><b>{a["direcao"].capitalize()}</b>'
                   + (f'<br><span class="small">convicção {esc(a["conviccao"])}</span>' if a["conviccao"] != "—" else "") + '</td>'
                   f'<td>{barra}<span class="small">{num(a["nota"], 1, True)} de 5</span><span class="gapc">{gap_curto(a)}</span></td>'
                   f'<td class="small">{esc(data_bal(a, tr))}</td></tr>'
                   f'<tr class="motivo"><td></td><td colspan="4"><b>Por quê:</b> {esc(a.get("motivo") or a["resumo"])}</td></tr>')
    tab = (f'<div class="scroll"><table class="tbl rank"><tr><th class="n">#</th><th>Ação</th><th>Direção</th><th>Nota · gaps</th>'
           f'<th>Balanço</th></tr>{linhas}</table></div>')
    conf = sorted([a for a in ats if 'CONFIRMADA' in data_bal(a, tr)], key=lambda a: dia_br(data_bal(a, tr)))
    cal = ''.join(f'<li><b>{esc(data_bal(a, tr).split(" (")[0])}</b> · <a href="{tri_acao(tr, a["ticker"])}">'
                  f'{a["ticker"]} · {esc(a["empresa"])}</a></li>' for a in conf)
    m = dr['metodo']
    return (f'<section class="section first"><div class="sec-head"><h2>Resultados do {tr}</h2><span class="sub">Para que '
            f'lado a ação tende a abrir no pregão seguinte ao balanço · conferido em {esc(dr["conferido_em"])}</span></div>{abas_tri(tr)}'
            + (f'<p>{esc(TRI_INFO[tr])}</p>' if tr in TRI_INFO else '') +
            f'<div class="box opv"><h3>Para que serve</h3><p>{esc(m.get("operacao", ""))} A conferência compara a abertura do dia '
            f'seguinte com o fechamento da véspera.</p></div>'
            f'<h3 class="art">Radar dos balanços: datas confirmadas pelas empresas</h3><ul>{cal or "<li>Nenhuma ainda.</li>"}</ul>'
            f'{tab}<p class="small">Nota de −5 a +5 montada com seis blocos de fatos: {esc(", ".join(m["blocos"].values()))}. '
            f'{esc(m["cortes"])} O ranking muda pouco: só quando os fatos mudam. Perto de cada balanço entra a revisão de véspera, com '
            f'consenso, horário da divulgação, ADR e o movimento que as opções já embutem. É opinião dos editores, não recomendação. '
            f'<a href="como-confere.html#resultados">Como a nota é feita →</a></p></section>')


def operacao_box(a):
    op = a.get('operacao') or {}
    g = op.get('gaps_historicos')
    if g:
        gtxt = (f'{g.get("altas", 0)} em alta e {g.get("baixas", 0)} em baixa nos últimos {g.get("n", 0)} balanços; gap médio de '
                f'{num(g.get("media_abs", 0), 1)}%')
    else:
        gtxt = 'em levantamento'
    v5 = op.get('variacao_5_pregoes_antes')
    me = op.get('movimento_esperado_opcoes')
    itens = [('Horário da divulgação', op.get('horario_divulgacao') or 'a empresa ainda não informou o horário'),
             ('ADR em Nova York', op.get('adr') or 'não tem ADR negociado em bolsa americana'),
             ('Histórico de gaps', gtxt),
             ('5 pregões antes', (f'{num(v5, 1, True)}%' if v5 is not None else 'entra na revisão de véspera')),
             ('Movimento que as opções embutem', (f'±{num(me, 1)}%' if me is not None else 'entra na revisão de véspera'))]
    tri = (g or {}).get('trimestres') or []
    tab = ''
    if tri:
        tab = ('<div class="scroll"><table class="tbl mini"><caption>Gaps nos últimos balanços</caption><tr><th>Trimestre</th>'
               '<th>Divulgação</th><th class="n">Fech. véspera</th><th class="n">Abertura</th><th class="n">Gap</th></tr>'
               + ''.join(f'<tr><td>{esc(t.get("tri", ""))}</td><td class="small">{esc(t.get("divulgacao", ""))}</td>'
                         f'<td class="n">{num(t.get("fech_vespera"))}</td><td class="n">{num(t.get("abertura"))}</td>'
                         f'<td class="n {cls_var(t.get("gap_pct"))}">{num(t.get("gap_pct"), 1, True)}%</td></tr>' for t in tri)
               + '</table></div>')
    return ('<div class="box opv"><h3>Para a operação de véspera</h3><div class="opgrid">'
            + ''.join(f'<div><b>{esc(k)}</b>{esc(v)}</div>' for k, v in itens)
            + '</div>' + tab + '<p class="small">Conferência: abertura do pregão seguinte ao balanço contra o fechamento da véspera. '
              'Se o balanço sair durante o pregão, a janela da operação muda.</p></div>')


def pagina_resultado3(a, dr, tr='4T26', fatos=''):
    up = '../' if tr == '4T26' else '../../'
    cl = 'up' if a['direcao'] == 'alta' else ('dn' if a['direcao'] == 'baixa' else 'fl')
    blocos = ''
    for k, b in a['blocos'].items():
        its = ''.join(f'<li class="{ {"✔": "up", "✘": "dn"}.get(i["sinal"], "fl") }"><b>{i["sinal"]}</b> {esc(i["fato"])} '
                      f'<span class="small">({esc(i["fonte"])})</span></li>' for i in b['itens'])
        blocos += (f'<section class="section"><div class="sec-head"><h2>{k}. {esc(b["nome"])}</h2><span class="sub">média '
                   f'{num(b["media"], 2, True)} · peso {int(b["peso"] * 100)}%</span></div><ul class="crit">{its}</ul></section>')
    return (f'<article class="artpage"><p class="kicker">Resultados · {tr}</p><h1 class="arth1">{a["ticker"]} · {esc(a["empresa"])}</h1>{abas_tri(tr, up, a["ticker"])}'
            f'<div class="box visao"><h3>Direção esperada para o pregão seguinte ao balanço <span class="tag">opinião</span></h3>'
            f'<p class="{cl} vbig">{a["direcao"]} <span class="small">nota {num(a["nota"], 1, True)} de 5'
            + (f' · convicção {esc(a["conviccao"])}' if a["conviccao"] != "—" else '') + '</span></p>'
            f'<p>{esc(a["resumo"])}</p><p class="small">Conferido em {esc(a["conferido_em"])}. '
            f'Balanço: {esc(data_bal(a, tr))}.</p></div>{operacao_box(a)}{blocos}{fatos}'
            f'<p class="leiamais"><a href="{up}acoes/{a["ticker"]}.html">Página da ação →</a> · '
            f'<a href="{up}{tri_pag(tr)}">← Ranking completo</a></p></article>')


# ---------------------------------------------------------------- Trimestre em coleta (1T27: fatos, sem direção)
def val_media(v):
    return '—' if v is None else (num(v) if isinstance(v, (int, float)) else esc(v))


def pagina_coleta(c):
    tr, ats = c['trimestre'], c['ativos']
    conf = sorted([a for a in ats if a.get('data_confirmada')], key=lambda a: dia_br(a['data_confirmada']))
    cal = ''.join(f'<li><b>{esc(a["data_confirmada"])}</b> · <a href="{tri_acao(tr, a["t"])}">{a["t"]} · {esc(a["n"])}</a>'
                  f'{(" · " + esc(a["horario"])) if a.get("horario") else ""}</li>' for a in conf)
    med = ''
    if c.get('medias'):
        cols = [k for k in ('1T26', '4T26', '1T27')]
        med = ('<h3 class="art">O que pesa no trimestre</h3><div class="scroll"><table class="tbl"><tr><th>Média</th>'
               + ''.join(f'<th class="n">{k}{" até agora" if k == tr else ""}</th>' for k in cols) + '</tr>'
               + ''.join(f'<tr><td>{esc(m["k"])}<br><span class="small">{esc(m.get("un", ""))}</span></td>'
                         + ''.join(f'<td class="n">{val_media(m.get(k))}</td>' for k in cols) + '</tr>' for m in c['medias'])
               + '</table></div>')
    linhas = ''
    for a in sorted(ats, key=lambda a: (-(len(a['pos']) + len(a['neg'])), a['t'])):
        q = (f'<span class="up">{len(a["pos"])} a favor</span> · <span class="dn">{len(a["neg"])} contra</span>'
             if a['pos'] or a['neg'] else '<span class="fl">sem fato ainda</span>')
        bal = f'<b>{esc(a["data_confirmada"])}</b>' if a.get('data_confirmada') else 'a empresa ainda não informou'
        tri = f'<td class="n {cls_var(a["tri"])}">{num(a["tri"], 1, True)}%</td>' if a.get('tri') is not None else '<td class="n">—</td>'
        linhas += (f'<tr><td><a href="{tri_acao(tr, a["t"])}"><b>{a["t"]}</b></a><br><span class="small">{esc(a["n"])}</span></td>'
                   f'<td>{q}</td>{tri}<td class="small">{bal}</td></tr>')
    return (f'<section class="section first"><div class="sec-head"><h2>Resultados do {tr}</h2><span class="sub">Trimestre em coleta: '
            f'{esc(c["periodo"])} · atualizado em {esc(c["atualizado"])}</span></div>{abas_tri(tr)}'
            f'<div class="box opv"><h3>Em coleta, ainda sem direção</h3><p>De janeiro a março o Araque junta os fatos que vão mexer com '
            f'os balanços do {tr}, que saem de abril a maio. A nota e a direção de cada ação entram em abril, quando a temporada '
            f'do 4T26 tiver acabado. Dar palpite antes disso seria chute.</p></div>'
            f'<h3 class="art">Radar dos balanços: datas confirmadas pelas empresas</h3><ul>{cal or "<li>Nenhuma ainda.</li>"}</ul>{med}'
            f'<h3 class="art">As 30 ações no trimestre</h3><table class="tbl"><tr><th>Ação</th><th>Fatos do {tr}</th>'
            f'<th class="n">No trimestre</th><th>Balanço</th></tr>{linhas}</table>'
            f'<p class="small">Variação no trimestre: preço da última atualização contra o fechamento de 30/12/2026, sem ajuste de '
            f'proventos. É informação, não recomendação.</p></section>')


def fatos_coleta(a, c):
    lis = lambda L: '<ul>' + ''.join(f'<li>{esc(x)}</li>' for x in L) + '</ul>'
    h = ''
    if a.get('vem'):
        h += f'<section class="section"><div class="sec-head"><h2>Vem do 4T26</h2></div>{lis(a["vem"])}</section>'
    if a.get('r4t26'):
        h += f'<section class="section"><div class="sec-head"><h2>Resultado do 4T26</h2></div>{lis(a["r4t26"])}</section>'
    if a.get('pos') or a.get('neg'):
        h += (f'<div class="pn"><div class="box pos"><h3>A favor</h3>{lis(a["pos"]) if a["pos"] else "<p>Nada ainda.</p>"}</div>'
              f'<div class="box neg"><h3>Contra</h3>{lis(a["neg"]) if a["neg"] else "<p>Nada ainda.</p>"}</div></div>')
    if a.get('ev'):
        h += (f'<section class="section"><div class="sec-head"><h2>Fatos do {c["trimestre"]}</h2></div><ul class="mencoes">'
              + ''.join(f'<li><span class="dateline">{esc(d_)}</span><br>{esc(x)}</li>' for d_, x in a['ev'][::-1]) + '</ul></section>')
    if a.get('olhar'):
        h += f'<section class="section"><div class="sec-head"><h2>O que olhar no balanço</h2></div>{lis(a["olhar"])}</section>'
    return h


def pagina_coleta_acao(a, c):
    tr = c['trimestre']
    b = a.get('base') or {}
    if a.get('data_confirmada'):
        bal = f'{esc(a["data_confirmada"])}, confirmada pela empresa' + (f' ({esc(a["horario"])})' if a.get('horario') else '')
    else:
        ref = a.get('ref') or ''
        bal = 'a empresa ainda não informou a data' + (f'; no ano passado, o 1T26 saiu em {esc(ref)}' if ref[:1].isdigit() else '')
    fatos = fatos_coleta(a, c) or (f'<p class="lead2">A coleta do {tr} começa em 01/01/2027. Os fatos desta ação entram aqui, com data e '
                                   'fonte, a cada atualização.</p>')
    base = (f'<p class="small">Base do trimestre: R$ {num(b["p"])} ({esc(b.get("dt", ""))})'
            + (f' · no trimestre: {num(a["tri"], 1, True)}%' if a.get('tri') is not None else '') + '.</p>') if b.get('p') else ''
    return (f'<article class="artpage"><p class="kicker">Resultados · {tr}</p><h1 class="arth1">{a["t"]} · {esc(a["n"])}</h1>'
            f'{abas_tri(tr, "../../", a["t"])}<div class="box visao"><h3>Em coleta, ainda sem direção</h3><p><b>Balanço do {tr}:</b> {bal}.</p>'
            f'{base}</div>{fatos}<p class="leiamais"><a href="../../acoes/{a["t"]}.html">Página da ação →</a> · '
            f'<a href="../../{tri_pag(tr)}">← Todas as ações no {tr}</a></p></article>')


# ---------------------------------------------------------------- Como o Araque confere
def pagina_como():
    return '''<article class="artpage"><p class="kicker">Transparência</p><h1 class="arth1">Como o Araque confere</h1>
<p>O Araque é opinião com número na mesa. Tudo o que vira palpite nasce com uma <b>régua</b>, escrita na edição, e é conferido em público, acerte ou erre.</p>
<h3 class="art" id="placar">Placar</h3>
<ul><li><b>Palpite do dia:</b> faixa e viés do Ibovespa, conferidos com o fechamento oficial da B3.</li>
<li><b>Gatilhos:</b> cada viés de alta ou de baixa traz ativo, data e preço de referência.</li>
<li><b>Bitcoin:</b> todo dia, uma faixa de preço para as 5h do dia seguinte, com a largura calculada pela oscilação dos últimos 20 dias. Direção de alta ou de baixa só com sinal forte: o movimento de 5 dias e a média de 20 dias apontando para o mesmo lado, com movimento acima do normal. Um palpite de direção aberto por vez, conferido 3 dias depois. Régua em vigor desde 31/12/2026.</li>
<li><b>Neutro não pontua.</b> O placar do mês zera no primeiro pregão; o histórico fica guardado.</li></ul>
<h3 class="art" id="resultados">Resultados trimestrais</h3>
<p>Esta aba é feita para a operação de véspera: entrar no fechamento do pregão anterior ao balanço e sair na abertura do pregão seguinte. Para cada uma das 30 ações, o Araque junta fatos em seis blocos: resultado esperado contra o trimestre anterior e o mesmo trimestre do ano passado; preços, câmbio e custos; saúde financeira e juros; valuation; expectativa e sentimento; e eventos. Cada fato vale ✔ (+1), ✘ (−1) ou • (0), sempre com a fonte. A média de cada bloco recebe um peso que depende do setor, e o total vira uma nota de −5 a +5. Nota de +2 para cima: alta; de −2 para baixo: baixa; no meio: neutro. Nenhum número do trimestre é inventado: enquanto não sai o consenso, a convicção fica no máximo média. Na véspera de cada balanço entram o consenso publicado, o horário da divulgação, a alta ou queda dos 5 pregões anteriores, a reação do ADR em Nova York (quando houver) e o movimento que o preço das opções já embute. Depois do balanço, o Araque confere pelo <b>gap</b>: a abertura do pregão seguinte contra o fechamento da véspera. Acerta se abrir para o lado indicado.</p>
<p>A página Resultados tem uma aba por trimestre. Enquanto o trimestre está em coleta, ela mostra só os fatos, as médias e as datas confirmadas; a nota e a direção entram quando há fatos suficientes.</p>
<p>Atenção para quem opera com opções: na véspera o prêmio costuma estar caro, porque o mercado já espera um movimento grande, e depois do balanço ele murcha. Acertar o lado não basta: o gap precisa ser maior do que o movimento que o prêmio já embute.</p>
<h3 class="art">Números e datas</h3>
<ul><li>Cada cotação mostra a data ou a hora em que foi lida. Se uma fonte falhar, fica o último número conferido, com a data dele: melhor velho e certo do que novo e errado.</li>
<li>Se o site passar mais de um dia sem atualizar, aparece um aviso no topo.</li>
<li>Fontes: B3, Banco Central, IBGE, empresas (CVM) e imprensa, citadas em cada edição.</li></ul>
<h3 class="art">Textos</h3>
<p>Escrevemos com as nossas palavras. Citação de outro veículo, quando existe, é curta e vem com a fonte.</p>
<div class="joke"><span class="jh">Tirada do Araque</span><p>Aqui erro não some no rodapé: vai para o placar, com data e tudo. Minha paz não tem preço, mas a vergonha tem.</p></div>
</article>'''


SITE_CSS3 = r"""
/* ---- site v2 ---- */
.velho{background:#b3261e;color:#fff;font-weight:700;text-align:center;padding:8px 12px;font-size:15px}
.nav{display:block;padding:0}
.menubtn{display:none}
.menu{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;padding:0 6px}
.menu::-webkit-scrollbar{display:none}
.menu a{flex:none;color:var(--paper);text-decoration:none;font-family:var(--display);text-transform:uppercase;letter-spacing:.07em;font-size:15px;padding:11px 12px 10px;border-bottom:3px solid transparent}
.menu a:hover{border-bottom-color:var(--gold)}
.menu a[aria-current]{border-bottom-color:var(--red);color:#fff}
.cot{background:var(--paper2);border-bottom:1px solid var(--rule)}
.cot ul{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));list-style:none;margin:0;padding:0}
.cot li{display:grid;grid-template-columns:auto 1fr;column-gap:6px;align-items:baseline;padding:5px 12px;border-right:1px solid var(--line);font-size:13px;line-height:1.25;min-width:0}
.cot li:last-child{border-right:0}
.nav{position:relative}
.lupa{position:absolute;right:6px;top:50%;transform:translateY(-50%);background:none;border:0;color:var(--paper);padding:8px 10px;cursor:pointer;min-width:44px;min-height:44px;display:flex;align-items:center;justify-content:center}
.lupa:hover,.lupa[aria-expanded=true]{color:var(--gold)}
.menu{padding-right:56px}
.buscanav{display:flex;gap:6px;background:var(--ink);padding:0 10px 10px}
.buscanav[hidden]{display:none}
.buscanav input{flex:1;min-width:0;font:inherit;font-size:16px;padding:8px 10px;border:0;background:var(--paper)}
.buscanav button{font-family:var(--display);letter-spacing:.06em;text-transform:uppercase;background:var(--red);color:#fff;border:0;padding:8px 14px;font-size:15px;cursor:pointer}
.alerta.curto{display:flex;flex-wrap:wrap;align-items:center;gap:4px 14px;padding:7px 14px;margin:10px 0 6px}
.alerta.curto .ah{display:inline;font-size:15px}
.alerta.curto ul{display:flex;flex-wrap:wrap;gap:2px 18px;margin:0;padding:0;list-style:none}
.alerta.curto li{margin:0;font-size:15.5px;font-weight:700}
.alerta.curto li a{color:var(--ink);text-decoration:none}
.alerta.curto li a:hover{color:var(--red)}
.alerta.curto li+li::before{content:"·";color:var(--red);margin-right:18px;margin-left:-10px}
.alerta.curto .amais{margin-left:auto}
.capa3{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:0;margin-top:12px;border-top:4px solid var(--ink);border-bottom:1px solid var(--ink)}
.cman{padding:14px 26px 16px 0;border-right:1px solid var(--rule)}
.capa3 .man{border:0;padding:0}
.capa3 .kicker{color:var(--red)}
.capa3 .manh{font-size:clamp(34px,5.2vw,62px);line-height:1.02;margin:4px 0 12px;letter-spacing:-.015em}
.capa3 .mlf{font-size:20px;line-height:1.45}
.clado{padding:10px 0 10px 22px;display:flex;flex-direction:column}
.dest{padding:10px 0 12px;border-bottom:1px solid var(--line)}
.dest:last-child{border-bottom:0}
.dest .kicker{font-size:12px;margin:0 0 3px}
.dest h2{font-family:var(--serif);font-weight:700;font-size:21px;line-height:1.18;margin:0 0 5px;text-transform:none;letter-spacing:0}
.dest h2 a{text-decoration:none}.dest h2 a:hover{text-decoration:underline}
.dest p{margin:0;font-size:15px;line-height:1.4}
.grade{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:0 22px}
.grade li{border-bottom:1px solid var(--line);padding:9px 0}
.grade a{display:block;font-family:var(--serif);font-weight:700;font-size:17px;line-height:1.22;text-decoration:none}
.grade a:hover{text-decoration:underline}
.grade .etq{margin:0 0 2px}
.cot .ck{grid-column:1/3;font-family:var(--display);text-transform:uppercase;letter-spacing:.06em;font-size:11.5px;color:var(--muted)}
.cot b{font-size:14.5px}.cot i{font-style:normal;font-weight:700;font-size:12.5px}
.cot small{grid-column:1/3;font-size:11px;color:var(--muted)}
.up{color:var(--green)}.dn{color:var(--red)}.fl{color:var(--muted)}
.alerta{border:2px solid var(--red);background:#fdecea;margin:12px 0 4px;padding:8px 14px 10px}
.alerta .ah{display:block;font-family:var(--display);letter-spacing:.07em;text-transform:uppercase;color:var(--red);font-size:16px}
.alerta ul{margin:4px 0 4px;padding-left:18px}.alerta li{margin:0 0 4px;font-size:15.5px}
.alerta .amais{font-weight:700;color:var(--red);text-decoration:none;font-size:14px}
.capa2{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr);grid-template-areas:"man side" "lista side";column-gap:28px;margin-top:10px;align-items:start}
.capa2 .man{grid-area:man}.capa2 .clista{grid-area:lista}.capa2 .capaside{grid-area:side}
.tcard .tk{border:0;padding:0;background:none}
.man{border-bottom:4px double var(--ink);padding-bottom:6px}
.manh{font-family:var(--serif);font-weight:700;font-size:clamp(30px,4.6vw,50px);line-height:1.06;margin:2px 0 8px;letter-spacing:-.01em}
.manh a{text-decoration:none}.manh a:hover{text-decoration:underline;text-decoration-thickness:2px}
.mlf{font-size:19px;margin:0 0 6px}
.tlist{list-style:none;padding:0;margin:0}
.tlist li{border-bottom:1px solid var(--line);padding:9px 0}
.tlist a{font-family:var(--serif);font-weight:700;font-size:19px;text-decoration:none;line-height:1.2}
.tlist a:hover{text-decoration:underline}
.etq{display:block;font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em;margin-top:2px}
.capaside{display:flex;flex-direction:column;gap:14px}
.plmini{display:block;border:2px solid var(--ink);outline:1px solid var(--ink);outline-offset:3px;background:var(--card);padding:10px 14px;text-align:center;text-decoration:none;color:inherit}
.plmini .k{display:block;font-family:var(--display);letter-spacing:.07em;text-transform:uppercase;font-size:14px}
.plmini b{display:block;font-family:'Franklin',var(--serif);font-size:54px;line-height:1.05}
.busca label{display:block;font-family:var(--display);letter-spacing:.07em;text-transform:uppercase;font-size:14px;margin-bottom:4px}
.busca div{display:flex;gap:6px}
.busca input{flex:1;min-width:0;font:inherit;font-size:16px;padding:9px 10px;border:2px solid var(--ink);background:#fff}
.busca button,.filtros button{font-family:var(--display);letter-spacing:.06em;text-transform:uppercase;background:var(--ink);color:var(--paper);border:0;padding:9px 14px;font-size:15px;cursor:pointer;min-height:44px}
.busca.grande{max-width:640px;margin:8px 0 6px}
.atalhos{display:flex;flex-direction:column;border-top:1px solid var(--rule)}
.atalhos a{padding:9px 2px;border-bottom:1px solid var(--line);font-weight:700;text-decoration:none}
.atalhos a::after{content:" →";color:var(--red)}
.filtros{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0 12px}
.filtros button{background:var(--card);color:var(--ink);border:2px solid var(--ink);padding:6px 12px;min-height:40px}
.filtros button[aria-pressed=true]{background:var(--ink);color:var(--paper)}
.resbusca{list-style:none;padding:0}.resbusca li{border-bottom:1px solid var(--line);padding:8px 0}
.resbusca .k{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted)}
.resbusca a{font-weight:700;font-size:18px}.resbusca p{margin:2px 0 0;font-size:14.5px}
.cgrid{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:18px;margin:10px 0}
.btcgrande,.fngbox{border:2px solid var(--ink);outline:1px solid var(--ink);outline-offset:4px;background:var(--card);padding:14px 16px}
.btcgrande .btcv{font-size:52px}
.tbl.mini{font-size:14px;margin-top:8px}.tbl.mini caption{text-align:left;font-weight:700;font-size:13px}
.fng svg{display:block;width:100%;max-width:260px;margin:4px auto 0}
.fngv{text-align:center;font-size:18px;margin:2px 0}.fngv b{font-size:30px}
.box.tend,.box.halv{margin:12px 0}.box.tend .vies{font-weight:600}
.ctiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.ctile{display:flex;flex-direction:column;border:1px solid var(--rule);background:var(--card);padding:8px 10px;border-top:4px solid var(--ink);font-size:13px}
.ctile.st{border-top-color:var(--gold);background:#fbf6e8}
.ctile .cr{font-size:11px;color:var(--muted)}.ctile b{font-family:var(--display);font-size:22px;letter-spacing:.05em;line-height:1}
.ctile .cn{font-weight:600}.ctile .cp{font-weight:700;font-size:14px}.ctile i{font-style:normal;font-weight:700}
.ctile .cm{color:var(--muted);font-size:12px}
.cnews{list-style:none;padding:0;margin:0}.cnews li{border-bottom:1px solid var(--line);padding:9px 0}
.cnews .k{display:block;font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em}
.cnews b{font-family:var(--serif);font-size:18px}.cnews p{margin:3px 0 0;font-size:15.5px}
.cnews a{font-size:13px;color:var(--muted)}
.stb{align-self:flex-start;background:var(--gold);color:#fff;font-size:10.5px;text-transform:uppercase;letter-spacing:.05em;padding:0 6px;font-weight:700;margin:2px 0}
.gsit{display:inline-block;font-size:11px;letter-spacing:.05em;text-transform:uppercase;font-weight:700;padding:1px 7px;color:#fff;background:var(--ink);margin-right:4px}
.gsit.novo{background:#1f5fae}.gsit.atu{background:var(--green)}.gsit.man{background:var(--muted)}.gsit.sai{background:var(--red)}
.box.mudou{border-top:5px solid #1f5fae;margin:10px 0 14px}
.gpart{font-family:'Anton',Impact,sans-serif;font-weight:400;font-size:24px;letter-spacing:.02em;text-transform:uppercase;border-bottom:3px solid var(--ink);padding:0 0 4px;margin:22px 0 12px}
.gpart span{font-family:'Lora',Georgia,serif;font-size:14px;text-transform:none;letter-spacing:0;color:var(--muted);margin-left:8px;font-style:italic}
.gnovo{display:inline-block;font-family:'Franklin',Arial,sans-serif;font-size:11px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:#1f5fae;border:1.5px solid #1f5fae;padding:0 6px;margin-right:6px;vertical-align:middle}
.gdesde{font-family:'Franklin',Arial,sans-serif;font-size:12px;letter-spacing:.04em;color:var(--muted);text-align:right;margin:6px 0 0}
.lado.vol{background:#b7852a!important;color:#fff!important}
.boteco{border:1px dashed var(--muted);padding:12px 16px;margin:0 0 12px;font-style:italic;font-size:17px}
.boteco p{margin:0}
.gnota{font-size:14px;color:var(--muted);margin:4px 0}
.regraspl{margin:14px 0 0}.regraspl ul{margin:6px 0 0;padding-left:20px}.regraspl li{margin:0 0 4px;font-size:15px}
.tblwrap{overflow:visible}
@media (max-width:760px){.tbl.hist .tc{display:none}}
.somecel{display:none}@media (max-width:760px){.somecel{display:block}}.tbl.hist th{font-size:12px}
.tbl.hist tr.total td{border-top:2px solid var(--ink);background:#efe8d6}
@media (max-width:760px){.gpart span{display:block;margin:2px 0 0}}.box.mudou ul{list-style:none;padding:0}.box.mudou li{margin:0 0 6px}
.tbl.rank tr.motivo td{border-top:0;padding-top:0;font-size:14.5px;line-height:1.4;color:var(--ink)}
.tbl.rank tr:not(.motivo) td{border-bottom:0}
.box.opv{margin:8px 0 12px}
.abas{display:flex;gap:0;margin:10px 0 14px;border-bottom:3px solid var(--ink)}
.abas a{display:flex;flex-direction:column;padding:8px 18px 7px;text-decoration:none;color:var(--ink);border:1px solid var(--rule);border-bottom:0;background:var(--paper2);margin-right:6px;min-height:44px;justify-content:center}
.abas a b{font-family:var(--display);font-weight:400;font-size:19px;letter-spacing:.06em;line-height:1.1}
.abas a span{font-size:12.5px;color:var(--muted)}
.abas a:hover{background:var(--card)}
.abas a[aria-current]{background:var(--ink);border-color:var(--ink);color:#fff}
.abas a[aria-current] span{color:#d9cfb8}
.gapc{display:block;font-size:12.5px;color:var(--muted);margin-top:2px;white-space:nowrap}
.opgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 18px;margin:6px 0}
.opgrid div{border-top:1px solid var(--line);padding-top:5px}.opgrid b{display:block;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.dtag{align-self:flex-start;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;border:1px solid currentColor;padding:0 6px;margin-top:3px}
.sitefoot .gerado{text-align:center;margin:4px 0 0;color:var(--muted)}
@media (max-width:760px){
  .menubtn{display:flex;width:100%;justify-content:space-between;align-items:center;background:var(--ink);color:var(--paper);border:0;font-family:var(--display);letter-spacing:.08em;text-transform:uppercase;font-size:17px;padding:11px 14px;min-height:46px;cursor:pointer}
  .menubtn .aqui{font-size:13px;color:var(--gold)}
  .menu{display:none;flex-direction:column;padding:0 0 6px;overflow:visible}
  .nav.aberto .menu{display:flex}
  .menu a{padding:12px 16px;border-bottom:1px solid #3a342a;font-size:16px}
  .menu a[aria-current]{border-bottom-color:#3a342a;border-left:4px solid var(--red)}
  .cot ul{grid-template-columns:repeat(3,minmax(0,1fr))}
  .cot li{display:block;padding:5px 8px;border-bottom:1px solid var(--line);white-space:nowrap;overflow:hidden}
  .cot li .ck,.cot li b,.cot li i,.cot li small{display:block}
  .cot li:nth-child(3n){border-right:0}
  .cot b{font-size:13.5px}
  .lupa{top:23px}
  .menubtn{padding-right:60px}
  .menubtn .aqui{margin-left:auto;margin-right:4px}
  .alerta.curto .amais{margin-left:0}
  .alerta.curto li+li::before{content:none}
  .alerta.curto ul{flex-direction:column}
  .capa3{grid-template-columns:1fr}
  .cman{padding:12px 0 14px;border-right:0;border-bottom:1px solid var(--rule)}
  .capa3 .mlf{font-size:17.5px}
  .clado{padding:4px 0}
  .grade{grid-template-columns:1fr}
  .capa2{grid-template-columns:1fr;grid-template-areas:"man" "side" "lista"}
  .cgrid{grid-template-columns:1fr}
  .capaside{margin-top:12px}
  .tlist a{font-size:18px}
  .mlf{font-size:17px}
  .btcgrande .btcv{font-size:40px}
  .plmini b{font-size:44px}
}
"""


def gerar(edicoes_dir, out, dados_dir=None, ranking_info=None):
    hdir, pdir = os.path.join(edicoes_dir, 'html'), os.path.join(edicoes_dir, 'pdf')
    eds = [Edicao(os.path.join(hdir, f), pdir) for f in os.listdir(hdir) if re.match(r'Ed_\d\d_\d\d_\d\d_TA\.html$', f)]
    eds.sort(key=lambda e: e.date, reverse=True)
    ed = eds[0]
    limite = ed.date - dt.timedelta(days=DIAS_ARQUIVO)
    eds = [e for e in eds if e.date >= limite]      # o site guarda só os últimos 30 dias; o Drive guarda tudo
    if os.path.exists(out):
        shutil.rmtree(out)
    for sub in ['noticias', 'acoes', 'resultados', os.path.join('edicoes', 'pdf'), os.path.join('edicoes', 'dados')]:
        os.makedirs(os.path.join(out, sub))

    faces, jornal_css = extrai_assets(ed, out)
    open(os.path.join(out, 'assets', 'site.css'), 'w', encoding='utf-8').write(
        faces + '\n' + jornal_css + '\n' + SITE_CSS + '\n' + SITE_CSS2 + '\n' + SITE_CSS3)

    dados, placar = carrega_dados(dados_dir)
    for nome in ('precos', 'cripto', 'direcao', 'direcao_1t27', 'coleta_1t27'):
        f = os.path.join(dados_dir or '', nome + '.json')
        EXTRA[nome] = json.load(open(f, encoding='utf-8')) if dados_dir and os.path.exists(f) else None
    if ed.date < TRI_VIRA['1T27']:      # a direção do 1T27 só vai ao ar em abril, depois da temporada do 4T26
        EXTRA['direcao_1t27'] = None
    direcao = EXTRA.get('direcao')
    mats = le_materias(ed)
    nomes, mencoes, gats = le_acoes(ed)
    for a in dados.get('ativos', []):
        nomes.setdefault(a['t'], a['n'])
    w = lambda rel, conteudo: open(os.path.join(out, rel), 'w', encoding='utf-8').write(conteudo)
    P = pagina2

    w('index.html', P(ed, '', 'index.html', 'Trader de Araque · jornal diário do mercado financeiro',
                      capa2(ed, mats, placar), capa=True))
    man = manchete_mat(ed)
    w('noticias/manchete.html', P(ed, '../', 'index.html', f'{ed.manchete} · Trader de Araque',
                                  materia_html(man, mats, '../', ed, manchete=True)))
    for m in mats:
        w(f'noticias/{m["slug"]}.html', P(ed, '../', 'index.html', f'{m["titulo"]} · Trader de Araque',
                                          materia_html(m, mats, '../', ed)))
    for curto, li in ligados(ed):
        w(f'noticias/{slug_ligado(curto)}.html', P(ed, '../', 'index.html', f'{curto} · Trader de Araque',
                                                  pagina_ligado(curto, li, ed, mats)))
    w('noticias.html', '<!DOCTYPE html><meta charset="utf-8"><meta name="robots" content="noindex">'
      '<meta http-equiv="refresh" content="0;url=index.html"><title>Notícias</title>'
      '<a href="index.html">As notícias agora ficam na capa</a>')
    w('busca.html', P(ed, '', '', 'Buscar · Trader de Araque', pagina_busca()))
    w('assets/busca.js', indice_busca(eds, mats, dados, direcao))
    w('edicao.html', P(ed, '', 'edicao.html', 'O jornal · Trader de Araque', pagina_edicao(eds)))
    w('fique-ligado.html', '<!DOCTYPE html><meta charset="utf-8"><meta name="robots" content="noindex">'
      '<meta http-equiv="refresh" content="0;url=index.html"><title>Fique ligado</title>'
      '<a href="index.html">O Fique ligado agora fica na capa</a>')
    w('agenda.html', P(ed, '', 'agenda.html', 'Agenda · Trader de Araque', pagina_agenda(ed)))
    w('cripto.html', P(ed, '', 'cripto.html', 'Cripto · Trader de Araque', pagina_cripto2(eds, mats)))
    cobertos = {a['t']: a for a in dados.get('ativos', [])}
    w('acoes.html', P(ed, '', 'acoes.html', 'Ações · Trader de Araque', pagina_acoes3(ed, dados, nomes, mencoes, direcao)))
    for t in sorted(set(cobertos) | set(mencoes)):
        a = cobertos.get(t)
        if a:
            p, d_, dt_ = preco_acao(a)
            a = dict(a, p=p, d=d_, dt='fech. ' + dt_)
        w(f'acoes/{t}.html', P(ed, '../', 'acoes.html', f'{t} · Trader de Araque',
                               pagina_acao2(t, a, ed, nomes, mencoes, gats, dados)))
    listas = {}
    if direcao:
        listas['4T26'] = pagina_resultados3(direcao)
        for a in direcao['ativos']:
            w(tri_acao('4T26', a['ticker']), P(ed, '../', 'resultados.html', f'Resultado 4T26 de {a["ticker"]} · Trader de Araque',
                                               pagina_resultado3(a, direcao)))
    col, d1 = EXTRA.get('coleta_1t27'), EXTRA.get('direcao_1t27')
    if col or d1:
        os.makedirs(os.path.join(out, 'resultados', '1t27'))
        porcol = {a['t']: a for a in (col or {}).get('ativos', [])}
        listas['1T27'] = pagina_resultados3(d1, '1T27') if d1 else pagina_coleta(col)
        if d1:
            pag = {a['ticker']: pagina_resultado3(a, d1, '1T27', fatos_coleta(porcol[a['ticker']], col) if a['ticker'] in porcol else '')
                   for a in d1['ativos']}
        else:
            pag = {t_: pagina_coleta_acao(a, col) for t_, a in porcol.items()}
        for t_, corpo in pag.items():
            w(tri_acao('1T27', t_), P(ed, '../../', 'resultados.html', f'Resultado 1T27 de {t_} · Trader de Araque', corpo))
    for tr, corpo in listas.items():
        w(tri_pag(tr), P(ed, '', 'resultados.html', f'Resultados do {tr} · Trader de Araque', corpo))
    atual = tri_atual(ed.date)
    w('resultados.html', P(ed, '', 'resultados.html', 'Resultados · Trader de Araque',
                           listas.get(atual) or listas.get('4T26') or pagina_resultados(ed)))
    w('gatilhos.html', P(ed, '', 'gatilhos.html', 'Gatilhos da semana · Trader de Araque', pagina_gatilhos2(eds)))
    w('placar.html', P(ed, '', 'placar.html', 'Placar do Araque · Trader de Araque', pagina_placar2(ed, placar)))
    w('quem-somos.html', P(ed, '', 'quem-somos.html', 'Quem somos · Trader de Araque', pagina_quem()))
    w('como-confere.html', P(ed, '', '', 'Como o Araque confere · Trader de Araque', pagina_como()))
    for e in eds:
        open(os.path.join(out, 'edicoes', e.code + '.html'), 'w', encoding='utf-8').write(com_paginacao(e))
        if e.pdf:
            shutil.copy(e.pdf, os.path.join(out, 'edicoes', 'pdf', e.code + '.pdf'))
    w('CNAME', 'traderdearaque.com.br\n')
    w('robots.txt', 'User-agent: *\nDisallow: /\n' if NOINDEX else 'User-agent: *\nAllow: /\n')
    print(f'Site gerado a partir de {ed.code}: {len(mats)} matérias, {len(cobertos)} ações acompanhadas, '
          f'{len(mencoes)} citadas, {len(eds)} edições, placar {"ok" if placar else "ausente"}, '
          f'preços {"do dia" if EXTRA.get("precos") else "do Banco"}, cripto {"ok" if EXTRA.get("cripto") else "sem dados"}, '
          f'resultados {"da Análise" if direcao else "ausentes"}, '
          f'1T27 {"com direção" if d1 else ("em coleta" if col else "ausente")}.')
    return {'edicao': ed.code}


DIAS_ARQUIVO = 30

FOLIO_CSS = ('<style id="folio-css">.folio{font-family:\'Franklin\',Arial,sans-serif;font-size:11px;letter-spacing:.08em;'
             'text-transform:uppercase;color:#6b6252;text-align:center;border-top:1px solid #cfc6b0;margin:10px 0 0;padding:5px 0 0}'
             '@media print{.folio{display:none}}'
             '@page{@bottom-center{content:"Trader de Araque · %s · página " counter(page) " de " counter(pages);'
             'font-family:Arial,sans-serif;font-size:7pt;letter-spacing:.06em;color:#6b6252}}</style>')


def com_paginacao(ed):
    """Cópia da edição para o site com o número da página no pé de cada página (tela e impressão).
    Se a edição já vier com a paginação do jornal, fica como está."""
    h = ed.raw
    if 'class="folio"' in h:
        return h
    s = BeautifulSoup(h, 'lxml')
    pages = s.select('div.page')
    if not pages:
        return h
    for i, pg in enumerate(pages, 1):
        f = s.new_tag('div', attrs={'class': 'folio'})
        f.string = f'Página {i} de {len(pages)}'
        pg.append(f)
    s.head.append(BeautifulSoup(FOLIO_CSS % ed.code, 'html.parser'))
    return str(s)


def poda_edicoes(ed_dir):
    """Tira do repositório as edições (HTML, PDF e dados) com mais de 30 dias da mais recente.
    Todas continuam guardadas no Google Drive."""
    datas = []
    for f in os.listdir(ed_dir):
        m = re.match(r'(Ed_\d\d_\d\d_\d\d_TA)\.html$', f)
        if m:
            datas.append(ed_date(m.group(1)))
    if not datas:
        return []
    limite = max(datas) - dt.timedelta(days=DIAS_ARQUIVO)
    saiu = []
    for sub, ext in (('', '.html'), ('pdf', '.pdf'), ('dados', '.json')):
        pasta = os.path.join(ed_dir, sub)
        if not os.path.isdir(pasta):
            continue
        for f in os.listdir(pasta):
            m = re.match(r'(Ed_\d\d_\d\d_\d\d_TA)' + re.escape(ext) + '$', f)
            if m and ed_date(m.group(1)) < limite:
                os.remove(os.path.join(pasta, f))
                saiu.append(f)
    if saiu:
        print(f'Edições com mais de {DIAS_ARQUIVO} dias tiradas do site (seguem no Drive): {", ".join(sorted(saiu))}')
    return saiu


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
    poda_edicoes(ed_dir)
    for f in os.listdir(ed_dir):            # número de página nas edições servidas pelo site
        if re.match(r'Ed_\d\d_\d\d_\d\d_TA\.html$', f):
            caminho = os.path.join(ed_dir, f)
            e = Edicao(caminho, os.path.join(ed_dir, 'pdf'))
            novo = com_paginacao(e)
            if novo != e.raw:
                open(caminho, 'w', encoding='utf-8').write(novo)
    for f in os.listdir(ed_dir):
        if f.endswith('.html'):
            shutil.copy(os.path.join(ed_dir, f), os.path.join(src, 'html', f))
    dd = os.path.join(ed_dir, 'dados')
    if os.path.isdir(dd):
        shutil.copytree(dd, os.path.join(src, 'html', 'dados'))
    pdf_dir = os.path.join(ed_dir, 'pdf')
    if os.path.isdir(pdf_dir):
        for f in os.listdir(pdf_dir):
            shutil.copy(os.path.join(pdf_dir, f), os.path.join(src, 'pdf', f))
    out = os.path.join(tmp, 'out')
    dados_dir = os.path.join(repo, '_dados')
    gerar(src, out, dados_dir)
    if os.path.isdir(dados_dir):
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
