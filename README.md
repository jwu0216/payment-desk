# Payment desk

Payment desk compares a company's payment records with its bank statement. Most payments show up in the bank exactly as recorded. A few don't, because the bank took a fee, someone swapped two digits, or the money arrived in two parts, and finding those by hand is slow.

The app closes the matches that are certain and puts the rest in a queue for a person to check. The case page marks what differs between the two sides, and every decision is saved with the reviewer's name and reason.

![A case where two digits of the reference are swapped](docs/images/case.png)

All the data is made up. The project has no real users or customers.

## How it works

```mermaid
flowchart LR
    A[Company records] --> C{Every row valid?}
    B[Bank statement] --> C
    C -- no --> D[Nothing is saved.<br/>Every problem is listed.]
    C -- yes --> E[Six matching rules]
    E -- same reference, same amount,<br/>0 to 3 days later --> F[Matched automatically]
    E -- anything less certain --> G[Review queue]
    F -- about 5% chosen at random --> G
    G --> H[A person decides<br/>and writes why]
    F --> I[Results and Excel export]
    H --> I
```

| Rule, in the order they run | What it finds | Who closes it |
|---|---|---|
| Recorded twice | The same reference entered two or more times | A person |
| Exact match | One bank line with the same reference and amount, 0 to 3 days later | The app |
| Split payment | Several bank lines with the same reference that add up to the payment | A person |
| Bank fee | Same reference, but the bank received up to $5.00 less | A person |
| Late arrival | Same reference and amount, 4 to 30 days later | A person |
| Reference typo | Same amount, 0 to 3 days later, with one wrong digit or two swapped digits in the reference | A person |

If a mistyped reference could belong to two different records, the app doesn't suggest either one.

![The results page](docs/images/results.png)

## Results

I scored the rules on 20 made-up months (seeds 101 to 120) that I hadn't looked at while the rules were being written. Each month has 505 company records and 508 bank lines.

| | Total over 20 months |
|---|---|
| Payments matched automatically | 8,600 |
| Matched automatically, but wrong | 0 |
| Suggested to a person | 920 |
| Suggested, but wrong | 0 |
| Missed: the money arrived, but no rule linked it | 280 |

Exactly 85.1% of payments (430 of 505) close automatically in every one of these months. That's because the generator always puts in the same number of each problem, so the percentage says more about the made-up data than about the rules. New seeds also give new records but the same kinds of problems, and I'd expect lower scores on real ones.

The 280 missed cases are of two kinds. Each month has 8 bank lines with a blank reference and 6 where the reference is wrong and a fee was taken as well. They stay in the review queue, where a person can link them by hand.

`python scripts/score.py` scores the sample month. It's the only program that reads the answer key, and a test fails if the app's code ever mentions it.

## Design choices

Only exact matches close automatically. If the app wrongly closes a payment, the mistake can go unnoticed, while a missed match only costs a person some time.

About 5% of the automatic matches still go to a person at random. Real records don't come with an answer key, so a team would need some way to notice that a rule had started going wrong.

Amounts are stored in whole cents because decimals like 0.1 can't be stored exactly, and the parts of a split payment might then not add up to the total.

A file is saved completely or not at all. If half a file were saved, the payments in the other half would look as if they had never reached the bank.

Past decisions can't be changed or deleted, and the database enforces this itself. If two reviewers open the same case, the first decision counts and the second reviewer is told the case is already closed.

## Run it on your computer

You need Python 3.13, Node.js 24 and PostgreSQL 17. The commands are for Windows. On macOS or Linux, use `.venv/bin/` in place of `.venv\Scripts\`.

Set up once. The third command asks for the password you chose when installing PostgreSQL, uses it once and doesn't save it.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python backend\setup_database.py
npm --prefix frontend ci
```

Start the API:

```powershell
.venv\Scripts\python -m uvicorn app.api:app --app-dir backend
```

Start the web pages in a second terminal, then open <http://localhost:5173>:

```powershell
npm --prefix frontend run dev
```

On the Import page, load `company_records.csv` and `bank_statement.csv` from `sample_data`, then run the matching rules. Try `company_records_broken.csv` too, to see how problems are reported.

After getting a newer version of the code, run `.venv\Scripts\python -m alembic upgrade head` to update the database.

### Tests

```powershell
.venv\Scripts\python -m pytest
npm --prefix frontend test
npm --prefix frontend run test:browser
```

The last one needs Chrome. It imports two files, approves a case and finds it in the Excel export. Don't run it together with pytest, because both empty the test database.

## Where things are

| Folder | What it holds |
|---|---|
| `backend/app` | File checks, matching rules, cases, reports and the API (FastAPI, SQL) |
| `backend/migrations` | Every change to the database tables, in order (Alembic) |
| `frontend/src` | The web pages (React, TypeScript) |
| `scripts` | The data generator and the scoring script |
| `tests`, `frontend/e2e` | Python tests and the browser test |
| `docs/requirements.md` | What the app must do, as user stories |

## Not done yet

The biggest gap is one bank line that pays several bills, which is common between companies. For now a person has to link those by hand. There are also no logins: reviewers type their own name, so the app should only run on your own computer. Days are counted on the calendar, so weekends and holidays can make a payment look later than it is.
