"""Documents written for these tests, that no list of phrases was chosen from.

The benchmark's own templates are scored in test_bench_score.py.  These are the ones it does
not have: the kinds bench/TAXONOMY.md names as belonging nowhere, and the pairs that are easy
to confuse.  Each is as short as it can be and still be what it says.  All of it is invented.
"""

from __future__ import annotations

import pytest

from ordo.classify.keywords import read_words
from ordo.classify.vocabulary import CATEGORIES

FILED = {
    "fatura do cartão": (
        "bills",
        "FATURA DO CARTÃO\nTotal da fatura R$ 1.932,10\nVencimento 15/04/2024\n"
        "Pagamento mínimo R$ 289,81\nLimite de crédito R$ 8.000,00\n"
        "Lançamentos\n02/03 PADARIA 18,00\n05/03 FARMACIA 44,10\n",
    ),
    "credit card bill": (
        "bills",
        "CREDIT CARD STATEMENT\nNew balance $412.33\nMinimum payment due $35.00\n"
        "Payment due date 04/21/2024\nTransactions\n03/02 COFFEE SHOP 4.50\n",
    ),
    "iptu": (
        "bills",
        "PREFEITURA DE EXEMPLO\nIPTU 2024\nCota única com desconto\nVencimento 10/02/2024\n"
        "Valor a pagar R$ 734,00\nApós o vencimento, multa e juros.\n",
    ),
    "conta de energia com nota fiscal": (
        "bills",
        "DOCUMENTO AUXILIAR DA NOTA FISCAL DE ENERGIA ELÉTRICA ELETRÔNICA\n"
        "Unidade consumidora 1234567\nVencimento 12/05/2024\nTotal a pagar R$ 188,40\n"
        "Consumo kWh 210\nChave de acesso 3524 0000\nProtocolo de autorização 135240\n",
    ),
    "phone bill": (
        "bills",
        "Your phone bill\nAccount number 5521\nBilling period 1 Mar to 31 Mar\n"
        "Payment received, thank you  -30.00\nTotal due  32.50\nDue date 14 April 2024\n",
    ),
    "extrato do fgts": (
        "statements",
        "EXTRATO DO FGTS\nEmpregador: Fábrica Modelo\nSaldo anterior 5.120,00\n"
        "Depósito 03/2024 240,00\nSaldo para fins rescisórios 5.360,00\n",
    ),
    "pension": (
        "statements",
        "Annual pension statement\nOpening balance £21,300\nContributions £1,900\n"
        "Closing balance £23,900\n",
    ),
    "contrato de trabalho": (
        "contracts",
        "CONTRATO INDIVIDUAL DE TRABALHO\nEMPREGADOR: Fábrica Modelo. EMPREGADO: Fulano.\n"
        "Cláusula 1ª. O empregado exercerá o cargo de auxiliar, com salário mensal de "
        "R$ 1.900,00, sujeito a INSS e FGTS.\nCláusula 2ª. Vigência de 90 dias.\n",
    ),
    "nda": (
        "contracts",
        "MUTUAL NON-DISCLOSURE AGREEMENT\nThis Agreement is made between Acme and Example.\n"
        "Confidential Information means any information the Disclosing Party shares.\n",
    ),
    "apólice": (
        "contracts",
        "APÓLICE DE SEGURO AUTOMÓVEL\nSeguradora Modelo\nSegurado: Fulano de Tal\n"
        "Vigência: 01/01/2024 a 01/01/2025\nCoberturas contratadas\nFranquia R$ 2.000,00\n"
        "Prêmio total R$ 1.840,00\n",
    ),
    "certidão de casamento": (
        "identity",
        "REPÚBLICA FEDERATIVA DO BRASIL\nREGISTRO CIVIL DAS PESSOAS NATURAIS\n"
        "CERTIDÃO DE CASAMENTO\nMatrícula 0000\nRegime de bens: comunhão parcial\n",
    ),
    "título de eleitor": (
        "identity",
        "JUSTIÇA ELEITORAL\nTÍTULO ELEITORAL\nNome do eleitor: Fulano de Tal\n"
        "Zona 001  Seção 0123\nData de nascimento 01/02/1990\n",
    ),
    "driving licence": (
        "identity",
        "DRIVING LICENCE\n1. PERSON\n2. ANY\n3. 01.02.1990 UNITED KINGDOM\n"
        "Date of birth  Place of birth\nLicence number PERSO902010\n",
    ),
    "assembly": (
        "manuals",
        "ASSEMBLY INSTRUCTIONS\nBookcase\nParts list: A x2, B x4\nTools required: screwdriver\n"
        "Step 1. Fix panel A to panel B with four screws.\n",
    ),
    "guia rápido": (
        "manuals",
        "GUIA RÁPIDO\nRoteador sem fio\nConteúdo da embalagem: roteador, fonte, cabo\n"
        "1. Ligue a fonte na tomada.\n2. Aperte o botão WPS.\n",
    ),
    "fatura, one word": (
        "bills",
        "FATURA\nCliente: Fulano de Tal\nData de vencimento 10/05/2024\n"
        "Total a pagar R$ 90,00\nApós o vencimento, multa de 2% e juros de 1% ao mês.\n",
    ),
    "contrato, one word": (
        "contracts",
        "CONTRATO\nCONTRATANTE: Fulano. CONTRATADA: Oficina Modelo.\n"
        "Cláusula 1. Do objeto: conserto de um portão.\nCláusula 2. Vigência de 30 dias.\n",
    ),
    "invoice, one word": (
        "bills",
        "INVOICE\nBill to: Example Ltd\nInvoice number 118\nPayment terms: 30 days\n"
        "Due date 14 April\nAmount due 240.00\n",
    ),
    "lease, one word": (
        "contracts",
        "LEASE\nThis lease is made between the Landlord and the Tenant.\n"
        "The Tenant shall pay the rent on the first day of each month.\n"
        "It is governed by the laws of Ohio.\n",
    ),
    "thesis": (
        "reading",
        "UNIVERSIDADE MODELO\nPrograma de pós-graduação em História\nDISSERTAÇÃO DE MESTRADO\n"
        "Orientador: Fulano\nRESUMO\nEste trabalho estuda feiras livres.\n",
    ),
}

#: All of these were paid.  They wait in triage, because an unpaid page can read the same.
RECEIPTS = {
    "nfce": (
        "MERCADO BOM PRECO LTDA\nCNPJ 00.000.000/0001-91\n"
        "DOCUMENTO AUXILIAR DA NOTA FISCAL DE CONSUMIDOR ELETRONICA\n"
        "CODIGO DESCRICAO QTDE UN VL UNIT VL TOTAL\n001 ARROZ 5KG 1 UN 24,90 24,90\n"
        "VALOR A PAGAR R$ 24,90\nFORMA DE PAGAMENTO  Dinheiro 30,00\nTROCO 5,10\n"
        "Consulte pela chave de acesso em www.exemplo.gov.br\n"
    ),
    "nfse": (
        "PREFEITURA MUNICIPAL DE EXEMPLO\nNOTA FISCAL DE SERVIÇOS ELETRÔNICA - NFS-e\n"
        "Código de verificação: ABCD-1234\nPRESTADOR DE SERVIÇOS\nOficina Modelo\n"
        "TOMADOR DE SERVIÇOS\nFulano de Tal\nValor total: R$ 300,00\n"
        "INSS 0,00  IRRF 0,00  ISS 6,00\nValor líquido R$ 294,00\n"
    ),
    "recibo de aluguel": (
        "RECIBO DE ALUGUEL\nRecebi de Fulano de Tal a quantia de R$ 1.200,00, referente ao "
        "aluguel de março.\nDou plena quitação.\n"
    ),
    "boleto pago": (
        "Banco Exemplo\nComprovante de pagamento\nPagamento efetuado em 10/03/2024\n"
        "Beneficiário: Escola Modelo\nVencimento: 10/03/2024\nValor pago: R$ 850,00\n"
        "Autenticação: 9F3A\n"
    ),
    "paid invoice": (
        "Payment receipt\nInvoice number 2041\nAmount paid $49.00\nPayment method Visa\n"
        "Thank you.\n"
    ),
    "donation": (
        "DONATION RECEIPT\nReceived with thanks from A. Person\nAmount: $100.00\n"
        "No goods or services were provided in exchange. Tax deductible.\n"
    ),
}

#: One everyday word as the heading, and ordinary words below it.  Each was filed once.
ONE_WORD_HEADING = {
    "contrato, esporte": (
        "Contrato\nO clube anunciou que o atacante assinou até 2027, sem multa.\n"
    ),
    "contrato, notícia": (
        "Contrato\nO sindicato aprovou a proposta. A vigência é de um ano e o empregado ganha "
        "folga.\n"
    ),
    "fatura, verbete": (
        "Fatura\nA palavra vem do latim. O vencimento era o dia da colheita e a multa era paga "
        "em grãos.\n"
    ),
    "boleto, aula": (
        "Boleto\nAprenda a emitir. O cliente recebe o código de barras e paga até o vencimento.\n"
    ),
    "recibo, conto": (
        "Recibo\nEle guardou o dinheiro, olhou a origem e o destino do bilhete e chorou.\n"
    ),
    "extrato, receita": "Extrato\nDe tomate, uma lata. Use o crédito do cupom na próxima compra.\n",
    "iptu, notícia": (
        "IPTU\nPrefeitura adia o vencimento. Quem atrasar paga multa, disse o secretário.\n"
    ),
    "passaporte, dicas": (
        "Passaporte\nDicas de viagem. Confira a validade e a nacionalidade do visto.\n"
    ),
    "bill, law": (
        "Bill\nAn Act to amend the schools code. The report is due on the first day of March.\n"
    ),
    "bill, name": "Bill\nHe was born in Ohio in 1952. In due course he became a teacher.\n",
    "invoice, article": (
        "Invoice\nHow we built a parser. The hard part was finding the due date and the account "
        "number on each page.\n"
    ),
    "statement, speech": (
        "Statement\nThe company regrets the error. Deposits are safe, the board said, and "
        "savings are not affected.\n"
    ),
    "receipt, poem": (
        "Receipt\nYou kept the change, I kept the cash, and nobody said thank you.\n"
    ),
    "agreement, news": (
        "Agreement\nThe two teams reached one last night. The parties shook hands and the "
        "employer smiled.\n"
    ),
    "lease, news": (
        "Lease\nThe village pub has a new one. The tenant is happy with the notice period.\n"
    ),
    "passport, travel": (
        "Passport\nWhat to pack. Check the date of issue and your date of birth before you "
        "travel.\n"
    ),
    "abstract, art": "Abstract\nArt for children. This article shows how to paint with sponges.\n",
}

#: A longer title names a document better, and one more ordinary word is still too little.
LONG_HEADING = {
    "simples nacional": "Simples Nacional\nO vencimento foi adiado, disse a Receita.\n",
    "contrato de trabalho": (
        "Contrato de trabalho\nO que muda com a nova lei. O empregado pode pedir folga.\n"
    ),
    "comprovante": (
        "Comprovante de pagamento\nComo guardar os seus. O dinheiro some, o papel fica.\n"
    ),
    "bank statement": "Bank statement\nHow to read yours. Look at the balance first.\n",
    "terms": "Terms of service\nWhy nobody reads them, and what users shall do about it.\n",
    "order": "Order confirmation\nHow to write one your customers read. Say thank you.\n",
}

LEFT = {
    "recibo da declaração de imposto": (
        "RECIBO DE ENTREGA DA DECLARAÇÃO DE AJUSTE ANUAL\nImposto sobre a renda - pessoa física\n"
        "Ano-calendário 2023\nImposto a pagar 0,00\nValor total 0,00\nCPF 000.000.000-00\n"
    ),
    "tax return": (
        "Tax return summary 2023\nFiling status: single\nAdjusted gross income 41,200\n"
        "Amount due 120.00\nDue date April 15\n"
    ),
    "boarding pass": (
        "BOARDING PASS\nPassenger PERSON/ANY\nFlight XX123  Gate 14  Seat 12A\n"
        "Passport checked\nNationality USA\nBoarding time 08:10\n"
    ),
    "cartão de embarque": (
        "CARTÃO DE EMBARQUE\nPassageiro Fulano\nVoo XX 3021  Assento 12A\nOrigem\nDestino\n"
    ),
    "event ticket": (
        "Thank you for your order\nEVENT TICKET\nAdmit one\nDoors open 19:00\nOrder number 991\n"
        "Paid with Visa\n"
    ),
    "passport application": (
        "APPLICATION FOR A PASSPORT\nPlease complete in block capitals\nSurname\nGiven names\n"
        "Date of birth\nPlace of birth\nNationality\nSignature of applicant\n"
    ),
    "requerimento": (
        "REQUERIMENTO DE SEGUNDA VIA\nCertidão de nascimento\nFiliação\nData de nascimento\n"
        "Assinatura do requerente\n"
    ),
    "proforma": (
        "PROFORMA INVOICE\nBill to: Example Ltd\nTotal due 900.00\nPayment terms: in advance\n"
        "Due date 1 May\n"
    ),
    "fatura proforma": (
        "FATURA PROFORMA\nValor total R$ 900,00\nVencimento a combinar\nTotal a pagar\n"
    ),
    "purchase order": (
        "PURCHASE ORDER 7781\nShip to: Warehouse 2\nPayment terms: net 30\nTotal due 1,200.00\n"
        "Invoice to: accounts\nDue date 3 May\n"
    ),
    "insurance quote": (
        "Your car insurance quote\nPremium 412.00\nCoverage: third party\nPolicyholder: A. Person\n"
        "This quote is valid until 3 May\n"
    ),
    "orçamento de obra": (
        "ORÇAMENTO Nº 41\nContratante: Fulano\nContratada: Obras Modelo\nValor total R$ 9.000,00\n"
        "Forma de pagamento: 50% na entrada\n"
    ),
    "course certificate": (
        "CERTIFICATE OF COMPLETION\nThis certifies that A. Person has successfully completed "
        "the course.\nDate of issue 3 May 2024\nRegistrar\n"
    ),
    "certificado de curso": (
        "CERTIFICADO\nCertificamos que Fulano de Tal, nacionalidade brasileira, concluiu o curso "
        "de Excel.\nCarga horária: 20 horas\n"
    ),
    "shipping label": (
        "SHIPPING LABEL\nFrom: Store  Ship to: A. Person\nTracking number 1Z999\nOrder number 41\n"
        "Delivery address\nReturns\n"
    ),
    "declaração de conteúdo": (
        "DECLARAÇÃO DE CONTEÚDO\nRemetente Fulano\nDestinatário Sicrano\nValor total 40,00\n"
        "Origem Destino\n"
    ),
    "prescription": (
        "RECEITUÁRIO\nPaciente: Fulano\nUso oral\nTomar 1 comprimido ao dia\nCRM 0000\n"
    ),
    "itinerary": (
        "Travel itinerary\nBooking confirmation\nFlight XX12\nHotel check in 3 May\n"
        "Payment method Visa\nAmount paid 700.00\n"
    ),
    "cover letter": (
        "Dear hiring manager,\nI am writing to apply for the contracts and invoices role. "
        "My current employer and the client value my work on lease agreements.\n"
    ),
    "informe de rendimentos": (
        "INFORME DE RENDIMENTOS FINANCEIROS\nAno-calendário 2023\nConta corrente\n"
        "Saldo em conta 31/12  1.200,00\nPoupança saldo 300,00\nAgência 0001\n"
    ),
    "expense report": (
        "EXPENSE REPORT\nReceipt 1  Taxi 20.00\nReceipt 2  Cash 8.00\nSubtotal 28.00\n"
    ),
    "school work": (
        "Escola Modelo\nAluno: Fulano  Turma: 7B  Professor: Sicrano\nDisciplina: Português\n"
        "Leia o contrato e responda. Quem é o locador? Quem é o locatário?\n"
    ),
    "slides": (
        "Agenda\n1. Invoice automation\n2. Contracts and terms of service\n3. Amount due and due "
        "date fields\nThank you\n"
    ),
    "whatsapp": (
        "10/03/2024 09:12 - As mensagens e ligações são protegidas\n10/03/2024 09:13 - Ana: me "
        "manda o boleto? vencimento é hoje\n10/03/2024 09:14 - Bia: valor a pagar 120\n"
        "10/03/2024 09:15 - Ana: paguei, segue o comprovante\n"
    ),
    "notes": "ligar para o banco\npagar fatura, vencimento dia 10\npegar extrato e contrato\n",
    "e-mail": (
        "Hi,\nplease find the rental agreement attached. The landlord wants the signed lease "
        "back by Friday, and the invoice is due next week.\nBest\n"
    ),
    "bula": (
        "BULA DO PACIENTE\nLeia esta bula antes de usar este medicamento.\n"
        "Instruções de uso: 1 comprimido.\nProduto\nAssistência técnica\n"
    ),
    "código": (
        'WORDS = {"Boleto", "Vencimento", "Total a pagar", "Contrato de locação", "Locador"}\n'
        'TITLES = ["Invoice", "Due date", "Receipt", "Amount paid", "Passport", "Surname"]\n'
    ),
    "novel": "The passport lay on the table. Her landlord wanted the lease signed by noon.\n",
    "empty": "",
}


@pytest.mark.parametrize("name", FILED)
def test_a_document_its_words_settle(name: str) -> None:
    category, text = FILED[name]
    verdict = read_words(text)
    assert verdict is not None, "left in triage"
    assert verdict.category == category, verdict.detail


@pytest.mark.parametrize("name", RECEIPTS)
def test_a_receipt_stays_in_triage(name: str) -> None:
    verdict = read_words(RECEIPTS[name])
    assert verdict is None, f"filed as {verdict.category}: {verdict.detail}"


@pytest.mark.parametrize("name", LEFT)
def test_a_document_that_belongs_nowhere_or_is_in_doubt(name: str) -> None:
    verdict = read_words(LEFT[name])
    assert verdict is None, f"filed as {verdict.category}: {verdict.detail}"


@pytest.mark.parametrize("text", ONE_WORD_HEADING.values(), ids=ONE_WORD_HEADING)
def test_a_heading_of_one_word_needs_more_than_ordinary_words(text: str) -> None:
    verdict = read_words(text)
    assert verdict is None, f"filed as {verdict.category}: {verdict.detail}"


@pytest.mark.parametrize("text", LONG_HEADING.values(), ids=LONG_HEADING)
def test_a_longer_heading_needs_more_than_one_ordinary_word(text: str) -> None:
    verdict = read_words(text)
    assert verdict is None, f"filed as {verdict.category}: {verdict.detail}"


@pytest.mark.usefixtures("phrases_alone")
@pytest.mark.parametrize("category", CATEGORIES)
def test_no_title_of_one_word_files_with_any_one_phrase(category: str) -> None:
    """Every such title ordo knows, in both languages, with every phrase of its category."""
    words = CATEGORIES[category]
    titles = [title for title in words.titles if title.isalpha()]
    assert titles or category == "manuals"
    needed = words.needs[:1]
    for title in titles:
        for phrase in (*words.strong, *words.usual):
            text = "\n".join((title, f"and so on, {phrase}, and so on", *needed))
            assert read_words(text) is None, (title, phrase)
