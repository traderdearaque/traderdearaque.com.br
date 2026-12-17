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
NAV = [('index.html', 'Capa'), ('edicao.html', 'Edição completa'), ('acoes.html', 'Ações'),
       ('resultados.html', 'Resultados'), ('gatilhos.html', 'Gatilhos'), ('placar.html', 'Placar'),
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
    nav = ''.join(f'<a href="{root}{h}"{" aria-current=page" if h == ativo else ""}>{esc(n)}</a>' for h, n in NAV)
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
<p class="contato">Fale com o Araque: <a href="mailto:contato@traderdearaque.com.br">contato@traderdearaque.com.br</a></p>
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
<p>Sugestão, crítica, errata ou só para dizer que o palpite de ontem foi um desastre: <a href="mailto:contato@traderdearaque.com.br">contato@traderdearaque.com.br</a>. A gente lê tudo, e as melhores reclamações viram tirada.</p>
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


def gerar(edicoes_dir, out):
    hdir, pdir = os.path.join(edicoes_dir, 'html'), os.path.join(edicoes_dir, 'pdf')
    eds = [Edicao(os.path.join(hdir, f), pdir) for f in os.listdir(hdir) if re.match(r'Ed_\d\d_\d\d_\d\d_TA\.html$', f)]
    eds.sort(key=lambda e: e.date, reverse=True)
    ed = eds[0]
    if os.path.exists(out):
        shutil.rmtree(out)
    os.makedirs(os.path.join(out, 'noticias'))
    os.makedirs(os.path.join(out, 'acoes'))
    os.makedirs(os.path.join(out, 'edicoes', 'pdf'))

    faces, jornal_css = extrai_assets(ed, out)
    open(os.path.join(out, 'assets', 'site.css'), 'w', encoding='utf-8').write(
        faces + '\n' + jornal_css + '\n' + SITE_CSS)

    mats = le_materias(ed)
    nomes, mencoes, gats = le_acoes(ed)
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
    w('acoes.html', pagina(ed, '', 'acoes.html', 'Ações · Trader de Araque', pagina_acoes(ed, nomes, mencoes, gats)))
    for t in mencoes:
        w(f'acoes/{t}.html', pagina(ed, '../', 'acoes.html', f'{t} · Trader de Araque',
                                    pagina_acao(t, ed, nomes, mencoes, gats, mats)))
    w('gatilhos.html', pagina(ed, '', 'gatilhos.html', 'Gatilhos da semana · Trader de Araque', pagina_gatilhos(ed)))
    w('resultados.html', pagina(ed, '', 'resultados.html', 'Resultados · Trader de Araque', pagina_resultados(ed)))
    w('placar.html', pagina(ed, '', 'placar.html', 'Placar do Araque · Trader de Araque', pagina_placar(ed)))
    w('quem-somos.html', pagina(ed, '', 'quem-somos.html', 'Quem somos · Trader de Araque', pagina_quem()))
    for e in eds:
        shutil.copy(e.path, os.path.join(out, 'edicoes', e.code + '.html'))
        if e.pdf:
            shutil.copy(e.pdf, os.path.join(out, 'edicoes', 'pdf', e.code + '.pdf'))
    w('CNAME', 'traderdearaque.com.br\n')
    print(f'Site gerado a partir de {ed.code}: {len(mats)} matérias, {len(mencoes)} ações, {len(eds)} edições.')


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
    gerar(src, out)
    manter = {'edicoes', 'CNAME', 'README.md', '.nojekyll', '_ferramentas', '.git'}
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
    ap.add_argument('--repo', help='pasta do repositório traderdearaque.com.br (modo da tarefa diária)')
    a = ap.parse_args()
    if a.repo:
        gerar_no_repo(a.repo)
    else:
        gerar(a.edicoes, a.out)


if __name__ == '__main__':
    main()
