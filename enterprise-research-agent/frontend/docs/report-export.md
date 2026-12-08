# Export a report (FR-09)

Open a completed research report and scroll to its export controls.

- **Export Markdown** downloads `research-{job_id}.md` as UTF-8, including the question, report
  Markdown and a reference list with source filenames and page/section metadata.
- **Export PDF** opens browser printing. Choose **Save as PDF**, choose a destination and save.
  Print styles hide navigation, controls and the interactive source panel. The PDF includes
  the question, rendered report and a source list; long reports paginate on A4, including long
  reference lists. Reports without citations omit the source section. The download filename
  stays active until `afterprint`, including browsers with an asynchronous print dialog.

Only successful jobs with a nonempty report are exportable. Export runs in the browser and
does not send the report to an external service. Printing can be restricted by browser policy;
the UI reports a failure if the print dialog cannot open.

Run `npm run test -- --run src/components/ReportExport.test.tsx` from `frontend`.
For manual acceptance, inspect Vietnamese text and a multi-page PDF with actual browser print settings.
