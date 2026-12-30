#!/usr/bin/env python3
"""Régua do Bitcoin do Placar do Araque: faixa para o dia seguinte e direção só com sinal forte.

Uso (tarefa do jornal, todo dia, com a leitura das 5h de Brasília):
  python3 btc_regra.py --repo <repo> --add 2026-12-30=48566.10        (fechamento diário, 00h UTC; repita se faltar mais de um)
  python3 btc_regra.py --repo <repo> --aprox 2026-12-30=48557         (sem o fechamento oficial: leitura das 5h; troque depois com --add)
  python3 btc_regra.py --repo <repo> --data 2026-12-31 --preco 48700 --placar <placar mais recente>

Faixa (24 h): leitura ± 1,3 × oscilação diária típica dos últimos 20 dias (mediana dos movimentos ÷ 0,6745, que não se
deixa inflar por um dia de queda ou alta fora do comum). Meta: acertar perto de 75% das vezes.
Direção (3 dias): só quando o movimento de 5 dias e a média de 20 dias apontam para o mesmo lado E o movimento de 5 dias
passa de 1 desvio (desvio diário dos últimos 20 dias × raiz de 5). Fora disso: neutro, não pontua. Um palpite de direção
aberto por vez.
Teste em 30/12/2026: faixa 76% em 230 pregões do IBIT e 75% em 24 dias do BTC; direção, um palpite por vez, 19 de 30 no
IBIT e 1 de 3 no BTC. É amostra pequena: revisar a régua a cada 3 meses.
"""
import argparse, datetime as dt, json, math, os, statistics as st, sys

ap = argparse.ArgumentParser()
ap.add_argument('--repo', required=True)
ap.add_argument('--add', action='append', default=[])
ap.add_argument('--aprox', action='append', default=[])
ap.add_argument('--data')
ap.add_argument('--preco', type=float)
ap.add_argument('--placar')
a = ap.parse_args()
arq = os.path.join(a.repo, '_dados', 'btc_diario.json')
d = json.load(open(arq, encoding='utf-8'))
F, X = d['fechamentos'], d.setdefault('aproximados', [])
for lista, aprox in ((a.aprox, True), (a.add, False)):
    for item in lista:
        dia, v = item.split('=')
        dt.date.fromisoformat(dia)
        v = float(v)
        ant = [F[k] for k in sorted(F) if k < dia][-1:]
        if ant and abs(math.log(v / ant[0])) > .25:
            sys.exit(f'Parado: {dia}={v} difere mais de 25% do dia anterior ({ant[0]}). Confira o número e a data.')
        if aprox and dia in F and dia not in X:
            continue
        F[dia] = v
        if aprox and dia not in X:
            X.append(dia)
        if not aprox and dia in X:
            X.remove(dia)
if a.add or a.aprox:
    d['fechamentos'] = {k: F[k] for k in sorted(F)[-120:]}
    json.dump(d, open(arq, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
if a.preco is None:
    sys.exit(0)
if not a.data:
    sys.exit('Parado: informe --data (a data da edição).')
hoje = dt.date.fromisoformat(a.data)
dias = [(hoje - dt.timedelta(days=k)).isoformat() for k in range(21, 0, -1)]
falta = [x for x in dias if x not in F]
if falta:
    sys.exit('Parado: faltam os fechamentos de ' + ', '.join(falta) + '. Acrescente com --add (ou --aprox) e rode de novo.')
C = [F[x] for x in dias]
if abs(math.log(a.preco / C[-1])) > .25:
    sys.exit(f'Parado: a leitura {a.preco} difere mais de 25% do último fechamento ({C[-1]}).')
R = [math.log(C[i] / C[i - 1]) for i in range(1, 21)]
larg = 1.3 * st.median(abs(x) for x in R) / .6745
lo, hi = (round(a.preco * (1 + s * larg) / 10) * 10 for s in (-1, 1))
media = (sum(C[-19:]) + a.preco) / 20
mov = math.log(a.preco / C[-5])
corte = st.pstdev(R) * 5 ** .5
lado = 'neutro'
if (mov > 0) == (a.preco > media) and abs(mov) >= corte:
    lado = 'alta' if mov > 0 else 'baixa'
aberto = []
if a.placar:
    p = json.load(open(a.placar, encoding='utf-8'))
    aberto = [x for x in p.get('pendentes', []) if x.get('tipo') == 'cripto' and x.get('conferir_em', '') > hoje.isoformat()]
us = lambda v: 'US$ ' + f'{v:,.0f}'.replace(',', '.')
br = lambda x: x.strftime('%d/%m/%Y')
am, d3 = hoje + dt.timedelta(days=1), hoje + dt.timedelta(days=3)
saida = {
    'leitura': a.preco,
    'faixa': {'piso': lo, 'teto': hi, 'largura_pct': round(100 * larg, 1), 'conferir_em': am.isoformat(),
              'regra': f'BTC entre {us(lo)} e {us(hi)} na leitura de {br(am)}, às 5h (horário de Brasília); fonte e horário citados na edição'},
    'sinal': lado,
    'por_que': {'movimento_5_dias_pct': round(100 * (math.exp(mov) - 1), 1), 'corte_pct': round(100 * (math.exp(corte) - 1), 1),
                'media_20_dias': round(media), 'preco_acima_da_media': a.preco > media},
    'direcao_aberta': [f'{x.get("vies")} ({x.get("origem")}), confere em {x.get("conferir_em")}' for x in aberto],
    'abrir_pendente_de_direcao': lado != 'neutro' and not aberto,
}
if saida['abrir_pendente_de_direcao']:
    saida['direcao'] = {'vies': lado, 'conferir_em': d3.isoformat(),
                        'regra': f'BTC {"acima" if lado == "alta" else "abaixo"} de {us(a.preco)} na leitura de {br(d3)}, às 5h '
                                 '(horário de Brasília); fonte e horário citados na edição'}
print(json.dumps(saida, ensure_ascii=False, indent=1))
