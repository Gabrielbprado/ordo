"""Kinds of document from many countries, each next to the paper it is easy to take it for.

Every pair shares most of its words.  The first one is filed.  The second is about such a
document, or comes before or after it, and stays in triage.  All of it is invented.
"""

from __future__ import annotations

import pytest

from ordo.classify.keywords import read_words

PAIRS = {
    "south african identity card, and the notice that it is ready": (
        "identity",
        "REPUBLIC OF SOUTH AFRICA\nNATIONAL IDENTITY CARD\nSurname\nMODEL\nNames\nANN\n"
        "Sex  F   Nationality  RSA\nIdentity Number\n0000000000000\nDate of Birth\n01 JAN 1990\n"
        "Country of Birth  RSA\nStatus  CITIZEN\n",
        "Department of Home Affairs\nDear Ann,\nYour identity card is ready for collection.\n"
        "Please bring your old identity document and this letter to the office.\n"
        "Yours sincerely,\nThe Office Manager\n",
    ),
    "irish birth certificate, and the act that says what it holds": (
        "identity",
        "Éire Ireland\nBIRTH CERTIFICATE\nissued in pursuance of the Civil Registration Act 2004\n"
        "Date and place of birth  1 May 1990, Example Hospital\nForename(s)  Ann\nSex  Female\n"
        "Mother's birth surname  Sample\nInformant  Bob Model, father\n"
        "Signature of registrar  C. Example\n",
        "CIVIL REGISTRATION ACT 2004\nFirst Schedule\nParticulars of birth to be entered in the "
        "register\n1. Date and place of birth.\n2. Forename and sex of the child.\n"
        "3. Birth surname of the mother.\n4. Signature of the informant.\n"
        "5. Signature of registrar.\nIn this Act a birth includes a stillbirth. It shall be the "
        "duty of a registrar to give a birth certificate.\n"
        "Amendment: textual amendments are shown in the notes.\n",
    ),
    "indian tax card, and the form that asks for one": (
        "identity",
        "INCOME TAX DEPARTMENT     GOVT. OF INDIA\nPermanent Account Number Card\nAAAAA0000A\n"
        "Name\nANN MODEL\nFather's Name\nBOB MODEL\nDate of Birth\n01/01/1990\nSignature\n",
        "Application Form\nRequest for a new Permanent Account Number Card\n"
        "Name ____________________\nFather's Name ____________________\n"
        "Date of Birth ____________\nAddress ____________________\nSignature ______________\n",
    ),
    "tenancy agreement, and the notice that ends it": (
        "contracts",
        "RESIDENTIAL TENANCY AGREEMENT\nLandlord: Ann Model\nTenant: Bob Sample\n"
        "Premises: 1 Example Street\nThe rent is $450 a week, payable in advance.\n"
        "The bond is $1,800.\nThe tenant must keep the premises reasonably clean.\n",
        "NOTICE TO QUIT\nTo: Bob Sample, tenant\nI give you notice to leave the premises at "
        "1 Example Street by 30 June.\nThe tenancy agreement ends on that day and the bond is "
        "returned after inspection.\nAnn Model, landlord\n",
    ),
    "contract of employment, and the offer that comes before it": (
        "contracts",
        "CONTRACT OF EMPLOYMENT\nThis contract is made between Acme Ltd (the Employer) and "
        "Ann Model (the Employee).\nJob title: baker. Place of work: Example Town.\n"
        "Hours of work: 37.5 a week. Holiday entitlement: 28 days.\n"
        "Notice period: four weeks on either side.\nSigned by the Employer and the Employee.\n",
        "Dear Ann,\nJob offer: baker\nWe are pleased to offer you the position of baker at Acme.\n"
        "Your salary would be 24,000 a year for 37.5 hours a week, with 28 days of holiday.\n"
        "A contract of employment follows once you accept.\nKind regards,\nAcme\n",
    ),
    "home insurance, and the leaflet every insurer must hand out": (
        "contracts",
        "HOMEOWNERS POLICY DECLARATIONS\nPolicy number HO 0001\nNamed insured: Ann Model\n"
        "Policy period: 01/01/2026 to 01/01/2027\nCoverage A Dwelling  $200,000\n"
        "Coverage C Personal property  $100,000\nDeductible $1,000\nTotal annual premium $900.00\n",
        "Home Insurance\nInsurance product information document\nWhat is this type of insurance?\n"
        "What is insured?\nBuildings up to the sum insured\nWhat is not insured?\n"
        "Where am I covered?\nWhat are my obligations?\nWhen and how do I pay the premium?\n",
    ),
    "contrato de comodato, e a lei que trata dele": (
        "contracts",
        "CONTRATO DE COMODATO\nCOMODANTE: Fulano de Tal. COMODATÁRIO: Beltrano de Tal.\n"
        "Cláusula 1ª. O comodante cede ao comodatário, a título gratuito, uma geladeira.\n"
        "Cláusula 2ª. O comodatário devolverá o bem no fim do prazo.\n",
        "Do Comodato\nArt. 579. O comodato é o empréstimo gratuito de coisas não fungíveis.\n"
        "Art. 580. Os tutores não poderão dar em comodato os bens confiados à sua guarda.\n"
        "Art. 581. Se o comodato não tiver prazo, o comodante não pode pedir a coisa antes.\n"
        "Art. 582. O comodatário é obrigado a conservar a coisa emprestada.\n",
    ),
    "contrato de arrendamento, e a notícia sobre as rendas": (
        "contracts",
        "CONTRATO DE ARRENDAMENTO PARA HABITAÇÃO\nSenhorio: Fulana de Tal, NIF 000000000\n"
        "Inquilino: Beltrano de Tal\nCláusula primeira. O senhorio dá de arrendamento a fração "
        "autónoma.\nCláusula segunda. A renda mensal é de 600,00 €, paga até ao dia 8.\n",
        "Rendas sobem 2% em janeiro\nPor Redação\nO contrato de arrendamento pode ser atualizado "
        "todos os anos, afirma o presidente da associação de inquilinos.\n"
        "O senhorio tem de avisar o inquilino com 30 dias, diz a advogada.\nLeia também\n",
    ),
    "termo de estágio, e o edital da vaga": (
        "contracts",
        "TERMO DE COMPROMISSO DE ESTÁGIO\nCONCEDENTE: Fábrica Modelo\nESTAGIÁRIO: Fulano de Tal\n"
        "INSTITUIÇÃO DE ENSINO: Escola Exemplo\nCláusula 1ª. A concedente pagará bolsa-auxílio de "
        "R$ 900,00.\nCláusula 2ª. A jornada é de 30 horas por semana.\n",
        "EDITAL Nº 4/2026\nProcesso seletivo de estágio\nInscrições até 10 de março.\n"
        "Bolsa-auxílio de R$ 900,00 e jornada de 30 horas por semana.\n"
        "O candidato aprovado assina termo de compromisso com a instituição de ensino.\n"
        "Resultado final em 30 de março.\n",
    ),
    "retirement account statement, and the page that explains one": (
        "statements",
        "KIWISAVER ANNUAL MEMBER STATEMENT\nFor the period 1 April 2025 to 31 March 2026\n"
        "Opening balance $12,400.10\nYour contributions $1,500.00\n"
        "Employer contributions $1,200.00\nFees -$48.00\nClosing balance $15,870.35\n",
        "Understanding your annual member statement\nOpening balance is what you had on 1 April.\n"
        "Employer contributions are what your employer paid in, for example $1,200.00.\n"
        "Closing balance is what you had at the end of the period.\n",
    ),
    "extrato de aplicações, e a lâmina do fundo": (
        "statements",
        "EXTRATO DE APLICAÇÕES FINANCEIRAS\nPeríodo: 01/03/2026 a 31/03/2026\n"
        "Saldo anterior 10.000,00\nRendimento bruto 88,10\nIR retido 13,20\n"
        "Resgates 0,00\nSaldo atual 10.074,90\n",
        "LÂMINA DE INFORMAÇÕES BÁSICAS\nFundo Exemplo Renda Fixa\nPúblico-alvo: investidores em "
        "geral.\nPolítica de investimento: títulos públicos.\nAplicação inicial R$ 100,00\n"
        "Rentabilidade no mês 0,88%\nTaxa de administração 0,50% ao ano\n",
    ),
    "extrato do banco, e o exercício de contabilidade": (
        "statements",
        "EXTRATO DE CONTA CORRENTE\nAgência 0001 Conta 00000-0\nSaldo anterior 5.000,00C\n"
        "04/09 CHEQUE COMPENSADO 800,00D\n10/09 CREDITO DE COBRANCA 1.500,00C\n"
        "15/09 TARIFA 35,00D\n22/09 PIX RECEBIDO 12,00C\nSaldo final 5.677,00C\n",
        "Contabilidade - Lista 6\nNome: ____________ Nº ____ Turma ____\n"
        "EXTRATO DO BANCO\nSaldo anterior 5.000,00\nCheque compensado 800,00\nTarifa 35,00\n"
        "Saldo final 4.165,00\nMarque V ou F e explique com suas palavras.\n"
        "Valor: 2,0 pontos. Pode ser feito em dupla.\n",
    ),
    "generator manual, and the recall of the same machine": (
        "manuals",
        "Section 3   Operating the generator\nWarning: never run the engine indoors.\n"
        "Pre-start checks\n1. Stand the unit on level ground.\n2. Turn the fuel valve on.\n"
        "3. Pull the recoil starter.\n4. Switch the breaker on after three minutes.\n"
        "Troubleshooting\nThe engine does not start: check the oil level.\n",
        "PRODUCT RECALL\nPortable generator, model EX-1\nHazard: the fuel valve can leak.\n"
        "What to do: stop using the generator at once. Unplug it and take it back to the store "
        "for a full refund.\nSold at: Example Stores from May to July.\n",
    ),
    "manual do esquentador, e o certificado de garantia": (
        "manuals",
        "Manual de instruções\nEsquentador EX-11\nAntes de usar o aparelho\n"
        "Introduza as pilhas na caixa.\nRode o seletor para a direita.\n"
        "Feche a torneira de água fria em caso de gelo.\nLimpe a frente com um pano húmido.\n"
        "Resolução de problemas\nNão acende: ar na tubagem de gás.\n",
        "CERTIFICADO DE GARANTIA\nEsquentador EX-11\nA garantia é de 3 anos a contar da data da "
        "compra e cobre defeitos de fabrico.\nA garantia não cobre o uso em desacordo com o "
        "manual de instruções.\nCarimbo do revendedor\nNota fiscal nº\n",
    ),
    "council rates, and the letter about how they are set": (
        "bills",
        "RATES NOTICE 2025-26\nExample Shire Council\nRateable value $310,000\n"
        "General rate $1,204.00\nWaste charge $310.00\nTotal amount payable $1,514.00\n"
        "Due date 30 September 2025\n",
        "How your rates are worked out\nThe council multiplies the rateable value of your land by "
        "the general rate.\nFor land worth $310,000 that comes to $1,204.00 a year.\n"
        "Have your say at the public meeting on 4 May.\n",
    ),
}


def _category(text: str) -> str | None:
    verdict = read_words(text)
    return verdict.category if verdict else None


@pytest.mark.parametrize("pair", PAIRS)
def test_the_document_is_filed(pair: str) -> None:
    category, document, _ = PAIRS[pair]
    assert _category(document) == category


@pytest.mark.parametrize("pair", PAIRS)
def test_what_is_only_about_it_is_not(pair: str) -> None:
    assert _category(PAIRS[pair][2]) is None


BODY = "The Hirer pays the hire charge.\nThe Owner keeps title to the equipment.\n"


@pytest.mark.parametrize(
    ("heading", "filed"),
    [
        ("Piano Hire Agreement", True),
        ("Piano Hire Agreement No. 4417", True),
        # A sentence, a sample, and what is written when one ends.
        ("any other piano hire agreement", False),
        ("Sample Piano Hire Agreement", False),
        ("Termination of the Piano Hire Agreement", False),
    ],
)
def test_a_heading_may_name_a_contract_no_list_has(heading: str, filed: bool) -> None:
    text = f"{heading}\n{BODY}"
    assert (_category(text) == "contracts") is filed


def test_blank_fields_make_a_contract_a_form() -> None:
    lease = PAIRS["tenancy agreement, and the notice that ends it"][1]
    blanks = "".join(f"Field {number}: ______________\n" for number in range(25))
    # What two people sign has a few lines left to sign on.
    assert _category(f"{lease}Signature ______________\nDate ______________\n") == "contracts"
    assert _category(lease + blanks) is None


def test_a_page_of_articles_is_a_law_unless_it_names_a_contract() -> None:
    law = PAIRS["contrato de comodato, e a lei que trata dele"][2]
    contract = PAIRS["contrato de comodato, e a lei que trata dele"][1]
    assert _category(law) is None
    assert _category(contract.replace("Cláusula", "Art.") + "Art. 3º. Foro de Exemplo.\n") == (
        "contracts"
    )


def test_questions_make_a_leaflet_and_not_a_contract() -> None:
    policy = PAIRS["home insurance, and the leaflet every insurer must hand out"][1]
    questions = "What is insured?\nWhat is not?\nWhere am I covered?\nWhen do I pay?\n"
    assert _category(policy) == "contracts"
    assert _category(questions + policy.partition("\n")[2]) is None


def test_the_two_letters_a_scan_of_capitals_gets_wrong_are_read() -> None:
    licence = "DRIVER LICENCE\nSurname MODEL\nLicence number 0000\nDate of birth 01/01/1990\n"
    licence += "Address 1 EXAMPLE ST\nCard number 0000\nClass C\nConditions NIL\n"
    licence += "Expiry date 01/01/2030\nDonor N\n"
    assert _category(licence) == "identity"
    assert _category(licence.replace("DRI", "DRl").replace("LICENCE N", "LlCENCE N")) == "identity"


def test_a_debit_with_its_letter_is_a_dated_amount() -> None:
    text = PAIRS["extrato do banco, e o exercício de contabilidade"][1]
    verdict = read_words(text)
    assert verdict is not None
    assert "dated amounts" in verdict.phrases


@pytest.mark.parametrize("amount", ["£21,300", "Rs. 1,12,408"])
def test_a_pension_may_be_told_in_whole_units(amount: str) -> None:
    text = f"Annual pension statement\nOpening balance {amount}\nClosing balance {amount}\n"
    assert _category(text) == "statements"
    assert _category(text.replace(amount, "unchanged")) is None


@pytest.mark.parametrize(
    "note",
    [
        "(Modelo. Substitua os campos entre colchetes antes de assinar.)",
        "Replace the text in brackets with your own details.",
    ],
)
def test_a_note_to_whoever_fills_it_in_makes_a_contract_a_model(note: str) -> None:
    lease = PAIRS["tenancy agreement, and the notice that ends it"][1]
    assert _category(lease) == "contracts"
    assert _category(f"{lease}{note}\n") is None


@pytest.mark.parametrize("heading", ["ENTENDA A SUA CONTA", "Understanding your electricity bill"])
def test_an_article_on_a_bill_is_not_the_bill(heading: str) -> None:
    bill = (
        "Unidade consumidora 000\nHistórico de consumo\nLeitura anterior 100\n"
        "Bandeira tarifária verde\nIluminação pública 9,00\nVencimento 10/01/2026\n"
        "Total a pagar R$ 90,00\n"
    )
    assert _category(f"Energia Exemplo\n{bill}") == "bills"
    assert _category(f"{heading}\n{bill}") is None


@pytest.mark.parametrize(
    "text",
    [
        "Bean soup\n1. Wash the beans.\n2. Fill the pot with water.\n3. Add the onion.\n"
        "4. Turn the heat down.\n5. Cover the pot.\n6. Stir now and then.\n7. Serve hot.\n",
        "IN CASE OF FIRE\n1. Press the nearest alarm.\n2. Close the doors.\n"
        "3. Use the stairs.\n4. Do not use the lift.\n5. Go to the meeting point.\n",
        "Treino A\n1. Ajuste o banco.\n2. Coloque os pés na plataforma.\n3. Empurre devagar.\n"
        "4. Repita doze vezes.\n5. Descanse um minuto.\n6. Remova os pesos.\n",
    ],
    ids=["recipe", "fire", "workout"],
)
def test_steps_alone_do_not_make_a_manual(text: str) -> None:
    assert _category(text) is None
