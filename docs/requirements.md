# Requirements

These are the things the app must do, from the point of view of the people who use it. A clerk imports the files, a reviewer decides the uncertain cases, and a manager reads the results. You can try each check in the app, and most are also covered by automatic tests.

### 1. Import a file
As a clerk, I want to load the company records and the bank statement, so that they can be compared.
- CSV and Excel files both work.
- After a good import, the page shows how many rows were loaded.

### 2. See everything wrong with a file
As a clerk, I want every problem listed at once, so that I can fix the file in one go.
- Each problem shows its row, its column and what is wrong.
- If any row has a problem, nothing from the file is saved.

### 3. Avoid double imports
As a clerk, I want to be stopped if I load the same file twice, so that payments aren't counted twice.
- The same file is refused, even under a new name.
- A new file that repeats an earlier payment ID or bank ID is refused.

### 4. Skip the obvious records
As a reviewer, I want clear matches closed for me, so that I only see records that need a person.
- A match closes automatically only with the same reference, the same amount and a bank date 0 to 3 days later.
- If two bank lines share that reference, it doesn't close automatically.
- A reference that is written differently or was used before goes to a person.
- Money going out is never matched. If it has the reference of a company record, a case opens.

### 5. Find the next case
As a reviewer, I want to filter the queue, so that I can work on one kind of problem at a time.
- I can filter by type, smallest amount, date and status.
- After a decision, the next case with the same filters opens.

### 6. See what differs
As a reviewer, I want both sides next to each other with the differences marked, so that I don't have to compare digit by digit.
- Different characters, amounts and dates are highlighted.
- One sentence explains why the records were put together.

### 7. Decide, and say why
As a reviewer, I want to approve or reject a match with a note, so that others can understand it later.
- A name and a note are both required.
- After a rejection, the records return to the queue, and the same match isn't suggested again.
- If someone else has already closed the case, I'm told and nothing changes.

### 8. Link records by hand
As a reviewer, I want to link records that no rule matched, so that they don't stay open.
- Waiting records from the other side are listed, closest amount first.
- I can link more than one record.

### 9. Trace a decision
As a manager, I want the full history of a case, so that I can answer questions about it.
- Every step shows who, when and why.
- The history can't be edited or deleted.

### 10. Report the results
As a manager, I want totals on screen and in Excel, so that I can see what is still open.
- Every record appears in the export exactly once, with its result.
- The totals in the export equal the totals in the database, to the cent.
- The results show how many spot checks found a wrong match.
