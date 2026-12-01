import csv
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import StringIO

MESES = 'Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro'.split()
SEMANA = 'Segunda-feira Terça-feira Quarta-feira Quinta-feira Sexta-feira Sábado Domingo'.split()


class Totais:
    def __init__(self):
        self.valor = Decimal(0)
        self.unidades = 0
        self.dias = set()

    def somar(self, valor, unidades, dia):
        self.valor += valor
        self.unidades += unidades
        self.dias.add(dia)


def numero(valor):
    return format(Decimal(valor).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), ',.2f').translate(str.maketrans(',.', '.,'))


def calcular(vendas):
    geral = Totais()
    grupos = [defaultdict(Totais) for _ in range(5)]
    credito = Decimal(0)
    for venda in vendas:
        dia = date.fromisoformat(venda.data_iso)
        valor = Decimal(str(venda.total)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        unidades = venda.quantidade
        geral.somar(valor, unidades, dia)
        nome = ' '.join(venda.cliente.split()).casefold() or 'sem identificação'
        produto = ' '.join(venda.produto_nome.split()).casefold()
        for indice, chave in ((0, MESES[dia.month-1]), (1, SEMANA[dia.weekday()]),
                              (2, produto.title()), (3 if venda.is_fiado else 4, nome.title())):
            grupos[indice][chave].somar(valor, unidades, dia)
        if venda.is_fiado:
            credito += valor

    dias = len(geral.dias)
    def media(valor, divisor):
        return numero(valor / divisor) if divisor else '0,00'

    indicadores = [
        ('Total vendido', 'R$', numero(geral.valor)),
        ('Média por dia de venda', 'R$', media(geral.valor, dias)),
        ('Unidades vendidas', '', geral.unidades),
        ('Dias com vendas', '', dias),
        ('Unidades por dia de venda', '', media(Decimal(geral.unidades), dias)),
        ('Meses com vendas', '', len(grupos[0])),
        ('Vendas à vista', 'R$', numero(geral.valor - credito)),
        ('Vendas fiadas', 'R$', numero(credito)),
        ('Preço médio por unidade', 'R$', media(geral.valor, geral.unidades)),
    ]
    secoes = []
    for i, titulo in enumerate(('Meses', 'Dias da semana', 'Produtos', 'Clientes no fiado', 'Clientes à vista')):
        def ordem(item):
            nome, t = item
            return (-t.unidades, -t.valor, nome) if i == 2 else (-t.valor, -t.unidades, nome)
        linhas = [(nome, numero(t.valor), t.unidades, len(t.dias), media(t.valor, len(t.dias)))
                  for nome, t in sorted(grupos[i].items(), key=ordem)]
        secoes.append((titulo, linhas))
    return indicadores, secoes


def tabela_csv(ano, indicadores, secoes):
    arquivo = StringIO()
    tabela = csv.writer(arquivo, delimiter=';')
    tabela.writerow(['Ano', 'Grupo', 'Indicador ou nome', 'Valor', 'Unidade', 'Total vendido (R$)',
                     'Unidades vendidas', 'Dias com vendas', 'Média por dia com venda (R$)'])
    for nome, unidade, valor in indicadores:
        tabela.writerow([ano, 'Geral', nome, valor, unidade, '', '', '', ''])
    for titulo, linhas in secoes:
        for nome, *valores in linhas:
            if nome.startswith(('=', '+', '-', '@')):
                nome = "'" + nome
            tabela.writerow([ano, titulo, nome, '', '', *valores])
    return '\ufeff' + arquivo.getvalue()
