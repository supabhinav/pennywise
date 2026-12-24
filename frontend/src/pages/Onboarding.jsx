import { useState } from 'react'
import { post } from '../api'
import { Field, Form, Input, Modal, Money, Select, useApp, useForm } from '../ui'

export default function Onboarding() {
  const { me, session, save, reload } = useApp()
  const [step, setStep] = useState(0)
  const { values: v, bind } = useForm({ currency: me.currency, bank: '', balance: '', budget: '' })
  const finish = async () => { await post('profile', { onboarded: true }); reload() }
  const next = [
    async () => { await save(post('profile', { currency: v.currency })); setStep(1) },
    async () => { if (v.bank) await save(post('accounts', { name: v.bank, kind: 'bank', opening: v.balance || 0 })); setStep(2) },
    async () => { if (v.budget) await save(post('budgets', { category: null, amount: v.budget })); await finish() },
  ][step]
  return (
    <Modal name={`Set up PennyWise, step ${step + 1} of 3`} onClose={finish}>
      <Form key={step} submit={step === 2 ? 'Finish' : 'Next'} onSubmit={next}>
        {step === 0 && <><p className="text-muted">Pick the currency you use most. Do this first: it does not convert amounts you save later.</p>
          <Field label="Main currency"><Select {...bind('currency')} options={Object.keys(session.currencies)} /></Field></>}
        {step === 1 && <><p className="text-muted">You already have a Cash account. Add your main bank account too, or leave this empty.</p>
          <Field label="Bank name"><Input {...bind('bank')} placeholder="For example HDFC" maxLength={40} /></Field>
          <Field label="Balance today"><Money {...bind('balance')} min="0" /></Field></>}
        {step === 2 && <><p className="text-muted">Set a limit for all spending in a month. You will be warned at 80%, 90% and 100%.</p>
          <Field label="Monthly budget" hint="Optional. You can add one for each category later."><Money {...bind('budget')} /></Field></>}
      </Form>
    </Modal>
  )
}
