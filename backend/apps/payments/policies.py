PERMISSIONS = [
    # Step 6.1 (doc 21 §5.2, D6-5): it decides where the shop's money goes.
    ("payments.account.manage", "Connect and manage the business's payment-provider account"),
    # D6-4: part of selling, so cashiers and up.
    ("payments.gateway.use", "Ask the customer to pay through the payment provider at a till"),
    ("payments.reconciliation.view", "View payments confirmed by the provider"),
    # Step 6.5 (doc 21 §5.5): a payment taken but not on any sale is attached to its sale.
    ("payments.payment.attach", "Attach a provider payment that was not used to its sale"),
    # Step 6.4 (doc 21 §5.4, D6-8): approve or close refunds through the provider, and refund
    # a payment that was on no sale.
    ("payments.refund.manage", "Approve and manage refunds through the payment provider"),
]
