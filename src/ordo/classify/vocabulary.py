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

__all__ = [
    "CATEGORIES",
    "NEITHER",
    "NOT_YET",
    "OF_A_SHOP",
    "ORDERS",
    "PLAIN",
    "PROOFS",
    "SCHEDULED",
    "UNPAID",
    "Words",
]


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


def _phrases(written: str) -> tuple[str, ...]:
    """The phrases of a block, which `|` separates."""
    return tuple(" ".join(phrase.split()) for phrase in written.split("|"))


def _words(written: str) -> frozenset[str]:
    return frozenset(written.split())


#: What a line of instructions begins with.
ORDERS: Final = _phrases("""
    abra | acesse | alinhe | aperte | baixe | clique | coloque | conecte | confira |
    confirme | desligue | digite | empurre | encaixe | entre | escolha | execute | fixe |
    gire | informe | insira | instale | ligue | marque | parafuse | passe | posicione | pressione |
    puxe | remova | retire | segure | selecione | toque | verifique | align |
    attach | bring | check | choose | click | connect | download | enter | fit | go to |
    hold | insert | install | lift | lock | log in | loosen | lower | open | pass |
    place | plug | press | pull | push | raise | register | remove | rotate | run | screw |
    select | sign in | slide | switch | tap | tighten | turn | twist | type | unlock |
    unplug | wind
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

#: What only a payment that is missing, late, waiting, refused or undone is called.  Every
#: entry is the part of a word that its forms share, or two words without the space.  They are
#: looked for in the bare letters of the page, with a few of them misread.
UNPAID: Final = _phrases("""
    agendad | agendament | programad | aguardando | pendente | pendencia | emprocessamento |
    emanalise | previstopara | dataprevista | previsaodepagamento | avencer | proximaparcela |
    scheduled | pending | awaiting | processing | inprogress | onhold | upcoming | nextpayment |
    recusad | negada | negado | rejeitad | insuficiente | invalidad | falhano | falhana |
    falhou | houveumerro | expirad | bloquead | suspens | declined | refused | rejected |
    denied | failed | failure | unsuccessful | insufficient | notenough | expired | cancelad |
    cancelament | estornad | estorno | devolvid | revertid | contestad | cancelled | canceled |
    reversed | reversal | returned | refunded | voided | bounced | chargeback | disputed |
    aberto | devedor | ematraso | atrasad | inadimplen | restante | parcial | vencida |
    outstanding | unpaid | overdue | pastdue | stillopen | falta | emsucesso | naopag | naofoi |
    naorealiz | naoefetu | notpaid | stillowe | stilldue | youowe | remaining | partial |
    anulad | annulled | incorret | incorrect | wrong | indisponive | unavailable | interromp |
    interrupted | excedid | exceeded | naolocaliz | notfound | semfundo | nofunds | rascunho |
    simulacao | copyforpayment
""")

#: The words a proof of payment is written with, folded.  Any other word in small letters may be
#: a way to say "not paid" that is not listed above, or one that is, badly scanned.
PLAIN: Final = _words("""
    a o as os e de da do das dos em no na nos nas ao aos por pelo pela para com um uma ou que se
    seu sua este esta esse essa foi ja aqui via conta contas agencia banco bancos corrente poupanca
    cliente clientes nome razao social cpf cnpj data dia dias hora horario valor total pago paga
    pagos pagas pagar pagador recebedor beneficiario favorecido cedente sacado contribuinte
    pagamento pagamentos comprovante comprovantes recibo numero codigo barras controle operacao
    transacao transferencia autenticacao mecanica bancaria bancario eletronico eletronica debito
    debitada debitado credito cartao dinheiro boleto boletos titulo titulos documento documentos
    referente referencia competencia mes ano periodo apuracao exercicio vencimento multa multas
    juros mora desconto abatimento acrescimo acrescimos deducoes outros outras encargos principal
    receita federal estadual municipal nacional uniao tesouro imposto predial territorial urbano
    taxa taxas tributo tributos aluguel condominio condominial cota unica parcela fundo reserva
    rateio mensalidade luz agua aguas esgoto gas energia telefone internet consumo faturado metros
    cubicos tarifa leitura anterior atual servico servicos emitido emissao realizado realizada
    efetuado efetuada confirmado confirmada aprovado aprovada concluido concluida sucesso quitado
    quitada quitados quitacao plena geral irrevogavel arrecadacao arrecadado arrecadadora
    recolhimento recolhido recebi recebemos recebido recebimento cobrado importancia quantia reais
    centavos mil cem cento assinatura local cidade estado rua avenida bairro apto bloco unidade
    edificio central atendimento presente instituicao chave pix ted doc tipo origem destino
    descricao detalhes situacao protocolo canal aplicativo caixa terminal liquidacao nao util
    seguinte ocorrera caso consta sistemas abaixo gerado imovel enviado enviada pagou recebeu quem
    ate fatura faturas consumidora presumido companhia certidao concessionaria secretaria
    prefeitura convenio sefa sefaz serra sara hill mill informacoes espelho confirmacao consulta
    auto autoatendimento hidrometro nosso nr darf gru iptu ipva r brl usd gbp eur imobiliaria
    inscricao orgao gestora infracao original confirmamos obrigado id doacao doacoes doador doadora
    contribuicao ajuda apoio causa entidade associacao compra compras pedido item itens produto
    produtos quantidade qtd preco unitario unidades frete entrega entregue troco loja vendedor
    comprador email site www http https br org viagem corrida motorista trajeto distancia
    hospedagem diaria diarias hospede quarto hotel ingresso ingressos plano mensal anual escola
    curso aula aulas aluno venda vendas nota fiscal auxiliar acesso natureza cupom danfe
    estabelecimento aluna matricula musica ingles danca piano violao natacao consultas sessao
    sessoes paciente medico medica odontologico reforma conserto reparo pecas mao obra limpeza
    material materiais trabalho prestacao prestados guarde fins direito comprovacao clareza verdade
    firmo firmamos assino declaro declaramos portador portadora inscrito inscrita situado situada
    localizado localizada residencial comercial casa sala andar locador locadora locatario
    locataria inquilino inquilina proprietario dou damos dando supra acima citado citada nada mais
    reclamar sr sra mediante janeiro fevereiro marco abril maio junho julho agosto setembro outubro
    novembro dezembro the an of for to from by on in at and or with your you we our us this that
    has have been was is are it account number name date day time amount sum paid payment payments
    payer payee received receipt receipts receiver recipient bank banking card cash check cheque
    credit debit transfer transaction reference ref confirmation code method type status thank
    thanks thankyou sent posted processed completed complete confirmed approved successful
    successfully cleared due before bill bills invoice rent rental rented tax fee fees charge late
    service address period billing reading previous present usage water sewer stormwater
    electricity phone property parcel owner year assessed value installment instalment payable
    balance permit plan review inspection application council band valuation subtotal vat terms net
    premises flat hundred thousand ninety eighty seventy sixty fifty forty thirty twenty ten nine
    eight seven six five four three two one pounds dollars cents ending online full details
    signature office street road city donation donations donor gift gifts generous generosity
    support charity charitable registered deductible goods exchange contribution contributions
    organization organisation purposes records record keep copy print please contact questions help
    visit website store shop app purchase purchased order ordered items description qty quantity
    price unit each shipping delivery discount sales seller buyer customer uk trip ride fare tip
    driver distance miles minutes booking booked guest nights night room ticket tickets
    subscription membership member monthly annual month weekly week school course lesson lessons
    class student tuition music guitar dance swimming training repair repairs parts labour labor
    materials work job cleaning visa mastercard contactless sale sold shopping merchant authorised
    authorized issued provided were services dated behalf amounts figure figures words sincerely
    regards dear mr mrs ms dr january february march april may june july august september october
    november december
""")

#: What the receipt of a shop has besides those, around the goods.
OF_A_SHOP: Final = _words("""
    consumidor identificado extrato sat ecf coo ccf gnf serie emitente destinatario remetente
    consulte portal fazenda aproximado aproximados aproximacao lei impostos incidentes fonte ibpt
    volte sempre preferencia operador operadora vendedora filial tel fone folha cep uf entrada
    saida mercadoria mercadorias digitada nsu aut lote vista garantia meses trocas prazo sac
    calculo adicionais dados cfop ncm endereco cashier register served operator change rewards
    points loyalty savings saved returns within days accepted required policy open hours daily fax
    come again soon nice great appreciate survey chance win feedback tell how did delivering
    estimated deliver arriving arrives arrive shipped ship shipment tracking placed wrap sku reg
    chip pin verified approval aid entry mode till trans charged free forma formas verificacao
    prestador tomador discriminacao iss aliquota base retencao retencoes liquido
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
            Documento único de arrecadação | Duplicata de serviço | Duplicata mercantil |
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
            Mensalidade | Mensalidade escolar | Nota fiscal conta de energia elétrica |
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
            Property tax bill | Property tax notice | Property tax statement | Rates notice |
            Real estate tax bill | Remittance slip | Renewal invoice | Renewal notice |
            Rent demand | Rent due | Rent invoice | Rent notice | Rent statement |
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
            data do processamento | data processamento | débitos anteriores |
            desconto abatimento | encargos do rotativo | espécie doc | espécie documento |
            fatura anterior | faturas em aberto | fechamento da fatura | ficha de compensação |
            formas de pagamento da fatura | fundo de reserva | hidrômetro |
            histórico de consumo | iluminação pública | inscrição imobiliária |
            instruções de responsabilidade do beneficiário | juros do rotativo |
            juros e ou encargos | juros encargos | leitura anterior | leitura atual |
            limite de crédito | limite disponível | limite total | linha digitável |
            local de pagamento | melhor dia de compra | mensalidade do plano | metros cúbicos |
            mora multa | não receber após | nº da instalação | nosso número |
            número da instalação | número de instalação | número de referência |
            número do documento de arrecadação | número do medidor | outras deduções |
            outros acréscimos | pagamento mínimo | pagamento total | pagar até | pagar com Pix |
            pagar este documento até | pagar via Pix | pagável em | pagável preferencialmente |
            pague com Pix | parcelamento da fatura | parcelar a fatura | período de apuração |
            Pix copia e cola | próxima fatura | próxima leitura | próximas faturas |
            sacador avalista | saldo financiado | serviços prestados no período |
            suspensão do fornecimento | tarifa de esgoto | tensão nominal | total a pagar |
            total da fatura | total desta fatura | TUSD | unidade consumidora | uso do banco |
            valor a pagar | valor da multa | valor do documento | valor do principal |
            valor dos juros | valor total do documento | valor venal | valores devidos |
            amount due | amount enclosed | amount payable | amount to pay | amount you owe |
            auto pay | autopay | available credit | avoid a late | bacs payment to |
            balance due | bill date | bill number | bill to | billing period | bottom portion |
            check payable | checks payable | cheque payable to | cheques payable | cheques to |
            contractual adjustment | credit limit | current charges | current reading |
            delivery charge | delivery charges | demand notice | detach and return | due by |
            due date | due on receipt | due upon receipt | full amount may become payable |
            homeowners association | how to pay | if an instalment is missed |
            instalment payable | insurance adjustment | interest charge calculation |
            interest charged | invoice due | invoice number as the reference | invoice total |
            is due on | is now due | late after | late charge | late fee | late payment charge |
            late payment fee | late payment warning | made payable | mail your check |
            meter reading | minimum payment | MPAN | MPRN | net 10 | net 14 | net 15 | net 30 |
            net 60 | next meter read | next reading | no vat | parcel number | past due |
            patient balance | pay by | pay this amount | pay your bill | payment coupon |
            payment due | payment is due | payment within | please detach | please pay |
            please remit | please settle | present reading | previous balance |
            previous reading | reason for bill | regular assessment | remit to | rent due |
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
            fatura | inscrição | instalação | instruções | juros | juros de mora | leitura |
            medição | medidor | mensalidade | mês de referência | mora de | multa | multa de |
            número do cliente | número do documento | pagador | pagamento | pagar | parcela |
            parcela única | parcelas | período | plano | primeira parcela | QR code | rateio |
            receita | referência | renavam | rotativo | sacado | serviços | sua fatura |
            tarifa | taxa | taxa condominial | taxa de condomínio | tensão | total |
            total a receber | tributo | unidade | valor | valor cobrado | valor da mensalidade |
            valor da parcela | valor principal | vence em | vencimento |
            account name | account no | account number | annual bill | annual percentage rate |
            APR | assessed value | assessment | balance | band | bank details | bank transfer |
            bill | billed to | billing date | cash advance | cash advances | cedente | charge |
            charges | CIP | council tax | credit line | customer charge | customer number |
            days | delinquency | delinquent | description | direct debit | due | dues |
            electricity | encargo | escrow | fee | fees | gallons | gas | hours | IBAN |
            installments | instalment | instalments | insurance paid | interest | inv |
            invoice | invoice date | invoice no | invoice number | invoice to | kWh |
            late charges | late payment | loan number | meter | monthly | new balance |
            new charges | not vat registered | outstanding balance | overdue | owed | parcel |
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
            Carteira de investimentos | Extrato | Extrato analítico | Extrato anual |
            Extrato bancário | Extrato completo | Extrato consolidado | Extrato conta corrente |
            Extrato da conta | Extrato da conta corrente | Extrato da conta vinculada |
            Extrato da corretora | Extrato de ações | Extrato de aplicações |
            Extrato de cartão | Extrato de cartão de débito | Extrato de cartão pré-pago |
            Extrato de conta | Extrato de conta corrente | Extrato de conta de pagamento |
            Extrato de conta digital | Extrato de conta poupança | Extrato de conta vinculada |
            Extrato de conta vinculada do FGTS | Extrato de contribuições | Extrato de cotista |
            Extrato de custódia | Extrato de fundos | Extrato de fundos de investimento |
            Extrato de investimento | Extrato de investimentos | Extrato de lançamentos |
            Extrato de movimentação | Extrato de movimentações | Extrato de negociação |
            Extrato de participante | Extrato de poupança | Extrato de previdência |
            Extrato de previdência privada | Extrato de recebíveis | Extrato de renda fixa |
            Extrato de transações | Extrato de vendas | Extrato do cartão |
            Extrato do cartão de débito | Extrato do cartão pré-pago | Extrato do cotista |
            Extrato do FGTS | Extrato do fundo | Extrato do período | Extrato FGTS |
            Extrato mensal | Extrato mensal da carteira | Extrato mensal de investimentos |
            Extrato para simples conferência | Extrato por período | Extrato poupança |
            Extrato previdenciário | Extrato previdenciário CNIS | Extrato resumido |
            Extrato semestral | Extrato trimestral | Extrato unificado |
            Histórico de movimentações | Histórico de transações | Movimentação da conta |
            Movimentação do período | Posição consolidada | Posição da carteira |
            Posição de custódia | Posição de investimentos | Posição do cotista |
            Relatório mensal da carteira | Resumo da carteira | Resumo de investimentos |
            Seu extrato | Últimos lançamentos |
            401 k statement | 401k statement | Account activity | Account history |
            Account statement | Annual account statement | Annual benefit statement |
            Annual pension statement | Annual statement | Annual student loan statement |
            Bank account statement | Bank statement | Benefit statement |
            Brokerage account statement | Brokerage statement | Business account statement |
            Business checking statement | Card transactions | Cash ISA |
            Checking account statement | Checking statement | Checking summary | CNIS |
            Combined statement | Combined statement of accounts |
            Consolidated account statement | Consolidated statement | Credit union statement |
            Crypto account statement | Current account statement | Debit card statement |
            Holdings summary | Instant access ISA | Interim statement |
            Investment account statement | Investment statement | Investment summary |
            IRA statement | ISA statement | Member statement | Mini statement |
            Money market statement | Monthly statement | Mutual fund statement |
            Pension statement | Portfolio review | Portfolio statement | Portfolio summary |
            Portfolio valuation | Prepaid card statement | Quarterly account statement |
            Quarterly statement | Regular shares | Retirement account statement |
            Retirement plan statement | Retirement savings statement | Retirement statement |
            Savings account statement | Savings statement | Savings summary | Share account |
            Social security statement | Statement | Statement of account |
            Statement of accounts | Statement of holdings | Statement of savings |
            Statement of transactions | Statement summary | Summary of accounts |
            Superannuation statement | Transaction history | Transaction list |
            Transaction report | Transaction statement | Valuation statement |
            Yearly statement | Your account statement | Your annual pension statement |
            Your annual statement | Your monthly statement | Your pension statement |
            Your social security statement | Your statement | Your yearly update
        """),
        strong=_phrases("""
            agenda de recebimentos | bandeira produto | cheque especial | come cotas |
            conta vinculada | contribuições no período | contribuições realizadas | cota aquis |
            crédito de JAM | data histórico | data movimentação | deb aut | deb cartao |
            domicílio bancário | entradas e saídas | extrato bancário | extrato de conta |
            já liquidados | juros e atualização monetária | lançamentos futuros |
            patrimônio líquido | pix env | pix rec | portabilidades | posição consolidada |
            preço médio | quantidade de cotas | recebimentos no período | recebíveis |
            rendimentos creditados | rentabilidade acumulada | rentabilidade no ano |
            rentabilidade no mês | rentabilidade no período | reserva acumulada | resgates |
            saldo a receber | saldo acumulado | saldo ant | saldo anterior | saldo aplicado |
            saldo atual | saldo atualizado | saldo bloqueado | saldo bruto | saldo da conta |
            saldo devedor credor | saldo disponível | saldo do dia | saldo do mês anterior |
            saldo em conta | saldo em cotas | saldo final | saldo inicial | saldo investido |
            saldo líquido | saldo na data | saldo para fins rescisórios | saldo parcial |
            saldo total investido | saque atm | simples conferência | taxa de administração |
            taxa de carregamento | TED recebida | total de créditos | total de débitos |
            total de entradas | total de saídas | total entradas | total saídas |
            transferência recebida | valor da cota | vendas e recebimentos | vendas no período |
            account activity | account number ending | account value | AER |
            annual percentage yield | arranged overdraft | asset allocation | ATM withdrawal |
            b fwd | balance after | balance at | balance brought forward | beginning balance |
            beginning market value | beginning value | c fwd | carried forward |
            change in value | charges we took | checks paid | closing balance | closing value |
            contributions received | cost basis | credit union | daily balance |
            deposits and additions | deposits and credits | deposits and other credits |
            dividend annual | dividend reinvested | dividends and interest | dividends paid |
            employee contributions | employer contributions | employer match | end balance |
            ending balance | ending market value | ending value |
            financial services compensation scheme | FSCS | fund value | gain loss |
            interest added | interest earned | ledger balance | member FDIC |
            merchant category | money in | money out | opening balance | opening value |
            overdraft limit | paid out | payroll transfer | pension pot | plan value |
            portfolio value | post date | posted date | posting date | rate of return |
            repayments made | roll no | running balance | share savings | shares held |
            standing order | start balance | starting balance | statement period |
            tax relief from the government | tax year end | this statement covers |
            this statement shows | total deposits | total shares | total withdrawals |
            transaction date | transaction detail | transfer value | units held |
            unrealised gain | unrealized gain | vested | withdrawals and debits |
            withdrawals and other debits | your contributions | ytd dividends
        """),
        usual=_phrases("""
            ações | agência | aplicação | atualização monetária | cartão | CDB | cheque |
            cliente | competência | composição | compra | compras | conta | contribuição |
            cotas | crédito | data | débito | depósito | depósitos | dividendos | DOC |
            empregador | entrada | entradas | extrato | FGTS | fundo | fundos |
            fundos imobiliários | histórico | IOF | lançamentos | movimentação | movimentações |
            pagamento | participante | patrimônio | perfil do investidor | performance |
            período | PIX | Pix enviado | Pix recebido | portfolio | posição em | poupança |
            proventos | qtde | remuneração | renda fixa | renda variável | rendimento |
            rendimentos | rentabilidade | resgate | saída | saídas | saldo | saldo em |
            saldo total | saque | tarifa | TED | tesouro | titular | total investido |
            transferência | transferência enviada | valor | valor aplicado | valor atual |
            valor bruto | valor líquido | vínculos |
            account | account number | ACH | allocation | ATM | balance | bonds |
            brought forward | card purchase | checking | contribution | contributions | credit |
            credits | current value | customer | date | debit | debits | deposit | deposits |
            description | direct debit | direct deposit | dividend | dividends | equities |
            faster payment | FDIC | fees | fund | funds | holdings | IBAN | interest |
            interest paid | investment performance | market value | net change | overdraft |
            paid | paid in | passbook | payroll | pension | period | plan summary | POS |
            quarter | retirement age | saques | savings | securities | shares | sort code |
            statement | summary | tarifas | total credits | total debits | total value |
            transactions | transfer | units | value | value of your investments | withdrawal |
            withdrawals | withdrawn
        """),
        never=_phrases("""
            extrato CF-e | extrato de contrato | extrato do contrato | pagamento mínimo |
            total a pagar | total da fatura | valor a pagar | vencimento da fatura |
            amount due | balance due | gross pay | guest folio | minimum payment | net pay |
            pay by | payment due | please pay | room charge | thank you for staying |
            total due
        """),
    ),
    "contracts": Words(
        titles=_phrases("""
            Acordo de confidencialidade | Acordo de não divulgação | Acordo de parceria |
            Acordo de sigilo | Acordo individual | Aditamento contratual | Aditivo contratual |
            Apólice | Apólice de seguro | Apólice de seguro auto | Apólice de seguro de vida |
            Apólice de seguro residencial | Bilhete de seguro | Cédula de crédito bancário |
            Certificado de seguro | Compra e venda de veículo | Compromisso de compra e venda |
            Condições de uso | Condições gerais | Condições gerais de uso |
            Condições gerais de venda | Condições gerais do contrato |
            Condições gerais do seguro | Confissão de dívida |
            Consignação em folha de pagamento | Contrato | Contrato de abertura de conta |
            Contrato de adesão | Contrato de administração | Contrato de aluguel |
            Contrato de aprendizagem | Contrato de arrendamento | Contrato de assinatura |
            Contrato de cartão de crédito | Contrato de cessão | Contrato de comodato |
            Contrato de compra e venda | Contrato de confidencialidade | Contrato de consórcio |
            Contrato de convivência | Contrato de corretagem | Contrato de crédito |
            Contrato de crédito pessoal | Contrato de doação | Contrato de empreitada |
            Contrato de empréstimo | Contrato de estágio | Contrato de experiência |
            Contrato de financiamento | Contrato de fornecimento | Contrato de franquia |
            Contrato de honorários | Contrato de hospedagem | Contrato de licença |
            Contrato de licença de uso | Contrato de licenciamento | Contrato de locação |
            Contrato de locação comercial | Contrato de locação de imóvel |
            Contrato de locação de veículo | Contrato de locação residencial |
            Contrato de manutenção | Contrato de matrícula | Contrato de mútuo |
            Contrato de parceria | Contrato de permuta | Contrato de plano de saúde |
            Contrato de prestação de serviços | Contrato de prestação de serviços educacionais |
            Contrato de promessa de compra e venda | Contrato de representação comercial |
            Contrato de seguro | Contrato de serviço | Contrato de serviços |
            Contrato de sociedade | Contrato de trabalho |
            Contrato de trabalho por prazo determinado | Contrato de transporte |
            Contrato de união estável | Contrato individual de trabalho | Contrato particular |
            Contrato por prazo determinado | Contrato social | Convenção de condomínio |
            Empréstimo com consignação | Empréstimo consignado | Escritura de compra e venda |
            Escritura pública | Estatuto social | Instrumento particular |
            Instrumento particular de confissão de dívida | Instrumento particular de contrato |
            Nota promissória | Primeiro termo aditivo | Promessa de compra e venda |
            Proposta aceita | Regulamento do plano | Seguro automóvel | Seguro de automóvel |
            Seguro de vida | Seguro residencial | Seguro viagem | Termo aditivo |
            Termo de acordo | Termo de adesão | Termo de cessão | Termo de compromisso |
            Termo de compromisso de estágio | Termo de confidencialidade |
            Termo de confissão de dívida | Termo de estágio | Termo de locação |
            Termo de responsabilidade | Termo de sigilo | Termo de uso | Termos de serviço |
            Termos de uso | Termos e condições | Termos e condições de uso |
            Agreement | Agreement for services | Agreement for the sale of a vehicle |
            Apartment lease | Apartment lease agreement | Asset purchase agreement |
            Assured shorthold tenancy | Assured shorthold tenancy agreement |
            Auto insurance policy | Auto policy declarations | Bill of sale |
            Car insurance policy | Car rental agreement | Cardholder agreement |
            Catering contract | Certificate of insurance | Certificate of motor insurance |
            Commercial lease | Commercial lease agreement | Confidentiality agreement |
            Confidentiality deed | Construction contract | Consultancy agreement |
            Consulting agreement | Contract | Contract for sale | Contract for services |
            Contract of employment | Contract of sale | Contractor agreement |
            Credit agreement | Credit card agreement | Customer agreement |
            Data processing agreement | Declarations page | Deed of trust | Distrato |
            Distribution agreement | Employment agreement | Employment contract |
            Employment offer and agreement | End user licence agreement |
            End user license agreement | Equipment lease agreement | Event contract |
            Fixed sum loan agreement | Franchise agreement | Freelance agreement |
            Freelance contract | General terms and conditions | Gym membership agreement |
            Hire agreement | Hire purchase agreement | Home insurance policy |
            Homeowners policy | Homeowners policy declarations | House lease |
            Independent contractor agreement | Insurance certificate | Insurance policy |
            Insurance schedule | Internship agreement | Joint venture agreement | Lease |
            Lease addendum | Lease agreement | Letter of agreement | Licence agreement |
            License agreement | Life insurance policy | Loan agreement | Lodger agreement |
            Maintenance agreement | Management agreement | Master services agreement |
            Membership agreement | Memorandum of agreement | Memorandum of understanding |
            Mortgage deed | Mutual non-disclosure agreement | Non-disclosure agreement |
            Nondisclosure agreement | Operating agreement | Pacto antenupcial |
            Parties to the agreement | Partnership agreement | Personal loan agreement |
            Photography contract | Policy declarations | Policy declarations page |
            Policy document | Policy schedule | Prenuptial agreement |
            Professional services agreement | Promissory note | Purchase agreement |
            Purchase contract | Real estate purchase agreement | Rental agreement |
            Renters insurance policy | Residential lease | Residential lease agreement |
            Residential purchase agreement | Residential rental agreement |
            Residential tenancy agreement | Retail installment contract |
            Retail installment sale contract | Retail instalment sale contract |
            Room rental agreement | Roommate agreement | Sale agreement |
            Sale and purchase agreement | Sales agreement | Sales contract |
            Schedule of insurance | Separation agreement | Service agreement |
            Services agreement | Settlement agreement | Share purchase agreement |
            Shareholders agreement | Software licence agreement | Software license agreement |
            Statement of employment particulars | Statement of main terms of employment |
            Statement of terms and conditions of employment | Statement of work |
            Stock purchase agreement | Storage agreement | Sublease agreement |
            Subscription agreement | Supply agreement | Tenancy agreement |
            Terms and conditions | Terms and conditions of employment | Terms of sale |
            Terms of service | Terms of use | Travel insurance policy | User agreement |
            Vehicle bill of sale | Vehicle lease agreement | Vehicle purchase agreement |
            Vehicle rental agreement | Vehicle sale agreement | Wedding contract |
            Written statement of employment particulars | Zero hours contract
        """),
        strong=_phrases("""
            aceite desta proposta | ao acessar | ao utilizar este | cessionário | cláusula 1 |
            cláusula 1a | cláusula 2 | cláusula 2a | cláusula 3 | cláusula 3a |
            cláusula primeira | cláusula quarta | cláusula segunda | cláusula terceira |
            comodante | comodatária | comodatário | concordo com as condições | contratada |
            contratante | contratantes | da rescisão | da vigência | das obrigações |
            de outro lado | de pleno direito | de um lado | deste contrato |
            direito de arrependimento | disposições gerais | do foro | do objeto |
            do outro lado | doravante | elegem o foro | eleito o foro | em comodato |
            em regime de comodato | emitente promete | empréstimo é gratuito | este contrato |
            estes termos | fidelidade mínima | força de contrato | foro da comarca |
            igual teor | importância segurada | informações confidenciais |
            infração contratual | justas e contratadas | justo e contratado |
            justos e contratados | li e aceito | li e concordo | limite máximo de indenização |
            liquidação antecipada | livre de ônus | livre e desembaraçado | locador | locadora |
            locatária | locatário | multa rescisória | mutuário | o contratado |
            o presente contrato | objeto do contrato | obriga as partes |
            os bens permanecem de propriedade | outorgada | pagarei por esta | parte receptora |
            parte reveladora | pela presente cédula | pelo preço certo | pelo presente |
            por estarem | por este instrumento | prazo de fidelidade | prêmio líquido |
            prêmio total | presente instrumento | promessa de pagamento | prometo pagar |
            recebi cópia e concordo | regido pelas leis | regido por | regulamento interno |
            renova automaticamente | renova se automaticamente | rescinde o contrato |
            rescindido | reserva de domínio | têm entre si | termo de aceite |
            termo de comodato | unidade concedente | valor de reposição | valor liberado |
            vencimento antecipado | vende ao comprador | vigência do seguro |
            accept these terms | acceptance of terms | agreement for sale | agrees to buy |
            agrees to pay | agrees to sell | amount financed | as a deed | between the parties |
            borrower may prepay | by and between | by clicking | by using the service |
            by using this | confidential information | copy of the contract | counterparts |
            days written notice | disclosing party | entire agreement | estipulante |
            finance charge | for value received | force majeure | governed by the laws |
            governing law | hereinafter | hereof | hereto | hereunder | holiday entitlement |
            i have read and accept | in consideration of | in witness whereof |
            indemnification | interest at the rate | is made between | is made on |
            joining fee | landlord and tenant | lessee | lessor | licensee | licensor |
            limit of liability | limitation of liability | limits of liability |
            made and entered | may terminate | membership terms | minimum term |
            mutual covenants | mutuante | named insured | non disclosure | outorgante |
            period of insurance | policy period | principal sum | probationary period |
            promise to pay | promises to pay | promitente | receiving party |
            regulated by the consumer credit act | renew automatically | right of withdrawal |
            right to cancel | security interest | seller creditor | severability |
            sold as seen | successors and assigns | sum insured | tenancy deposit |
            term of this | terminate this | the agreement | the borrower | the client shall |
            the contractor | the discloser | the employee shall | the hirer | the insured |
            the lender | the parties agree | the seller agrees | the undersigned | thereof |
            these terms are | this agreement | this contract | this lease |
            total charge for credit | truth in lending | unpaid principal | waives presentment |
            what you have agreed to | whereas | witnesseth | you agree to
        """),
        usual=_phrases("""
            a empregadora | aceite | acordo | aditivo | aluguel | aluguel mensal | apólice |
            as partes | assinatura | aviso prévio | benfeitorias | cargo | caução | cláusula |
            cobertura | coberturas | código civil | comarca | comodato | comprador |
            concedente | condições gerais | confidencial | confidencialidade | consignação |
            consolidação das leis do trabalho | contratado | contrato | corretor | credor |
            credora | das partes | descumprimento | desistência | devedor | devedora |
            devolução | do prazo | do preço | duas vias | emitente | empregado | empregador |
            entre si | estagiário | este termo | fiador | foro | franquia | função | imóvel |
            inadimplemento | indenização | jornada de trabalho | legislação | locação | multa |
            neste ato | nota promissória | o comprador | o empregado | o empregador |
            o usuário | o vendedor | obriga | obrigação | obrigações | pagamento |
            parágrafo primeiro | parágrafo único | partes | período de experiência | prazo |
            prazo indeterminado | prêmio | propriedade intelectual | reajuste |
            renovação automática | rescisão | responsabilidade | salário | segurado |
            seguradora | segurados | seguro | serviço | serviços | sinistro | sinistros |
            SUSEP | termos | testemunhas | usuário | vendedor | vigência | vigente |
            você concorda |
            aderente | agree to | agreement | agreement number | agrees to | amendment |
            annual leave | arbitration | assignment | borrower | breach | buyer | clause |
            client | co buyer | commencement date | company | confidential | confidentiality |
            consideration | contract | contractor | cooling off | coverage | days notice |
            dealer | deductible | default | deposit | deposit protection | duties |
            effective date | employee | employer | entered into | fiadores | fixed term |
            grievance | hereby | herein | hours of work | indemnify | insurance | insured |
            insurer | intellectual property | jurisdiction | landlord | landlord s | law |
            laws | lease | lender | liability | membership | monthly fee | monthly rent |
            notice | notice period | notices | obligations | owner | parties | payment |
            penalty | perils | place of work | policy | policy number | policyholder |
            position | premises | premium | prepayment | property | purchase price | rent |
            rights | salary | section | security deposit | seller | services | shall |
            shall not | shall pay | signature | signed | signed by | tenancy | tenant | term |
            termination | terms | testemunha | the buyer | the client | the employee |
            the employer | the insurer | the owner | the parties | the policy | the premises |
            the recipient | the seller | the tenant | these conditions | these terms |
            this policy | total of payments | trade secrets | user | users | vehicle | waiver |
            witness | written notice
        """),
        never=_phrases("""
            apache license | general public license | permission is hereby granted |
            redistribution and use | software is provided |
            warranties or conditions of any kind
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
            Certidão de quitação eleitoral | Certidão de união estável |
            Certificado de alistamento militar | Certificado de dispensa de incorporação |
            Certificado de isenção | Certificado de naturalização | Certificado de reservista |
            Certificado militar | CNH | CNH digital | Comprovante de inscrição |
            Comprovante de inscrição CPF |
            Comprovante de inscrição no cadastro de pessoas físicas |
            Comprovante de inscrição no CPF | Comprovante de situação cadastral |
            Comprovante de situação cadastral no CPF | CPF | Documento de identidade |
            Documento nacional do estudante |
            Documento provisório de registro nacional migratório | e-Título |
            Identidade de advogado | Identidade digital | Identidade funcional |
            Identidade militar | Identidade profissional | Passaporte | Passaporte brasileiro |
            Permissão internacional para dirigir | Permissão para dirigir | Registro civil |
            Registro civil de nascimento | Registro geral | Registro nacional de estrangeiro |
            Registro nacional migratório | República Federativa do Brasil Passaporte |
            Título de eleitor | Título eleitoral | Título eleitoral digital |
            Adoption certificate | Alien registration card | Biometric residence permit |
            Birth certificate | Birth registration | British nationality act 1981 |
            British passport | Canadian passport | Certificate of adoption |
            Certificate of birth | Certificate of British citizenship |
            Certificate of citizenship | Certificate of civil partnership |
            Certificate of death | Certificate of divorce | Certificate of live birth |
            Certificate of marriage | Certificate of name change |
            Certificate of naturalization | Certificate of registration of birth |
            Certification of birth | Certification of live birth | Certification of marriage |
            Certification of report of birth | Certification of vital record |
            Certified abstract of marriage | Certified copy of a birth certificate |
            Certified copy of an entry | Certified copy of an entry of birth |
            Certified copy of an entry of death | Certified copy of an entry of marriage |
            Certified copy of birth certificate | Change of name deed | Citizen card |
            Civil partnership certificate | Commercial driver license |
            Consular report of birth abroad | Death certificate | Driver licence |
            Driver license | Driver's licence | Driver's license | Drivers license |
            Driving licence | Employment authorization | Employment authorization card |
            Employment authorization document | Entry of birth | Entry of death |
            Entry of marriage | Green card | ID card | Identification card | Identity card |
            Identity document | Instruction permit | International driving permit |
            Learner license | Learner permit | Learner's permit | Marriage certificate |
            Marriage licence | Marriage license | Military identification card | National ID |
            National ID card | National identification card | National identity card |
            Operator license | Operator's license | Passport | Passport card |
            Permanent resident card | Photo identification card | Provisional driving licence |
            Provisional licence | Residence card | Residence permit | Resident card |
            Social security card | State ID | State ID card | State identification card |
            Student ID card | Student identification card |
            Uniformed services identification card | United States of America passport |
            United States passport | Voter card | Voter ID card | Voter identification card |
            Voter information card | Voter registration | Voter registration card |
            Voter registration certificate | Your National Insurance number
        """),
        strong=_phrases("""
            1 habilitação | 1a habilitação | anotações de cadastro | assinatura do condutor |
            assinatura do diretor | assinatura do emissor | assinatura do portador |
            assinatura do titular | autoridade emissora | averbações | avós maternos |
            avós paternos | carteira nacional de habilitação | cat hab | causa da morte |
            causas da morte | civil registry | código de controle do comprovante |
            comprovante de inscrição no cpf | comunhão parcial de bens |
            comunhão universal de bens | cônjuges | data da inscrição | data do casamento |
            data do óbito | data do registro | departamento nacional de trânsito | DL no | DNV |
            do not laminate | doador de órgãos | doc identidade | documento de viagem |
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
            separação total de bens | situação cadastral | tipo sanguíneo | título eleitoral |
            tribunal regional eleitoral | tribunal superior eleitoral |
            válida em todo o território nacional | zona eleitoral |
            administrative area | alien number | as a british citizen | bearer s signature |
            board of elections | card expires | certified to be a true | child s name |
            citizenship ceremony | code of issuing state | congressional district |
            contraentes | country code | county clerk | date of expiry | date of marriage |
            date of naturalization | decedent | department of public safety | deputy registrar |
            DLN | driver license number | driver number | embossed seal | entry of birth |
            father s name | father s occupation | fator RH | general register office |
            given names | hereby grants this certificate | HGT | holder s signature |
            hour of birth | informant | lawfully married | leave to remain | license class |
            live birth | maiden surname | mother's maiden name | mother s name |
            name and surname | name at birth | name of child | name of father | name of mother |
            name of the child | nubentes | officiant | organ donor |
            permanent residence address | place and country of birth | place of birth |
            place of death | place of issue | place of marriage | polling location |
            polling place | precinct | raised seal | rank or profession | registered voter |
            registrar general | registro electoral | reservista | resident since |
            sign this card | signature of bearer | signature of holder | solemnized | spinster |
            state file number | state registrar | state senate | sub district |
            superintendent registrar | the bearer | this number has been established |
            time of birth | true and correct copy | type of permit | united in marriage |
            USCIS | vital records | voter id | voter must personally sign |
            voter registration certificate | VUID | were married | WGT | when registered |
            where born | your national insurance number is | your own personal number
        """),
        usual=_phrases("""
            assinatura | avós | brasileira | brasileiro | cartão nacional de saúde | cartório |
            casados | casamento | categoria | certidão de nascimento | CNS | comarca |
            conselho federal | conselho regional | CPF | data de emissão | data de expedição |
            data de nascimento | data de validade | dígito verificador | documento | dou fé |
            emissão | estado | estado civil | expedição | falecimento | fé pública | feminino |
            folha | governo do estado | governo federal | habilitação | inscrição | livro |
            local | mãe | masculino | matrícula | ministério | ministério da defesa |
            ministério do trabalho | município | nacionalidade | nascimento | naturalidade |
            nome | nome do pai | nome social | número | número de registro | número pessoal |
            observações | oficial de registro | órgão | pai | país | passaporte | permissão |
            pessoas físicas | PIS PASEP | polícia civil | polícia federal | profissional |
            receita federal | registro | registro civil | RG | seção | secretaria |
            separação de bens | sepultamento | série | serviço militar | sexo | sobrenome |
            solteira | solteiro | tem fé pública | termo | testemunhas | titular | UF |
            validade | válido até | zona |
            address | age | authority | bachelor | bearer | birth | born | bride | card number |
            categories | category | cause of death | certificate | certificate no |
            certificate number | certified copy | citizen | citizenship | country |
            country of birth | county | date filed | date of birth | date of death |
            date of issue | date of registration | date registered | deceased |
            department of health | department of homeland security |
            department of motor vehicles | department of state | DETRAN | DOB | document no |
            document number | donor | DVLA | elections | endorsements | expiration date |
            expires | expiry | eyes | falecida | falecido | father | female | file number |
            first name | full name | genitores | given name | government of | groom | hair |
            health department | height | hmrc | home office | id number |
            identification number | identity | immigration status | issue date | issued |
            keep this letter | kingdom of | last name | licence | licence no | licence number |
            license | license no | license number | maiden name | male | marriage |
            middle name | mother | motor vehicles | mulher | name | national | nationality |
            occupation of father | official seal | parent s name | party | passport no |
            passport number | personal | personal no | personal number | proof | registered |
            registrar | registration district | remarks | republic of | residence |
            restrictions | safe place | school district | seal | seccional |
            secretary of state | sex | sex F | sex M | signature | social security | spouse |
            state of | surname | true copy | valid from | valid to | valid until | voter |
            weight | witnesses
        """),
        never=_phrases("""
            formulário | para solicitar | requerimento |
            application for | application form | how to apply | how to renew
        """),
    ),
    "manuals": Words(
        titles=_phrases("""
            Antes de chamar o serviço autorizado | Comece aqui | Comece por aqui |
            Como configurar | Como emitir | Como instalar | Como montar | Como usar |
            Documentação da API | Documentação do usuário | Documentação técnica |
            Folheto de instruções | Guia de configuração | Guia de inicialização rápida |
            Guia de início rápido | Guia de instalação | Guia de instalação rápida |
            Guia de manutenção | Guia de montagem | Guia de operação |
            Guia de primeiros passos | Guia de referência | Guia de referência rápida |
            Guia de solução de problemas | Guia de uso | Guia de utilização |
            Guia do administrador | Guia do aplicativo | Guia do consumidor |
            Guia do desenvolvedor | Guia do proprietário | Guia do usuário |
            Guia passo a passo | Guia prático de uso | Guia rápido | Guia rápido de instalação |
            Instalação da unidade interna | Instalação e configuração | Instalação elétrica |
            Instalação hidráulica | Instruções de instalação | Instruções de limpeza |
            Instruções de manutenção | Instruções de montagem | Instruções de operação |
            Instruções de segurança | Instruções de uso | Instruções de uso e conservação |
            Instruções para instalação | Instruções para montagem | Instruções para uso |
            Limpeza e manutenção | Manual de instalação | Manual de instalação e operação |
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
            Tabela de manutenção |
            Admin guide | Administrator guide | API documentation | API reference |
            Assembly guide | Assembly instructions | Assembly manual | Care and cleaning |
            Care and use guide | Care guide | Care instructions | Cleaning and maintenance |
            Cleaning instructions | Command reference | Configuration guide | Deployment guide |
            Developer guide | Directions for use | Fitting instructions |
            Get to know your device | Getting started | Getting started guide |
            Getting started with | How to assemble | How to install | How to set up |
            How to use | Important safeguards | Important safety instructions |
            Installation and maintenance | Installation and operating instructions |
            Installation and operation manual | Installation and user guide |
            Installation guide | Installation instructions | Installation manual |
            Instruction and safety manual | Instruction booklet | Instruction guide |
            Instruction manual | Instruction sheet | Instructions for use |
            Instructions manual | Integration guide | Jump starting | Lighting the boiler |
            Maintenance guide | Maintenance instructions | Maintenance manual |
            Maintenance schedule | Migration guide | Mounting instructions |
            Operating instructions | Operating manual | Operation manual | Operations guide |
            Operator guide | Operator manual | Operator's manual | Operators manual |
            Ordering parts | Owner's guide | Owner's manual | Owners manual |
            Periodic maintenance | Product guide | Product manual | Programming guide |
            Quick guide | Quick install guide | Quick installation guide | Quick reference |
            Quick reference card | Quick reference guide | Quick set up guide |
            Quick setup guide | Quick start | Quick start guide | Quickstart |
            Quickstart guide | Reference guide | Reference manual | Repair guide |
            Repair manual | Safety and instruction manual | Safety instructions |
            Service manual | Set up guide | Set up instructions | Setup guide |
            Setup instructions | Start here | Step by step guide | Technical manual |
            Troubleshooting guide | Tutorial | Upgrade guide | Usage instructions |
            Use and care | Use and care guide | Use and care manual | User documentation |
            User guide | User handbook | User instructions | User manual | User's guide |
            User's manual | Users manual | Warranty and care | Wiring instructions |
            Workshop manual
        """),
        strong=_phrases("""
            alcance das crianças | alcance de crianças | antes da montagem | antes de começar |
            antes de iniciar | antes de instalar | antes de ligar | antes de usar |
            antes de utilizar | antes do primeiro uso | application json |
            arquivo de configuração | assistência autorizada | assistência técnica |
            aterramento | baixe o app | botão lateral | cabo de alimentação | cabo de força |
            características técnicas | carga completa | cargo install | carregador de |
            causa possível | causa provável | chave de fenda | chave phillips |
            choque elétrico | clique em salvar | como configurar | como instalar |
            concessionária autorizada | consultas futuras | consulte o manual |
            conteúdo da embalagem | cordão de alimentação | cuidados com o produto |
            cuidados e limpeza | da tomada | dados técnicos | defeito de fabricação |
            defeitos de fabricação | deslizar para | deslize para | dicas de uso |
            do not immerse | emparelhar | erros comuns | esta página foi útil | este aparelho |
            este guia | este manual | execute o comando | ferramentas necessárias |
            filtro de ar | fio terra | futuras consultas | guarde estas instruções |
            indicador luminoso | instruções de segurança | instruções importantes |
            interferência prejudicial | itens inclusos | leia atentamente | leia com atenção |
            leia todas as instruções | limpeza e conservação | limpeza e cuidados |
            limpeza e manutenção | linha de comando | lista de componentes | lista de peças |
            luz indicadora | mantenha pressionada | mantenha pressionado | manual do usuário |
            manutenção preventiva | marcha lenta | menu superior | modo de usar | modo de uso |
            não use em | nbr 5410 | nível do óleo | no menu | oficina autorizada |
            óleo do motor | parafusos | pareamento | passo 2 | passo a passo | peças incluídas |
            pés niveladores | plano de manutenção | possíveis causas | possível causa |
            pré-requisitos | precauções de segurança | pressione e segure | pressione o botão |
            primeira utilização | primeiros passos | rede autorizada | rede elétrica |
            referência futura | reiniciar o dispositivo | resistência à água |
            resolução de problemas | risco de incêndio | serviço autorizado |
            solução de problemas | solucionando problemas | token de acesso | tomada exclusiva |
            toque duas vezes | torque de aperto | variáveis de ambiente | vela de ignição |
            access token | air filter | allen key | allen wrench | apt install |
            authorised service | authorization bearer | authorized service | before assembly |
            before cleaning | before first use | before installing | before operating |
            before using | before you begin | bivolt | box contents | brew install |
            care and cleaning | care and maintenance | charge the battery | charging cable |
            chave allen | class B digital device | cleaning and care |
            cleaning and maintenance | click save | command line | common errors |
            contents of the box | defects in materials | desconecte | docker compose |
            docker run | double tap | dowels | electric shock | electrical shock | engine oil |
            environment variable | environment variables | exit status | factory reset |
            fcc rules | firmware | first time use | future reference | gas safe registered |
            git clone | hardware included | harmful interference | hex key | hold down |
            hold the button | included hardware | included in the box | indicator light |
            input voltage | keep out of reach | keep these instructions |
            leave these instructions | limited warranty | maintenance schedule |
            materials and workmanship | model and serial number | motor oil | npm install |
            oil level | operating temperature | out of reach of children | out of the reach |
            package contents | pairing mode | parking brake | part 15 | parts included |
            parts list | pip install | pip3 install | possible cause | power button |
            prerequisites | press and hold | press the button | presser foot | pressure gauge |
            probable cause | quick start | rated power | rated voltage | read all instructions |
            read before | read the manual | read these instructions | requires python |
            risk of fire | risk of injury | safety instructions | save these instructions |
            select confirm | select continue | serial number and model | serious injury |
            smell gas | spark plug | step 2 | step by step guide | sudo apt | sudo dnf |
            swipe down | swipe up | synopsis | systemctl | technical specifications |
            the appliance | the boiler | this appliance | this device complies | this guide |
            this manual | this unit | tighten | tools needed | tools required |
            tools you will need | troubleshooting | user instructions | user name and password |
            warranty does not cover | was this page helpful | what's in the box |
            what's included | yarn add
        """),
        usual=_phrases("""
            abraçadeira | aparelho | aperte | api | aplicativo | app | atenção | atualização |
            aviso | base URL | bateria | bomba | botão | cabo | capacidade | carregador |
            celular | certificado de garantia | chave | clique | clique em |
            código de defesa do consumidor | comando | como usar | concessionária | conecte |
            conexão | configuração | configurações | corrente | cuidado | desligar |
            desligar o aparelho | desligue | dispositivo | do aparelho | do produto | encaixe |
            endpoint | equipamento | especificações técnicas | este equipamento | este produto |
            exemplos | fabricante | figura | filtro | fonte | garantia | garantia legal | guia |
            importante | instalação | instalar | instale | instrução | instruções | ligar |
            ligue | limpeza | lubrificar | mangueira | manutenção | menu | modelo | montagem |
            não utilize | no aplicativo | nota fiscal de compra | nunca | o aparelho |
            o equipamento | o produto | óleo | painel de controle | parafuso | passo | passo 1 |
            passo 3 | peça | peças | perguntas frequentes | potência | pressione |
            primeiro uso | produto | quilômetros | rede | remova | requisição | requisitos |
            roteador | segurança | senha | solução | suporte | tela | tela inicial |
            temperatura | tensão | token | tomada | toque em | torque | uso | vareta | wi-fi |
            API key | appliance | assembly | authentication | battery | before installation |
            blade | bluetooth | bolts | button | cable | caution | charge the | charger |
            charging | clean | cleaning | click | click on | cloth | command | config file |
            configurar | configuration | configuration file | connect | control panel |
            could result in | curl | daily use | damage | device | documentation | dowel |
            download | dry | etapa 1 | etapa 2 | example | examples | exemplo | features | fig |
            figure | filter | first use | getting started | guide | how to use | in the box |
            install | installation | instruction | instructions | LED | lever | lid | log in |
            log off | lubrifique | machine | maintenance | manual | manufacturer | model |
            motor | needle | oil | options | outlet | overview | pairing | panel | parts |
            password | phillips | plug | pneu | pneus | power cord | press | problem |
            problema | product | replacement parts | requirements | reset | rotate | safety |
            screen | screwdriver | screws | see also | server | set up | settings | setup |
            sincronizar | solution | spanner | spare parts | specifications | step | step 1 |
            step 3 | step by step | support | switch | tap the | temperature | the device |
            the product | the unit | this device | this product | thread | tip | tips |
            turn off | turn on | unplug | upgrading | usage | version | voltage | voltagem |
            warning | warranty | webhook | wrench | you will need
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
        Agenda | Agendamento de pagamento | Agendamento de Pix | Alerta de golpe | Ata |
        Ata da assembleia | Ata de reunião | Atestado | Atestado de comparecimento |
        Atestado de saúde ocupacional | Atestado médico | Aviso de férias |
        Aviso de privacidade | Aviso prévio | Bilhete de embarque | Bilhete de passagem |
        Bilhete eletrônico | Boletim de ocorrência | Boletim escolar | Boletim informativo |
        Bula do paciente | Caderneta de vacinação | Cardápio | Carta de apresentação |
        Carta de demissão | Carta de recomendação | Carta proposta | Cartão de embarque |
        Cartão de vacina | Cartão de vacinação | Carteira de vacinação | Catálogo |
        Catálogo de produtos | Certidão de antecedentes criminais | Certidão negativa |
        Certidão negativa de débitos | Certificado de conclusão | Certificado de curso |
        Certificado de participação | Certificado de registro de veículo |
        Certificado de registro e licenciamento de veículo | Certificado de treinamento |
        Certificado de vacinação | Circular | Comprovante de agendamento |
        Comprovante de rendimentos | Comprovante de rendimentos pagos | Comunicado |
        Confirmação da reserva | Confirmação de agendamento | Confirmação de consulta |
        Confirmação de inscrição | Confirmação de reserva | Conhecimento de transporte |
        Conversa do WhatsApp | Convocação | Cotação | Cotação de preços | Cotação de seguro |
        Currículo | Curriculum vitae | Declaração de ajuste anual |
        Declaração de comparecimento | Declaração de conteúdo | Declaração de escolaridade |
        Declaração de imposto de renda | Declaração de matrícula | Declaração de residência |
        Declaração do imposto de renda | Decreto | Demonstrativo de pagamento |
        Demonstrativo de salário | E-ticket | Encaminhamento médico | Etiqueta |
        Etiqueta de envio | Etiqueta de postagem | Exames laboratoriais | Exercícios |
        Fatura proforma | Ficha cadastral | Ficha de anamnese | Ficha de cadastro |
        Ficha de inscrição | Ficha de matrícula | Ficha médica | Ficha técnica |
        Folha de exercícios | Folha de pagamento | Formulário | Histórico escolar | Holerite |
        Informe anual de rendimentos | Informe de rendimentos |
        Informe de rendimentos financeiros | Itinerário | Laudo | Laudo de exame |
        Laudo de vistoria | Laudo médico | Laudo técnico | Lista de compras |
        Lista de exercícios | Lista de preços | Lista de presença | Lista de tarefas |
        Lista de verificação | Manifesto de carga | Memória de reunião | Nota de crédito |
        Nota de débito | Nota de empenho | Nota de entrega | Notas de reunião |
        Notificação extrajudicial | Orçamento | Orçamento de | Ordem de compra |
        Ordem de serviço | Pagamento agendado | Parecer | Pedido de compra | Pedido de exame |
        Pedido de exames | Pedido de orçamento | Pedido médico | Pix agendado |
        Plano alimentar | Plano de aula | Plano de estudos | Plano de treino |
        Política de cookies | Política de privacidade | Portaria | Pré-fatura | Pro forma |
        Pro forma invoice | Procuração | Proforma | Proforma invoice | Projeto de lei |
        Prontuário | Proposta comercial | Proposta de orçamento |
        Proposta de prestação de serviços | Proposta de seguro | Questionário | Receita médica |
        Receituário | Receituário de controle especial | Receituário médico |
        Recibo de 13º salário | Recibo de décimo terceiro | Recibo de entrega |
        Recibo de férias | Recibo de pagamento de férias | Recibo de pagamento de salário |
        Recibo de salário | Redação | Relatório de despesas | Relatório de reunião |
        Relatório de viagem | Requerimento | Reserva confirmada | Resultado de exame |
        Resultado de exames | Resumo da declaração | Roteiro de viagem | Sentença |
        Seu ingresso | Seus ingressos | Simulação | Simulação de | Simulação de empréstimo |
        Simulação de financiamento | Solicitação de exames | Solicitação de orçamento |
        Tabela de preços | Termo de rescisão do contrato de trabalho | Trabalho escolar |
        Transferência agendada | Voucher |
        Academic transcript | Admit one | Application for | Application form |
        Appointment card | Appointment confirmation | Appointment reminder | Assignment |
        Award certificate | Balance sheet | Bank reconciliation | Bill of lading |
        Board minutes | Boarding pass | Book report | Booking confirmation | Booking reference |
        Budget | Bula | Business proposal | Certificate of achievement |
        Certificate of appreciation | Certificate of attendance | Certificate of completion |
        Certificate of excellence | Certificate of participation | Certificate of training |
        Change of address form | Chat export | Chat history | Checklist | Claim form |
        Class schedule | Consent form | Contracheque | Cookie policy | Cost estimate |
        Course schedule | Cover letter | Credit application | Credit memo | Credit note |
        Cronograma | Customs declaration | Dear hiring manager | Debit note | Delivery note |
        Diploma | Discharge summary | Earnings and deductions | Earnings statement | Edital |
        Enrollment form | Essay | Estimate | Eticket | Event ticket | Exam | Examination |
        Expense report | Explanation of benefits | Feedback form | Final exam | Fit note |
        Flight itinerary | Form 1040 | Form 1099 | Form W-2 | Fraud alert | Gift card |
        Gift certificate | Goods received note | Grocery list | Homework | Hotel reservation |
        Immunisation record | Immunization record | Income statement | Ingresso |
        Insurance quote | Intake form | Invitation | Itinerary | Job application |
        Job description | Job offer | Lab report | Lab results | Laboratory report |
        Lecture notes | Lesson plan | Letter of intent | Letter of introduction |
        Letter of recommendation | Letter of reference | Letter of resignation |
        Loan application | Loan estimate | Meal plan | Medical certificate | Medical history |
        Medical report | Meeting minutes | Meeting notes | Meeting summary |
        Membership application | Memorando | Midterm exam | Minuta | Minutes | Minutes of |
        Minutes of meeting | Newsletter | Notice of meeting | Offer letter |
        Official transcript | Order form | P45 | P60 | Packing checklist | Packing list |
        Packing slip | Patient intake form | Pauta | Pay advice | Pay slip | Pay statement |
        Pay stub | Payroll | Payroll summary | Payslip | Paystub | Permission slip |
        Personal statement | Power of attorney | Prescription | Press release | Price list |
        Price quotation | Price quote | Privacy notice | Privacy policy | Product catalog |
        Product catalogue | Profit and loss statement | Project plan | Project proposal |
        Project status report | Proposal | Prova bimestral | Purchase order | Questionnaire |
        Quiz | Quotation | Quote | Recipe | Reference letter | Referral letter |
        Registration certificate | Registration form | Remittance advice | Rental application |
        Repair estimate | Report card | Request for proposal | Request for quotation |
        Request for quote | Request form | Reservation confirmation | Reservation details |
        Resignation letter | Resume | Return authorization | Return form | Return label |
        Romaneio | Salary slip | Salary statement | Sales quotation | Sales quote | Scam alert |
        Schedule of events | Scholarship application | Self assessment |
        Self assessment tax return | Shipping label | Shopping list | Slide 1 | Speaker notes |
        Statement of earnings | Statement of purpose | Status report | Study guide |
        Study notes | Survey | Syllabus | Tax calculation | Tax return | Tax return summary |
        Tax return transcript | Tax summary | Test results | Timetable | To do list |
        Transcript | Travel itinerary | Trip itinerary | Vaccination card | Vaccination record |
        Vehicle registration | Vehicle registration certificate | W-2 | Wage and tax statement |
        Warranty registration card | Wedding invitation | Work order | Workout plan |
        Worksheet | You are invited | You're invited | Your booking | Your itinerary |
        Your quote | Your reservation | Your ticket | Your tickets | Your trip
    """),
    strong=_phrases("""
        a quem possa interessar | abertura dos portões | afastado de suas atividades |
        agendado para | apresente este código na entrada | apresente este ingresso |
        assinale a alternativa | assinatura do requerente | atualizado há | base cálc FGTS |
        base de cálculo FGTS | base FGTS | boa prova | cartão de embarque | certificamos que |
        código de rastreamento | código de rastreio | colher de chá | colher de sopa |
        colheres de sopa | como se proteger | compartilhe esta | concluiu com êxito |
        concluiu o curso | conversas são protegidas | deixe seu comentário |
        deixe um comentário | desta lei | deste decreto | diário oficial | esta lei |
        esta portaria | esta resolução | este artigo | este decreto | experiência profissional |
        FGTS do mês | golpistas | hemograma | horário de embarque | imposto a restituir |
        justifique sua resposta | lavrada a presente ata | leia mais | leia também |
        líquido a receber | lista de exercícios | lista de participantes | material biológico |
        matérias relacionadas | mensagem encaminhada | mensagem original | mg tablet |
        modo de fazer | modo de preparo | nada mais havendo | não clique |
        não tem valor fiscal | neste artigo | nome do aluno | nos comentários | o golpe |
        ordem do dia | para os devidos fins | portão de embarque | posts relacionados |
        preencher em letra de forma | presidência da república | pretensão salarial |
        questão 1 | redação dada pela | rendimentos isentos | rendimentos tributáveis |
        responda às questões | restituição a receber | resumo da aula | revogado pela |
        revogam se | salário base | salário líquido | sem valor fiscal |
        sujeita a análise de crédito | todos os direitos de imprensa | tomar 1 |
        total de descontos | total de vencimentos | total líquido | trabalho em grupo |
        uso oral | veja também | venho por meio desta | vide lei | xícara de chá |
        actual cost may vary | adjusted gross income | admit one | answer all questions |
        answer the following | apologies for absence | applicant name | applicant s signature |
        applicant signature | baggage allowance | bake for | block capitals | boarding pass |
        boarding time | check all that apply | code of federal regulations |
        complete all sections | complete this form | cooking time | cover letter | doors open |
        end to end encrypted | estimated refund | explanation of benefits |
        federal income tax withheld | filing status | fill in the blanks | fill out |
        for completing | for office use only | forwarded message | gate closes | GPA |
        gross pay | hiring manager | how to spot | I am applying | I am writing to apply |
        if you already paid | in attendance | in the comments | in your own words |
        is awarded to | is hereby awarded | leave a comment | lecture notes | mark with an X |
        meeting adjourned | meeting was called to order | mg daily | min read |
        minutes approved | minutes of the | multiple choice | next meeting |
        official interpretation | original message | parcel weight | pay period | place label |
        please print | posologia | preheat oven | preheat the oven | prep time |
        present this ticket | print clearly | professional experience | read more |
        record locator | reference range | references available | references on request |
        refund amount due | related articles | related posts | return this form | scammers |
        serves 4 | serves 6 | share this post | show your work | signature of applicant |
        statutory instrument | subject to credit approval | successfully completed |
        tablespoon | tablespoons | take one tablet | teaspoon | teaspoons | these regulations |
        this article | this regulation | this scam | this section | this subpart |
        ticket holder | valid for 30 days | was adjourned | we are pleased to offer you |
        work experience | your refund
    """),
    usual=_phrases("""
        ajuste anual | aluno | ano calendário | assento | bagagem | carga horária |
        código da reserva | código de reserva | comprimidos | convidados | CRM | currículo |
        curriculum | curso | descontos | destinatário | embarque | escola | evento | exames |
        experiência | FGTS | foi agendado | formação | formação acadêmica | forno | holerite |
        hóspede | idiomas | ingredientes | INSS | IRRF | jejum | localizador |
        matrícula do funcionário | médico | método | objetivo | paciente | participantes |
        participou da | participou do | passageiro | passenger | peso | peso kg | porção |
        porções | portão | preencha | preparo | previsão do tempo | prezado | prezados |
        professor | professora | questão | remetente | rendimento | reserva | resultado |
        reunião | simulação | sujeito a alteração | transportadora | turma |
        valor de referência | valores de referência | vencimentos | voo | voos | xícara |
        xícaras |
        absent | action items | admission | airline | arrival | assignment | atenciosamente |
        attendees | bachelor of | baggage | best regards | booking reference | butter |
        candidate | candidato | carrier | chair | check-in | check one | class | clinic |
        cordialmente | course | deductions | departure | diagnosis | directions | disciplina |
        discussed | doctor | dosage | dose | education | employee id | estimate | event | exam |
        exame | experience | fasting | flight | flour | gate | grade | guest | habilidades |
        has completed | homework | hotel | in recognition of | ingredients | ingresso |
        interview | kind regards | laboratory | meeting | method | motion carried |
        my experience | national insurance | net pay | next steps | nights | oven | parcel |
        patient | pauta | pergunta | physician | please complete | poltrona | proposal |
        question | questions | quote | refills | refund | regards | repouso | respostas |
        result | results | resume | salary | salt | school | seat | sender | serves | ship to |
        sincerely | skills | specimen | student | sugar | tablet | tablets | tax withheld |
        tax year | taxable income | tbsp | teacher | the applicant | tick one | tick the |
        ticket | to whom it may concern | total income | tracking number | tsp | unsubscribe |
        venue | wages | weight | withholding | year to date | yours sincerely
    """),
)

#: What only a quote or a proposal says, which nobody has accepted yet.
NOT_YET: Final = _phrases("""
    agendamento não garante | cai na prova | congresso nacional decreta | cotação é válida |
    cotação válida | entra em vigor na data de sua publicação |
    entrará em vigor na data de sua publicação | esta proposta | este orçamento |
    matéria da prova | não é documento fiscal | orçamento é válido | orçamento tem validade |
    orçamento válido | preços válidos | proposta é válida | proposta tem validade |
    proposta válida | sanciono a seguinte lei | validade da proposta |
    validade deste orçamento | validade do orçamento |
    answer key | be it enacted | code of federal regulations | estimate is valid |
    estimate only | estimate valid | not a bill | not a receipt | not a tax invoice |
    not an invoice | price valid | prices valid | proposal is valid | quotation is valid |
    quotation valid | quote expires | quote is valid | quote valid | round to the nearest |
    show your work | this estimate | this proposal is | this quotation | this quote
""")
