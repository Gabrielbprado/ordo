# The default taxonomy, and how the benchmark labels documents

ordo files a document into one category from a closed list, or into triage when it is not
sure. These are the seven categories decided by **reading** a document. (Images, videos,
audio, archives and installers are decided by file extension and are not part of this
benchmark.)

## The seven categories

Canonical slug (English) / Portuguese slug, then what belongs:

- **receipts / nf.** Proof that something was ALREADY paid or delivered, with nothing left
  to pay: store receipt, paid invoice, order confirmation, payment or transfer
  confirmation, donation receipt; in Brazil NF-e/DANFE, NFC-e, NFS-e, cupom fiscal, recibo,
  comprovante de pagamento, comprovante de PIX/TED.
- **bills / boletos.** A charge STILL to be paid, with a due date and an amount owed:
  utility, phone and internet bills, an invoice with payment terms, rent or condominium
  charge, tuition, tax payment slip; in Brazil boleto bancário, fatura, carnê, guia de
  IPTU, DARF, DAS. A credit-card bill belongs here: it has a payment due date and an amount
  due, even though English calls it a "statement".
- **statements / extratos.** A periodic listing of transactions and balances with nothing
  to pay: bank account statement, savings, investment or brokerage statement, pension or
  FGTS statement, a card transaction listing with no payment requested.
- **contracts / contratos.** An agreement that binds parties: contract, lease, service
  agreement, employment contract, loan agreement, NDA, accepted terms of service, signed
  proposal, insurance policy.
- **identity / documentos.** A document that identifies a person or certifies a civil fact
  about them: ID card, passport, driver's licence, birth or marriage certificate, voter or
  tax registration; in Brazil RG, CNH, CPF, certidão de nascimento/casamento, título de
  eleitor.
- **manuals / manuais.** Instructions for using, installing, assembling or maintaining a
  product or a service: user manual, quick-start guide, installation guide, assembly
  instructions, software documentation.
- **reading / leitura.** Long-form material meant to be read: e-book, academic paper,
  article, thesis, report, whitepaper, magazine.

## Tie-breaks, in order

1. **Paid versus owed decides receipts versus bills.** A PAID stamp, a zero balance or a
   payment confirmation means receipts. A due date with an amount still owed means bills.
2. **A card document that asks for a payment is a bill.** One that only lists transactions
   is a statement.
3. **A quote, estimate, proforma or budget is neither a bill nor a receipt:** triage.
4. **Anything that fits no category is TRIAGE.** The benchmark calls these documents
   distractors, and filing one of them into a category is the worst error there is.
   Examples: CV, cover letter, meeting minutes, slide text, school work, recipe, lab
   result, prescription, boarding pass, event ticket, payslip, tax return summary, form to
   fill in, course-completion certificate, shipping label, itinerary, notes, chat export.
5. **When a document is honestly ambiguous under these rules, it does not belong in the
   benchmark.** Leave it out.

## In code

The seven pairs are `CATEGORIES` in `bench/corpus/api.py` (canonical slug to Portuguese
slug), and the label of a distractor is `TRIAGE`. A test keeps that table and this page
from drifting apart.
