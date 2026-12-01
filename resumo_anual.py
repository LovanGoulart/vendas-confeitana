from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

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


def tabela_excel(ano, indicadores, secoes):
    livro = Workbook()
    livro.remove(livro.active)
    dinheiro = '"R$" #,##0.00'

    def criar_aba(nome, colunas, larguras):
        aba = livro.create_sheet(nome)
        aba.sheet_view.showGridLines = False
        aba.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(colunas))
        aba.cell(1, 1, f'{nome} · {ano}').font = Font(bold=True, size=16, color='18573C')
        aba.row_dimensions[1].height = 30
        aba.append(colunas)
        for celula, largura in zip(aba[2], larguras):
            celula.font = Font(bold=True, color='FFFFFF')
            celula.fill = PatternFill('solid', fgColor='176B45')
            aba.column_dimensions[get_column_letter(celula.column)].width = largura
        aba.freeze_panes = 'B3'
        return aba

    def decimal_br(valor):
        return Decimal(str(valor).replace('.', '').replace(',', '.'))

    geral = criar_aba('Resumo', ['Indicador', 'Resultado'], [33, 22])
    for nome, unidade, valor in indicadores:
        geral.append([nome, decimal_br(valor)])
        celula = geral.cell(geral.max_row, 2)
        celula.number_format = dinheiro if unidade else ('#,##0.00' if ',' in str(valor) else '#,##0')

    nomes = ['Mês', 'Dia da semana', 'Produto', 'Cliente', 'Cliente']
    for (titulo, linhas), rotulo in zip(secoes, nomes):
        aba = criar_aba(titulo, [rotulo, 'Total vendido', 'Unidades', 'Dias com venda', 'Média por dia ativo'],
                        [34, 20, 14, 19, 24])
        for nome, valor, unidades, dias, media in linhas:
            aba.append([nome, decimal_br(valor), unidades, dias, decimal_br(media)])
            linha = aba.max_row
            aba.cell(linha, 1).data_type = 's'
            for coluna in (2, 5):
                aba.cell(linha, coluna).number_format = dinheiro
        if linhas:
            aba.auto_filter.ref = f'A2:E{aba.max_row}'
    arquivo = BytesIO()
    livro.save(arquivo)
    return arquivo.getvalue()
