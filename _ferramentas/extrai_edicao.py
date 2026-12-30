#!/usr/bin/env python3
"""Arquivo de dados da edição do Trader de Araque.

Uso (tarefa do jornal, depois de gerar o HTML):
    python3 extrai_edicao.py <Ed_DD_MM_AA_TA.html> <saida.json>
Lê a edição pronta, grava um JSON com o que o site usa (manchete, linha fina, Bom dia do Araque,
Fique ligado, cotações, gatilhos, palpite e o quadro do Bitcoin) e CONFERE se nada essencial ficou
vazio. Se faltar algo, sai com erro e lista o que falta: a tarefa corrige a edição antes de publicar.
O site (build_site.py) lê esse JSON; se ele não existir, extrai os mesmos campos do HTML.
"""
import json, re, sys
from bs4 import BeautifulSoup

VERSAO = 1


def _t(el):
    return re.sub(r'\s+', ' ', el.get_text(' ')).strip() if el else ''


def _sem_bomdia(el):
    import copy
    el = copy.copy(el)
    for b in el.select('.bomdia'):
        b.decompose()
    return el


def linha_fina(lede, lim=230):
    t = _t(lede)
    m = re.match(r'(.{40,%d}?[.!?])(\s|$)' % lim, t)
    if m:
        return m.group(1)
    return t if len(t) <= lim else t[:lim].rsplit(' ', 1)[0] + '…'


def extrai(html, codigo):
    s = BeautifulSoup(html, 'lxml')
    d = {'versao': VERSAO, 'codigo': codigo}
    h = s.select_one('.headline')
    d['manchete'] = _t(h)
    lede = s.select_one('article.lead .lede')
    d['linha_fina'] = linha_fina(lede) if lede else ''
    b = s.select_one('.bomdia')
    d['bom_dia'] = re.sub(r'^\s*Bom dia do Araque\s*:?\s*', '', _t(b), flags=re.I).strip() if b else ''
    nota = s.select_one('.datanote')
    d['nota_editor'] = _t(_sem_bomdia(nota)).replace('Nota do editor:', '').strip() if nota else ''
    lig = s.select_one('.ligado')
    itens = [li.decode_contents().strip() for li in lig.select('li')] if lig else []
    d['ligado'] = [i for i in itens if 'nada que mereça alarme' not in i.lower()]
    curtos = []
    for li in (lig.select('li') if lig else []):
        if 'nada que mereça alarme' in _t(li).lower():
            continue
        b = li.find(['b', 'strong'])
        c = _t(b) if b else _t(li).split(':')[0]
        curtos.append(c.rstrip(':').strip())
    d['ligado_curto'] = curtos
    cot = []
    for t in s.select('.ticker .tk'):
        g = lambda c: _t(t.select_one('.' + c))
        dc = 'up' if t.select_one('.d.up') else ('dn' if t.select_one('.d.dn') else 'fl')
        cot.append({'k': g('l'), 'v': g('v'), 'var': g('d'), 'cls': dc, 'obs': g('s')})
    d['cotacoes'] = cot
    gats = []
    for g in s.select('.gat'):
        hd = g.select_one('.hd')
        tk = _t(hd.select_one('.tk')) if hd else ''
        lados = [_t(x) for x in hd.select('.lado')] if hd else []
        ttl = _t(hd.select_one('.ttl')) if hd and hd.select_one('.ttl') else ''
        corpo = g.select_one('.bd') or g
        txt = _t(corpo)
        gats.append({'tema': tk, 'vies': lados, 'titulo': ttl, 'texto': txt, 'data_evento': g.get('data-evento', '')})
    d['gatilhos'] = gats
    pal = s.select_one('.box.palpite')
    d['palpite'] = _t(pal)[:600] if pal else ''
    cripto = {}
    h3 = next((x for x in s.select('h3.art') if 'bitcoin' in _t(x).lower()), None)
    if h3:
        cripto['titulo'] = _t(h3)
        el = h3
        for _ in range(25):
            el = el.find_next_sibling()
            if el is None or (el.name == 'h3'):
                break
            tx = _t(el)
            if el.name == 'table':
                cripto['quadro'] = [[_t(c) for c in tr.find_all(['td', 'th'])] for tr in el.select('tr')]
            elif tx.startswith('Leitura gráfica'):
                cripto['leitura'] = tx
            elif 'vies' in (el.get('class') or []) or tx.startswith('Viés do Araque'):
                cripto['vies'] = tx
            elif el.name == 'p' and 'texto' not in cripto and len(tx) > 60:
                cripto['texto'] = tx
    d['cripto'] = cripto
    return d


def confere(d):
    falta = []
    for k in ('manchete', 'linha_fina', 'bom_dia'):
        if not d.get(k):
            falta.append(k)
    if len(d.get('cotacoes', [])) < 8:
        falta.append('cotacoes (menos de 8 no painel)')
    if len(d.get('gatilhos', [])) > 6:
        falta.append(f'gatilhos (são {len(d.get("gatilhos", []))}; o máximo é 6)')
    c = d.get('cripto', {})
    for k in ('quadro', 'leitura', 'vies'):
        if not c.get(k):
            falta.append('cripto.' + k)
    if c.get('vies') and not re.search(r'(?i)faixa.{0,80}US\$ [\d.]+ (?:a|e) US\$ [\d.]+', c['vies']):
        falta.append('cripto.vies sem a faixa do Bitcoin ("Faixa para amanhã, às 5h: de US$ X a US$ Y")')
    proib = re.compile(r'(?i)a confirmar|não localiz|\bn/d\b|sem dado')
    tudo = json.dumps(d, ensure_ascii=False)
    if proib.search(tudo):
        falta.append('texto com lacuna proibida: ' + proib.search(tudo).group(0))
    return falta


if __name__ == '__main__':
    src, out = sys.argv[1], sys.argv[2]
    codigo = re.search(r'(Ed_\d\d_\d\d_\d\d_TA)', src).group(1)
    d = extrai(open(src, encoding='utf-8').read(), codigo)
    falta = confere(d)
    json.dump(d, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    if falta:
        sys.exit('Arquivo de dados com problema: ' + '; '.join(falta))
    print(f'{out}: ok ({len(d["cotacoes"])} cotações, {len(d["gatilhos"])} gatilhos, {len(d["ligado"])} no Fique ligado)')
