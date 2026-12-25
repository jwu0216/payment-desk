# Payment desk

Payment desk compares a company's payment records with its bank statement. Most payments show up in the bank exactly as recorded. A few don't, because the bank took a fee, someone swapped two digits, or the money arrived in two parts, and finding those by hand is slow.

The app closes the matches that are certain and puts the rest in a queue for a person to check. The case page marks what differs between the two sides, and every decision is saved with the reviewer's name and reason.

[Try the live demo](https://d5f5hdg4rcinq.cloudfront.net) or [watch a one-minute video](https://youtu.be/f5rE6asKsFs). The demo resets every night.

![A case where two digits of the reference are swapped](docs/images/case.png)

All the data is made up. The project has no real users or customers.

## How it works

```mermaid
flowchart LR
    A[Company records] --> C{Every row valid?}
    B[Bank statement] --> C
    C -- no --> D[Nothing is saved.<br/>Every problem is listed.]
    C -- yes --> E[Seven matching rules]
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
| Combined payment | One bank line with the reference of one bill that equals the total of 2 to 4 bills from the same customer, up to 30 days later | A person |
| Reference typo | Same amount, 0 to 3 days later, with one wrong digit or two swapped digits in the reference | A person |

If a mistyped reference could belong to two different records, or two sets of bills add up to the same total, the app doesn't suggest any of them.

Banks don't always write a reference the way the company does. Before comparing, the app reads `inv 123456` or `Payment INV-123456` as INV-123456. A match found this way goes to a person even if everything else agrees, and the page shows the reference as the bank wrote it.

Money going out, such as bank charges, is saved but never matched. If it carries the reference of a company record, the app opens a case, because that payment may have been returned.

The rules also look back at earlier imports. If a reference was already used by an earlier record, even an exact match goes to a person, because the bill may have been recorded or paid twice.

![The results page](docs/images/results.png)

## Results

I scored the rules on 20 made-up months (seeds 301 to 320) that I hadn't looked at while the rules were being written. Each month has 540 company records and 535 bank lines.

| | Total over 20 months |
|---|---|
| Payments matched automatically | 8,600 |
| Matched automatically, but wrong | 0 |
| Suggested to a person | 1,277 |
| Suggested, but wrong | 0 |
| Missed: the money arrived, but no rule linked it | 343 |

Exactly 79.6% of payments (430 of 540) close automatically in every one of these months. That's because the generator always puts in the same number of each problem, so the percentage says more about the made-up data than about the rules. New seeds also give new records but the same kinds of problems, and I'd expect lower scores on real ones.

Of the 343 missed cases, 340 are kinds the rules don't handle. Each month has 11 bank lines with a blank reference (3 of them pay two bills at once) and 6 where the reference is wrong and a fee was taken as well. In the other 3 cases, a customer paid several bills together and had two bills for the same amount, so the app couldn't tell which one was paid. All of these stay in the review queue, where a person can link them by hand.

### Compared with simpler matching

Would one simple rule be enough? I ran three on the same 20 months. Each closes a payment with the first bank line that fits.

| Closed without a person when | Closed | Wrong or incomplete | Right, but needed a check |
|---|---|---|---|
| Same amount, 0 to 3 days later | 9,426 | 2,205 | 553 |
| Same reference | 9,380 | 460 | 320 |
| Same reference and amount | 8,820 | 100 | 120 |
| The app's rules | 8,600 | 0 | 0 |

Matching on reference and amount comes close. Its 100 incomplete matches are all bills that were recorded twice: it closes one copy and never says that the other is a duplicate. The 120 in the last column are the right records, but the money came more than 3 days late. I chose to have a person look at those, so that column partly reflects my own choice. The app closes 220 fewer payments than this method, and in return a person sees every one of these cases with the reason next to it.

`python scripts/compare.py` prints this table. `python scripts/score.py` scores the sample month. It's the only program that reads the answer key, and a test fails if the app's code ever mentions it.

## Design choices

Only exact matches close automatically. If the app wrongly closes a payment, the mistake can go unnoticed, while a missed match only costs a person some time.

About 5% of the automatic matches still go to a person at random. Real records don't come with an answer key, so a team would need some way to notice that a rule had started going wrong.

Amounts are stored in whole cents because decimals like 0.1 can't be stored exactly, and the parts of a split payment might then not add up to the total.

A file is saved completely or not at all. If half a file were saved, the payments in the other half would look as if they had never reached the bank.

Past decisions can't be changed or deleted, and the database enforces this itself. If two reviewers open the same case, the first decision counts and the second reviewer is told the case is already closed.

## Try the demo with Docker

With Docker installed, one command builds the app, starts it with its own database and loads the sample month:

```powershell
docker compose up --build
```

Then open <http://localhost:8080>. In the demo, uploads are turned off, the reviewer's name is fixed and notes come from a list, so a visitor can't add real bank data or leave text for others. The API checks these rules itself. The sample data comes back every night, or right away with this command:

```powershell
docker compose exec nightly python backend/demo_data.py now
```

The web part of the demo uses a database account that can add decisions but can't change past ones or alter any table. A separate program with the owner's account does the reset by building all the tables again. To stop the demo and delete its data, run `docker compose down --volumes`.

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
| `scripts` | The data generator, the scoring script and a check of the running demo |
| `tests`, `frontend/e2e` | Python tests and the browser test |
| `Dockerfile`, `compose.yaml`, `deploy` | The demo in Docker, and the files that put it on AWS |
| `docs/requirements.md` | What the app must do, as user stories |

## Not done yet

There are no logins: reviewers type their own name, so the full app should only run on your own computer. The online demo is limited: it has only made-up data, and visitors cannot upload files or write their own notes. Days are counted on the calendar, so weekends and holidays can make a payment look later than it is. The app also works in one currency only. A returned payment gets its own case, but the match it cancels still counts as matched in the results.
