import { execFileSync } from 'node:child_process'
import { expect, test } from '@playwright/test'

const python = process.platform === 'win32' ? '..\\.venv\\Scripts\\python' : '../.venv/bin/python'

/** Read the downloaded file with the same library that wrote it. */
function readExport(path: string): Record<string, unknown>[] {
  const code = `
import json, sys
from openpyxl import load_workbook
header, *rows = load_workbook(open(sys.argv[1], "rb"))["Company records"].iter_rows(values_only=True)
print(json.dumps([dict(zip(header, row)) for row in rows], default=str))`
  return JSON.parse(execFileSync(python, ['-c', code, path], { encoding: 'utf8' }))
}

test('import two files, approve a case and find it in the export', async ({ page }) => {
  await page.goto('/import')
  await page.getByLabel('1. Company records').setInputFiles('../sample_data/company_records.csv')
  await expect(page.getByText('Loaded 505 rows.')).toBeVisible()
  await page.getByLabel('2. Bank statement').setInputFiles('../sample_data/bank_statement.csv')
  await expect(page.getByText('Loaded 508 rows.')).toBeVisible()
  await page.getByRole('button', { name: 'Run the matching rules' }).click()
  await expect(page.getByText('430 matched automatically')).toBeVisible()

  await page.getByRole('link', { name: 'Open the review queue' }).click()
  await page.getByLabel('Type').selectOption('Bank fee')
  await expect(page.getByText('10 cases, oldest first')).toBeVisible()
  await page.getByRole('link', { name: /^Case/ }).first().click()

  const heading = page.getByRole('heading', { level: 1 })
  await expect(heading).toContainText('Bank fee')
  const caseId = Number((await heading.textContent())!.match(/\d+/)![0])
  await page.getByLabel('Your name').fill('Amy')
  await page.getByLabel('Note (required)').fill('The bank confirmed the fee.')
  await page.getByRole('button', { name: 'Yes, they belong together' }).click()
  await expect(page.getByText(`Case ${caseId} approved.`)).toBeVisible()

  await page.getByRole('link', { name: 'Results' }).click()
  await expect(page.getByText('430 of 505')).toBeVisible()
  const download = page.waitForEvent('download')
  await page.getByRole('link', { name: 'Download as Excel' }).click()
  const rows = readExport(await (await download).path())

  expect(rows).toHaveLength(505)
  expect(rows.find((row) => row.Case === caseId)).toMatchObject({
    Result: 'Matched by a person',
    Rule: 'bank_fee',
    'Decided by': 'Amy',
    Note: 'The bank confirmed the fee.',
  })
})
