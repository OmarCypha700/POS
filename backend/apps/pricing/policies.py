PERMISSIONS = [
    # Step 6.6 (doc 21 §5.6): the business's own fee schedules, each with where and when it
    # was checked. We ship no rates.
    ("pricing.fees.manage", "Enter the payment fee schedules the business pays"),
    # Step 6.7 (doc 21 §5.7, D6-9): suggest prices, and approve them (never one's own run).
    ("pricing.recommendation.run", "Run the pricing assistant and ask for its prices"),
    ("pricing.price_change.approve", "Approve prices suggested by the pricing assistant"),
]
