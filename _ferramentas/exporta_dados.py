#!/usr/bin/env python3
"""Gera <repo>/_dados/ativos.json (versão pública) a partir do dados.json do Banco de dados 4T26.

Uso: python3 exporta_dados.py <caminho do dados.json> <repo>

Só passa o que pode ir a público: preço, variações, faixa de 52 semanas, resumo, visão de longo prazo,
fatos a favor e contra, fundamentos, fatos do trimestre e o placar de direção do balanço (−5 a +5).
NUNCA passa preço de entrada, alvo, saída, stop, notas internas ou qualquer texto que fale em call/put.
A data confirmada do balanço entra só quando o campo bal.data_confirmada existir no dados.json.
"""
import json, os, re, sys

PROIBIDO = re.compile(r'(?i)\b(call|put)\b|compra em|alvo|sai se|\bnota\b|acionad|encerrad|stop|gatilho|entrada|candidata')


def ok(t):
    return bool(t) and not PROIBIDO.search(t)


def exporta(origem, repo):
    d = json.load(open(origem, encoding='utf-8'))
    meta = d.get('meta', {})
    m = re.search(r'fechamento de [^,]*?(\d\d/\d\d/\d{4})', meta.get('precos', ''))
    out = {'atualizado': meta.get('atualizado', ''),
           'precos': f'fechamento de {m.group(1)} (Fundamentus)' if m else 'último fechamento (Fundamentus)',
           'fonte': 'Banco de dados 4T26 do Trader de Araque', 'ativos': []}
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
            'bal': {'placar': b.get('placar'), 'revisado': b.get('atual'),
                    'criterios': [[c, t] for c, t in zip(b.get('c', []), b.get('tx', [])) if ok(t)],
                    'olhar': [t for t in b.get('olhar', []) if ok(t)],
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


if __name__ == '__main__':
    exporta(sys.argv[1], sys.argv[2])
