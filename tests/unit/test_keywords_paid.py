"""A proof that a bill was paid repeats the bill, and never lands with the bills.

It stays in triage, like every receipt.  The two sides are tested together: what is still to
be paid is filed as a bill, whatever it says about receipts.  Every text here is invented,
and the numbers in it belong to nobody.
"""

from __future__ import annotations

import pytest

from ordo.classify.keywords import read_words

#: Paid, and each repeats most of the fields of what it paid.
PAID = {
    "tax-authority-pt": """
Receita Federal do Brasil
Comprovante de Arrecadação
Consta nos sistemas de controle da Receita Federal o pagamento abaixo
Contribuinte: Oficina Beira Rio Ltda        CNPJ 12.345.678/0001-90
Tipo de documento: DARF
Número do documento de arrecadação 07.16.26300.1234567-8
Período de apuração 31/10/2026        Data de vencimento 19/11/2026
Código da receita 2089        IRPJ - Lucro presumido
Valor do principal 1.230,00
Valor da multa 0,00
Valor dos juros 0,00
Valor total do documento 1.230,00
Banco / Agência arrecadadora 001 / 1234
Data da arrecadação 18/11/2026
""",
    "vehicle-tax-pt": """
BANCO MODELO S/A            18/01/2026 10:21:33
COMPROVANTE DE PAGAMENTO DE IPVA
AUTOATENDIMENTO
Cliente: Marina Tavares     Agência 1234-5   Conta 67890-1
Convênio SEFA - GR
82670000001-2 34560000000-7 12345678901-2 23456789012-3
Renavam 00123456789         Placa ABC1D23
IPVA/2026        Cota única
Data de vencimento 20/01/2026
Valor total 1.482,30
Em caso de pagamento em dia não útil, a liquidação ocorrerá no dia útil seguinte
Autenticação 1.A2B.3C4.D5E.6F7
""",
    "property-tax-pt": """
Prefeitura Municipal de Vila Serena
Secretaria da Fazenda
Certidão de Pagamento
Imposto Predial e Territorial Urbano - exercício 2026
Inscrição imobiliária 012.345.0067
Contribuinte Rui Barreto
Parcela 03/10      Vencimento 10/04/2026
Valor da parcela 187,45   Multa 0,00   Juros de mora 0,00
Data de pagamento 09/04/2026      Banco 104      Agência 0321
Valor arrecadado 187,45
""",
    "utility-bank-pt": """
Comprovante de Pagamento de Contas
Concessionária: Energia do Vale Distribuidora
Unidade consumidora 3004-5
Mês de referência 11/2026
Código de barras 82670000001-2 34560000000-7 12345678901-2 23456789012-3
Data de vencimento 15/12/2026
Valor do documento R$ 214,87
Data do pagamento 11/12/2026
Valor pago R$ 214,87
Autenticação bancária 0A1B2C3D4E5F
""",
    "utility-company-pt": """
Águas da Serra Saneamento
Espelho de fatura quitada
Conta de água e esgoto     Matrícula 55210
Hidrômetro A12B3456   Leitura anterior 812   Leitura atual 829
Consumo faturado 17 metros cúbicos
Tarifa de esgoto 41,20
Data de vencimento 08/12/2026     Total da fatura R$ 126,90
Situação: Paga
Data do pagamento: 07/12/2026
""",
    "boleto-pt": """
BANCO MODELO
COMPROVANTE DE PAGAMENTO DE BOLETOS
Cliente: Condomínio Jardim das Acácias
00190.00009 01234.567890 12345.678901 1 23450000012345
Beneficiário: Editora Campo Belo Ltda
CNPJ/CPF do pagador 123.456.789-09
Nosso número 000123456
Data de vencimento 10/12/2026
Data do pagamento 09/12/2026
Valor do documento 123,45
Valor do desconto/abatimento 0,00
Valor dos juros/mora 0,00
Valor cobrado 123,45
Nr. autenticação 1.234.ABC.567.DEF
""",
    "condominium-pt": """
Administradora Lar Certo
Confirmação de recebimento
Recebemos o pagamento da taxa condominial abaixo
Condomínio Edifício Aurora   Unidade 42   Bloco B
Cota condominial 11/2026      Vencimento 10/11/2026
Taxa de condomínio 540,00   Fundo de reserva 27,00   Rateio 12,00
Nosso número 0099887
Valor do documento R$ 579,00
Pago em 09/11/2026
""",
    "rent-pt": """
Imobiliária Porto Novo
Comprovante de Pagamento de Aluguel
Locatário: Davi Moura        Locador: Ivone Prates
Imóvel: Rua das Laranjeiras, 10, apto 3
Mês de referência novembro/2026    Vencimento 05/11/2026
Aluguel 1.500,00   Condomínio 320,00   IPTU parcela 9/10  74,00
Valor do documento R$ 1.894,00
Data do pagamento 04/11/2026
Valor pago R$ 1.894,00
""",
    "fee-pt": """
Tesouro Nacional
Comprovante de Pagamento de GRU
Guia de Recolhimento da União
Unidade gestora 110060      Código de recolhimento 18822-0
Contribuinte: Helena Duarte     CPF 123.456.789-09
Número de referência 20260001    Competência 11/2026
Vencimento 30/11/2026
Valor do principal 85,00
Outras deduções 0,00   Outros acréscimos 0,00
Valor total 85,00
Data do pagamento 25/11/2026
Operação realizada com sucesso
""",
    "tax-treasurer-en": """
Marlow County Treasurer
Property Tax Receipt
Tax year 2026          Parcel number 014-220-31
Property owner: Dana Whitlock
Assessed value 212,000     First installment
Due date 12/10/2026
Tax due 1,204.55    Late charge 0.00
Total due 1,204.55
Amount paid 1,204.55
Date paid 12/02/2026
""",
    "council-tax-en": """
Northbrook Borough Council
Council Tax payment confirmation
Account number 70012345       Valuation band C
Council Tax 2026 to 2027      Instalment 8 of 10
Instalment payable 1 November 2026    £148.00
Balance due before this payment £444.00
Payment received on 28 October 2026
Amount paid £148.00
Receipt number TELE 01000042
""",
    "utility-en": """
Lakeside Water District
Payment Receipt
Account number 5500-21       Service address 14 Mill Road
Billing period 10/01/2026 - 10/31/2026
Previous reading 4410   Present reading 4478   Usage 68
Water 31.20    Sewer 22.10    Stormwater 4.00
Amount due $57.30       Due date 11/20/2026
Payment date 11/14/2026
Payment amount $57.30
Your payment has been posted to your account
Confirmation number 90331
""",
    "rent-en": """
Receipt for Rent Paid
Harbour View Lettings
Received from: Tom Ashdown
Rented premises: Flat 3, 21 Quay Street
Rental for the period 1 November 2026 to 30 November 2026
Rent due 1 November 2026     £950.00
Service charge £40.00
Balance due £0.00
Sum of: nine hundred and ninety pounds
Date paid 30 October 2026    Amount paid £990.00
""",
    "fee-en": """
City of Fairmont - Permits Office
Fee payment receipt
Permit fee for application BP-2026-118
Invoice number 55120     Due date 11/30/2026
Plan review fee 120.00
Inspection fee 85.00
Total due 205.00
Total paid 205.00
Paid on 11/18/2026 by card
Transaction number 4410092
""",
    "fine-pt": """
Departamento Estadual de Trânsito
Consulta de multa
Comprovante de pagamento de multas e taxas
Auto de infração 1C884210-3     Vencimento 30/09/2026
Valor original 130,16     Valor com desconto 104,13
Situação da multa: PAGA
Data do pagamento 21/09/2026
Valor arrecadado R$ 104,13
""",
    # These are headed as a bill, or name it first.
    "tax-heading-second-pt": """
Documento de Arrecadação do Simples Nacional
COMPROVANTE DE RECOLHIMENTO
CNPJ 12.345.678/0001-90     Razão social Padaria Sol Nascente
Período de apuração outubro/2026
Data de vencimento 20/11/2026
Pagar este documento até 20/11/2026
Valor total do documento R$ 412,50
Informações da arrecadação
Data do pagamento: 19/11/2026
Banco/Agência 104 / 0321
Valor pago R$ 412,50
""",
    "tax-extract-pt": """
Extrato do DAS
Documento de Arrecadação do Simples Nacional
Nº do DAS 07.20.26300.7654321-0
Período de apuração 10/2026       Data de vencimento 20/11/2026
Principal 398,10   Multa 0,00   Juros 0,00   Total 398,10
Valor total do documento R$ 398,10
Informações de arrecadação do DAS gerado
Data de arrecadação 20/11/2026
Valor arrecadado R$ 398,10
""",
    "tax-bill-heading-first-en": """
Real Estate Tax Bill
PAYMENT CONFIRMATION
Parcel number 88-1204-7      Tax year 2026
Assessed value 198,400
Total amount due 986.10      Due by November 30, 2026
Your payment has been processed
Payment date: 11/21/2026
Confirmation number 7741200
Payment amount $986.10
""",
    "invoice-en": """
Hollis & Reed Joinery
Confirmation of payment
Invoice number 2041     Invoice date 3 November 2026
Bill to: Priya Nair
Fitted shelving, supply and fit   640.00
Subtotal 640.00   VAT 128.00
Invoice total £768.00
Payment terms net 30, due by 3 December 2026
We have received your payment of £768.00 on 20 November 2026 by bank transfer
""",
}

#: Still to be paid, though each speaks of a receipt or of a payment.
TO_PAY = {
    "tax-pt": """
Documento de Arrecadação de Receitas Federais
DARF
Período de apuração 31/10/2026     Código da receita 2089
Número do documento de arrecadação 07.16.26300.1234567-8
Data de vencimento 19/11/2026
Pagar este documento até 19/11/2026
Valor do principal 1.230,00
Valor total do documento 1.230,00
82670000001-2 34560000000-7 12345678901-2 23456789012-3
Guarde este documento com o comprovante de pagamento
AUTENTICAÇÃO MECÂNICA
""",
    "utility-pt": """
Conta de energia elétrica
Energia do Vale Distribuidora
Unidade consumidora 3004-5    Classe de consumo residencial
Leitura anterior 1204   Leitura atual 1391   Consumo kWh 187
Bandeira tarifária verde
Data de vencimento 15/12/2026
Total a pagar R$ 214,87
Último pagamento: data do pagamento 11/11/2026, valor pago R$ 198,02
Guarde o recibo até a chegada da próxima fatura
Linha digitável 82670000001-2 34560000000-7 12345678901-2 23456789012-3
Autenticação mecânica
""",
    "boleto-pt": """
Banco Modelo 001-9
Recibo do pagador
00190.00009 01234.567890 12345.678901 1 23450000012345
Local de pagamento: pagável em qualquer banco
Beneficiário: Editora Campo Belo Ltda    Agência/código do beneficiário 1234/567890
Nosso número 000123456   Espécie doc DM   Aceite N
Data de vencimento 10/12/2026     Valor do documento 123,45
Instruções: não receber após 30 dias do vencimento. Multa de 2%.
O comprovante de pagamento do banco vale como recibo
Autenticação mecânica - Ficha de compensação
""",
    "rent-pt": """
Boleto de cobrança
Imobiliária Porto Novo
Aluguel, condomínio e IPTU de dezembro/2026
Pagador: Davi Moura     Beneficiário: Imobiliária Porto Novo
Data de vencimento 05/12/2026
Valor do documento R$ 1.894,00
Nosso número 0099888
Linha digitável 00190.00009 01234.567890 12345.678901 1 23450000189400
Após o vencimento, multa de 10% e juros de mora
Este boleto só vale como recibo de aluguel depois do pagamento. Guarde o comprovante.
""",
    "fee-pt": """
Guia de Recolhimento da União
GRU Cobrança
Código de recolhimento 18822-0     Número de referência 20260001
Vencimento 30/11/2026
Valor do principal 85,00     Outras deduções 0,00    Outros acréscimos 0,00
Valor total 85,00
Pagar até 30/11/2026 em qualquer banco
Apresente o comprovante de pagamento no dia do atendimento
Comprovante de pagamento
Autenticação mecânica
""",
    "property-tax-pt": """
Carnê de IPTU 2026
Prefeitura Municipal de Vila Serena
Inscrição imobiliária 012.345.0067    Valor venal 210.000,00
Parcela 04/10     Data de vencimento 10/05/2026
Valor da parcela 187,45
Pagar até 10/05/2026. Depois do vencimento, multa de 2% e juros de mora
82670000001-2 34560000000-7 12345678901-2 23456789012-3
Via do contribuinte. Guarde o comprovante por cinco anos.
Data do pagamento ___/___/______    Autenticação mecânica
""",
    "tax-en": """
Property Tax Bill
Marlow County Treasurer       Tax year 2026
Parcel number 014-220-31      Assessed value 212,000
Tax due 1,204.55
Total amount due 1,204.55     Due date 12/10/2026
Make checks payable to the Marlow County Treasurer
For a paid receipt, please detach and return this portion with a stamped envelope
Payment receipt
""",
    "council-tax-en": """
Council Tax bill 2026 to 2027
Northbrook Borough Council     Account number 70012345
Valuation band C
Balance due £444.00
Instalment payable 1 December 2026   £148.00
Last payment received on 28 October 2026   £148.00
How to pay: by Direct Debit or at a PayPoint. Keep your receipt as proof of payment.
""",
    "utility-en": """
Water bill
Lakeside Water District
Account number 5500-21      Billing period 11/01/2026 - 11/30/2026
Previous reading 4478   Present reading 4540
Previous balance $57.30
Payment received 11/14/2026   -$57.30     Thank you for your payment
Current charges $54.80
Amount due $54.80        Due date 12/20/2026
Please detach and return this portion with your payment
""",
    "rent-en": """
Rent invoice
Harbour View Lettings
Bill to: Tom Ashdown, Flat 3, 21 Quay Street
Invoice number 311      Rent due 1 December 2026
Amount due £990.00
Payment terms: due by 1 December 2026
A rent receipt will be sent once the payment has been received
""",
    "fee-en": """
Invoice
City of Fairmont - Permits Office
Invoice number 55121     Invoice date 11/18/2026
Bill to: Oak Lane Builders
Plan review fee 120.00
Inspection fee 85.00
Total due 205.00     Due date 12/18/2026
Please pay online or by check payable to the City of Fairmont
Your payment confirmation is your receipt
""",
    "yearly-clearance-pt": """
Conta de água e esgoto
Companhia de Águas do Vale Sereno
DECLARAÇÃO DE QUITAÇÃO ANUAL
Em atendimento à Lei 12.007/2009, declaramos quitados os débitos do ano de 2025.
Matrícula 0098-7     Referência 11/2026     Vencimento 10/12/2026
Hidrômetro   Leitura anterior 2352   Leitura atual 2371   Consumo m³ 19
Total a pagar R$ 126,30
82670000001-2 34560000000-7 12345678901-2 23456789012-3
Após o vencimento: multa de 2% e juros de mora
""",
    "tax-reminder-en": """
Property Tax Bill
Marlow County Treasurer       Tax year 2026
Parcel number 014-220-31
Tax due 1,204.55
Total amount due 1,204.55     Due date 12/10/2026
Make checks payable to the Marlow County Treasurer
If you already paid in full, please keep your proof of payment and call us
""",
    "you-paid-en": """
Your electricity bill
Lakeside Energy
Account number 5500-21      Meter reading 22938
Your last bill £118.02
You paid on 2 Dec, thank you -£118.02
Electricity this period £135.87     VAT £6.79
Amount due £142.66        Please pay by 28 December 2026
""",
}

#: Neither: a payment only asked for, a slip nobody has filled in over the name of a bill, and a
#: page that looks paid and does not say so well enough: a stamp, columns, a bad scan.
IN_DOUBT = {
    "stamped-invoice-pt": """
Fatura de serviços
Contabilidade Rio Claro
Fatura nº 7731        Emissão 01/11/2026
Cliente: Studio Lume Arquitetura
Honorários contábeis 1.450,00
Total da fatura 1.450,00     Vencimento 10/11/2026
LIQUIDADO
em 09/11/2026
Valor pago R$ 1.450,00
Forma de pagamento: boleto
""",
    "scheduled-pt": """
Banco Modelo
Comprovante de Pagamento de Contas
Pagamento agendado
Concessionária: Energia do Vale Distribuidora
Data de vencimento 15/12/2026
Data do pagamento 15/12/2026
Valor do pagamento R$ 214,87
""",
    "scheduled-en": """
Lakeside Water District
Payment Receipt
On 14 November 2026 you scheduled a payment to be made against your account
Account number 5500-21       Billing period 10/01/2026 - 10/31/2026
Payment date 11/20/2026
Payment amount $57.30
""",
    "slip-first-pt": """
Comprovante de pagamento
Destaque aqui
Documento de Arrecadação Municipal
Inscrição imobiliária 012.345.0067
Data de vencimento 10/05/2026     Pagar até 10/05/2026
Valor do principal 187,45
""",
    "columns-pt": """
Energia do Vale Distribuidora
Informamos que a conta abaixo foi baixada em nosso sistema
Nº da instalação 3014772908     Consumo kWh 211
Referência    Vencimento    Valor da fatura   Data do pagamento   Valor pago
MAI/2026      12/06/2026    228,46            15/06/2026          233,30
Encargos por atraso: multa 2% e juros de mora
""",
    "cleared-pt": """
Condomínio Edifício Monte Claro
Cota condominial de agosto/2026, unidade 73, bloco B
Fundo de reserva 40,60     Rateio da pintura 135,00
Taxa ordinária 812,00      Multa 19,75     Juros 9,22
Vencimento 10/08/2026      Total 1.016,57
Damos plena quitação do mês acima
""",
    "bad-scan-pt": """
COPROVANTE DE PAGAMEMT0 - DARF
Banco Modelo    Internet Banking
Período de apuração 30/06/2026
Número de referência 0012     Código da receita 5952
Data de vencimento 20/07/2026
Valor do principal 1.302,00
Valor da multa 0,00     Valor dos juros 0,00
Valor total 1.302,00
Dafa da transacao 17/07/2026
""",
}


#: A receipt, and words that are enough for another category when they are alone.
RUNNERS_UP = {
    "bills": (
        "CORNER SHOP\nTILL 4 TRANS 0123\nVISA ************3307\nITEMS SOLD 1\nCHANGE 2.50\n"
        "Thank you for shopping with us\n",
        "Tax invoice\nAmount due 7.50\nDue date 14 April\n",
    ),
    "contracts": (
        "Recibo\nRecebemos de Rui Alves a quantia de R$ 1.200,00\n",
        "Locador: Ivone Prates\nLocatário: Rui Alves\nImóvel objeto do contrato\n",
    ),
    "statements": (
        "Comprovante de Pix\nPix enviado\nvalor R$ 20,00\nID E12345678202401151030abcDEF12345\n",
        "Saldo anterior 100,00\nSaldo final 80,00\nExtrato de conta corrente\n",
    ),
}


@pytest.mark.parametrize("name", PAID)
def test_a_proof_of_payment_is_left_and_is_not_a_bill(name: str) -> None:
    assert read_words(PAID[name]) is None


@pytest.mark.parametrize("name", RUNNERS_UP)
def test_a_receipt_never_goes_to_the_next_category(name: str) -> None:
    """The words of a receipt are weighed, though none is filed by them."""
    receipt, other = RUNNERS_UP[name]
    assert read_words(receipt + other) is None
    verdict = read_words(other)
    assert verdict is not None, "left in triage"
    assert verdict.category == name


@pytest.mark.parametrize("name", TO_PAY)
def test_a_bill_to_pay_that_speaks_of_receipts_is_a_bill(name: str) -> None:
    verdict = read_words(TO_PAY[name])
    assert verdict is not None, "left in triage"
    assert verdict.category == "bills"


@pytest.mark.parametrize("name", IN_DOUBT)
def test_a_payment_that_is_not_certain_is_left(name: str) -> None:
    assert read_words(IN_DOUBT[name]) is None
