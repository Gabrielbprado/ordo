"""The words that name each kind of document, in Portuguese and in English.

`keywords.py` weighs them and says how.  They are written the way people write them: case,
accents and punctuation are ignored when comparing, because a scanned page keeps none of
them reliably.

Where a document has a legal or an official form, the words come from it: the fields the
Brazilian central bank requires on a boleto, the ones a DANFE prints, what a tenancy law says
a lease must state, the numbered fields of a driving licence.  The rest is the vocabulary of
the trade.

Within a list, Portuguese comes first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["CATEGORIES", "NEITHER", "NOT_YET", "ORDERS", "PROOFS", "SCHEDULED", "Words"]


@dataclass(frozen=True, slots=True)
class Words:
    """The phrases that point at one category."""

    #: What such a document is called.  Counts only in a heading.
    titles: tuple[str, ...]
    #: Phrases that hardly appear on any other kind of document.
    strong: tuple[str, ...]
    #: Ordinary words of such a document, that others use as well.
    usual: tuple[str, ...]
    #: When there are any, a document without one of these is not of this category.
    needs: tuple[str, ...] = ()
    #: A document with one of these is not of this category, whatever else it says.
    never: tuple[str, ...] = ()
    #: Kinds of title: "Contrato de …" with anything after it, "… Agreement" after anything.
    made: tuple[str, ...] = ()


def _phrases(written: str) -> tuple[str, ...]:
    """The phrases of a block, which `|` separates."""
    return tuple(" ".join(phrase.split()) for phrase in written.split("|"))


#: What a line of instructions begins with.
ORDERS: Final = _phrases("""
    abaixe | abra | acenda | acesse | acione | acople | adjust | aguarde | ajuste | align | alinhe
    | apague | aperte | aplique | apoie | apply | attach | baixe | bring | cadastre | carregue |
    charge | check | choose | clean | click | clip | clique | close | cole | coloque | conecte |
    confira | confirme | connect | cover | cut | deixe | desconecte | desenrosque | desligue |
    deslize | desmonte | desparafuse | detach | digite | disconnect | download | drain | drive |
    dry | empty | empurre | encaixe | encha | encoste | energize | enrosque | enter | entre |
    enxágue | escolha | esvazie | execute | fasten | feche | fill | fit | fixe | fold | gire | go
    to | grave | hang | hold | informe | insert | insira | instale | install | introduza | inverta
    | lave | levante | lift | ligue | limpe | lock | log in | loosen | lower | mantenha | marque |
    meça | monte | mount | move | open | parafuse | pass | passe | peel | place | plug | posicione
    | pour | prenda | press | pressione | prima | pull | push | put | puxe | raise | recoloque |
    register | regule | reinicie | release | remova | remove | repeat | replace | retire | rinse |
    rode | rotate | run | screw | scroll | segure | selecione | select | seque | set | shake | shut
    | sign in | slide | slot | soak | solte | stand | start | substitua | switch | tap | tighten |
    tire | toque | troque | turn | twist | type | unlock | unplug | unscrew | utilize | verifique |
    wait | wash | wind | wipe
""")

#: What a proof that a bill was paid is called.  All of them are titles of a receipt.  Tax
#: offices, banks and landlords print them over the fields of the very bill that was paid.
PROOFS: Final = _phrases("""
    Certidão de pagamento | Certidão de quitação | Contas quitadas | Débitos quitados |
    Extrato de débitos quitados | Faturas quitadas |
    Comprovante de arrecadação | Comprovante de débito automático |
    Comprovante de pagamento | Comprovante de Pix | Comprovante de quitação |
    Comprovante de recebimento | Comprovante de recolhimento | Comprovante de transação |
    Comprovante de transação bancária | Comprovante de transferência |
    Comprovante do pagamento | Comprovante Pix | Confirmação de pagamento |
    Confirmação de recebimento | Confirmação do pagamento | Conta paga | Conta quitada |
    Espelho de fatura quitada | Fatura paga | Fatura quitada | Pagamento confirmado |
    Pagamento efetuado | Pagamento realizado | Recibo de aluguel | Recibo de arrecadação |
    Recibo de condomínio | Recibo de pagamento | Recibo de quitação |
    Bill pay confirmation | Bill payment confirmation | Bill payment receipt |
    Certificate of payment |
    Confirmation of payment | Council tax payment confirmation |
    Council tax payment receipt | Fee payment receipt | Fee receipt | Official receipt |
    Official tax receipt | Paid receipt | Paid tax receipt | Payment acknowledgement |
    Payment acknowledgment | Payment confirmation | Payment receipt | Proof of payment |
    Property tax payment receipt | Property tax receipt | Receipt for payment |
    Receipt for rent | Receipt for rent paid | Receipt for taxes | Receipt for your payment |
    Receipt of payment | Rent payment receipt | Rent receipt | Tax payment confirmation |
    Tax payment receipt | Tax receipt
""")

#: A payment asked for and not made yet, which a bank confirms with much the same page.
SCHEDULED: Final = _phrases("""
    agendamento efetuado | agendamento realizado | pagamento agendado |
    pagamento foi agendado | payment is scheduled | payment scheduled | scheduled payment |
    you scheduled a payment
""")

CATEGORIES: Final[dict[str, Words]] = {
    "receipts": Words(
        titles=PROOFS
        + _phrases("""
            Compra aprovada | Compra confirmada | Comprovante da transação |
            Comprovante da transferência | Comprovante de compra | Comprovante de depósito |
            Comprovante de doação | Comprovante de operação |
            Comprovante de pagamento de boleto | Comprovante de pagamento de título |
            Comprovante de pagamento de títulos | Comprovante de recarga |
            Comprovante de TED | Comprovante de transferência Pix | Comprovante de venda |
            Comprovante do Pix | Comprovante eletrônico de venda | Confirmação de pedido |
            Confirmação do pedido | Cupom fiscal | Cupom fiscal eletrônico | DANFE |
            DANFE NFC-e | DANFSe | Declaração anual de quitação de débitos |
            Declaração de quitação | Declaração de quitação anual de débitos |
            Detalhes do pedido | Documento auxiliar da NFC-e | Documento auxiliar da NFS-e |
            Documento auxiliar da nota fiscal de consumidor |
            Documento auxiliar da nota fiscal eletrônica | NFC-e | NFS-e |
            Nota fiscal avulsa | Nota fiscal de consumidor eletrônica |
            Nota fiscal de serviço | Nota fiscal de serviço eletrônica |
            Nota fiscal de serviços | Nota fiscal de serviços eletrônica |
            Nota fiscal de venda | Nota fiscal de venda ao consumidor |
            Nota fiscal eletrônica | Nota fiscal eletrônica de serviços |
            Obrigado pela compra | Obrigado pela sua compra | Obrigado pela sua doação |
            Obrigado por viajar com | Pagamento aprovado | Pagamento concluído |
            Pagamento de boleto | Pagamento de títulos | Pagamento recebido |
            Pedido confirmado | Pedido entregue | Pedido realizado | Pix enviado |
            Pix realizado | Pix recebido | Recebemos o pagamento | Recebemos o seu pagamento |
            Recebemos seu pagamento | Recibo | Recibo da sua compra | Recibo de compra |
            Recibo de consulta | Recibo de doação | Recibo de estacionamento |
            Recibo de honorários | Recibo de mensalidade | Recibo de prestação de serviços |
            Recibo de serviço | Recibo de serviços | Recibo de sinal | Recibo de táxi |
            Recibo de venda | Recibo de viagem | Recibo eletrônico | Resumo do pedido |
            Termo de quitação | Transferência concluída | Transferência efetuada |
            Transferência enviada | Transferência Pix | Transferência realizada |
            Via cliente | Via do cliente |
            Annual giving statement | Card receipt | Cash receipt |
            Charitable contribution receipt | Charitable donation receipt |
            Contribution receipt | Customer copy | Deposit receipt |
            Donation acknowledgement | Donation acknowledgment | Donation receipt |
            E-receipt | Folio | Folio no | Gift receipt | Guest folio | Hotel folio |
            Hotel receipt | Money transfer receipt | Order complete | Order confirmation |
            Order confirmed | Order details | Order receipt | Order summary | Paid invoice |
            Parking receipt | Payment approved | Payment complete | Payment completed |
            Payment made | Payment posted | Payment received | Payment sent |
            Payment successful | Proof of purchase | Purchase confirmation |
            Purchase receipt | Purchase summary | Receipt | Receipt for | Receipt from |
            Ride receipt | Room receipt | Sales receipt | Store receipt |
            Tax invoice and receipt | Taxi receipt | Thank you for your contribution |
            Thank you for your donation | Thank you for your gift | Thank you for your order |
            Thank you for your payment | Thank you for your purchase | Thanks for riding |
            Thanks for shopping | Thanks for your order | Thanks for your payment |
            Thanks for your purchase | Till receipt | Transaction confirmation |
            Transaction receipt | Transaction successful | Transfer complete |
            Transfer completed | Transfer confirmation | Transfer receipt |
            Transfer successful | Trip receipt | VAT receipt | Vehicle tax confirmation |
            We have received your order | We have received your payment |
            We received your payment | Wire confirmation | Wire transfer confirmation |
            Year end giving statement | Your order | Your order is confirmed | Your receipt
        """),
        strong=_phrases("""
            a quantia de | agência conta de débito | agradecemos a preferência |
            base de cálculo do ICMS | chave de acesso da nfs e | código da transação |
            código de tributação nacional | competência da nfs e | confirmamos o pagamento |
            confirmamos o recebimento | consulta via leitor de QR code |
            consumidor não identificado | conta creditada | conta de destino |
            conta de origem | conta debitada | crédito à vista | dados do favorecido |
            dados do pagador | dados do recebedor | dados dos produtos | damos quitação |
            dando quitação | data da arrecadação | data da transferência |
            data de arrecadação | data do débito | data e hora da emissão da nfs e |
            data e hora da transação | débito à vista | débitos quitados | declara quitados |
            declaramos que recebemos | declaro que recebi | discriminação dos serviços |
            dou quitação | extrato CF-e | fatura quitada | firmamos o presente |
            firmo a presente | firmo amos o presente | firmo o presente | foi pago |
            geral e irrevogável quitação | geral quitação | guarde este comprovante |
            ID da transação | identificador da transação | importância de |
            informações da arrecadação | informações de arrecadação | informações do pagador |
            informações do recebedor | inscrição estadual do subst | lei 12 741 |
            lei federal 12 741 | liquidação ocorrerá no dia útil seguinte |
            nada mais a reclamar | não possui débitos | natureza da operação | NFC-e |
            número da nfs e | número da transação | obrigado por viajar | operação efetuada |
            operação realizada com sucesso | pagamento aprovado | pagamento confirmado |
            pagamento efetuado | pagamento realizado | pago com | para clareza firmo |
            plena quitação | preço da viagem | prestador de serviços | prestador do serviço |
            protocolo de autorização | qtd total de itens | qtde total de itens | quem pagou |
            quem recebeu | recebemos de | recebemos o pagamento | recebemos o seu pagamento |
            recebi da | recebi de | recebi do | recebi emos de | referente ao aluguel |
            seu pedido foi | tipo de transferência | tomador de serviços |
            tomador do serviço | total pago | transação aprovada | transação autorizada |
            transação efetuada | tributos aproximados | tributos totais incidentes | troco |
            valor aproximado dos tributos | valor arrecadado | valor da transferência |
            valor dos serviços | valor líquido da nfs e | valor pago | valor total da nota |
            valor total dos produtos | valor total dos serviços | via cliente |
            via do estabelecimento | via estabelecimento | você viajou com | volte sempre |
            501 c 3 | amount paid | amount sent | amount tendered | amt paid | approval code |
            auth code | authorisation code | authorization code | balance remaining 0 00 |
            cardholder copy | cash tendered | cashier | change due | charged to |
            charity number | check no | chip read | confirmation of payee | customer copy |
            date paid | entry mode | extent allowed by law | folio | for rent |
            fully deductible | gift aid | goods or services in exchange | gratuity |
            i agree to pay above total amount | in app purchase | in payment of |
            includes vat | insert card | item count | items ordered | items sold |
            keep for your records | merchant copy | money has left your account |
            no goods or services | occupancy tax | order placed | paid in full | paid via |
            paid with | payment has been posted | payment has been processed |
            payment has been received | payment received | payment reference number |
            payment was received | please retain | receipt date | receipt no |
            receipt number | received from | received the sum | received with thanks |
            recipient gets | registered charity | rental for the period |
            retain for your records | returns accepted | room and tax | room charge |
            room tax | shopping with us | thank you for shopping | thank you for staying |
            thank you for your donation | thank you for your generous |
            thank you for your gift | thank you for your order | thank you for your payment |
            thank you for your purchase | thanks for riding | thanks for your order |
            this email confirms a charge | this receipt | total charged | total paid |
            total tendered | total to recipient | trip fare | vat included | view your order |
            visa tend | we got your order | we have received your | we received your |
            you rode with | you sent | your card has been charged | your order is in |
            zero balance
        """),
        usual=_phrases("""
            agente arrecadador | alíquota | autenticação | autenticação bancária |
            autenticação mecânica | banco arrecadador | caixa | cartão de crédito |
            cartão de débito | CFOP | chave de acesso | chave de segurança | chave Pix |
            cliente | CNPJ | código da operação | código de verificação | código descrição |
            com sucesso | consulte pela chave de acesso | consumidor | conta de débito |
            correspondente a | corrida | CPF | cupom | dados do produto | DANFE |
            data da operação | data da transação | data de emissão | data de pagamento |
            data do pagamento | desconto | descrição dos serviços | destinatário | destino |
            dinheiro | em moeda corrente | emissão | emitente | endereço de entrega |
            forma de pagamento | frete | hora | ICMS | inexistência de débitos | instituição |
            ISS | item | item código descrição | itens | itens do pedido | loja |
            maior clareza | meio de pagamento | município | NCM | NF-e | NFS-e | nota fiscal |
            nr autenticação | NSU | número da autenticação | número de autenticação |
            número do pedido | obrigado pela compra | obrigado pela preferência | operação |
            operador | origem | paga | pagador | pago | pago em | pedido | Pix |
            previsão de entrega | proveniente de | quantidade | quitada | quitado | quitados |
            recebedor | recebemos | recebemos da | recebemos do | recebi | referente a |
            referente ao | remetente | série | TED | terminal | total | total do pedido |
            transferência | tributos | valor do ICMS | valor do pagamento | valor enviado |
            valor líquido | valor recebido | valor total | via do cliente | viagem |
            acknowledgement number | acknowledgment number | aid | amount | amount received |
            amt | approved | auth | billed to | billing address | card | card ending | cash |
            change | check out | city tax | confirmation number | contactless | contribution |
            credit card | customer | debit | debit card | delivering to | delivery |
            delivery address | discount | donation | donor | EFT number | EIN |
            estimated delivery | fare | favorecido | folio no | for your records | gallons |
            has been processed | items | labor | labour | litres | mastercard | merchant |
            nightly rate | order | order date | order details | order no | order number |
            order total | paid | paid by | paid on | parts | payment | payment amount |
            payment date | payment method | payment reference | payment type | pump |
            purchase | qty | quantity | quitadas | receipt | received by | recipient |
            reference | refund | register | returns | room | room rate | sales tax |
            served by | shipping | shipping address | shipping and handling |
            shipping handling | sold by | store | subtotal | sum of | tax | tax deductible |
            tax ID | tendered | thank you | the sum of | till | tip | transaction ID |
            transaction number | trip | unleaded | VAT | visa | was successful | you paid |
            your donation | your gift
        """),
        never=_phrases("""
            nota fiscal de energia elétrica | nota fiscal fatura de serviços de comunicação
        """),
    ),
    "bills": Words(
        titles=_phrases("""
            Aviso de cobrança | Aviso de débito | Aviso de vencimento | Boleto |
            Boleto bancário | Boleto condominial | Boleto de cobrança | Boleto de condomínio |
            Boleto de pagamento | Boleto do condomínio | Carnê | Carnê de IPTU |
            Carnê de pagamento | Carnê do IPTU | Carnê IPTU | Cobrança |
            Cobrança de condomínio | Cobrança Pix | Conta de água | Conta de água e esgoto |
            Conta de celular | Conta de consumo | Conta de energia | Conta de energia elétrica |
            Conta de gás | Conta de internet | Conta de luz | Conta de telefone | Conta mensal |
            Cota condominial | Cota de condomínio | DARF | DAS | DAS MEI |
            Demonstrativo da fatura | Documento auxiliar da nota fiscal de energia elétrica |
            Documento auxiliar da nota fiscal fatura de serviços de comunicação |
            Documento de arrecadação | Documento de arrecadação de receitas estaduais |
            Documento de arrecadação de receitas federais |
            Documento de arrecadação de receitas municipais |
            Documento de arrecadação do eSocial | Documento de arrecadação do Simples Nacional |
            Documento de arrecadação estadual | Documento de arrecadação municipal |
            Documento de cobrança | Documento único de arrecadação | Documento único de cobrança |
            Duplicata de serviço |
            Duplicata mercantil |
            Fatura | Fatura cartão | Fatura de água | Fatura de água e esgoto |
            Fatura de cartão de crédito | Fatura de energia | Fatura de energia elétrica |
            Fatura de gás | Fatura de gás natural | Fatura de internet | Fatura de serviços |
            Fatura de serviços de telecomunicações | Fatura de telefonia | Fatura digital |
            Fatura do cartão | Fatura do cartão de crédito | Fatura do plano de saúde |
            Fatura mensal | Ficha de compensação | Guia da previdência social |
            Guia de arrecadação | Guia de arrecadação municipal | Guia de IPTU |
            Guia de pagamento | Guia de recolhimento | Guia de recolhimento da União |
            Guia de recolhimento do FGTS | Guia do FGTS digital | Imposto predial |
            Imposto predial e territorial urbano |
            Imposto sobre a propriedade de veículos automotores | IPTU | Lembrete de pagamento |
            Mensalidade | Mensalidade escolar | Nota de cobrança |
            Nota fiscal conta de energia elétrica |
            Nota fiscal de energia elétrica | Nota fiscal fatura |
            Nota fiscal fatura de energia elétrica | Nota fiscal fatura de serviços |
            Notificação de lançamento | Notificação de penalidade | Reaviso de vencimento |
            Recibo do pagador | Recibo do sacado | Resumo da fatura | Segunda via de conta |
            Segunda via de fatura | Simples Nacional | Sua conta de energia | Sua conta de luz |
            Sua fatura | Taxa condominial | Taxa de condomínio | Total desta fatura |
            Annual assessment | Annual bill | Assessment notice | Auto loan statement | Bill |
            Bill summary | Billing statement | Broadband bill | Business rates bill |
            Cable bill | Council tax | Council tax bill | Council tax demand notice |
            Credit card account statement | Credit card bill | Credit card statement | DARE |
            Demand notice | Disconnection notice | Dues invoice | Dues notice | Duplicata |
            eBill | Electric bill | Electric service statement | Electricity and gas bill |
            Electricity bill | Energy bill | Final notice | GARE | Gas and electricity bill |
            Gas bill | GRF | GRU | HOA assessment | HOA assessment notice | HOA dues |
            Homeowners association dues | Hospital bill | Insurance premium notice |
            Internet bill | Invoice | IPVA | Loan billing statement | Medical bill |
            Membership dues | Mobile bill | Monthly bill | Monthly mortgage statement |
            Mortgage statement | Natural gas bill | Notice of assessment due | Overdue notice |
            Parking charge notice | Parking ticket | Past due notice | Patient bill |
            Patient statement | Payment coupon | Payment due notice | Payment notice |
            Payment reminder | Payment request | Payment slip | Payment voucher |
            Penalty charge notice | Phone bill | Premium due notice | Premium notice |
            Property tax bill | Property tax notice | Property tax statement |
            Rate and valuation notice | Rates and valuation notice | Rates notice |
            Real estate tax bill | Remittance slip | Renewal invoice | Renewal notice |
            Renewal premium notice | Rent demand | Rent due | Rent invoice | Rent notice |
            Rent statement |
            Sales invoice | School fees invoice | Second notice | Service charge demand |
            Service invoice | Sewer bill | Statement of account due | Statement of charges |
            Student account | Student account statement | Student loan statement | Tax bill |
            Tax invoice | Tax notice | Toll bill | Toll invoice | Trash bill |
            Tuition and fees | Tuition and fees statement | Tuition bill | Tuition invoice |
            Tuition statement | Utility bill | VAT invoice | Water and sewer bill |
            Water and wastewater bill | Water bill | Wireless bill | Your bill |
            Your bill summary | Your broadband bill | Your council tax bill |
            Your credit card statement | Your electricity bill | Your energy bill |
            Your gas bill | Your internet bill | Your invoice | Your mobile bill |
            Your monthly bill | Your phone bill | Your water bill
        """),
        strong=_phrases("""
            agência código beneficiário | agência código cedente | agência código do cedente |
            após o vencimento | após vencimento | até o vencimento | aviso de corte |
            bandeira amarela | bandeira tarifária | bandeira verde | bandeira vermelha |
            cadastre em débito automático | classe de consumo | código da receita |
            código de cadastramento | código de débito automático | código de instalação |
            código do beneficiário | competência da fatura | condição 15 dias |
            condição 30 dias | consumo faturado | consumo kWh | conta contrato |
            contas em atraso | coparticipação | cota condominial | cota única |
            crédito rotativo | dados para pagamento | data da leitura | data de vencimento |
            data do processamento | data limite de pagamento | data processamento |
            débitos anteriores |
            desconto abatimento | encargos do rotativo | espécie doc | espécie documento |
            fatura anterior | faturas em aberto | fechamento da fatura | ficha de compensação |
            formas de pagamento da fatura | fundo de reserva | hidrômetro |
            histórico de consumo | iluminação pública | importância a pagar |
            inscrição imobiliária |
            instruções de responsabilidade do beneficiário | juros do rotativo |
            juros e ou encargos | juros encargos | leitura anterior | leitura atual |
            limite de crédito | limite disponível | limite total | linha digitável |
            local de pagamento | melhor dia de compra | mensalidade do plano |
            mensalidades em aberto | metros cúbicos |
            mora multa | não receber após | nº da instalação | nosso número |
            número da instalação | número de instalação | número de referência |
            número do documento de arrecadação | número do medidor | outras deduções |
            outros acréscimos | pagamento mínimo | pagamento total | pagamentos ao estado |
            pagar até | pagar com Pix |
            pagar este documento até | pagar via Pix | pagável em | pagável preferencialmente |
            pague com Pix | parcelamento da fatura | parcelar a fatura | período de apuração |
            Pix copia e cola | prestação 1 | próxima fatura | próxima leitura | próximas faturas |
            referência para pagamento | sacador avalista | saldo financiado |
            serviços prestados no período |
            suspensão do fornecimento | tarifa de esgoto | tensão nominal | total a pagar |
            total da fatura | total desta fatura | TUSD | unidade consumidora | uso do banco |
            valor a pagar | valor atualizado | valor da multa | valor do documento |
            valor do principal |
            valor dos juros | valor total do documento | valor venal | valores devidos |
            amount due | amount enclosed | amount payable | amount to pay | amount you owe |
            auto pay | autopay | available credit | avoid a late | bacs payment to |
            balance due | bill date | bill number | bill to | billing period | bottom portion |
            charged at a discount | check payable | checks payable | cheque payable to |
            cheques payable | cheques to |
            contractual adjustment | credit limit | current charges | current reading |
            delivery charge | delivery charges | demand notice | detach and return | due by |
            due date | due on receipt | due upon receipt | full amount may become payable |
            homeowners association | how to pay | if an instalment is missed |
            instalment payable | insurance adjustment | interest charge calculation |
            interest charged | invoice due | invoice number as the reference | invoice total |
            is due on | is now due | late after | late charge | late fee | late payment charge |
            late payment fee | late payment warning | made payable | mail your check |
            meter reading | minimum payment | MPAN | MPRN | net 10 | net 14 | net 15 | net 30 |
            net 60 | next meter read | next reading | no vat | parcel number |
            parked in a restricted street | past due |
            patient balance | pay by | pay this amount | pay your bill | payment coupon |
            payment due | payment is due | payment within | pcn no | penalty charge of |
            please detach | please pay |
            please remit | please settle | present reading | previous balance |
            previous reading | rates are due | reason for bill | reduced by a discount of |
            regular assessment |
            remit to | rent due |
            return this portion | standing charge | stormwater | supply charges |
            supply number | tax due | tax point | therms | total due | total payable |
            unit rate | valuation band | wastewater | ways to pay | your instalments are due |
            your responsibility
        """),
        usual=_phrases("""
            aceite | acréscimos | agência | água | água e esgoto | apto | atraso |
            autenticação mecânica | banco | beneficiário | bloco | carteira | cliente |
            cobrança | cobrar juros | cobrar multa | código de barras | concessionária |
            condomínio | consumo | contribuinte | cota | CPF CNPJ do pagador |
            custo efetivo total | data do documento | data limite | débito automático |
            desconto | em atraso | encargos | energia | esgoto | esta fatura | exercício |
            falta de pagamento | fatura | inscrição | instalação | instruções | juros |
            juros de mora | leitura |
            medição | medidor | mensalidade | mês de referência | mora de | multa | multa de |
            número do cliente | número do documento | pagador | pagamento | pagar | parcela |
            parcela única | parcelas | período | plano | primeira parcela | QR code | rateio |
            receita | referência | renavam | rotativo | sacado | serviços | sua fatura |
            tarifa | taxa | taxa condominial | taxa de condomínio | tensão | total |
            total a receber | total da coleta | tributo | unidade | valor | valor cobrado |
            valor da mensalidade |
            valor da parcela | valor patrimonial | valor principal | vence em | vencimento |
            account name | account no | account number | annual bill | annual percentage rate |
            APR | assessed value | assessment | balance | band | bank details | bank transfer |
            bill | billed to | billing date | cash advance | cash advances | cedente | charge |
            charges | CIP | council tax | credit line | customer charge | customer number |
            days | delinquency | delinquent | description | direct debit | due | dues |
            electricity | encargo | escrow | fee | fees | gallons | gas | hours | IBAN |
            installments | instalment | instalments | insurance paid | interest | inv |
            invoice | invoice date | invoice no | invoice number | invoice to | kWh |
            late charges | late payment | loan number | meter | monthly | new balance |
            new charges | not vat registered | outstanding balance | overdue | owed | owing |
            parcel |
            patient | patient responsibility | pay | pay online | payable by | payable to |
            payment | payment reference | payment terms | payments and credits | plan |
            PO number | precept | premium | principal | property | property tax | provider |
            purchases | quantity | rate | reference | remittance | semester | service |
            service address | service period | services | sewer | sort code | statement |
            statement balance | statement date | subtotal | supply and fit | tax | tuition |
            unit price | unpaid | usage | VAT | VAT number | VAT registration | water |
            with your payment | work carried out | you owe
        """),
        needs=_phrases("""
            a pagar | cota única | data limite | pagamento mínimo | pagar até |
            pagar este documento até | pagável | pague até | pague com Pix | vence | vencida |
            vencimento |
            due | installments | instalments | minimum payment | net 14 | net 15 | net 30 |
            overdue | pay by | pay online | pay this amount | payable | payment within |
            please pay | please remit | remit to | settle within | to pay | you owe
        """),
        never=_phrases("""
            conta debitada | data do débito | fatura paga | operação efetuada |
            pagamento confirmado | pagamento efetuado | pagamento realizado |
            transação efetuada |
            invoice paid | no payment due | no payment is due | nothing to pay |
            paid invoice | thank you for your order | thank you for your purchase |
            this is a receipt | this is not a bill | zero balance
        """),
    ),
    "statements": Words(
        titles=_phrases("""
            Agenda de recebíveis | Cadastro nacional de informações sociais |
            Caderneta | Caderneta de poupança | Carteira de investimentos | Consulta de movimentos |
            Consulta de utilização | Conta aforro | Conta corrente extrato |
            Conta poupança | Demonstrativo da conta | Demonstrativo de cotista |
            Demonstrativo de investimentos |
            Demonstrativo de movimentação | Extracto | Extracto bancário | Extracto de conta |
            Extracto mensal | Extrato |
            Extrato analítico | Extrato anual |
            Extrato bancário | Extrato combinado | Extrato completo | Extrato consolidado |
            Extrato conta corrente |
            Extrato da carteira | Extrato da conta | Extrato da conta corrente |
            Extrato da conta de pagamento | Extrato da conta digital | Extrato da conta vinculada |
            Extrato da corretora | Extrato da poupança | Extrato de ações | Extrato de aplicações |
            Extrato de ativos | Extrato de benefícios | Extrato de cartão |
            Extrato de cartão de débito |
            Extrato de cartão pré-pago |
            Extrato de conta | Extrato de conta à ordem | Extrato de conta corrente |
            Extrato de conta de depósito | Extrato de conta de depósitos |
            Extrato de conta de pagamento |
            Extrato de conta depósito | Extrato de conta digital | Extrato de conta poupança |
            Extrato de conta salário | Extrato de conta vinculada |
            Extrato de conta vinculada do FGTS | Extrato de contas | Extrato de contribuições |
            Extrato de cotista |
            Extrato de criptoativos | Extrato de custódia | Extrato de fundos |
            Extrato de fundos de investimento |
            Extrato de investimento | Extrato de investimentos | Extrato de lançamentos |
            Extrato de milhas | Extrato de movimentação | Extrato de movimentações |
            Extrato de movimentos | Extrato de negociação |
            Extrato de operações | Extrato de pagamentos | Extrato de participante |
            Extrato de poupança |
            Extrato de previdência |
            Extrato de previdência privada | Extrato de recebíveis | Extrato de renda fixa |
            Extrato de rendimentos da poupança | Extrato de tesouro direto | Extrato de transações |
            Extrato de utilização | Extrato de vale alimentação | Extrato de vale refeição |
            Extrato de vendas |
            Extrato do cartão |
            Extrato do cartão de débito | Extrato do cartão pré-pago | Extrato do cotista |
            Extrato do FGTS | Extrato do fundo | Extrato do período | Extrato do plano |
            Extrato do tesouro direto | Extrato FGTS |
            Extrato financeiro | Extrato global | Extrato integrado | Extrato mensal |
            Extrato mensal da carteira |
            Extrato mensal de conta | Extrato mensal de investimentos |
            Extrato para simples conferência | Extrato PIS PASEP | Extrato por período |
            Extrato poupança |
            Extrato previdenciário | Extrato previdenciário CNIS | Extrato resumido |
            Extrato semestral | Extrato trimestral | Extrato unificado |
            Extrato vale transporte | Histórico da carteira | Histórico de movimentações |
            Histórico de transações |
            Lançamentos do período | Movimentação da conta |
            Movimentação do período | Movimentos da conta | Movimentos de conta |
            Posição consolidada |
            Posição da carteira |
            Posição de custódia | Posição de investimentos | Posição do cotista |
            Posição financeira | Posição global | Relatório de recebimentos |
            Relatório de recebíveis | Relatório mensal da carteira |
            Resumo da carteira |
            Resumo da conta | Resumo da sua conta | Resumo de investimentos |
            Resumo do período | Saldo e extrato | Saldos e movimentos | Seu extrato |
            Últimos lançamentos |
            401 k statement | 401k statement | Account activity | Account history |
            Account statement | Account summary | Account transactions | Annual account statement |
            Annual benefit statement |
            Annual KiwiSaver statement | Annual member statement | Annual pension statement |
            Annual statement |
            Annual student loan statement |
            Annual super statement | Annual superannuation statement | Annuity statement |
            Bank account statement |
            Bank statement | Benefit statement |
            Brokerage account statement | Brokerage statement | Business account statement |
            Business checking statement | Card transactions | Cash ISA |
            Checking account statement | Checking statement | Checking summary |
            Cheque account statement | Chequing account statement | CNIS |
            Combined statement | Combined statement of accounts |
            Consolidated account statement | Consolidated portfolio statement |
            Consolidated statement | Credit union statement |
            Crypto account statement | Current account statement | Debit card statement |
            Demat account statement | Everyday account statement | Fund statement |
            Holding statement | Holdings summary |
            Instant access ISA | Interim statement |
            Investment account statement | Investment statement | Investment summary |
            IRA statement | ISA statement | KiwiSaver annual statement | KiwiSaver statement |
            Loan account statement | Member annual statement | Member benefit statement |
            Member passbook | Member statement |
            Merchant statement | Mini statement |
            Mobile money statement | Money market statement | Monthly statement |
            Mutual fund statement |
            Passbook | Payout statement | Pension benefit statement | Pension statement |
            Portfolio review |
            Portfolio statement |
            Portfolio summary |
            Portfolio valuation | PPF account statement | Prepaid card statement |
            Provident fund account statement | Provident fund statement |
            Quarterly account statement |
            Quarterly statement | Recent transactions | Regular shares |
            Retirement account statement |
            Retirement plan account statement | Retirement plan statement |
            Retirement savings statement | Retirement statement |
            Savings account statement | Savings passbook | Savings statement | Savings summary |
            Share account |
            Social security statement | Statement | Statement of account |
            Statement of account activity | Statement of accounts | Statement of holdings |
            Statement of investment | Statement of investments | Statement of pension benefits |
            Statement of savings |
            Statement of transactions | Statement of your account | Statement summary |
            Summary of accounts |
            Super statement | Superannuation statement | Term deposit statement |
            Transaction account statement | Transaction details | Transaction history |
            Transaction list |
            Transaction report | Transaction statement | Transactions | Trust account statement |
            Unit holder statement | Unitholder statement | Units statement | Valuation statement |
            Wallet statement | Yearly statement | Your account statement |
            Your account summary | Your annual pension statement |
            Your annual statement | Your benefit statement | Your KiwiSaver statement |
            Your member statement | Your monthly statement |
            Your pension statement |
            Your plan statement | Your social security statement | Your statement |
            Your super statement | Your yearly update
        """),
        strong=_phrases("""
            agenda de recebimentos | aplicação automática | aplicação financeira |
            bandeira produto | certificados de aforro | cheque especial |
            come cotas |
            compra cartão | conta à ordem | conta de origem dos recursos | conta vinculada |
            contribuições no período | contribuições realizadas |
            cota aquis |
            cotas adquiridas | cotas resgatadas | crédito de JAM | créditos do período |
            créditos recebidos | custódia remunerada |
            data histórico |
            data lançamento | data mov | data movimentação | data movimento | data valor | deb aut |
            deb cartao |
            débitos do período | débitos realizados | descritivo | detalhamento da carteira |
            dinheiro que entrou |
            dinheiro que saiu | domicílio bancário |
            entradas e saídas |
            extrato bancário |
            extrato de conta |
            extrato emitido | extrato mensal | imposto de renda retido | já liquidados |
            juros e atualização monetária |
            lançamentos do período | lançamentos futuros |
            levantamento atm | liquidação de operação | movimentações do período |
            movimentos do período | nº de cotas | patrimônio consolidado | patrimônio líquido |
            pix env | pix rec |
            portabilidades |
            posição consolidada |
            posição na data | preço médio | quantidade de cotas | quantidade de unidades |
            recarga de benefício | recargas no período | recebimentos no período |
            recebíveis |
            relações previdenciárias | rendimento bruto no mês | rendimentos creditados |
            rentabilidade acumulada |
            rentabilidade bruta | rentabilidade líquida | rentabilidade no ano |
            rentabilidade no mês | rentabilidade no período | reserva acumulada |
            resgate automático | resgates |
            resumo da conta | resumo da sua conta | resumo do período | saldo a receber |
            saldo acumulado | saldo ant |
            saldo anterior |
            saldo aplicado |
            saldo após | saldo atual | saldo atual das cotas | saldo atualizado | saldo autorizado |
            saldo bloqueado |
            saldo bruto |
            saldo consolidado | saldo contábil | saldo contabilístico | saldo credor |
            saldo da conta |
            saldo depois | saldo devedor credor | saldo devedor em conta | saldo diário |
            saldo disponível |
            saldo do dia |
            saldo do mês anterior |
            saldo do período | saldo em conta | saldo em cotas | saldo em reais | saldo final |
            saldo inicial |
            saldo inicial do período | saldo investido |
            saldo líquido | saldo na data | saldo no fim do mês | saldo no fim do período |
            saldo no final do período | saldo no início do mês |
            saldo no início do período | saldo para fins rescisórios |
            saldo parcial |
            saldo por dia de aniversário | saldo projetado | saldo total em conta |
            saldo total investido | saldo transportado |
            saque aniversário | saque atm |
            seu saldo em | simples conferência |
            taxa de administração |
            taxa de carregamento | TED recebida | total aplicado | total de aplicações |
            total de créditos |
            total de débitos |
            total de entradas | total de resgates | total de saídas | total entradas |
            total saídas |
            transferência recebida | transferências recebidas | unidades de participação |
            valor bruto atual | valor da cota |
            valor da quota | valor líquido atual | vendas e recebimentos | vendas no período |
            vínculo previdenciário |
            account activity | account number ending | account opening balance | account value |
            ACH credit | ACH debit | AER |
            annual percentage yield | arranged overdraft | asset allocation | ATM withdrawal |
            available balance | average balance | b fwd | bal b f | bal c f | balance after |
            balance as at | balance as of | balance at |
            balance at end of month | balance at start of month | balance b f |
            balance brought forward |
            balance c f | balance carried forward | balance units | beginning balance |
            beginning market value | beginning value | benefits earned | buy sell | c fwd |
            carried forward |
            cash balance | change in value | charges we took | check each entry | checks paid |
            closing bal |
            closing balance |
            closing units | closing value |
            contributions paid by you | contributions received | contributions tax | cost basis |
            cost value | cr balance |
            credit interest | credit union |
            daily balance |
            death benefit | debit interest | depository account | deposits and additions |
            deposits and credits |
            deposits and interest | deposits and other credits |
            dividend annual | dividend reinvested | dividends and interest | dividends paid |
            electronic deposits | electronic withdrawals | employee contributions |
            employee share | employer contributions | employer match |
            employer share | end balance |
            end of period | ending balance | ending market value | ending shares | ending value |
            estimated annual income | financial services compensation scheme | FSCS | fund value |
            gain loss |
            government contribution | insurance fees | interest added | interest credited |
            interest earned |
            investment earnings | investment option | investment returns | ledger balance |
            loyalty bonus | market price | member FDIC |
            member tax credit | merchant category | money in | money out | narration |
            NAV per unit | net asset value | net contributions | normal retirement date |
            number of shares |
            number of units | opening bal | opening balance |
            opening units | opening value |
            overdraft limit | paid out | payroll transfer | pension earned | pension pot |
            pension share |
            personal rate of return | plan value |
            portfolio value | post date | posted date | posting date | PRAN |
            prescribed investor rate |
            preservation age | preserved | previous statement | rate of return |
            repayments made | roll no | running balance | share savings | shares held |
            standing order | start balance | start of period | starting balance | statement period |
            superannuation guarantee | tax relief from the government | tax year end |
            term deposit | this statement covers |
            this statement shows | total contributions for the year | total deposits |
            total paid in | total paid out | total return |
            total shares |
            total withdrawals |
            total withdrawals for the year | transaction date | transaction detail |
            transfer value | txn date | unit balance |
            units allotted | units held |
            unrealised gain | unrealized gain | value date | vested | withdrawal benefit |
            withdrawal value | withdrawals and debits |
            withdrawals and other debits | your account value | your contributions |
            your employer contributed | your employer s contributions | your investments |
            ytd dividends
        """),
        usual=_phrases("""
            à ordem | ações | agência | aplicação | aplicações | aposentadoria | assessor |
            atualização monetária |
            benefício | cartão | cashback | categoria | CDB |
            CDI | cheque |
            cliente | competência | composição | compra | compra débito | compras | conta |
            conta corrente | conta poupança | contribuição |
            corretora | cota | cotas | cred | crédito | crédito salário | créditos | custódia |
            data |
            data base | data fim | data início | débito |
            débitos | dep | depósito |
            depósitos | descrição | detalhes | dividendos |
            DOC |
            documento | empregador | entrada | entradas | extrato | FGTS | fundo | fundos |
            fundos imobiliários | histórico | ibovespa | integração | IOF | IR | juros |
            lançamento |
            lançamentos |
            levantamento | mês | mov | movimentação |
            movimentações |
            movimento | movimentos | NIF | NIT | operações | pagamento | papel | parcelas |
            participante |
            patrimônio |
            perfil do investidor |
            performance |
            período | PGBL | PIX | Pix enviado | Pix recebido | plano | portfolio | posição em |
            poupança |
            proventos | qtde | quantidade | recarga | remuneração | remunerações | renda fixa |
            renda variável | rendimento |
            rendimento bruto | rendimentos | rentabilidade | resgate | resumo | saída | saídas |
            saldo |
            saldo em |
            saldo total | saldos | saque | tarifa | taxa | TED | tesouro | tipo | titular |
            titularidade | títulos | total investido |
            transf | transferência | transferência enviada | transferências | trf | valor |
            valor aplicado |
            valor atual |
            valor bruto | valor líquido | vencimento | VGBL | vínculos |
            account | account balance | account holder | account name | account number |
            account summary | account type | ACH |
            allocation | asset class | ATM |
            b f | balance | BIC | bonds |
            branch | brought forward | BSB | card purchase | cash | charges | checking |
            cheque no | chq no | closing | contribution |
            contributions |
            CR | credit |
            credits | current balance | current value | customer | date | date of birth | debit |
            debits | deposit |
            deposits |
            description | direct debit | direct deposit | dividend | dividends | DR | eftpos |
            employee | employer | equities |
            faster payment | FDIC | fees | fund | fund name | funds | gain | gross | growth |
            growth fund | holdings |
            IBAN |
            IFSC | interest |
            interest paid | investment | investment performance | investments | last statement |
            loss | lump sum | market value |
            member | member id | member number | members | membership category | mobile money |
            NAV | net change |
            net earnings | opening | overdraft |
            page | paid | paid in | particulars | passbook | payroll | pension |
            pension contribution | pensionable pay |
            period |
            plan | plan summary | POS |
            price | purchases | quarter | redemption | ref | retirement | retirement age | return |
            returns |
            sale | saques |
            savings |
            scheme | securities | security | shares |
            sort code |
            statement | statement date | statement no | statement number | summary | SWIFT |
            tarifas |
            tax | total | total credits |
            total debits |
            total value |
            transaction | transaction type | transactions | transfer | type | UAN | unit price |
            units | value |
            value of your investments |
            withdrawal |
            withdrawals | withdrawn | year to date
        """),
        never=_phrases("""
            extrato CF-e | extrato de contrato | extrato do contrato | pagamento mínimo |
            total a pagar | total da fatura | valor a pagar | vencimento da fatura |
            amount due | balance due | gross pay | guest folio | minimum payment | net pay |
            pay by | payment due | please pay | room charge | thank you for staying |
            total due
        """),
        made=_phrases("""
            Extrato da … | Extrato de … | Extrato do … | … Account Statement
        """),
    ),
    "contracts": Words(
        titles=_phrases("""
            Acordo de cavalheiros | Acordo de confidencialidade | Acordo de não divulgação |
            Acordo de parceria |
            Acordo de prestação de serviços | Acordo de sigilo | Acordo individual |
            Adenda ao contrato | Aditamento ao contrato | Aditamento contratual |
            Aditivo contratual |
            Alteração contratual | Aluguel p/ temporada | Aluguel por temporada | Apólice |
            Apólice de seguro |
            Apólice de seguro auto |
            Apólice de seguro automóvel | Apólice de seguro de saúde | Apólice de seguro de vida |
            Apólice de seguro empresarial | Apólice de seguro residencial | Auto de arrendamento |
            Bilhete de seguro |
            Cédula de crédito bancário |
            Certificado de seguro | Certificado individual de seguro | Compra e venda de veículo |
            Compromisso de compra e venda |
            Compromisso de venda e compra | Condições contratuais | Condições de uso |
            Condições especiais | Condições gerais |
            Condições gerais de uso |
            Condições gerais de venda | Condições gerais do contrato |
            Condições gerais do seguro | Condições particulares |
            Condições particulares da apólice | Confissão de dívida |
            Confissão e parcelamento de dívida | Consignação em folha de pagamento | Contrato |
            Contrato a termo certo |
            Contrato administrativo | Contrato de abertura de conta |
            Contrato de adesão | Contrato de administração | Contrato de aluguel |
            Contrato de aprendizagem | Contrato de arrendamento |
            Contrato de arrendamento para habitação | Contrato de arrendamento urbano |
            Contrato de assinatura |
            Contrato de cartão de crédito | Contrato de casamento | Contrato de cessão |
            Contrato de comodato |
            Contrato de compra e venda | Contrato de confidencialidade | Contrato de consórcio |
            Contrato de convivência | Contrato de corretagem | Contrato de crédito |
            Contrato de crédito ao consumo | Contrato de crédito pessoal | Contrato de depósito |
            Contrato de doação |
            Contrato de empreitada |
            Contrato de empréstimo | Contrato de estágio | Contrato de experiência |
            Contrato de financiamento | Contrato de fornecimento | Contrato de franquia |
            Contrato de honorários | Contrato de hospedagem | Contrato de licença |
            Contrato de licença de uso | Contrato de licenciamento | Contrato de locação |
            Contrato de locação comercial | Contrato de locação de imóvel |
            Contrato de locação de veículo | Contrato de locação residencial |
            Contrato de manutenção | Contrato de matrícula | Contrato de mútuo |
            Contrato de parceria | Contrato de parceria agrícola | Contrato de permuta |
            Contrato de plano de saúde |
            Contrato de prestação de serviços | Contrato de prestação de serviços educacionais |
            Contrato de promessa de compra e venda | Contrato de renegociação de dívida |
            Contrato de representação comercial |
            Contrato de seguro | Contrato de serviço | Contrato de serviços |
            Contrato de sociedade | Contrato de trabalho |
            Contrato de trabalho a termo certo | Contrato de trabalho intermitente |
            Contrato de trabalho por prazo determinado |
            Contrato de trabalho sem termo | Contrato de transporte |
            Contrato de união estável | Contrato individual de trabalho | Contrato particular |
            Contrato por prazo determinado | Contrato promessa |
            Contrato promessa de compra e venda | Contrato social |
            Contrato social de constituição | Convenção de condomínio |
            Empréstimo com consignação | Empréstimo consignado | Escritura de compra e venda |
            Escritura de doação | Escritura pública | Escritura pública de compra e venda |
            Escritura pública de união estável | Estatuto social | Frontispício da apólice |
            Instrumento de cessão | Instrumento particular |
            Instrumento particular de compra e venda |
            Instrumento particular de confissão de dívida | Instrumento particular de contrato |
            Nota promissória | Primeiro termo aditivo | Promessa de compra e venda |
            Proposta aceita | Proposta de adesão | Proposta de adesão e contrato |
            Registro de aceite | Regulamento do consórcio |
            Regulamento do plano |
            Seguro automóvel |
            Seguro de automóvel |
            Seguro de responsabilidade civil | Seguro de vida | Seguro multirriscos habitação |
            Seguro residencial | Seguro viagem |
            Termo aditivo |
            Termo aditivo ao contrato | Termo de acordo | Termo de adesão | Termo de cessão |
            Termo de cessão de imagem | Termo de comodato | Termo de compromisso |
            Termo de compromisso de estágio | Termo de confidencialidade |
            Termo de confissão de dívida | Termo de contratação | Termo de contratação de serviços |
            Termo de contratação e adesão |
            Termo de doação |
            Termo de estágio | Termo de locação |
            Termo de prestação de serviços | Termo de responsabilidade | Termo de sigilo |
            Termo de uso | Termo de voluntariado | Termos de serviço |
            Termos de uso | Termos de uso e contrato de licença | Termos e condições |
            Termos e condições de uso |
            Agreement | Agreement for sale | Agreement for services |
            Agreement for the sale of a vehicle |
            Agreement of sale | Amendment to agreement | Amendment to lease | Apartment lease |
            Apartment lease agreement |
            Asset purchase agreement |
            Assured shorthold tenancy | Assured shorthold tenancy agreement |
            Auto insurance policy | Auto policy declarations | Bareboat charter | Bill of sale |
            Booking conditions | Car insurance policy | Car rental agreement |
            Cardholder agreement |
            Catering contract | Certificate of insurance | Certificate of motor cover |
            Certificate of motor insurance |
            Commercial lease | Commercial lease agreement | Conditional sale agreement |
            Conditions of carriage |
            Conditions of hire | Conditions of sale | Confidentiality agreement |
            Confidentiality deed | Construction contract | Consultancy agreement |
            Consulting agreement | Contract | Contract for sale | Contract for services |
            Contract of employment | Contract of sale | Contractor agreement |
            Cover note | Coverage summary | Credit agreement | Credit card agreement |
            Customer agreement |
            Data processing agreement | Declarations | Declarations page | Deed of assignment |
            Deed of gift | Deed of guarantee | Deed of trust |
            Deed of variation | Distrato |
            Distribution agreement | Employment agreement | Employment contract |
            Employment offer and agreement | End user licence agreement |
            End user license agreement | Engagement letter | Equipment lease agreement |
            Event contract |
            Evidence of insurance | Evidence of property insurance | Fixed sum loan agreement |
            Franchise agreement |
            Freelance agreement |
            Freelance contract | General terms and conditions | Grant deed |
            Guarantee agreement | Gym membership agreement |
            Hire agreement | Hire purchase agreement | Home insurance policy |
            Homeowners declarations page | Homeowners policy | Homeowners policy declarations |
            House lease |
            Independent contractor agreement | Insurance certificate | Insurance policy |
            Insurance schedule | Internship agreement | Joint venture agreement |
            Key employment terms | Lease |
            Lease addendum | Lease agreement | Lease extension | Lease of | Lease renewal |
            Letter of agreement |
            Letter of engagement | Licence agreement |
            Licence to occupy | License agreement | Life insurance policy | Loan agreement |
            Lodger agreement |
            Maintenance agreement | Management agreement | Master services agreement |
            Membership agreement | Memorandum of agreement | Memorandum of understanding |
            Mortgage deed | Motor insurance policy | Motor insurance schedule |
            Mutual non-disclosure agreement |
            Non-disclosure agreement |
            Nondisclosure agreement | Operating agreement | Pacto antenupcial |
            Particulars of employment | Parties to the agreement | Partnership agreement |
            Personal guarantee | Personal loan agreement |
            Pet insurance policy | Photography contract | Policy certificate | Policy declarations |
            Policy declarations page |
            Policy document | Policy schedule | Prenuptial agreement |
            Principal statement of terms | Professional services agreement | Promissory note |
            Purchase agreement |
            Purchase contract | Quitclaim deed | Real estate purchase agreement | Rental agreement |
            Renters insurance policy | Residential lease | Residential lease agreement |
            Residential purchase agreement | Residential rental agreement |
            Residential tenancy agreement | Retail installment contract |
            Retail installment sale contract | Retail instalment sale contract |
            Room rental agreement | Roommate agreement | Sale agreement |
            Sale and purchase agreement | Sales agreement | Sales contract |
            Schedule of insurance | Separation agreement | Service agreement |
            Services agreement | Settlement agreement | Share purchase agreement |
            Shareholders agreement | Software licence agreement | Software license agreement |
            Standard terms and conditions | Statement of employment particulars |
            Statement of insurance | Statement of main terms of employment |
            Statement of particulars of employment |
            Statement of terms | Statement of terms and conditions of employment |
            Statement of work |
            Stock purchase agreement | Storage agreement | Sublease agreement |
            Subscription agreement | Supply agreement | Table of cover | Tenancy agreement |
            Terms and conditions | Terms and conditions of employment | Terms of business |
            Terms of engagement | Terms of hire | Terms of sale |
            Terms of service | Terms of use | Transfer of whole of registered title |
            Transfer of whole of registered titles | Travel insurance policy | User agreement |
            Vehicle bill of sale | Vehicle lease agreement | Vehicle purchase agreement |
            Vehicle rental agreement | Vehicle sale agreement | Warranty deed | Wedding contract |
            Wedding photography contract | Written statement of employment particulars |
            Written statement of particulars |
            Written statement of terms and conditions of employment | Your motor insurance policy |
            Your policy schedule | Zero hours contract
        """),
        strong=_phrases("""
            a sociedade girará | aceite desta proposta | acordam entre si |
            administradora de consórcio |
            alienação fiduciária | ao acessar |
            ao marcar li e concordo | ao utilizar este | arrendamento urbano | arrendatária |
            arrendatário | as partes acima |
            as partes acordam | as partes ajustam | as partes resolvem | bolsa auxílio |
            capital seguro |
            cede e autoriza | celebram entre si | celebram o presente | cessionária | cessionário |
            cláusula 1 |
            cláusula 1a | cláusula 2 | cláusula 2a | cláusula 3 | cláusula 3a |
            cláusula 4 | cláusula 4a | cláusula 5 | cláusula 5a | cláusula décima |
            cláusula oitava | cláusula penal | cláusula primeira |
            cláusula quarta |
            cláusula quinta | cláusula segunda |
            cláusula sétima | cláusula sexta | cláusula terceira |
            cobertura fotográfica | cobertura parcial temporária | comodante | comodatária |
            comodatário |
            concedente do estágio | concordo com as condições |
            condições particulares | confessa dever | consumidor aderente | contratada |
            contratante | contratantes | da rescisão | da vigência | das obrigações |
            de outro lado | de pleno direito | de um lado | denúncia do contrato | deste contrato |
            devedor fiduciante | direito de arrependimento | disposições gerais | do foro |
            do objeto |
            do outro lado | do pagamento e do reajuste | doadora | donatária | donatário |
            dono da obra | doravante |
            é celebrado | é livremente celebrado | elegem o foro |
            eleito o foro |
            em comodato |
            em regime de comodato | emitente promete | empréstimo é gratuito |
            entre os outorgantes | este contrato |
            estes termos | faturação e pagamento | feito em duplicado | fica eleito |
            ficam eleitas |
            fidelidade mínima |
            firmam o presente | força de contrato |
            forma e condições | foro da comarca |
            franqueada | franqueadora | honorários de êxito | igual teor | importância segurada |
            informações confidenciais |
            infração contratual | instrumento contratual | irrevogável e irretratável |
            justas e contratadas |
            justo e contratado |
            justos e contratados | lei do inquilinato | li e aceito | li e concordo |
            licenciada | licenciante | limite de responsabilidade | limite máximo de garantia |
            limite máximo de indenização |
            liquidação antecipada | livre de ônus | livre e desembaraçado | locador | locadora |
            locatária | locatário | mediante as cláusulas | multa proporcional | multa rescisória |
            mutuário |
            não exclusiva e intransferível |
            o assinante declara |
            o cliente responde por | o contratado |
            o empreiteiro | o ora contratado | o presente contrato | objeto do contrato |
            obriga as partes |
            obriga se a | obrigam se | os bens permanecem de propriedade | os contratantes |
            outorgada |
            pagarei por esta |
            parte contratante | parte receptora |
            parte reveladora | pela presente cédula | pelas cláusulas seguintes | pelo preço certo |
            pelo presente |
            período experimental | período normal de trabalho | pessoa segura |
            por conta do empreiteiro | por estarem |
            por este instrumento |
            prazo de fidelidade |
            prêmio líquido |
            prêmio total | presente contrato | presente instrumento | prestadora obriga |
            primeira outorgante | primeiro outorgante | promessa de pagamento |
            prometo pagar |
            promitente comprador | promitente comprador a | promitente vendedor |
            promitente vendedora | recebi cópia e concordo |
            regido pelas leis | regido por |
            regulamento interno |
            renova automaticamente | renova se automaticamente | rescinde o contrato |
            rescindido | reserva de domínio | resolução do contrato | resolvem constituir |
            resolvem de comum acordo | retribuição mensal |
            riscos cobertos | segunda outorgante | segundo outorgante | senhorio |
            sobre o valor da condenação | têm entre si |
            termo de aceite |
            termo de comodato | termos aceitos | título gratuito e por prazo indeterminado |
            tomador do seguro | unidade concedente |
            uso exclusivo residencial |
            valor de reposição |
            valor financiado | valor liberado |
            valor total financiado | vencimento antecipado | vende ao comprador |
            vigência do seguro | vontade das partes |
            accept these terms | acceptance of terms | agree as follows | agree to be bound |
            agreed and accepted by | agreement for sale |
            agreement is made between | agrees to buy |
            agrees to pay | agrees to sell | all other perils | amount financed | amount of credit |
            as a deed |
            between the parties |
            bodily injury | borrower may prepay | business use excluded | by and between |
            by clicking |
            by using the service |
            by using this | cash price | combined single limit | compulsory excess |
            confidential information |
            construed in accordance with | continuous employment | copy of the contract |
            counterparts |
            cover starts | coverage a | coverage limits | days written notice | deed of sale |
            disclosing party |
            duly executed | duration of agreement | each accident | each occurrence | each person |
            employment began |
            employment commenced | employment will begin | entire agreement |
            estipulante |
            executed as a deed | finance charge | for value received | force majeure |
            full title guarantee | good and valuable consideration | governed by and construed |
            governed by the law | governed by the laws |
            governing law | grievance procedure | hereinafter | hereof | hereto | hereunder |
            holiday entitlement |
            i have read and accept | in consideration of | in witness whereof |
            indemnification | independent contractor | insured person | insured value |
            insured vehicle | insuring agreement | interest at the rate |
            is made between |
            is made on |
            joining fee | joint and several | jointly and severally | landlord and tenant |
            length of probation | lessee |
            lessor | licence fee | licensee |
            licensor |
            life assured | limit of liability | limitation of liability | limits of liability |
            loss payee | made and entered | made between us | may terminate | membership terms |
            minimum term |
            mortgagee | mutual covenants | mutuante | named insured | no claims discount |
            non disclosure | normal hours of work | normal place of work |
            notice period for termination | now therefore |
            offer to purchase |
            parties have agreed | period of cover | period of hire | period of insurance |
            period of insurance cover | period of notice | personal liability | policy period |
            policy term | principal sum |
            probation period | probationary period |
            promise to pay | promises to pay | promitente | property damage | quiet enjoyment |
            receipt of which is hereby acknowledged | receiving party |
            regulated by the consumer credit act | regulated by the consumer credit act 1974 |
            remuneration package | renew automatically |
            repossession | right of withdrawal |
            right to cancel | right to withdraw | security interest | seller creditor |
            severability |
            shall be governed | signed as a deed | sold as seen | successors and assigns |
            sum assured | sum insured |
            tenancy deposit |
            term of this | terminate this | territorial limits | the agreement | the borrower |
            the client agrees | the client shall |
            the consultant | the contract between us | the contractor | the couple agree |
            the customer agrees |
            the customer shall |
            the discloser |
            the disclosing | the employee shall | the franchisee | the guarantor | the hirer |
            the insured |
            the landlord agrees | the landlord must | the landlord shall | the landlord will |
            the lender |
            the licensee | the licensor | the parties agree |
            the parties hereby agree | the purchaser and the seller | the receiving |
            the seller agrees |
            the studio agrees | the supplier shall | the tenant agrees | the tenant must |
            the tenant shall |
            the tenant will | the transferee | the transferor | the undersigned | the vendor |
            thereof |
            these terms are | this agreement | this contract | this deed | this lease |
            this lease agreement | this policy covers | this tenancy | total amount of credit |
            total charge for credit |
            truth in lending |
            type of cover | unpaid principal |
            voluntary excess | waiting periods | waives presentment |
            what is covered | what is not covered | what you have agreed to | whereas |
            withdraw from this agreement | witnesseth |
            you agree to | your cancellation rights | your employment | your right to withdraw |
            your rights to cancel
        """),
        usual=_phrases("""
            a empregadora | aceite | aceito por | acordo | aditivo | administradora | adquirente |
            alienante |
            alimentação | aluguel |
            aluguel mensal |
            anexo | apólice |
            as partes | assinante | assinatura | aviso prévio | beneficiários | benefícios |
            benfeitorias |
            capital social | carências | cargo | caução |
            celebrado | cláusula |
            cobertura | cobertura básica | coberturas | cobrança | código civil | comarca |
            comodato |
            comprador |
            concedente | condições | condições gerais | confidencial | confidencialidade |
            conforme |
            consignação |
            consolidação das leis do trabalho | consorciado | contratação | contratado | contrato |
            coparticipação | corretor |
            credor |
            credora | danos | das partes | descumprimento | desistência | devedor | devedora |
            devolução | direitos | do prazo | do preço | duas vias | duração | emitente |
            empregado |
            empregador |
            empreiteiro | empresa | entre si | estagiário | este termo | exclusividade | execução |
            férias |
            fiador |
            fiadora | fornecedor | foro |
            franquia | função |
            garantia | garantias | horário | imóvel |
            inadimplemento | indenização | início de vigência | inquilina | inquilino |
            instituição de ensino |
            jornada | jornada de trabalho |
            juros | legislação | LGPD | licença | locação |
            local de trabalho | manutenção | mensal | mensalidade | mercadoria | mora | multa |
            multa contratual | na assinatura | neste ato | nota promissória | o comprador |
            o empregado |
            o empregador |
            o usuário | o vendedor | objeto | obriga | obrigação | obrigações | outorgante |
            pagamento |
            pagar | parágrafo primeiro | parágrafo único | partes | período |
            período de experiência | permanência | plano | prazo |
            prazo de entrega | prazo indeterminado | prazo mínimo | preço | preço fechado | prêmio |
            proposta |
            propriedade intelectual |
            proprietário | quotas | reajuste |
            remarcação | renda | renovação | renovação automática | renúncia | rescisão |
            responsabilidade |
            retribuição | salário |
            sede | segurado |
            segurador | seguradora | segurados | seguro | serviço | serviços | sinistro |
            sinistros |
            sócio | sócios | SUSEP | taxa de instalação | taxa de juros | teletrabalho | termos |
            testemunhas |
            trabalhador | trabalhadora | usuário |
            usufruto | valor | vencimento | venda | vendedor |
            vigência |
            vigente |
            você concorda |
            addendum | aderente | agree that | agree to | agreed | agreement | agreement number |
            agrees that | agrees to |
            amendment |
            annual leave | annual premium | arbitration | assignment | beneficiary | bond |
            borrower |
            breach | buyer |
            cancel within 14 days | cancellation | charges | clause |
            client | co buyer | collision | commencement date | commencing | company |
            comprehensive | condition | conditions | conditions of | confidential |
            confidentiality |
            consideration | contract | contractor | cooling off | cover | coverage | days notice |
            dealer | declarations | deductible | default | delivery | deposit | deposit protection |
            dispute | disputes | duties |
            dwelling | early repayment | effective date | employee | employer | end date |
            endorsement |
            endorsements |
            entered into |
            excess | executed | expiry date | fee | fees | fiadores | fixed term |
            goods | grievance | guarantor | hereby | herein | hire | hirer | holiday |
            hourly rate | hours of work |
            indemnify |
            insurance | insured |
            insurer | intellectual property | inventory | job title | jurisdiction | landlord |
            landlord s |
            law |
            laws | lease | lender | liability | licence | limits | loan amount | maintenance |
            membership |
            missing payments | monthly fee |
            monthly rent |
            next renewal date | normal hours | not refundable | notice | notice period | notices |
            obligations |
            occupier | owner |
            parties |
            party | payment |
            penalty | people covered | perils | pets | place of work | plan name | policy |
            policy number |
            policy start date | policyholder |
            position | postponement | premises | premium | prepayment | probation | property |
            purchase price |
            purchaser | rate of pay | renewal | rent |
            repairs | repayment | repayments | representations | rest day | retainer | rights |
            salary |
            schedule |
            section |
            security deposit |
            seller | services |
            shall |
            shall not | shall pay | sick pay | signature | signed | signed by | start date |
            sublet | subletting | supplier | tenancy | tenant |
            tenants | term |
            terminate | termination | terms | testemunha | the buyer | the client | the employee |
            the employer | the insurer | the owner | the parties | the policy | the premises |
            the recipient | the seller | the tenant | these conditions | these terms |
            this policy | total of payments | trade secrets | user | users | utilities | vehicle |
            vendor | waiver |
            warranties | warranty | witness | working hours | written notice
        """),
        never=_phrases("""
            apache license | general public license | permission is hereby granted |
            redistribution and use | software is provided |
            warranties or conditions of any kind
        """),
        made=_phrases("""
            Acordo de … | Apólice de … | Compromisso de … | Contrato de … | Contrato para … |
            Contrato particular de … | Escritura de … | Escritura pública de … |
            Instrumento particular de … | Agreement for … | Contract for … | Deed of … |
            Lease of … | … Agreement | … Contract | … Deed | … Lease | … Tenancy
        """),
    ),
    "identity": Words(
        titles=_phrases("""
            Autorização para conduzir ciclomotor | Cadastro da pessoa física |
            Cadastro de pessoa física | Cadastro de pessoas físicas | Cartão CPF |
            Cartão de identidade | Cartão do SUS | Cartão nacional de saúde | Cartão SUS |
            Carteira da pessoa idosa | Carteira de estudante | Carteira de habilitação |
            Carteira de identidade | Carteira de identidade de advogado |
            Carteira de identidade militar | Carteira de identidade nacional |
            Carteira de identidade profissional | Carteira de identificação estudantil |
            Carteira de registro nacional migratório | Carteira de registro profissional |
            Carteira de trabalho | Carteira de trabalho digital |
            Carteira de trabalho e previdência social | Carteira digital de trânsito |
            Carteira funcional | Carteira nacional | Carteira nacional de habilitação |
            Carteira profissional | Cédula de identidade | Cédula de identidade de estrangeiro |
            Cédula de identidade de médico | Cédula de identidade médica |
            Cédula de identidade profissional | Certidão de casamento |
            Certidão de emancipação | Certidão de inteiro teor | Certidão de nascimento |
            Certidão de nascimento em inteiro teor | Certidão de natimorto | Certidão de óbito |
            Certidão de quitação eleitoral | Certidão de transcrição | Certidão de união estável |
            Certificado de alistamento militar | Certificado de dispensa de incorporação |
            Certificado de isenção | Certificado de naturalização |
            Certificado de registo de cidadão da União Europeia | Certificado de reservista |
            Certificado do registo de cidadão da União Europeia | Certificado militar | CNH |
            CNH digital | Comprovante de inscrição |
            Comprovante de inscrição CPF |
            Comprovante de inscrição no cadastro de pessoas físicas |
            Comprovante de inscrição no CPF | Comprovante de situação cadastral |
            Comprovante de situação cadastral no CPF | CPF | Documento comprovativo de inscrição |
            Documento de identidade |
            Documento nacional do estudante |
            Documento provisório de registro nacional migratório | e-Título |
            Identidade de advogado | Identidade digital | Identidade funcional |
            Identidade militar | Identidade profissional | Passaporte | Passaporte brasileiro |
            Permissão internacional para dirigir | Permissão para dirigir | Registro civil |
            Registro civil de nascimento | Registro geral | Registro nacional de estrangeiro |
            Registro nacional migratório | República Federativa do Brasil Passaporte |
            Título de eleitor | Título eleitoral | Título eleitoral digital |
            Aadhaar | Aadhaar card | Abridged birth certificate | Abridged marriage certificate |
            Adoption certificate |
            Adult proof of age card | Alien registration card |
            Anonymous elector's document | Australian citizenship certificate |
            Australian passport | Biometric residence permit |
            Birth certificate | Birth registration | British nationality act 1981 |
            British passport | Canadian citizenship certificate | Canadian passport |
            Certificate of adoption |
            Certificate of Australian citizenship | Certificate of birth |
            Certificate of British citizenship |
            Certificate of Canadian citizenship | Certificate of change of name |
            Certificate of citizenship |
            Certificate of civil partnership |
            Certificate of death | Certificate of divorce | Certificate of identity |
            Certificate of Indian status | Certificate of live birth |
            Certificate of marriage | Certificate of name change |
            Certificate of nationality | Certificate of naturalisation |
            Certificate of naturalization |
            Certificate of New Zealand citizenship | Certificate of no record of marriage |
            Certificate of registration of birth |
            Certification of birth | Certification of live birth | Certification of marriage |
            Certification of report of birth | Certification of vital record |
            Certified abstract of marriage | Certified copy of a birth certificate |
            Certified copy of a death certificate | Certified copy of a marriage certificate |
            Certified copy of an entry |
            Certified copy of an entry of birth |
            Certified copy of an entry of death | Certified copy of an entry of marriage |
            Certified copy of birth certificate | Certified copy of death certificate |
            Certified copy of marriage certificate | Change of name certificate |
            Change of name deed | Citizen card |
            Citizenship card | Citizenship certificate | Civil partnership certificate |
            Commercial driver license |
            Commercial driver's license | Confirmation of social insurance number |
            Consular report of birth abroad | Convention travel document | Death certificate |
            Deed of change of name | Deed poll | Divorce certificate | Driver licence |
            Driver license | Driver's licence | Driver's license | Driver's permit |
            Drivers licence | Drivers license |
            Driving licence | Driving license | Elector photo identity card |
            Elector's photo identity card | Emergency passport | Emergency travel document |
            Employment authorization |
            Employment authorization card |
            Employment authorization document | Employment permit | Enhanced driver license |
            Enhanced driver's license | Entry of birth |
            Entry of death |
            Entry of marriage | Extract from the register of births |
            Extract from the register of deaths | Extract from the register of marriages |
            Extract of an entry in a register of births |
            Extract of an entry in a register of deaths |
            Extract of an entry in a register of marriages | Green card | ID card |
            Identification card | Identity card |
            Identity certificate | Identity document | Instruction permit |
            International driving permit |
            Irish passport | Irish residence permit | Learner driver permit | Learner licence |
            Learner license |
            Learner permit |
            Learner's licence | Learner's license | Learner's permit |
            Marriage certificate |
            Marriage licence | Marriage license | Medicare card | Military identification card |
            National ID |
            National ID card | National identification card | National identification number |
            National identification number slip | National identity card |
            National identity document | National registration identity card |
            New Zealand birth certificate | New Zealand passport | Operator license |
            Operator's license | PAN card | Passport |
            Passport card |
            Permanent account number | Permanent account number card | Permanent resident card |
            Photo card | Photo driving licence | Photo ID card | Photo identification card |
            PIN certificate | Proof of age card | Provisional driver licence |
            Provisional driving licence |
            Provisional licence | Public services card | Refugee travel document |
            Register of births | Registration certificate of European Union citizen |
            Registration of birth | Residence card |
            Residence permit |
            Resident card |
            Smart ID card | Social insurance number | Social security card | State ID |
            State ID card |
            State identification | State identification card |
            Student ID card | Student identification card |
            Taxpayer identification card | Taxpayer identification number card |
            Taxpayer registration number | Temporary driver license | Temporary driver's license |
            Tribal identification card | Unabridged birth certificate |
            Unabridged marriage certificate | Uniformed services identification card |
            United States of America passport |
            United States passport | Voter authority certificate | Voter card | Voter ID card |
            Voter identification card |
            Voter identity card | Voter information card | Voter registration |
            Voter registration card |
            Voter registration certificate | Voter's identification card |
            Your National Insurance number
        """),
        strong=_phrases("""
            1 habilitação | 1a habilitação | anotações de cadastro | assinatura do condutor |
            assinatura do diretor | assinatura do emissor | assinatura do portador |
            assinatura do titular | autoridade emissora | averbações | avós maternos |
            avós paternos | carteira nacional de habilitação | cat hab | causa da morte |
            causas da morte | certifica se que se encontra registado | cidadão da união europeia |
            civil registry |
            código de controle do comprovante |
            comprovante de inscrição no cpf | comunhão parcial de bens |
            comunhão universal de bens | cônjuges | data da inscrição | data do casamento |
            data do óbito | data do registro | departamento nacional de trânsito | DL no | DNV |
            do not laminate | doador de órgãos | doc identidade |
            documento comprovativo de inscrição | documento de viagem |
            eleitor | escrevente | exercício da profissão | exército brasileiro | filiação |
            grupo sanguíneo | hora de nascimento | identidade civil | identificação biométrica |
            impressão digital | inscrição eleitoral | instituto de identificação |
            issuing authority | juiz eleitoral | justiça eleitoral | lei 7116 | Lei nº 7.116 |
            local de nascimento | município de nascimento | município de registro |
            nascido vivo | nº registro | nome da mãe | número de inscrição no cpf |
            oficial do registro civil | oficial registrador | ordem dos advogados do brasil |
            órg emissor | órgão emissor | órgão expedidor | país emissor | passou a usar |
            passou a utilizar | polegar direito | prazo de residência | primeira habilitação |
            regime de bens | registro civil das pessoas naturais | registro geral |
            registro nacional migratório | república federativa do brasil | RNM |
            secretaria da segurança pública | secretaria de estado da segurança pública |
            secretaria de segurança pública | secretaria nacional de trânsito | selo digital |
            separação total de bens | sistema único de saúde ministério da saúde |
            situação cadastral | tipo sanguíneo | título eleitoral |
            transcrição de casamento | transcrição de nascimento | transcrição de óbito |
            tribunal regional eleitoral |
            tribunal superior eleitoral |
            válida em todo o território nacional | zona eleitoral |
            aadhaar no | aadhaar number | abandon the use of my former | administrative area |
            age last birthday | alien number |
            as a british citizen | authorised celebrant | bearer s signature |
            bears the name | birth surname | blood group | board of elections | born in canada |
            both parties of full age | british citizen | canadian citizenship | card expires |
            certificated cause of death | certified to be a true |
            certify that the above particulars | change of name | child s name |
            citizen of the european union | citizenship by birth | citizenship by descent |
            citizenship ceremony |
            citizenship number | civil registration | class of licence | code of issuing state |
            congressional district |
            contraentes | country code | country of birth | country of citizenship | county clerk |
            customer identifier | date of expiry |
            date of first issue | date of marriage |
            date of naturalization | decedent | deed poll | department of home affairs |
            department of public safety |
            deputy registrar |
            district of birth | DLN | document discriminator | driver license number |
            driver number | election commission of india | elector s name | electoral roll |
            embossed seal |
            entered in the register | entry of birth |
            extracted from the register | family name at birth | father s name |
            father s occupation | fator RH |
            first given name | for social security purposes | former surname |
            general register office |
            given names | good likeness of the elector | government of india |
            hereby grants this certificate | HGT |
            holder of this passport | holder s signature |
            hour of birth | husband s name | if found please |
            improper use of this card | income tax department govt of india |
            indefinite leave | informant |
            is a canadian citizen | issuing country | issuing state | known by the name |
            lawfully married |
            leave to remain |
            licence class | licence expiry | licence type | license class |
            license expiry | live birth | maiden surname | mother's maiden name | mother s name |
            mother s surname | must wear corrective lenses | name and surname | name at birth |
            name of child | name of father |
            name of mother |
            name of the child | national identification number | nubentes | oath of allegiance |
            officiant |
            organ donor |
            particulars from the population register | permanent residence address |
            permanent resident | personal public service number | place and country of birth |
            place of birth |
            place of death | place of issuance | place of issue | place of marriage |
            place of residence | place where marriage solemnised | place where marriage solemnized |
            polling location |
            polling place | precinct | previous children | previous children of | raised seal |
            rank or profession |
            register of births | register of marriages | registered voter |
            registrar general | registrar of births | registrar of voters | registro electoral |
            registry group | registry of births | renounce and abandon | reservista |
            residence permit | resident since |
            residential district | sex of child | sign this card | signature of bearer |
            signature of holder |
            signature of registrar | social insurance number | solemnised | solemnized | spinster |
            state file number | state registrar | state senate | sub district |
            superintendent registrar | supervisor of elections | surname at birth |
            surname at marriage | the bearer |
            this card belongs to the social security administration |
            this number has been established |
            time of birth | true and correct copy | type of permit |
            unique client identifier | unique identification authority of india |
            united in marriage |
            USCIS | usual place of residence | vital records | voter id |
            voter must personally sign |
            voter registration certificate | voter registration number | VUID | were married | WGT |
            when and where born | when and where died | when registered |
            where born | without the national crown | your national insurance number is |
            your own personal number
        """),
        usual=_phrases("""
            assinatura | avós | brasileira | brasileiro | cartão nacional de saúde | cartório |
            casados | casamento | categoria | certidão de nascimento | CNS | comarca |
            conselho federal | conselho regional | CPF | data de emissão | data de expedição |
            data de nascimento | data de validade | data do registo | data nasc |
            dígito verificador |
            documento |
            documento de identificação | domicílio fiscal | dou fé |
            emissão | estado | estado civil | expedição | falecimento | fé pública | feminino |
            folha | governo do estado | governo federal | habilitação | inscrição | livro |
            local | mãe | masculino | matrícula | ministério | ministério da defesa |
            ministério do trabalho | município | município de residência | nacionalidade |
            nascimento | naturalidade |
            nome | nome do pai | nome social | número | número de identificação fiscal |
            número de registro | número pessoal |
            observações | oficial de registro | órgão | pai | país | passaporte | permissão |
            pessoal e intransferível | pessoas físicas | PIS PASEP | polícia civil |
            polícia federal | profissional |
            receita federal | registro | registro civil | residência fiscal | RG | seção |
            secretaria |
            separação de bens | sepultamento | série | serviço militar | sexo | sobrenome |
            solteira | solteiro | tem fé pública | termo | testemunhas | titular | UF |
            validade | válido até | zona |
            address | age | assembly constituency | authority | bachelor | bearer | birth | born |
            bride | bridegroom | card no | card number |
            cardholder | categories | category | cause of death | celebrant | certificate |
            certificate no |
            certificate number | certified copy | citizen | citizenship | civil status |
            class of vehicle | client id | conditions | constituency | country |
            county | date filed | date issued | date of birth | date of death |
            date of issuance | date of issue | date of registration | date registered |
            daughter of | deceased |
            department of health | department of homeland security |
            department of motor vehicles | department of state | descent | DETRAN | district | DOB |
            document no |
            document number | donor | DVLA | election | elections | elector | endorsements |
            enrolment no |
            entry no | exp | expiration date |
            expires | expires on | expiry | eyes | falecida | falecido | family name | father |
            female |
            file number |
            first name | first names | forename | forenames | former name | full name | full names |
            gender | genitores |
            given name |
            government of | groom |
            hair |
            health department | height | hmrc | holder | home affairs | home office | id number |
            identification number | identity | identity no | identity number | immigration status |
            in the presence of | iss | issue date |
            issued |
            issuing | keep this letter | kingdom of | last name | learner | licence | licence no |
            licence number |
            license | license no | license number | maiden name | male | marital status | marriage |
            medicare | middle name | mother | motor vehicles | motorcycle | mulher | name |
            national |
            nationality |
            new name | occupation | occupation of father | official seal | organ | parent s name |
            parish | party |
            party affiliation | passport no |
            passport number | personal | personal details | personal no | personal number |
            photograph | place | polling station | polling stations | PPS number | precincts |
            previous name |
            profession | proof |
            proof of age | province | province of | race | register | registered |
            registered at | registrar | registration | registration district | registration no |
            registration number | relationship | remarks |
            republic of | residence |
            residential address | restrictions | safe place | school district | seal | seccional |
            secretary of state | serial no | sex | sex F | sex M | signature | social security |
            social security administration | son of | spouse |
            state of | status | surname | true copy | type | valid from | valid to | valid until |
            voter |
            ward | weight | wife of | witnesses
        """),
        never=_phrases("""
            formulário | para solicitar | requerimento |
            acceptable documents | application for | application form | apply online |
            how to apply | how to get |
            how to renew | how to replace | proof of identity documents
        """),
    ),
    "manuals": Words(
        titles=_phrases("""
            Antes de chamar o serviço autorizado | Antes de ligar | Autodiagnóstico | Comece aqui |
            Comece por aqui |
            Como configurar | Como emitir | Como instalar | Como medir | Como medir corretamente |
            Como montar | Como usar |
            Conteúdo da embalagem | Cuidados e manutenção | Documentação da API |
            Documentação do usuário |
            Documentação técnica |
            Folheto de instruções | Guia de configuração | Guia de inicialização rápida |
            Guia de início rápido | Guia de instalação | Guia de instalação rápida |
            Guia de manutenção | Guia de montagem | Guia de operação |
            Guia de primeiros passos | Guia de referência | Guia de referência rápida |
            Guia de solução de problemas | Guia de uso | Guia de utilização |
            Guia do administrador | Guia do aplicativo | Guia do consumidor |
            Guia do desenvolvedor | Guia do instalador | Guia do proprietário | Guia do usuário |
            Guia passo a passo | Guia prático de uso | Guia rápido | Guia rápido de instalação |
            Instalação da unidade interna | Instalação e configuração | Instalação elétrica |
            Instalação hidráulica | Instruções de instalação | Instruções de limpeza |
            Instruções de manutenção | Instruções de montagem | Instruções de operação |
            Instruções de segurança | Instruções de uso | Instruções de uso e conservação |
            Instruções para instalação | Instruções para montagem | Instruções para uso |
            Limpeza e manutenção | Lista de componentes | Lista de ferragens | Lista de peças |
            Manual de instalação |
            Manual de instalação e operação |
            Manual de instalação e uso | Manual de instruções | Manual de manutenção |
            Manual de montagem | Manual de operação | Manual de operação e manutenção |
            Manual de serviço | Manual de uso | Manual de uso e conservação |
            Manual de uso e manutenção | Manual de utilização | Manual do aplicativo |
            Manual do condutor | Manual do consumidor | Manual do equipamento |
            Manual do operador | Manual do produto | Manual do proprietário |
            Manual do sistema | Manual do software | Manual do usuário |
            Manual do usuário e garantia | Manual rápido | Manual técnico |
            Manutenção e limpeza | Manutenção periódica | Passo a passo |
            Passo a passo de instalação | Primeiros passos | Referência da API |
            Regras do jogo | Símbolos no visor | Tabela de manutenção | Troca do refil |
            Admin guide | Administrator guide | Aim of the game | API documentation |
            API reference |
            Assembly guide | Assembly instructions | Assembly manual |
            Care and cleaning |
            Care and maintenance | Care and use guide | Care guide | Care instructions |
            Care sheet | Changing the battery | Cleaning and maintenance |
            Cleaning instructions | Command reference | Configuration guide | Deployment guide |
            Developer guide | Directions for use | Fitting guide | Fitting instructions |
            Get to know your device | Getting started | Getting started guide |
            Getting started with | Handbook | Hitching up | How to assemble | How to install |
            How to play |
            How to set up |
            How to use | Important safeguards | Important safety instructions |
            Installation and maintenance | Installation and operating instructions |
            Installation and operation manual | Installation and user guide |
            Installation guide | Installation instructions | Installation manual |
            Installer guide | Instruction and safety manual | Instruction booklet |
            Instruction guide |
            Instruction manual | Instruction sheet | Instructions | Instructions for assembly |
            Instructions for installation | Instructions for use |
            Instructions manual | Integration guide | Jump starting | Lighting the boiler |
            Maintenance and care | Maintenance guide | Maintenance instructions |
            Maintenance manual |
            Maintenance schedule | Migration guide | Mounting instructions |
            Object of the game | Operating guide | Operating instructions |
            Operating instructions and safety |
            Operating manual | Operation guide | Operation manual |
            Operations guide |
            Operator guide | Operator manual | Operator's manual | Operators manual |
            Ordering parts | Original instructions | Owner's guide | Owner's handbook |
            Owner's information | Owner's manual |
            Owners manual |
            Package contents | Parts list | Periodic maintenance | Product guide |
            Product instructions |
            Product manual |
            Programming guide |
            Quick guide | Quick install guide | Quick installation guide | Quick reference |
            Quick reference card | Quick reference guide | Quick reference manual |
            Quick set up guide |
            Quick setup guide | Quick start | Quick start guide | Quickstart |
            Quickstart guide | Reference guide | Reference manual | Repair guide |
            Repair manual | Rules of play | Safety and instruction manual |
            Safety and operating instructions |
            Safety information | Safety instructions |
            Safety manual | Service manual | Set up guide | Set up instructions |
            Setup and user guide | Setup guide |
            Setup instructions | Start here | Step by step guide | Technical manual |
            Translation of the original instructions | Troubleshooting | Troubleshooting guide |
            Turning on and off | Tutorial |
            Upgrade guide | Usage instructions |
            Use and care | Use and care guide | Use and care instructions | Use and care manual |
            User documentation |
            User guide | User handbook | User instructions | User manual |
            User manual and warranty | User's guide |
            User's manual | Users manual | Warranty and care | Washing instructions |
            What is in the box | Wiring instructions |
            Workshop manual
        """),
        strong=_phrases("""
            água e sabão neutro | alcance das crianças | alcance de crianças | antes da montagem |
            antes de começar |
            antes de iniciar | antes de instalar | antes de ligar | antes de usar |
            antes de utilizar | antes do primeiro uso | application json |
            arquivo de configuração | assistência autorizada | assistência técnica |
            até travar | aterramento | baixe o app | botão lateral | cabo de alimentação |
            cabo de força |
            características técnicas | carga completa | cargo install | carregador de |
            causa possível | causa provável | cesto do | chave de fenda | chave phillips |
            choque elétrico | clique em salvar | código de erro | códigos de erro |
            como configurar | como instalar |
            concessionária autorizada | consultas futuras | consulte o manual |
            conteúdo da embalagem | controle remoto | cordão de alimentação |
            cuidados com o produto |
            cuidados e limpeza | da tomada | dados técnicos | defeito de fabricação |
            defeitos de fabricação | depósito de água | desligue o disjuntor | deslizar para |
            deslize para |
            dicas de uso |
            do not immerse | emparelhar | erros comuns | esta página foi útil | este aparelho |
            este guia | este manual | execute o comando | ferramentas necessárias |
            filtro de ar | filtro sujo | fim de curso | fio terra | futuras consultas |
            guarde estas instruções |
            indicador luminoso | instruções de segurança | instruções importantes |
            interferência prejudicial | itens inclusos | lave com água | led pisca | led piscar |
            leia atentamente |
            leia com atenção |
            leia todas as instruções | limpeza e conservação | limpeza e cuidados |
            limpeza e manutenção | linha de comando | lista de componentes | lista de peças |
            luz indicadora | luz vermelha | mantenha pressionada | mantenha pressionado |
            manual do usuário |
            manutenção preventiva | marcha lenta | menu superior | modo de usar | modo de uso |
            não é defeito | não use em | nbr 5410 | nível do óleo | no menu | oficina autorizada |
            óleo do motor | painel frontal | pano macio | pano úmido | parafusos | pareamento |
            passo 2 |
            passo a passo |
            peças incluídas |
            pés niveladores | piscando | plano de manutenção | possíveis causas | possível causa |
            pré-requisitos | precauções de segurança | pressione e segure | pressione o botão |
            primeira carga | primeira utilização | primeiros passos | rede autorizada |
            rede elétrica |
            referência futura | reiniciar o dispositivo | reservatório de água |
            resistência à água |
            resolução de problemas | risco de incêndio | senha de fábrica | sentido anti horário |
            sentido contrário ao dos ponteiros do relógio | sentido dos ponteiros do relógio |
            sentido horário |
            serviço autorizado |
            símbolos no visor | solução de problemas | solucionando problemas | token de acesso |
            tomada exclusiva |
            toque duas vezes | torque de aperto | trocar a cada | troque as pilhas |
            unidade externa |
            unidade interna |
            variáveis de ambiente |
            vela de ignição | verificar a cada |
            AA batteries | AAA batteries | abrasive cleaners | access token | after each use |
            aim of the game | air filter |
            allen key | allen wrench |
            anticlockwise | apt install |
            authorised service | authorization bearer | authorized service | batteries included |
            battery compartment |
            battery door | before assembly |
            before cleaning | before connecting | before each use | before first use |
            before installing |
            before operating |
            before using | before you begin | before you start | bivolt | blinking | blinks |
            box contents |
            brew install |
            care and cleaning | care and maintenance | carton contents | changing the battery |
            charge the battery |
            charging cable |
            chave allen | children should be supervised | class B digital device |
            cleaning and care |
            cleaning and maintenance | click save | clicks into place | clockwise | command line |
            common errors |
            contents of the box | control knob | counterclockwise | ctrl shift | damp cloth |
            declaration of conformity |
            defects in materials | descale | descaling | desconecte |
            dishwasher safe | do not attempt to | do not expose | do not overtighten |
            do not use the | docker compose |
            docker run | double tap | dowels | drag and drop | electric shock | electrical shock |
            engine oil |
            environment variable | environment variables | error code | error codes | exit status |
            factory reset |
            fcc rules | fill line | filter cartridge | firmware | first time use | flashes |
            flashing |
            future reference |
            game board | gas safe registered |
            git clone | hand tighten | hardware included | harmful interference | hex key |
            hold down |
            hold the button | if the light | improper use | included hardware |
            included in the box |
            indicator light |
            indoor use only | input voltage | instruction manual | intended use |
            keep children away | keep out of reach |
            keep these instructions |
            leave these instructions | let air dry | limited warranty | load capacity | mains lead |
            mains supply | maintenance schedule |
            materials and workmanship | maximum load | medicine cup | model and serial number |
            motor oil |
            mouthpiece | npm install |
            oil level | on off button | on off switch | on the display | on your turn |
            operating temperature |
            out of reach of children |
            out of the reach |
            owner s manual | package contents | packaging material | packaging materials |
            pairing mode | parking brake |
            part 15 |
            parts included |
            parts list | peel off the | personal protective equipment | pilot hole | pilot holes |
            pip install |
            pip3 install |
            possible cause | power adapter | power button |
            power cable | power supply | pre start checks | prerequisites | press and hold |
            press the button |
            presser foot |
            pressure gauge |
            probable cause | product registration | qualified electrician | qualified person |
            qualified technician | quick start |
            rated power | rated voltage |
            read all instructions |
            read before | read the manual | read these instructions | recoil starter |
            replace the filter |
            requires python |
            reset button | right click | risk of fire | risk of injury | roll the dice |
            safety instructions |
            safety precautions | save changes | save these instructions |
            scan the QR code | select confirm | select continue | serial number and model |
            serious injury |
            service center | service centre | smell gas | soapy water | soft cloth | spark plug |
            standby |
            step 2 |
            step by step guide |
            sudo apt |
            sudo dnf |
            swipe down | swipe up | synopsis | system requirements | systemctl |
            technical data | technical specifications |
            the appliance | the boiler | this appliance | this device complies | this guide |
            this manual | this unit | tighten | tip over | tools needed | tools required |
            tools you will need | troubleshooting | turning on and off | unpack | unpacking |
            until it clicks | upside down | USB C | USB cable |
            user instructions |
            user manual | user name and password |
            wall attachment device | wall bracket | wall plug | wall plugs | warm water |
            warnings and precautions |
            warranty does not cover |
            was this page helpful |
            water tank | weight capacity | what's in the box |
            what's included | what you need | what you will need | wheel nut | wheel nuts | yarn add
        """),
        usual=_phrases("""
            abra | abraçadeira | água | agulha | alavanca | aparelho | aperte | api | aplicativo |
            app |
            areia |
            atenção |
            atualização |
            aviso | bandeja | base URL | bateria | bobina | bomba | botão | cabo | capacidade |
            cápsula | carregador |
            celular | certificado de garantia | chave | clique | clique em |
            código de defesa do consumidor | códigos | comando | como usar | concessionária |
            conecte |
            conexão | configuração | configurações | corrente | cuidado | defeito | descrição |
            desligar |
            desligar o aparelho | desligue | disjuntor | dispositivo | do aparelho | do produto |
            encaixe |
            encha | endpoint | equipamento | especificações técnicas | este equipamento |
            este produto |
            exemplos | fabricante | falha | feche | figura | filtro | fonte | garantia |
            garantia legal |
            gire | guia |
            importante | instalação | instalar | instale | instrução | instruções | lave | leitura |
            ligar |
            ligue | limpeza | lubrificar | luz | mangueira | mangueiras | manutenção | menu |
            modelo | montagem |
            não utilize | no aplicativo | nota fiscal de compra | nunca | o aparelho |
            o equipamento | o produto | o que fazer | óleo | painel de controle | parafuso | passo |
            passo 1 |
            passo 3 | peça | peças | perguntas frequentes | pilha | pilhas | potência | pressão |
            pressione |
            primeiro uso | produto | puxe | quilômetros | rede | refil | remova | requisição |
            requisitos |
            reservatório | roteador | segurança | senha | seque | solução | suporte | tampa |
            tecla | tela |
            tela inicial |
            temperatura | tensão | token | tomada | toque em | torneira | torque | troque | uso |
            vareta |
            vazamento | visor |
            wi-fi |
            accessories | adapter | adjust | API key | appliance | assembly | authentication |
            base | batteries | battery |
            beep | beeps | before installation |
            blade | bluetooth | board | bolts | bracket | button | cable | cap | care | cartridge |
            caution |
            charge the |
            charger |
            charging | check that | clamp | clean | cleaning | click | click on | cloth | command |
            compressor | config file |
            configurar | configuration | configuration file | connect | contents | control panel |
            could result in | cover | curl | daily use | damage | detergent | device |
            dial | dice | display | disposal | do not | documentation | dowel |
            download | drain | drill | dry | ensure | ensure that | error | etapa 1 | etapa 2 |
            example |
            examples |
            exemplo |
            fault | features |
            fig |
            figure | filter | first use | fitted | fitting | flame | floor | function |
            functions | getting started |
            guide |
            handle | hole | holes | hook | hose | hot | how to use |
            icon | in the box |
            indicator | insert | install | installation | instruction | instructions | key | knob |
            LED |
            lever |
            lid |
            light | locked | log in |
            log off | loosen | lower | lubrifique | machine | maintenance | make sure |
            make sure that |
            manual |
            manufacturer | mode | model |
            model no | motor | mount | needle | nut | nuts | oil | operate | operating | operation |
            options |
            outlet |
            overview |
            pairing |
            panel |
            parts |
            password | phillips | players | plug | plugged | pneu | pneus | power cord | press |
            pressure |
            problem |
            problema | product | protective | pump | raise | recycle | release | remote control |
            remove |
            repair | replacement parts |
            requirements |
            reset |
            rinse | rotate |
            run | safety |
            screen | screw | screwdriver | screws | seconds | see also | select | sensor |
            serial number |
            server | service | set up |
            setting up | settings | setup |
            side | sincronizar | soak | socket | solution | spanner | spare parts | specifications |
            step |
            step 1 |
            step 3 | step by step | storage | store | support | surface | swallowed | switch |
            tank | tap |
            tap the |
            temperature |
            the device |
            the product | the unit | this device | this product | thread | timer | tip | tips |
            tool | tools | towel | tray | tube | turn off | turn on | unit | unplug | update |
            upgrading |
            usage |
            USB | user | valve | version |
            voltage |
            voltagem |
            wall | warning | warranty | wash | washer | washers | water | wear | webhook | wheel |
            wheels | wi fi network | wind | window | wipe | wire | wires | wrench |
            you will need
        """),
        made=_phrases("""
            Instruções de … | Instruções para … | Manual da … | Manual de … | Manual do … |
            Instructions for … | … Instructions | … Manual
        """),
    ),
    "reading": Words(
        titles=_phrases("""
            Artigo | Capítulo | Capítulo 1 | Dissertação | Dissertação de mestrado | Prefácio |
            Prólogo | Relatório | Relatório anual | Resumo | Revista | Tese de doutorado |
            Trabalho de conclusão de curso |
            Abstract | Annual report | Chapter 1 | Chapter One | Dissertation |
            Executive summary | Foreword | Magazine | Monografia | Preface | Prologue |
            Research report | Technical report | Tese | Thesis | White paper | Whitepaper
        """),
        strong=_phrases("""
            este artigo | este trabalho | neste capítulo | o presente estudo | orientador |
            palavras-chave | programa de pós-graduação | revista brasileira |
            doi | et al | first published | in this chapter | ISBN | journal of |
            peer reviewed | this article | this paper | this report | this thesis |
            working paper
        """),
        usual=_phrases("""
            capítulo | conclusão | edição | introdução | metodologia | referências |
            resultados | resumo | sumário | todos os direitos reservados | universidade |
            abstract | all rights reserved | chapter | conclusion | copyright | editora |
            introduction | keywords | methods | press | references | results |
            table of contents | university
        """),
    ),
}

#: The kinds of document that belong in no category: quotes, payslips, minutes, tickets.
#: They look like the ones that do, so they are weighed against them.
NEITHER: Final = Words(
    titles=_phrases("""
        Acordo de princípio | Agenda | Agendamento de pagamento | Agendamento de Pix |
        Alerta de golpe | Alvará | Alvará de funcionamento | Ata |
        Ata da assembleia | Ata de reunião | Atestado | Atestado de comparecimento |
        Atestado de saúde ocupacional | Atestado médico | Aviso ao mercado | Aviso de cancelamento |
        Aviso de férias |
        Aviso de licitação | Aviso de privacidade | Aviso de reajuste | Aviso de recall |
        Aviso de rescisão |
        Aviso prévio |
        Balancete | Balanço patrimonial | Bilhete de embarque |
        Bilhete de passagem |
        Bilhete eletrônico | Boletim de ocorrência | Boletim eletrônico de ocorrência |
        Boletim escolar | Boletim informativo |
        Bula do paciente | Caderneta de vacinação | Cardápio | Carta de apresentação |
        Carta de cobrança | Carta de demissão | Carta de recomendação | Carta de rescisão |
        Carta proposta |
        Cartão de embarque |
        Cartão de vacina | Cartão de vacinação | Carteira de vacinação | Catálogo |
        Catálogo de produtos | Certidão de antecedentes criminais |
        Certidão de matrícula do imóvel | Certidão negativa |
        Certidão negativa de débitos | Certidão permanente | Certificado de conclusão |
        Certificado de curso |
        Certificado de garantia | Certificado de origem | Certificado de participação |
        Certificado de qualidade | Certificado de registro de veículo |
        Certificado de registro e licenciamento de veículo | Certificado de treinamento |
        Certificado de vacinação | Certificado digital | Chamamento | Circular | Código de conduta |
        Comprovante de agendamento |
        Comprovante de rendimentos | Comprovante de rendimentos pagos | Comprovante de residência |
        Comunicação de sinistro | Comunicado |
        Comunicado de recall | Conciliação bancária | Condições comerciais |
        Confirmação da reserva |
        Confirmação de agendamento |
        Confirmação de consulta |
        Confirmação de inscrição | Confirmação de reserva | Conhecimento de transporte |
        Controle de estoque | Conversa do WhatsApp | Convocação | Cotação | Cotação de preços |
        Cotação de seguro |
        Currículo | Curriculum vitae | Declaração de ajuste anual |
        Declaração de comparecimento | Declaração de conteúdo | Declaração de escolaridade |
        Declaração de imposto de renda | Declaração de matrícula | Declaração de rendimentos |
        Declaração de residência |
        Declaração de vínculo | Declaração de vínculo empregatício |
        Declaração do imposto de renda | Decreto |
        Demonstração do resultado | Demonstrações financeiras | Demonstrativo de pagamento |
        Demonstrativo de salário | Documento de informação sobre o produto de seguros |
        Documentos necessários | E-ticket |
        Edital de proclamas | Encaminhamento médico |
        Etiqueta |
        Etiqueta de envio | Etiqueta de postagem | Exames laboratoriais | Exercícios |
        Extrato da ata | Extrato de contrato | Extrato de edital | Extrato de inexigibilidade |
        Extrato do contrato | Extrato do edital | Fatura pró forma | Fatura proforma |
        Ficha cadastral |
        Ficha de anamnese | Ficha de cadastro |
        Ficha de inscrição | Ficha de matrícula | Ficha de treino | Ficha médica | Ficha técnica |
        Folha de exercícios | Folha de pagamento | Folha de ponto | Folha de rosto | Formulário |
        Guia de encaminhamento | Guia do aluno | Guia do investidor | Guia do participante |
        Histórico escolar |
        Holerite |
        Informe anual de rendimentos | Informe de rendimentos |
        Informe de rendimentos financeiros | Itinerário | Lâmina de informações básicas |
        Lâmina de informações essenciais | Lâmina do fundo | Laudo |
        Laudo de avaliação |
        Laudo de exame |
        Laudo de vistoria | Laudo de vistoria de entrada | Laudo médico | Laudo técnico |
        Lista de compras |
        Lista de exercícios | Lista de preços | Lista de presença | Lista de presentes |
        Lista de tarefas |
        Lista de verificação | Livro razão | Manifesto de carga | Manual da marca |
        Manual de boas práticas |
        Manual de compliance | Manual de conduta | Manual de identidade visual |
        Manual de integração | Manual de redação | Manual do aluno | Manual do candidato |
        Manual do colaborador | Manual do estudante | Manual do funcionário | Memória de reunião |
        Modelo de contrato | Modo de preparo | Nota de crédito |
        Nota de débito | Nota de empenho | Nota de entrega | Nota informativa | Notas de reunião |
        Notificação de desocupação | Notificação de rescisão | Notificação extrajudicial |
        Orçamento | Orçamento de |
        Ordem de compra |
        Ordem de serviço | Pagamento agendado | Parecer | Parecer jurídico |
        Parecer técnico | Pedido de cancelamento |
        Pedido de compra | Pedido de demissão | Pedido de exame |
        Pedido de exames | Pedido de orçamento | Pedido de rescisão | Pedido médico |
        Perguntas e respostas | Perguntas frequentes | Pix agendado |
        Plano alimentar | Plano de aula | Plano de estudos | Plano de negócios | Plano de treino |
        Política de cookies | Política de devolução | Política de privacidade | Política de trocas |
        Política de trocas e devoluções | Política interna | Portaria |
        Pré-fatura | Prestação de contas | Primeiros socorros | Pro forma |
        Pro forma invoice | Procuração | Proforma | Proforma invoice | Projeto de lei |
        Prontuário | Prontuário médico | Proposta comercial | Proposta de abertura de conta |
        Proposta de admissão |
        Proposta de emprego | Proposta de financiamento | Proposta de orçamento |
        Proposta de prestação de serviços | Proposta de seguro | Questionário | Recall |
        Receita médica |
        Receituário | Receituário de controle especial | Receituário médico |
        Recibo de 13º salário | Recibo de décimo terceiro | Recibo de entrega |
        Recibo de férias | Recibo de pagamento de férias | Recibo de pagamento de salário |
        Recibo de salário | Recibo de vencimento | Redação | Regimento interno |
        Registro de ocorrência | Regulamento da promoção | Relatório de despesas |
        Relatório de gestão | Relatório de inspeção | Relatório de reunião |
        Relatório de viagem | Relatório de visita técnica | Relatório técnico | Requerimento |
        Rescisão de contrato | Reserva confirmada |
        Resolução de contrato | Resultado de exame |
        Resultado de exames | Resumo da declaração | Roteiro de viagem | Sentença |
        Seu ingresso | Seus ingressos | Simulação | Simulação de | Simulação de crédito |
        Simulação de empréstimo |
        Simulação de financiamento | Solicitação de cancelamento | Solicitação de exames |
        Solicitação de orçamento |
        Tabela de amortização | Tabela de preços | Termo de garantia |
        Termo de rescisão | Termo de rescisão contratual |
        Termo de rescisão do contrato de trabalho |
        Teste de conhecimentos | Trabalho escolar |
        Transferência agendada | Vistoria de entrada | Voucher |
        Academic transcript | Acceptance letter | Account verification letter | Admit one |
        Amortization schedule | Annual tax certificate | Annual tax statement | Application for |
        Application form |
        Appointment card | Appointment confirmation | Appointment reminder | Assignment |
        Award certificate | Balance confirmation | Balance sheet | Bank reconciliation |
        Baptism certificate | Bill of lading |
        Board minutes | Boarding pass | Book report | Booking confirmation | Booking reference |
        Budget | Bula | Business licence | Business license | Business proposal |
        Buying guide | Cancellation notice | Cash flow statement | Certificate of achievement |
        Certificate of analysis | Certificate of appreciation | Certificate of attendance |
        Certificate of authenticity | Certificate of baptism | Certificate of calibration |
        Certificate of completion |
        Certificate of compliance | Certificate of conformity | Certificate of employment |
        Certificate of excellence |
        Certificate of good standing | Certificate of incorporation | Certificate of interest |
        Certificate of occupancy | Certificate of origin | Certificate of participation |
        Certificate of registration of a company | Certificate of service |
        Certificate of title | Certificate of training |
        Change of address form | Character certificate | Character reference | Chat export |
        Chat history | Check in inventory | Checklist |
        Claim decision | Claim form |
        Class schedule | Code of conduct | Conditional offer | Conditional offer of employment |
        Consent form | Contracheque |
        Contract note | Cookie policy |
        Cost estimate |
        Course schedule | Cover letter | Credit application | Credit memo | Credit note |
        Cronograma | Customs declaration | Data sheet | Datasheet | Dear hiring manager |
        Debit note |
        Delivery note |
        Diploma | Direct debit mandate | Discharge summary | Documents required |
        Earnings and deductions |
        Earnings statement | Edital |
        Employee handbook | Employment verification letter | Energy performance certificate |
        Enrollment form | Essay | Estimate |
        Eticket | Event ticket | Exam |
        Examination |
        Expense report | Explanation of benefits | Expression of interest | Fact sheet |
        Feedback form |
        Final exam | Financial statements | First aid | First aid certificate | Fishing licence |
        Fishing license | Fit note |
        Flight itinerary | Form 1040 | Form 1099 | Form W-2 | Fraud alert |
        Frequently asked questions | Fund factsheet | Gas safety record | General ledger |
        Gift card |
        Gift certificate | Goods received note | Grocery list | Heads of terms | Homework |
        Hotel reservation |
        Hunting license | Immunisation record | Immunization record | In case of fire |
        Income statement |
        Income tax statement | Ingresso |
        Inspection checklist | Inspection report | Insurance product information document |
        Insurance quote | Intake form |
        Interest certificate | Inventory | Invitation |
        Itinerary |
        Job application |
        Job description | Job offer | Key facts | Key information document | Lab report |
        Lab results | Laboratory report |
        Lecture notes | Legal opinion | Lesson plan | Letter of authorisation |
        Letter of authority |
        Letter of authorization | Letter of employment | Letter of intent |
        Letter of introduction |
        Letter of offer | Letter of recommendation | Letter of reference | Letter of resignation |
        Library card | Loan application | Loan estimate | Loyalty card | Maintenance log |
        Maintenance record | Meal plan |
        Media release | Medical certificate |
        Medical history |
        Medical record | Medical report | Meeting minutes | Meeting notes | Meeting summary |
        Membership application | Membership card | Memorando | Midterm exam |
        Minimum disclosure document | Minuta | Minutes |
        Minutes of |
        Minutes of meeting | MOT test certificate | Newsletter | Notice of cancellation |
        Notice of change | Notice of meeting | Notice of proposed property taxes |
        Notice of rent increase | Notice of termination |
        Notice to end tenancy | Notice to quit | Notice to terminate | Notice to vacate |
        Offer letter |
        Offer of employment | Official transcript | Order form | P45 | P60 | Packing checklist |
        Packing list |
        Packing slip | Parent handbook | Patient intake form | Patient record | Pauta | Pay advice |
        Pay slip |
        Pay statement |
        Pay stub | Payment arrangement | Payment plan | Payroll | Payroll summary | Payslip |
        Paystub | Permission slip |
        Personal statement | Pet passport | Pet vaccination | Police certificate |
        Police clearance certificate | Police report | Power of attorney | Premises licence |
        Prescription |
        Press release |
        Price list |
        Price quotation | Price quote | Privacy notice | Privacy policy | Product brochure |
        Product catalog |
        Product catalogue | Product data sheet | Product recall | Product safety recall |
        Product specification |
        Product specifications | Profit and loss statement |
        Project plan |
        Project proposal |
        Project status report | Proposal | Prova bimestral | Purchase order | Question time |
        Questionnaire |
        Quiz | Quotation | Quote | Recall notice | Recipe | Reference letter | Referral letter |
        Registration certificate | Registration form | Release notes | Remittance advice |
        Rental application |
        Rental listing | Repair estimate | Repayment schedule | Report card | Request for proposal |
        Request for quotation |
        Request for quote | Request form | Reservation confirmation | Reservation details |
        Resignation letter | Resume | Return authorization | Return form | Return label |
        Risk assessment | Romaneio | Safe work method statement | Safety alert | Safety data sheet |
        Safety notice |
        Safety recall |
        Salary slip |
        Salary statement |
        Sales quotation |
        Sales quote | Scam alert |
        Schedule of condition | Schedule of events | Scholarship application | Self assessment |
        Self assessment tax return | Service record | Service report | Share certificate |
        Shipping label |
        Shopping list | Slide 1 |
        Speaker notes |
        Spec sheet | Staff handbook | Statement of earnings | Statement of purpose | Status report |
        Stock control | Student handbook | Study guide |
        Study notes | Summary of rights | Survey | Syllabus | Tax calculation | Tax certificate |
        Tax return |
        Tax return summary |
        Tax return transcript | Tax summary | Tenancy application | Termination letter |
        Termination notice | Terms of business letter | Terms of reference | Test results |
        Timetable |
        To do list |
        Toolbox talk | Trade confirmation | Training certificate | Training manual | Transcript |
        Travel itinerary | Treasurer's report | Trial balance | Trip itinerary |
        Truth in millage | TV licence | Vaccination card |
        Vaccination record |
        Vehicle inspection report | Vehicle registration | Vehicle registration certificate |
        Vehicle service record | Verification of employment | Voluntary recall | W-2 |
        Wage and tax statement |
        Warranty card | Warranty certificate | Warranty registration card | Wedding invitation |
        Witness statement | Work order |
        Workout plan |
        Worksheet | You are invited | You're invited | Your booking | Your itinerary |
        Your quote | Your reservation | Your ticket | Your tickets | Your trip
    """),
    strong=_phrases("""
        a partir de quando | a quem possa interessar | abertura dos portões |
        afastado de suas atividades |
        afirma a | afirma o | afirmou o | agendado para | apresente este código na entrada |
        apresente este ingresso |
        assinale a alternativa | assinatura do requerente | atualizado há | base cálc FGTS |
        base de cálculo FGTS | base FGTS | boa prova | cara cliente | carga horária de |
        caro cliente |
        carta de oferta |
        cartão de embarque |
        certificamos que |
        código de rastreamento | código de rastreio | colher de chá | colher de sopa |
        colheres de sopa | como funciona o contrato | como se proteger | comparecer ao cartório |
        compartilhe esta |
        concluiu com êxito |
        concluiu o curso | conforme publicado | conversas são protegidas |
        data hora do fato | de acordo com o especialista | declaramos para os devidos fins |
        deixe seu comentário |
        deixe um comentário | delegacia eletrônica | descanse por | desta lei | deste decreto |
        diário oficial |
        disse em nota |
        diz a advogada | diz o advogado | documentação necessária | documentos necessários |
        é a senhora |
        é o parecer | em caso de incêndio | especialistas ouvidos | esta lei |
        esta portaria | esta resolução | estamos felizes em | este artigo | este decreto |
        exma senhora | exmo senhor |
        experiência profissional |
        explique com suas palavras | faça saber | faço saber | falsa comunicação de crime |
        FGTS do mês | fique atento |
        foi indeferido |
        fundo de investimento está sujeito | golpistas | hemograma |
        horário de embarque |
        imposto a restituir |
        informamos que | justifique sua resposta | lamentamos informar | lavrada a presente ata |
        leia mais |
        leia também |
        levantamento feito por | leve ao forno | líquido a receber | lista de exercícios |
        lista de participantes |
        marque V ou F |
        material biológico |
        matérias relacionadas | mensagem encaminhada | mensagem original | mg tablet |
        mínimo 5 linhas | modo de fazer | modo de preparo | n turma | nada mais havendo |
        não clique |
        não podemos atender | não substitui os documentos | não tem valor fiscal |
        natureza da ocorrência | neste artigo |
        no turma | nome data turma | nome do aluno |
        nome turma | nos comentários |
        nossa equipe comercial | o cliente deverá solicitar | o golpe |
        oferta de emprego | ordem do dia | os interessados deverão |
        pagamento da indenização foi negado |
        para fins de comprovação | para os devidos fins |
        pare de usar | passo a passo para emitir | pediu para não ter | pode ser feito em dupla |
        política de investimento | portão de embarque |
        posts relacionados |
        preencher em letra de forma | presidência da república | pretendem se casar |
        pretensão salarial |
        prezada cliente | prezada senhora | prezado cliente | prezado senhor | público alvo |
        quem tem direito |
        questão 1 |
        redação dada pela |
        relata a comunicante | relata o comunicante | rendimentos isentos |
        rendimentos tributáveis |
        reparo gratuito | responda às questões | restituição a receber | resumo da aula |
        revogado pela |
        revogam se | saiba mais em | salário base | salário líquido | segundo o especialista |
        sem valor fiscal |
        séries de | solicito a rescisão | solicito o cancelamento | souber de algum impedimento |
        sua candidatura | sujeita a análise de crédito |
        suspenda o uso | suspender o uso | temos o prazer de | tire suas dúvidas |
        todos os direitos de imprensa |
        tomar 1 |
        total de descontos | total de vencimentos | total líquido | trabalho em grupo |
        turma entrega | uso oral | veja também | venho por este meio | venho por meio desta |
        venho solicitar |
        verdadeiro ou falso | vide lei |
        vimos por meio desta | xícara de | xícara de chá | xícaras de |
        a spokesperson | according to the | actual cost may vary | adjusted gross income |
        admit one |
        answer all questions |
        answer the following | apologies for absence | apologies received | applicant name |
        applicant s signature |
        applicant signature | as advertised | ask your doctor | assembly point |
        attending physician | baggage allowance |
        bake for |
        batch codes | block capitals |
        boarding pass |
        boarding time | book a call | campaigners | changes to legislation |
        changes to your account | changes we re making |
        check all that apply |
        code of federal regulations |
        complete all sections | complete this form | conditional offer | cooking time |
        cover letter | dear applicant | dear customer | dear mr | dear mrs | dear ms |
        dear sir or madam |
        dear tenant |
        documents required | documents you need | doors open |
        drop in to any branch | end to end encrypted | estimated refund | explanation of benefits |
        family tree | federal income tax withheld | filing status | fill in every blank |
        fill in the blanks |
        fill out |
        fire warden | first schedule | for a full refund | for completing |
        for general information only |
        for office use only |
        forwarded message |
        frequently asked questions |
        from only | gate closes | GPA |
        gross pay | guide price | has been employed | he or she | hereby certify that this company |
        hiring manager | how to spot | how to use this form | I am applying |
        I am writing to apply |
        I authorise | I authorize | I hereby apply | if you already paid | in attendance |
        in lieu of notice |
        in the comments |
        in your own words |
        incorporated under the companies act | is awarded to | is hereby awarded | leave a comment |
        lecture notes | letter before action | mark with an X |
        meeting adjourned | meeting was called to order | mg daily | min read |
        minutes approved | minutes of the | more templates | multiple choice | name class date |
        name date class | name date period | next meeting |
        notice is hereby given | of this act | official interpretation | on behalf of my |
        on completion of |
        original message |
        our new range | our verdict | out of 5 | parcel weight |
        patient name | pay period | place label |
        please print | posologia | preheat oven | preheat the oven | prep time |
        present this ticket | print clearly | professional experience | proposed by | rates as of |
        rates from |
        read more |
        read our guide | recommended retail price | record locator | reference range |
        references available |
        references on request |
        refund amount due | regrets any inconvenience | related articles | related posts |
        return this form | sample only |
        scammers |
        seconded by | section 21 | serves 4 | serves 6 | shall be the duty of | share this post |
        show your work |
        signature of applicant |
        statutory instrument | stop using the | subject to change without notice |
        subject to contract | subject to credit approval |
        subsection 1 | subsection 2 | successfully completed |
        tablespoon | tablespoons | take one tablet | taken as read | target market | teaspoon |
        teaspoons |
        terms apply |
        textual amendments | thank you for your interest | the claimant | the defendant |
        the minister may |
        these regulations |
        this act | this act may be cited | this article | this is not a bill |
        this is not a tax bill | this regulation |
        this scam |
        this section | this subpart |
        ticket holder | to apply | to be entered in the register | to whom it may concern this |
        to whom this may concern |
        told reporters | toolbox talk | treasurer s report |
        treasurers report | valid for 30 days | was adjourned |
        we are pleased to offer you |
        we are unable to | we are writing to | we have decided | we re changing | we regret |
        with immediate effect |
        work experience |
        you should seek |
        your application has been | your claim has been | your refund
    """),
    usual=_phrases("""
        advogado especialista | ajuste anual | aluno | ano calendário | assento | assunto |
        bagagem | boletim |
        carga horária |
        código da reserva | código de reserva | comprimidos | comunicante | convidados |
        convidamos | CRM |
        currículo |
        curriculum | curso | delegacia | descontos | destinatário | dúvidas | economia | embarque |
        escola |
        especialista | estoque | evento |
        exames |
        exercício | experiência | FGTS | foi agendado | formação | formação acadêmica | forno |
        gratuito | holerite |
        hóspede | idiomas | ingredientes | INSS | IRRF | jejum | jornal | leitores | localizador |
        lote | lotes | matrícula do funcionário | médico | método | notícia | objetivo | paciente |
        parecer | participantes |
        participou da | participou do | passageiro | passenger | peso | peso kg | pontos | porção |
        porções | portão | preencha | preparo | previsão do tempo | prezado | prezados |
        professor | professora | questão | recall | remetente | rendimento | repetições |
        reportagem | reserva |
        resultado |
        reunião | segundo levantamento | simulação | sujeito a alteração | transportadora | treino |
        turma |
        valor de referência | valores de referência | vencimentos | voo | voos | xícara |
        xícaras |
        absent | action items | admission | airline | apologies | arrival | article | assignment |
        atenciosamente |
        attendees | bachelor of | baggage | best regards | booking reference | brochure | butter |
        candidate | candidato | carried | carrier | chair | check-in | check one | class | clinic |
        condition on entry | cons | cordialmente | course | crew | deductions | departure |
        diagnosis |
        directions | disciplina |
        discussed | doctor | dosage | dose | education | employee id | estimate | event | exam |
        exame | experience | factsheet | fasting | flight | flour | gate | genealogy | grade |
        guest |
        habilidades |
        has completed | hazard | homework | hotel | in recognition of | ingredients | ingresso |
        interview | kind regards | laboratory | leaflet | ledger | legislation | meeting | method |
        minutes |
        motion carried |
        moved | my experience | national insurance | net pay | news | next steps | nights | oven |
        parcel |
        patient | pauta | pergunta | physician | please complete | poltrona | proposal |
        pros | question | questions | quote | readers | refills | refund | refunds | regards |
        regulations | repouso |
        respostas |
        result | results | resume | salary | salt | school | seat | seconded | sender | serves |
        ship to |
        sincerely | skills | specimen | spokesperson | student | subsection | sugar | tablet |
        tablets |
        tax withheld |
        tax year | taxable income | tbsp | teacher | template | templates | the act |
        the applicant | tick one |
        tick the |
        ticket | to whom it may concern | total income | tracking number | treasurer | tsp |
        unsubscribe |
        venue | verdict | wages | weight | withholding | year to date | yours sincerely
    """),
    made=_phrases("""
        Ata da … | Ata de … | Ata do … | Edital de … | Lista de … | Minuta de … | Modelo de … |
        Relatório de … | Requerimento de … | Solicitação de … |
        Minutes of … | Notice of … | Report on … | Request for … | … Application | … Brochure |
        … Checklist | … Exam | … Form | … Guidelines | … Inventory | … Leaflet | … Minutes |
        … Newsletter | … Proposal | … Questionnaire | … Quotation | … Quote | … Recall |
        … Recipe | … Report | … Template | … Worksheet
    """),
)

#: What only a quote or a proposal says, which nobody has accepted yet.
NOT_YET: Final = _phrases("""
    agendamento não garante | cai na prova | campos entre colchetes | congresso nacional decreta |
    cotação é válida | preencha os campos entre | substitua os campos |
    cotação válida | entra em vigor na data de sua publicação |
    entrará em vigor na data de sua publicação | esta proposta | este orçamento |
    matéria da prova | não é documento fiscal | orçamento é válido | orçamento tem validade |
    orçamento válido | preços válidos | proposta é válida | proposta tem validade |
    proposta válida | sanciono a seguinte lei | validade da proposta |
    validade deste orçamento | validade do orçamento |
    answer key | be it enacted | code of federal regulations | delete this note before |
    estimate is valid | fields in square brackets | replace the text in brackets |
    text in square brackets |
    estimate only | estimate valid | not a bill | not a receipt | not a tax invoice |
    not an invoice | price valid | prices valid | proposal is valid | quotation is valid |
    quotation valid | quote expires | quote is valid | quote valid | round to the nearest |
    show your work | this estimate | this proposal is | this quotation | this quote
""")
