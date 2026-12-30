#!/usr/bin/env python3
"""Gera <repo>/_dados/ativos.json (versão pública) a partir do dados.json do Banco de dados 4T26.

Uso: python3 exporta_dados.py <caminho do dados.json> <repo>
     python3 exporta_dados.py <caminho do dados.json do 1T27> <repo> --coleta
       (grava <repo>/_dados/coleta_1t27.json: os fatos do trimestre em coleta, para a página Resultados do 1T27)

Só passa o que pode ir a público: preço, variações, faixa de 52 semanas, resumo, visão de longo prazo,
fatos a favor e contra, fundamentos, fatos do trimestre, o que olhar no balanço e a reação histórica.
NUNCA passa preço de entrada, alvo, saída, stop, notas internas, o placar/critérios internos do balanço
(bal.placar, bal.c, bal.tx, bal.atual, bal.placar/vies) ou qualquer texto que fale em call/put.
A data confirmada do balanço entra só quando o campo bal.data_confirmada existir no dados.json.
"""
import json, os, re, sys

PROIBIDO = re.compile(r'(?i)\b(call|put)\b|compra em|alvo|sai se|\bnota\b|acionad|encerrad|stop|gatilho|entrada|candidata')


def ok(t):
    return bool(t) and not PROIBIDO.search(t)


def exporta(origem, repo):
    d = json.load(open(origem, encoding='utf-8'))
    meta = d.get('meta', {})
    m = re.search(r'fechamento de .{0,40}?(\d\d/\d\d/\d{4})', meta.get('precos', ''))
    out = {'atualizado': meta.get('atualizado', ''),
           'precos': f'fechamento de {m.group(1)}' if m else 'último fechamento',
           'fonte': f'Banco de dados {meta.get("trimestre", "4T26")} do Trader de Araque', 'ativos': []}
    for x in d['ativos']:
        b = x.get('bal', {})
        out['ativos'].append({
            't': x['t'], 'n': x['n'], 'setor': x.get('setor', ''),
            'p': x.get('p'), 'd': x.get('d'), 'dt': x.get('dt', ''), 'mes': x.get('mes'), 'a12': x.get('a12'),
            'd30': x.get('d30'), 'lo': x.get('lo'), 'hi': x.get('hi'),
            'resumo': x.get('x_resumo') if ok(x.get('x_resumo')) else '',
            'lp': (x.get('lp') or {}).get('st', ''),
            'pos': [t for t in (x.get('x_pos') or []) if ok(t)],
            'neg': [t for t in (x.get('x_neg') or []) if ok(t)],
            'fund': x.get('x_f') or {}, 'fund_dt': x.get('x_fdt') or '',
            'ev': [[dt, t] for dt, t in x.get('ev', []) if ok(t)],
            'bal': {'olhar': [t for t in b.get('olhar', []) if ok(t)],
                    'reacao': b.get('reac') if ok(b.get('reac')) else '',
                    'data_confirmada': b.get('data_confirmada')},
        })
    s = json.dumps(out, ensure_ascii=False)
    sobra = PROIBIDO.findall(s)
    if sobra:
        sys.exit(f'Parado: termos proibidos na exportação: {sobra[:5]}')
    os.makedirs(os.path.join(repo, '_dados'), exist_ok=True)
    json.dump(out, open(os.path.join(repo, '_dados', 'ativos.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'ativos.json: {len(out["ativos"])} ativos, dados de {out["atualizado"]}')


def exporta_coleta(origem, repo):
    """Versão pública do trimestre em coleta (ex.: 1T27): só fatos, datas confirmadas e médias. Sem direção nem nota."""
    d = json.load(open(origem, encoding='utf-8'))
    meta = d['meta']
    tri = meta.get('trimestre')
    if not tri or not re.fullmatch(r'[1-4]T\d\d', tri):
        sys.exit('Parado: meta.trimestre ausente ou inválido (esperado algo como 1T27).')
    lst = lambda v: [t for t in (v or []) if ok(t)]
    out = {'trimestre': tri, 'periodo': meta.get('periodo', ''), 'atualizado': meta.get('atualizado', ''),
           'medias': [m for m in d.get('medias', []) if any(m.get(k) is not None for k in m if re.fullmatch(r'[1-4]T\d\d', k))],
           'ativos': []}
    for x in d['ativos']:
        b = x.get('bal', {})
        r4 = b.get('r4t26')
        out['ativos'].append({
            't': x['t'], 'n': x['n'], 'setor': x.get('setor', ''), 'base': x.get('base') or {}, 'tri': x.get('tri'),
            'vem': lst(x.get('x_vem')), 'pos': lst(x.get('x_pos')), 'neg': lst(x.get('x_neg')),
            'ev': [[dt, t] for dt, t in x.get('ev', []) if ok(t)], 'olhar': lst(b.get('olhar')),
            'r4t26': lst([r4] if isinstance(r4, str) else r4), 'ref': b.get('d1t26', ''),
            'data_confirmada': b.get('data_confirmada'), 'horario': b.get('horario')})
    s = json.dumps(out, ensure_ascii=False)
    sobra = PROIBIDO.findall(s)
    if sobra:
        sys.exit(f'Parado: termos proibidos na exportação: {sobra[:5]}')
    nome = f'coleta_{tri.lower()}.json'
    os.makedirs(os.path.join(repo, '_dados'), exist_ok=True)
    json.dump(out, open(os.path.join(repo, '_dados', nome), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'{nome}: {len(out["ativos"])} ativos, dados de {out["atualizado"]}')


if __name__ == '__main__':
    if '--coleta' in sys.argv:
        a = [x for x in sys.argv[1:] if x != '--coleta']
        exporta_coleta(a[0], a[1])
    else:
        exporta(sys.argv[1], sys.argv[2])
