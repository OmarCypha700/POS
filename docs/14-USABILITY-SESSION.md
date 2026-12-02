# 14 — Usability Session: First Sale in 5 Minutes (Phase 3, exit criterion 1)

**Goal:** check that a new shop owner can register, add a product and record a sale **in 5 minutes or less, without help**.
**Who:** 5 shop owners (or the person who runs the till), arranged by the product owner. They should not have seen the app before.
**What this does not test:** credit, expenses, reports or exports. Those can be shown after the timed part if there is time.

---

## 1. Before the session

| Item | Detail |
|---|---|
| Device | An Android phone with Chrome, ideally the participant's own kind of phone. Use one phone per session, with the app **not** signed in. |
| App address | The demo over HTTPS (doc 10 §3), or `http://localhost:8100` on the phone through USB port forwarding (doc 15 §2). Check that the sign-up page opens. |
| Clean state | Each participant creates **their own new business**. Before each session, sign out and clear the site data (Chrome → Settings → Site settings → the demo address → Clear & reset) so the next person starts fresh. |
| Timer | A phone stopwatch, or the observer's watch. |
| Products | Have three real items from the shop on the table (e.g. a tin of milk, a soap, a drink) with their prices written on a card. Participants may use their own instead. |
| Cash | A few notes, so "taking the money" feels real. |
| Sheets | One observation sheet (§4) per participant, printed or on a laptop. |
| Roles | One **facilitator** (talks) and, if possible, one **observer** (writes). Do not help during the timed part. |
| Consent | Read the consent text (§2). Record only what the sheet asks. No photos of faces; screen recording only with permission. |

## 2. Consent (read aloud)

> "We are testing a new shop till app, not you. There are no wrong answers. If something is confusing, that is the app's fault, and it helps us to see it. I won't help while you try, but you can stop at any time. I'll write down what happens and what you say, without your name. You will create a pretend shop on a test system; nothing is real money, and the test data is deleted afterwards. Is that okay?"

Write down the time and "consent: yes" on the sheet. If the answer is no, thank them and end the session.

## 3. Script

### 3.1 Warm-up (2 minutes, not timed)

- "What do you sell? How do you keep track of sales today? (Book, memory, another app?)"
- "Do you use WhatsApp or mobile money on this kind of phone?"
- Note the answers in the sheet's background section.

### 3.2 The task (timed, 5-minute target, stop at 10 minutes)

Read this once, word for word, and then start the timer:

> "Imagine you just heard about this app and want to try it in your shop. Please **create your shop in the app, add one thing you sell, and sell one of it to me for cash.** I am your customer; here is the money. Please think aloud: say what you are looking for and what you expect to happen. I can't help you, but you can tell me when you think you are finished."

While they work:
- **Don't help.** If they ask, say "What would you try?" If they are stuck for **60 seconds** on one screen, you may say only "Take your time; what are you looking for?" Write it down as a **prompt**.
- If they have been stuck for **3 minutes** in total, or they ask to stop, give the smallest hint that unblocks them. Write it down as **assisted**: that attempt no longer counts as "without help".
- Write the time at each milestone (sheet §4.2).
- Write down their own words when they are surprised, unsure or pleased.

**Stop the timer** when the receipt is on screen. If they don't reach a receipt, stop at 10 minutes.

### 3.3 Short questions afterwards (3 minutes)

1. "On a scale of 1 (very hard) to 5 (very easy), how easy was that?"
2. "What was the most confusing moment?"
3. "Was anything missing that you need in your shop every day?"
4. "Would you give the customer this receipt on WhatsApp? (Show **Share**.)"
5. "If this worked without internet, would you use it instead of your book? What would stop you?"

### 3.4 Optional demo (not timed, if they have time)

Show them a sale on credit, a debt payment, an expense, the **Today** page, and the receipt details in **Settings**. Write down their reactions on the sheet's free-text line.

## 4. Observation sheet (one per participant)

### 4.1 Session

| Field | Value |
|---|---|
| Participant code | P1 / P2 / P3 / P4 / P5 (no names) |
| Date and place | |
| Phone model and browser | |
| Kind of shop | |
| How they track sales today | |
| Consent given (time) | |
| Facilitator / observer | |

### 4.2 Timings (minutes:seconds from start)

| Milestone | Time | Prompts (count) | Assisted? (Y/N, what) |
|---|---|---|---|
| Sign-up screen filled and **Create business** pressed | | | |
| Lands on the till and notices the **Getting started** list | | | |
| Opens **Products** (through the list or the menu) | | | |
| First product saved | | | |
| Back at the till, product tapped | | | |
| Cash entered and **Complete sale** pressed | | | |
| **Receipt on screen (stop)** | | | |

**Result:** ☐ Done in ≤ 5:00 without help ☐ Done in ≤ 5:00 with prompts only ☐ Done but over 5:00 ☐ Assisted ☐ Not completed

### 4.3 Problems seen

Use one line per problem. **Severity:** 1 = cosmetic, 2 = slowed them down, 3 = needed a prompt, 4 = blocked or needed help.

| # | Screen | What happened (their words if possible) | Severity |
|---|---|---|---|
| | | | |
| | | | |
| | | | |

### 4.4 Answers

| Question | Answer |
|---|---|
| Ease, 1–5 | |
| Most confusing moment | |
| Missing for daily use | |
| Share on WhatsApp? | |
| Would they switch from their book? What would stop them? | |
| Anything else said | |

## 5. Reading the results (after all 5 sessions)

- **Criterion 1 is met** if **at least 4 of 5** participants finish in **5:00 or less without help** (prompts allowed, no assists), and nobody hits a severity-4 problem that the others also hit. The product owner may set a stricter bar before the sessions.
- Combine all the problem tables. Group the same problem across participants and rank the groups by **how many people hit it × severity**.
- For each group with severity 3 or 4, or hit by 2 or more people: propose a fix, then the product owner decides before Phase 4.
- Record the outcome in doc 13 §10 (3.8): times per participant, the result line, the top problems and the decisions.
- Delete the test businesses afterwards (`demo.py reset --yes` on the demo server), or keep the session data on a server that holds only fictional data.

## 6. What a dry run showed (2 Dec 2026, Claude, not a real participant)

I ran the task myself on a 375 × 812 phone-sized screen, to catch obvious friction before real sessions. **This is not evidence for criterion 1**, because I know the app.
- The path was sign-up (4 fields) → till with **Getting started** (0 of 3) → **Add your first products** → name, price, opening stock → **Add product** → **Checkout** → tap the product → **GHS 50.00** → **Complete sale** → receipt with change GHS 15.00, and the checklist at 2 of 3.
- Three problems were fixed straight away:
  - On a phone, the menu wrapped onto three lines above everything. It is now one row that scrolls sideways, with the business name and **Sign out** on their own line.
  - An empty till said products "download automatically when online", which is misleading for a brand-new business. It now says "No products yet. **Add your first product**".
  - After a product was saved there was no way back to selling. The message now ends with **Sell it at the till**.
- Left for the sessions to judge:
  - Business details are step 1 of the checklist but are not needed for a first sale.
  - The checklist pushes the till down on a small phone; it can be hidden.
