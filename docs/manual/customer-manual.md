# Aurora Bank — customer manual

Aurora Bank is a **simulated** bank: the money, people and data in it are not real. This manual walks through the customer area at `/app`. Screenshots use synthetic data.

> **Development note:** in the development stack a small "Dev OTP inbox" box appears at the bottom left and shows one-time passwords. It never appears in a production build, where codes arrive by email.

## 1. Signing in

1. Open the web app and choose **Sign in**. You are taken to the Aurora sign-in page.
2. Enter your username and password.
3. Enter the 6-digit code from your authenticator app. Two-step sign-in is required for everyone.
4. After sign-in you land on **Home**.

Your session ends after 15 minutes of inactivity, or 8 hours in total. Use **Sign out** (top right) on a shared device. Aurora never keeps your sign-in in the browser's storage: it uses a protected cookie only.

## 2. Home

![Home](img/customer-home.png)

- **Total available balance** and a card for each account.
- **Recent transactions**: use **See all** for the full list.
- **Spending** this month against last month, and **income against spending** for six months. Each chart has **View as table** for the exact numbers.
- Below these: your financial health score with the three things behind it, any items **needing your attention** (alerts, held payments), and up to three **recommendations**, each with the reason you are seeing it. Choose **Dismiss** and we will not show it again for 30 days.
- **Make a transfer** and **Add payee** are shortcuts at the top.

## 3. Transactions

![Transactions](img/customer-transactions.png)

Choose an account, then filter by date range, text, category, money in or out, and minimum amount. Select a row to see its details. **Export CSV** (top right of the list) downloads the filtered list.

## 4. Payees

![Payees](img/customer-payees.png)

A payee is someone you can pay. To add one:

1. Choose **Add payee** and enter the name on the account, the account number and the bank's IFSC code.
2. Aurora checks the name against the account and tells you whether it **matches**, **nearly matches** (check the spelling) or **does not match**.
   - If it does not match, you must confirm a second time that you want to continue. Be careful: this is how people end up paying the wrong person.
3. Enter the one-time password to confirm. Without it, no payee is created.

For safety a new payee is in a **cooling period** for 24 hours, during which you can send them at most ₹50,000 in total. You can delete a payee at any time.

## 5. Transferring money

![Transfer](img/customer-transfer.png)

You can send money between your own accounts, to another Aurora customer, or to an account at another bank.

1. **From**: pick the account.
2. **To**: pick your other account or a payee.
3. **Amount** and an optional reference.
4. **Review**: you see the fee before you confirm. Transfers to other banks cost ₹2.50 below ₹10,000 and ₹5 from ₹10,000, plus 18% GST on the fee. Transfers within Aurora are free.
5. **Safety check** (only sometimes): if a payment looks unusual, Aurora asks a few questions, such as whether someone asked you to move money to keep it safe. **Answer honestly.** Scammers rely on people hurrying and keeping quiet.
6. **OTP**: enter the code. It is tied to this amount and this payee, so it cannot be reused for another payment.
7. **Status**: the status updates by itself.

What the final status means:

| Status | Meaning |
|---|---|
| Completed | The money has arrived |
| On hold for a safety check | We paused it to check it is safe; a specialist will review it and you will be told |
| Returned by the receiving bank | The other bank did not accept it; the money is back in your account |
| Cancelled or blocked | The payment did not go ahead and no money left your account |

## 6. Security centre

![Security centre](img/customer-security.png)

- **Was this you?** lists activity we want you to confirm, such as a payment held for review, a new payee or a sign-in from a new device.
  - Choose **Yes, it was me** if you recognise it.
  - Choose **No, this wasn't me** if you do not. Aurora **immediately freezes outgoing payments** on your account and raises the matter with our fraud team. Your money and incoming payments are not affected.
- **Freeze outgoing payments** lets you freeze your own account at any time, if you think someone else can reach it or you have been tricked into paying. You confirm first. No transfers leave your accounts until Aurora support unfreezes them after a check (only a fraud supervisor can). Incoming payments carry on.
- **Scam-safety tips** are a short list of the tricks scammers use.
- **Recent security events** shows your latest sign-ins and changes.

If you ever see something you do not recognise, choose **No, this wasn't me** first and ask questions afterwards.

## 7. Products

![Products](img/customer-products.png)

- **Loans**: move the amount and tenure sliders to see the monthly EMI, total interest and the repayment schedule. Aurora also tells you what you could safely borrow, based on your income, and whether you look eligible. If you are, you can apply: an application is recorded as submitted (nothing is paid out in this simulation).
- **Investments**: answer a short risk questionnaire to get a risk profile and a suggested split between asset classes, and see only products that suit your profile.
- **Savings** and **Insurance**: browse the available products.

Figures are illustrative and are not offers or advice.

## 8. Ask Aurora (assistant)

![Assistant](img/customer-assistant.png)

Ask questions in plain language, such as "How much did I spend on dining last month?" or "Can I afford a personal loan of 3 lakh?". Answers appear as they are written and use your own figures.

- The assistant can **look things up but cannot move money**. For a payment it gives you a link to the transfer page.
- It does not give personal investment, legal or tax advice.
- Use the thumbs to rate an answer, and **Clear history** to start again. Never type passwords, OTPs or full card or account numbers: they are removed before anything is processed, but there is no reason to share them.
- Conversations are kept for 90 days only if you allow it, and you can delete them yourself.

## 9. Privacy and consent

![Privacy](img/customer-privacy.png)

You choose how Aurora uses your data. There are three separate switches:

| Choice | If on | If off |
|---|---|---|
| Analytics | Anonymous app-usage data helps improve the app | No usage data is collected |
| Personalisation | Recommendations use your transactions | You see general suggestions, labelled as such |
| Assistant history | Past assistant chats are kept for 90 days | Only minimal metadata is kept |

Changes take effect straight away, and turning one off also stops processing for that purpose. The page shows when you gave or withdrew each consent and which notice version applied. **Download my data (JSON)** gives you a copy of what Aurora holds about you.

## 10. Getting help

Every error message ends with a **reference** (a long id). Quote it to support: it lets us find exactly what happened without needing any of your personal details.
