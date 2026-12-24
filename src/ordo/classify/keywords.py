"""Filing a common document by the words printed on it, with no model.

An electricity bill says "Vencimento" and "Total a pagar".  A lease says "Contrato de
locação" and "Locatário".  For documents like these the words settle the question, in
milliseconds, on this machine, with nothing to install.

A wrong folder costs a person more than a file waiting in triage, so everything here leans
towards saying nothing:

* **One word never decides.**  A category needs a title and something to back it, or some
  phrases that hardly appear anywhere else.  Any number of ordinary words proves nothing.
* **A title only counts as a title.**  "Contrato de locação" heading a page names the
  document.  The same words in the middle of a sentence are a mention.
* **Close calls are not calls.**  When a second category has half the evidence of the first,
  neither gets the file.
* **Some documents belong nowhere.**  A quote looks like a bill and a payslip looks like a
  receipt.  The phrases in `_NEITHER` recognise those, and end the matter.

The categories here are the seven in bench/TAXONOMY.md.  A category that wins but that the
configuration does not have still wins: its document goes to triage, not to the runner-up.

The phrases are written the way people write them.  Case, accents and punctuation are
ignored when comparing, because a scanned page keeps none of them reliably.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Final

from ordo.config.models import Config

__all__ = ["SLUGS", "Verdict", "declared_slugs", "read_words"]

#: Each category as its canonical slug, with the slug `ordo init` gives it.  Either one in a
#: configuration is recognised.
SLUGS: Final[dict[str, str]] = {
    "receipts": "nf",
    "bills": "boletos",
    "statements": "extratos",
    "contracts": "contratos",
    "identity": "documentos",
    "manuals": "manuais",
    "reading": "leitura",
}

#: What a title is worth.  More than any other phrase, and still not enough alone.
_TITLE: Final = 3
_STRONG: Final = 2
_USUAL: Final = 1
#: The least evidence that files a document.
_ENOUGH: Final = 4
#: The same, when all but one of the phrases are ordinary ones.
_ENOUGH_WITH_ONE: Final = 6
#: How many times the evidence of the second category the first one needs.
_MARGIN: Final = 2
#: Titles are looked for this far into the text.  Below it, a heading names a section.
_HEAD_CHARS: Final = 1500
#: The longest line, in words, that can be a title.
_TITLE_WORDS: Final = 14
#: How many usual phrases of `_NEITHER` rule a document out.
_NEITHER_USUAL: Final = 3
#: How many phrases `ordo explain` shows.
_SHOWN: Final = 5


@dataclass(frozen=True, slots=True)
class _Words:
    """The phrases that point at one category."""

    #: Name the document.  Count only near the top, on a short line, starting with a capital.
    titles: tuple[str, ...]
    #: Hardly appear in any other kind of document.  Worth two.
    strong: tuple[str, ...]
    #: Usual in this kind, possible in others.  Worth one.
    usual: tuple[str, ...]
    #: At least one of these has to be there, when any is listed.
    needs: tuple[str, ...] = ()
    #: Any one of these rules the category out.
    never: tuple[str, ...] = ()


_WORDS: Final[dict[str, _Words]] = {
    "receipts": _Words(
        titles=(
            # Portuguese
            "DANFE", "Documento auxiliar da nota fiscal eletrônica",
            "Documento auxiliar da nota fiscal de consumidor", "Nota fiscal eletrônica",
            "Nota fiscal de serviço", "Nota fiscal de serviços", "NFS-e", "NFC-e",
            "Nota fiscal de venda", "Cupom fiscal", "Recibo", "Recibo de pagamento",
            "Recibo de aluguel", "Recibo de doação", "Comprovante de pagamento",
            "Comprovante de transferência", "Comprovante de Pix", "Comprovante Pix",
            "Comprovante de TED", "Comprovante de depósito", "Comprovante de compra",
            "Comprovante de transação", "Comprovante de doação", "Pix enviado",
            "Pix realizado", "Transferência realizada", "Transferência enviada",
            "Pagamento realizado", "Pagamento efetuado", "Pagamento confirmado",
            "Pagamento aprovado", "Pedido confirmado", "Confirmação de pedido",
            "Confirmação do pedido", "Confirmação de pagamento",
            # English
            "Receipt", "Sales receipt", "Payment receipt", "Official receipt",
            "Donation receipt", "Rent receipt", "Cash receipt", "Order confirmation",
            "Order confirmed", "Order receipt", "Thank you for your order",
            "Thank you for your purchase", "Thank you for your donation",
            "Thanks for your order", "We have received your order", "Payment confirmation",
            "Payment successful", "Transfer confirmation",
            "Paid invoice",
        ),
        strong=(
            # Portuguese
            "natureza da operação", "chave de acesso", "protocolo de autorização",
            "recebemos de", "ID da transação", "quem pagou", "quem recebeu",
            "valor da transferência", "pagamento efetuado", "pagamento realizado",
            "recebi de", "recebi da", "recebi do", "dou plena quitação", "plena quitação",
            "a importância de", "a quantia de", "troco", "consumidor não identificado",
            "consulte pela chave de acesso", "prestador de serviços", "tomador de serviços",
            "forma de pagamento", "valor pago", "código de verificação", "extrato CF-e",
            # English
            "payment received", "received with thanks", "received from", "paid in full",
            "amount paid",
            "total paid", "your card has been charged", "paid with", "payment method",
            "with this receipt", "keep this receipt", "this receipt", "change due",
            "tax deductible", "thank you for shopping", "shopping with us", "returns accepted",
            "cashier", "customer copy", "merchant copy", "includes VAT", "VAT included",
            "auth code", "approval code",
            "order total", "card ending", "no goods or services were provided",
        ),
        usual=(
            # Portuguese
            "nota fiscal", "destinatário", "remetente", "emitente", "ICMS", "ISS", "NCM",
            "CFOP", "origem", "destino", "instituição", "autenticação", "chave Pix",
            "data da transação", "data do pagamento", "cartão de crédito", "cartão de débito",
            "dinheiro", "valor total", "CNPJ", "pagador", "recebedor", "endereço de entrega",
            # English
            "subtotal", "sales tax", "VAT", "cash", "change", "approved", "till",
            "order number", "order no", "shipping address", "delivering to", "delivery address",
            "thank you", "returns", "refund", "visa", "mastercard", "transaction ID", "qty",
        ),
        never=(
            "nota fiscal de energia elétrica", "nota fiscal fatura de serviços de comunicação",
        ),
    ),
    "bills": _Words(
        titles=(
            # Portuguese
            "Boleto", "Boleto bancário", "Ficha de compensação", "Recibo do pagador",
            "Recibo do sacado", "Fatura", "Fatura mensal", "Fatura do cartão", "Sua fatura",
            "Carnê", "Carnê de pagamento", "Conta de energia", "Conta de energia elétrica",
            "Conta de luz", "Conta de água", "Conta de gás", "Conta de telefone",
            "Conta de internet", "Conta de consumo", "Fatura de energia elétrica",
            "Fatura de água e esgoto", "Nota fiscal de energia elétrica", "IPTU", "IPVA",
            "DARF", "Documento de arrecadação", "Simples Nacional", "Guia de recolhimento",
            "Guia de pagamento", "Taxa condominial", "Cota condominial", "Mensalidade",
            "Cobrança", "Aviso de cobrança", "Aviso de vencimento",
            # English
            "Invoice", "Tax invoice", "Bill", "Your bill", "Electricity bill", "Electric bill",
            "Your electricity bill", "Gas bill", "Water bill", "Phone bill", "Internet bill",
            "Utility bill", "Energy bill", "Electric service statement", "Credit card statement",
            "Council tax bill", "Property tax bill", "Tuition statement", "Rent due",
            "Rent invoice", "Payment reminder", "Payment slip",
        ),
        strong=(
            # Portuguese
            "nosso número", "local de pagamento", "ficha de compensação", "linha digitável",
            "total a pagar", "valor a pagar", "valor do documento", "pagamento mínimo",
            "pagável em qualquer banco", "após o vencimento", "unidade consumidora",
            "consumo kWh", "bandeira tarifária", "leitura anterior", "leitura atual",
            "cota única", "período de apuração", "código da receita", "total da fatura",
            "débito automático", "melhor dia de compra", "até o vencimento",
            # English
            "amount due", "total due", "balance due", "payment due", "due date", "please pay",
            "minimum payment", "bill to", "how to pay", "late fee", "late payment", "pay by",
            "meter reading", "standing charge", "customer charge", "remit to",
            "payment terms", "remittance",
        ),
        usual=(
            # Portuguese
            "vencimento", "beneficiário", "cedente", "pagador", "sacado", "juros", "multa",
            "autenticação mecânica", "mês de referência", "referência", "kWh", "consumo",
            "código de barras", "parcela", "fatura", "tarifa", "CIP", "medidor",
            "número do cliente",
            # English
            "invoice", "invoice no", "invoice number", "account number", "statement date",
            "meter", "usage", "billing period", "service address", "new charges",
            "previous balance", "new balance", "credit limit", "bank transfer", "due",
        ),
        needs=(
            "vencimento", "total a pagar", "valor a pagar", "pagar até", "pague até",
            "pagamento mínimo", "amount due", "total due", "balance due", "payment due",
            "due date", "due by", "please pay", "pay by", "due on", "minimum payment",
            "due upon receipt", "due", "payable by",
        ),
        never=(
            "comprovante de pagamento", "comprovante de transferência", "pagamento efetuado",
            "pagamento realizado", "pagamento confirmado", "paid in full", "zero balance",
            "no payment due", "no payment is due", "nothing to pay", "do not pay",
            "payment confirmation", "fatura paga", "recibo de quitação",
        ),
    ),
    "statements": _Words(
        titles=(
            # Portuguese
            "Extrato", "Extrato bancário", "Extrato de conta", "Extrato da conta",
            "Extrato de conta corrente", "Extrato mensal", "Extrato consolidado",
            "Extrato de poupança", "Extrato de investimentos", "Extrato do cartão",
            "Extrato de cartão", "Extrato do FGTS", "Extrato FGTS", "Extrato previdenciário",
            "Extrato de movimentação", "Extrato para simples conferência",
            "Posição consolidada", "Movimentação da conta", "Conta corrente",
            # English
            "Bank statement", "Account statement", "Statement of account", "Monthly statement",
            "Your monthly statement", "Checking account statement", "Current account statement",
            "Savings account statement", "Savings statement", "Statement of savings",
            "Brokerage statement", "Portfolio statement", "Investment statement",
            "Quarterly statement", "Quarterly account statement", "Pension statement",
            "Annual pension statement", "Retirement account statement", "Account activity",
            "Transaction history", "Card transactions", "Your statement", "Statement",
        ),
        strong=(
            # Portuguese
            "saldo anterior", "saldo final", "saldo inicial", "saldo atual", "saldo do dia",
            "saldo disponível", "saldo em conta", "saldo bruto", "saldo líquido",
            "extrato de conta", "extrato bancário", "saldo para fins rescisórios",
            # English
            "opening balance", "closing balance", "beginning balance", "ending balance",
            "statement period", "balance brought forward", "balance carried forward",
            "total account value", "market value", "money in", "money out", "paid out",
            "paid in", "average daily balance", "dividend reinvested", "current value",
            "account activity",
        ),
        usual=(
            # Portuguese
            "saldo", "lançamentos", "movimentação", "movimentações", "histórico", "período",
            "agência", "conta corrente", "poupança", "crédito", "débito", "depósito", "saque",
            "Pix enviado", "Pix recebido", "TED recebida", "tarifa", "rendimento",
            "rentabilidade", "aplicação", "resgate", "competência",
            # English
            "transactions", "deposits", "withdrawals", "deposit", "withdrawal", "sort code",
            "account number", "direct debit", "interest paid", "holdings", "securities",
            "shares", "contributions", "dividend", "balance", "checking", "savings",
        ),
        never=(
            "total a pagar", "valor a pagar", "pagamento mínimo", "minimum payment",
            "payment due", "amount due", "total due", "balance due", "please pay",
            "total da fatura", "extrato de contrato", "extrato do contrato", "extrato CF-e",
        ),
    ),
    "contracts": _Words(
        titles=(
            # Portuguese
            "Contrato", "Contrato de locação", "Contrato de prestação de serviços",
            "Contrato de aluguel", "Contrato de trabalho", "Contrato individual de trabalho",
            "Contrato de compra e venda", "Contrato de empréstimo", "Contrato de mútuo",
            "Contrato de honorários", "Contrato de adesão", "Contrato social",
            "Contrato particular", "Instrumento particular", "Termo de adesão", "Termo aditivo",
            "Termo de confidencialidade", "Acordo de confidencialidade",
            "Acordo de não divulgação", "Termo de compromisso de estágio", "Termos de uso",
            "Termos de serviço", "Termos e condições", "Termos e condições de uso",
            "Condições gerais", "Apólice de seguro", "Apólice", "Distrato",
            "Cédula de crédito bancário",
            # English
            "Agreement", "Contract", "Lease", "Lease agreement", "Residential lease agreement",
            "House lease", "Tenancy agreement", "Rental agreement", "Services agreement",
            "Service agreement", "Master services agreement", "Consulting agreement",
            "Contractor agreement", "Independent contractor agreement", "Employment agreement",
            "Employment contract", "Contract of employment", "Loan agreement",
            "Non-disclosure agreement", "Nondisclosure agreement", "Confidentiality agreement",
            "Mutual non-disclosure agreement", "License agreement", "Licence agreement",
            "Purchase agreement", "Sales agreement", "Partnership agreement",
            "Subscription agreement", "Terms of service", "Terms of use", "Terms and conditions",
            "Insurance policy", "Policy schedule", "Certificate of insurance",
        ),
        strong=(
            # Portuguese
            "cláusula primeira", "cláusula 1", "cláusula segunda", "o presente contrato",
            "presente instrumento", "deste contrato", "justo e contratado",
            "justos e contratados", "justas e contratadas", "do objeto", "objeto do contrato",
            "contratante", "contratada", "locador", "locadora", "locatário", "locatária",
            "fica eleito o foro", "mutuante", "mutuário", "parte reveladora",
            "parte receptora", "informações confidenciais", "ao utilizar este",
            # English
            "this agreement", "this lease", "this contract", "by and between", "whereas",
            "witnesseth", "in witness whereof", "governing law", "governed by the laws",
            "hereinafter", "entire agreement", "severability", "disclosing party",
            "receiving party", "confidential information", "landlord", "lessor", "lessee",
            "the borrower", "the lender", "the insured", "sum insured", "the parties agree",
            "by using the service", "by using this", "you agree to",
        ),
        usual=(
            # Portuguese
            "cláusula", "as partes", "foro", "testemunhas", "rescisão", "vigência",
            "contratado", "empregador", "empregado", "obrigações", "multa", "comarca",
            "segurado", "seguradora", "coberturas", "franquia", "prêmio", "devedor", "credor",
            # English
            "the parties", "tenant", "hereby", "herein", "termination", "contractor",
            "the client", "employer", "employee", "obligations", "indemnify", "liability",
            "policyholder", "policy number", "premium", "coverage", "shall", "effective date",
            "signed by", "notice period", "arbitration",
        ),
        # The licence at the top of a source file, and a LICENSE file on its own.
        never=(
            "software is provided", "warranties or conditions of any kind", "apache license",
            "general public license", "redistribution and use", "permission is hereby granted",
        ),
    ),
    "identity": _Words(
        titles=(
            # Portuguese
            "Carteira de identidade", "Cédula de identidade", "Registro geral",
            "Carteira de identidade nacional", "Carteira nacional de habilitação",
            "Permissão para dirigir", "Certidão de nascimento", "Certidão de casamento",
            "Certidão de óbito", "Título eleitoral", "Título de eleitor",
            "Cadastro de pessoas físicas", "Comprovante de inscrição no CPF",
            "Comprovante de situação cadastral no CPF", "Passaporte", "Carteira de trabalho",
            "Registro nacional migratório", "Registro nacional de estrangeiro",
            "Certificado de reservista", "Certificado de dispensa de incorporação",
            # English
            "Passport", "Driver license", "Driver's license", "Drivers license",
            "Driving licence", "Driver's licence", "Identity card", "Identification card",
            "National identity card", "Birth certificate", "Certificate of birth",
            "Certificate of live birth", "Entry of birth", "Marriage certificate",
            "Certificate of marriage", "Entry of marriage", "Voter registration card",
            "Voter identification card", "Permanent resident card", "Residence permit",
            "Social security card", "Certificate of naturalization",
        ),
        strong=(
            # Portuguese
            "registro civil das pessoas naturais", "órgão emissor", "órg emissor",
            "filiação", "cat hab", "primeira habilitação", "1a habilitação",
            "secretaria de segurança pública", "instituto de identificação",
            "válida em todo o território nacional", "assinatura do titular", "avós",
            "zona eleitoral", "justiça eleitoral", "nome dos contraentes", "cônjuges",
            "regime de bens", "carteira nacional de habilitação", "certidão de nascimento",
            # English
            "date of expiry", "given names", "general register office", "vital records",
            "mother's maiden name", "maiden name", "name of child", "place of birth",
            "issuing authority", "entry of birth", "live birth", "name of father",
            "name of mother", "date of marriage", "solemnized", "polling place",
            "precinct",
            "licence number", "license class",
        ),
        usual=(
            # Portuguese
            "república federativa do brasil", "data de nascimento", "naturalidade",
            "nacionalidade", "matrícula", "dou fé", "oficial de registro", "cartório",
            "registro geral", "validade", "data de expedição", "ministério", "seção", "sexo",
            # English
            "surname", "nationality", "date of birth", "sex", "registrar", "date of issue",
            "endorsements", "restrictions", "height", "eyes", "registration district", "county",
        ),
        never=("application for", "requerimento", "formulário", "application form"),
    ),
    "manuals": _Words(
        titles=(
            # Portuguese
            "Manual de instruções", "Manual do usuário", "Manual do proprietário",
            "Manual de instalação", "Manual de operação", "Manual de montagem",
            "Manual de uso", "Manual de serviço", "Manual de manutenção", "Manual do produto",
            "Guia do usuário", "Guia do consumidor", "Guia de instalação", "Guia de montagem",
            "Guia de uso", "Guia rápido", "Guia de início rápido", "Guia de referência rápida",
            "Instruções de montagem", "Instruções de uso", "Instruções de instalação",
            "Documentação do usuário", "Primeiros passos",
            # English
            "User manual", "User's manual", "User guide", "User's guide", "Instruction manual",
            "Owner's manual", "Owner's guide", "Operating instructions", "Operating manual",
            "Operation manual", "Installation guide", "Installation manual",
            "Installation instructions", "Assembly instructions", "Assembly guide",
            "Quick start guide", "Quick start", "Quick reference guide", "Getting started",
            "Use and care guide", "Use and care manual", "Service manual", "Maintenance manual",
            "Instructions for use", "Developer guide", "API reference",
            "Setup guide", "Administrator guide", "Admin guide",
        ),
        strong=(
            # Portuguese
            "leia este manual", "este manual", "instruções de segurança", "solução de problemas",
            "conteúdo da embalagem", "itens inclusos", "ferramentas necessárias",
            "assistência técnica", "primeiros passos", "erros comuns", "perguntas frequentes",
            "sudo apt", "sudo dnf", "pip install", "npm install", "docker run",
            "manual do usuário", "limpeza e manutenção", "limpeza e conservação",
            "antes de usar", "antes de ligar",
            # English
            "this manual", "important safety instructions", "safety instructions",
            "read all instructions", "troubleshooting", "what's in the box", "package contents",
            "parts list", "tools required", "limited warranty", "before you begin",
            "before using", "before first use", "care and cleaning", "cleaning and care",
            "quick start", "apt install", "brew install", "command line",
        ),
        usual=(
            # Portuguese
            "instalação", "configuração", "requisitos", "atualização", "como usar",
            "especificações técnicas", "certificado de garantia", "garantia", "aparelho",
            "produto", "tomada", "parafuso", "parafusos", "montagem", "passo 1", "botão",
            "desligue", "voltagem",
            # English
            "installation", "configuration", "requirements", "usage", "authentication",
            "documentation", "specifications", "warranty", "appliance", "screws",
            "screwdriver", "step 1",
            "power cord", "unplug", "outlet", "button", "warning", "caution", "model",
            "maintenance", "upgrading", "examples",
        ),
    ),
    "reading": _Words(
        titles=(
            # Portuguese
            "Resumo", "Capítulo", "Capítulo 1", "Prólogo", "Prefácio", "Dissertação", "Tese",
            "Dissertação de mestrado", "Tese de doutorado", "Monografia", "Artigo",
            "Trabalho de conclusão de curso", "Relatório", "Relatório anual", "Revista",
            # English
            "Abstract", "Chapter One", "Chapter 1", "Prologue", "Foreword", "Preface",
            "Thesis", "Dissertation", "Whitepaper", "White paper", "Annual report",
            "Executive summary", "Research report", "Technical report", "Magazine",
        ),
        strong=(
            # Portuguese
            "palavras-chave", "este artigo", "este trabalho", "ISBN", "revista brasileira",
            "programa de pós-graduação", "orientador", "neste capítulo", "o presente estudo",
            # English
            "journal of", "et al", "this paper", "this thesis", "this article", "this report",
            "first published", "peer reviewed", "working paper", "in this chapter", "doi",
        ),
        usual=(
            # Portuguese
            "resumo", "introdução", "metodologia", "referências", "conclusão", "resultados",
            "sumário", "editora", "edição", "todos os direitos reservados", "universidade",
            "capítulo",
            # English
            "abstract", "keywords", "introduction", "methods", "results", "references",
            "conclusion", "table of contents", "all rights reserved", "university", "press",
            "chapter", "copyright",
        ),
    ),
}  # fmt: skip

#: Documents that resemble one of the seven and belong to none.  A title here, or one strong
#: phrase, or three usual ones, and nothing is filed.
_NEITHER: Final = _Words(
    titles=(
        # Portuguese
        "Orçamento", "Proposta comercial", "Proposta de orçamento", "Cotação",
        "Cotação de preços", "Pré-fatura", "Fatura proforma", "Pedido de compra",
        "Ordem de compra", "Ordem de serviço", "Romaneio", "Currículo", "Curriculum vitae",
        "Holerite", "Contracheque", "Recibo de pagamento de salário",
        "Demonstrativo de pagamento", "Demonstrativo de salário", "Folha de pagamento",
        "Recibo de férias", "Ata", "Ata da assembleia", "Ata de reunião", "Pauta",
        "Laudo", "Resultado de exames", "Resultado de exame", "Exames laboratoriais",
        "Receituário", "Receita médica", "Atestado médico", "Atestado", "Cartão de embarque",
        "Ingresso", "Itinerário", "Roteiro de viagem", "Declaração de ajuste anual",
        "Informe de rendimentos", "Comprovante de rendimentos", "Recibo de entrega",
        "Imposto de renda", "Formulário", "Requerimento", "Ficha de inscrição",
        "Ficha cadastral", "Ficha de cadastro", "Certificado de conclusão",
        "Certificado de participação", "Histórico escolar", "Boletim escolar",
        "Declaração de matrícula", "Etiqueta de envio", "Declaração de conteúdo",
        "Carta de apresentação", "Lista de exercícios", "Plano de aula", "Procuração",
        "Edital", "Convocação", "Bula", "Cardápio", "Reserva confirmada", "Voucher",
        "Relatório de despesas", "Minuta", "Notificação extrajudicial",
        # English
        "Estimate", "Quote", "Quotation", "Proforma invoice", "Pro forma invoice", "Pro forma",
        "Proforma", "Budget", "Purchase order", "Work order", "Delivery note", "Packing slip",
        "Packing list", "Proposal", "Curriculum vitae", "Resume", "Résumé", "Cover letter",
        "Payslip", "Pay slip", "Pay stub", "Paystub", "Pay statement", "Pay advice",
        "Earnings statement", "Minutes", "Minutes of", "Meeting minutes", "Agenda",
        "Laboratory report", "Lab report", "Lab results", "Test results", "Prescription",
        "Boarding pass", "E-ticket", "Eticket", "Event ticket", "Your ticket", "Your tickets",
        "Admit one", "Itinerary",
        "Travel itinerary", "Tax return", "Tax return summary", "Tax summary",
        "Wage and tax statement", "Application form", "Registration form", "Enrollment form",
        "Request form", "Application for", "Certificate of completion", "Credit note",
        "Certificate of achievement", "Certificate of attendance", "Shipping label",
        "Homework", "Assignment", "Worksheet", "Syllabus", "Lesson plan", "Expense report",
        "Booking confirmation", "Reservation confirmation", "Press release", "Newsletter",
        "Power of attorney",
    ),
    strong=(
        # Portuguese
        "validade deste orçamento", "validade do orçamento", "validade da proposta",
        "este orçamento", "esta proposta", "não tem valor fiscal", "sem valor fiscal",
        "não é documento fiscal", "salário base", "total de descontos", "total de vencimentos",
        "experiência profissional", "formação acadêmica", "pretensão salarial",
        "ordem do dia", "foi lavrada a presente ata", "lavrada a presente ata",
        "valores de referência", "valor de referência", "material biológico", "modo de preparo",
        "modo de fazer", "uso oral", "comprimidos", "portão de embarque", "horário de embarque",
        "abertura dos portões", "ajuste anual", "ano calendário", "carga horária",
        "concluiu o curso", "certificamos que", "código de rastreio", "código de rastreamento",
        "preencher em letra de forma", "preços válidos", "assinatura do requerente",
        "venho por meio desta", "conversas são protegidas", "nome do aluno", "boa prova",
        # English
        "not an invoice", "not a bill", "not a receipt", "not a tax invoice", "this quote",
        "this estimate", "this quotation", "this proposal is", "net pay", "gross pay",
        "pay period", "work experience",
        "professional experience", "references available", "references on request",
        "dear hiring manager", "I am writing to apply", "next meeting", "apologies for absence",
        "meeting was called to order", "action items", "reference range", "specimen",
        "take one tablet", "refills", "boarding time", "doors open", "gate closes",
        "adjusted gross income", "filing status", "prices valid", "price valid", "quote valid",
        "for office use only", "block capitals", "signature of applicant",
        "has successfully completed", "successfully completed", "end to end encrypted",
        "preheat the oven",
        "preheat oven",
    ),
    usual=(
        # Portuguese
        "INSS", "IRRF", "FGTS", "ingredientes", "rendimento", "idiomas", "objetivo",
        "habilidades", "formação", "paciente", "médico", "CRM", "posologia", "presentes",
        "assento", "passageiro", "voo", "embarque", "aluno", "professor", "disciplina",
        "turma", "preencha",
        # English
        "ingredients", "serves", "directions", "method", "skills", "education", "experience",
        "deductions", "patient", "physician", "dosage", "attendees", "present", "passenger",
        "flight", "seat", "gate", "student", "teacher", "grade", "employee id",
        "tracking number", "ship to", "year to date", "taxable income", "national insurance",
        "please complete",
    ),
)  # fmt: skip


#: The code line of a passport or an identity card, which a scan reads more reliably than
#: the words around it.
_MACHINE_LINE: Final = re.compile(r"^[PIAC][A-Z<][A-Z]{3}[A-Z0-9<]{20,}$", re.MULTILINE)
#: An amount owed that is zero: paid, whatever else the page says.
_NOTHING_OWED: Final = re.compile(
    r"\b(?:amount|balance|total)(?: now)? due\W{0,6}(?:[A-Z]{3}|R\$|[$£€])?\W{0,3}0[.,]00\b", re.I
)
_TOKEN: Final = re.compile(r"[^\W_]+")


@dataclass(frozen=True, slots=True)
class Verdict:
    """The category a text belongs to, and the phrases that say so."""

    #: A key of `SLUGS`.
    category: str
    #: ordo's own phrases, heaviest first, and never text copied out of the document.
    phrases: tuple[str, ...]

    @property
    def detail(self) -> str:
        """What `ordo explain` prints."""
        shown = ", ".join(f'"{phrase}"' for phrase in self.phrases[:_SHOWN])
        more = len(self.phrases) - _SHOWN
        return f"found the words {shown}" + (f" and {more} more" if more > 0 else "")


def read_words(text: str) -> Verdict | None:
    """The category `text` belongs to, or `None` when its words do not settle it."""
    page = _Page.of(text)
    if page.belongs_nowhere():
        return None
    found = {category: page.evidence(words) for category, words in _WORDS.items()}
    if _MACHINE_LINE.search(text):
        found["identity"]["machine-readable line"] = _TITLE
    if _NOTHING_OWED.search(text):
        found["bills"] = {}

    ranked = sorted(found, key=lambda one: sum(found[one].values()), reverse=True)
    first, second = (sum(found[one].values()) for one in ranked[:2])
    evidence = found[ranked[0]]
    if not _settles(evidence) or first < _ENOUGH or first < _MARGIN * second:
        return None
    return Verdict(ranked[0], tuple(sorted(evidence, key=lambda one: -evidence[one])))


def _settles(evidence: Mapping[str, int]) -> bool:
    """Whether there is a title with something to back it, or enough strong phrases."""
    telling = [weight for weight in evidence.values() if weight >= _STRONG]
    if len(telling) == 1 and _TITLE not in telling:
        return sum(evidence.values()) >= _ENOUGH_WITH_ONE
    return bool(telling) and len(evidence) > 1


def declared_slugs(config: Config) -> Mapping[str, str]:
    """Each category the configuration has, with the slug it goes by there."""
    declared = {category.slug for category in config.categories}
    return {
        category: slug
        for category, portuguese in SLUGS.items()
        for slug in (portuguese, category)
        if slug in declared
    }


@dataclass(frozen=True, slots=True)
class _Page:
    """A text made comparable: its folded words, and the titles found near the top."""

    words: str
    titles: frozenset[str]

    @classmethod
    def of(cls, text: str) -> _Page:
        titles: set[str] = set()
        for line in text[:_HEAD_CHARS].splitlines():
            titles.update(_titles_in(line))
        return cls(f" {_plain(text)} ", frozenset(titles))

    def says(self, phrase: str) -> bool:
        return f" {_phrase(phrase)} " in self.words

    def belongs_nowhere(self) -> bool:
        return (
            any(map(self.says, _NEITHER.strong))
            or any(_phrase(title) in self.titles for title in _NEITHER.titles)
            or sum(map(self.says, _NEITHER.usual)) >= _NEITHER_USUAL
        )

    def evidence(self, words: _Words) -> dict[str, int]:
        """The phrases of one category found here, with what each is worth."""
        if any(map(self.says, words.never)):
            return {}
        if words.needs and not any(map(self.says, words.needs)):
            return {}
        found: dict[str, int] = {}
        # One title, the longest.  A page that says "Contrato" twice is not twice a contract.
        titled = [title for title in words.titles if _phrase(title) in self.titles]
        if titled:
            found[max(titled, key=len)] = _TITLE
        for weight, phrases in ((_STRONG, words.strong), (_USUAL, words.usual)):
            for phrase in sorted(filter(self.says, phrases), key=len, reverse=True):
                if not _within(phrase, found):
                    found[phrase] = weight
        return found


def _titles_in(line: str) -> Iterable[str]:
    """The known titles on one line, folded.

    A title inside a longer one is not reported: "Recibo do pagador" is a part of a boleto,
    and not a "Recibo".
    """
    written = _TOKEN.findall(line)
    if not 0 < len(written) <= _TITLE_WORDS:
        return
    folded = [_fold(word) for word in written]
    known = _known_titles()
    covered = 0
    for start, word in enumerate(written):
        if word[0].islower():
            continue
        for end in range(len(written), max(start, covered), -1):
            title = " ".join(folded[start:end])
            # A single word is too common to be a title anywhere but at the start.
            if title in known and (end - start > 1 or start == 0):
                covered = end
                yield title
                break


@cache
def _known_titles() -> frozenset[str]:
    return frozenset(
        _phrase(title) for words in (*_WORDS.values(), _NEITHER) for title in words.titles
    )


def _within(phrase: str, others: Iterable[str]) -> bool:
    """Whether `phrase` is part of one already counted, and so says nothing new."""
    return any(f" {_phrase(phrase)} " in f" {_phrase(other)} " for other in others)


def _fold(word: str) -> str:
    """`word` without case or accents."""
    split = unicodedata.normalize("NFKD", word.casefold())
    return "".join(char for char in split if not unicodedata.combining(char))


def _plain(text: str) -> str:
    """`text` as folded words with one space between them."""
    return " ".join(map(_fold, _TOKEN.findall(text)))


@cache
def _phrase(phrase: str) -> str:
    """`_plain`, remembered.  For ordo's own phrases, and never for a document."""
    return _plain(phrase)
